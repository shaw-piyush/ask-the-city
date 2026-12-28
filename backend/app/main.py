import json
import logging
import sys
import threading
import time
from contextlib import asynccontextmanager
from http import HTTPStatus

import duckdb
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import db
from app.config import Settings
from app.limits import DailyCap, LRUCache, SlidingWindowLimiter
from app.llm import LLM, make_llm
from app.pipeline import LLM_UNAVAILABLE_MESSAGE, AskError, AskTrace, ask

MAX_BODY_BYTES = 4096
RATE_LIMITED_MESSAGE = "Too many questions from your address. Wait a minute and try again."

logger = logging.getLogger("ask_the_city")


def _configure_logging() -> None:
    """Make sure the per-request lines are printed even when nothing configures logging."""
    if logger.level == logging.NOTSET:
        logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)


def error_response(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": code, "message": message})


def _read_snapshot(settings: Settings) -> dict:
    snap = json.loads(settings.snapshot_path.read_text())
    created_range = snap["created_at_range"]
    return {
        "as_of": created_range[-1][:10],
        "row_count": snap["row_count"],
        "created_at_range": created_range,
        "source_url": snap["source_url"],
    }


class _Data:
    """Opens the database and reads the schema card on first use, so the app starts without them."""

    def __init__(self, settings: Settings):
        self._settings = settings
        self._lock = threading.Lock()
        self.con: duckdb.DuckDBPyConnection | None = None
        self.schema_card = ""
        self.as_of = ""

    def load(self) -> bool:
        with self._lock:
            if self.con is not None:
                return True
            try:
                schema_card = self._settings.schema_card_path.read_text()
                as_of = _read_snapshot(self._settings)["as_of"]
                con = db.connect(self._settings.db_path)
            except (OSError, ValueError, KeyError, IndexError, TypeError, duckdb.Error):
                return False
            self.schema_card, self.as_of, self.con = schema_card, as_of, con
            return True

    def close(self) -> None:
        with self._lock:
            if self.con is not None:
                self.con.close()
                self.con = None


async def _read_body(request: Request, limit: int = MAX_BODY_BYTES) -> bytes:
    """Read the request body, or raise AskError(413) as soon as it exceeds `limit` bytes."""
    too_large = AskError(
        413, "invalid_question", f"The request body is larger than {limit // 1024} KB."
    )
    length = request.headers.get("content-length")
    if length is not None:
        try:
            if int(length) > limit:
                raise too_large
        except ValueError:
            raise AskError(400, "invalid_question", "The Content-Length header is invalid.") from None
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise too_large
    return bytes(body)


def _log_ask(
    question: str | None,
    status: int,
    outcome: str,
    cached: bool,
    trace: AskTrace,
    start: float,
) -> None:
    logger.info(
        json.dumps(
            {
                "event": "ask",
                "question": question,
                "sql": trace.sql,
                "status": status,
                "outcome": outcome,
                "cached": cached,
                "error": trace.error,
                "llm_calls": trace.llm_calls,
                "timing_ms": {
                    "llm": round(trace.llm_ms),
                    "query": round(trace.query_ms),
                    "total": round((time.perf_counter() - start) * 1000),
                },
                "usage": {
                    "input_tokens": trace.input_tokens,
                    "output_tokens": trace.output_tokens,
                    "cache_read_input_tokens": trace.cache_read_input_tokens,
                    "cache_creation_input_tokens": trace.cache_creation_input_tokens,
                },
            }
        )
    )


def _parse_question(body: bytes, max_chars: int) -> str:
    """Return the stripped question, or raise AskError(400, invalid_question)."""

    def invalid(message: str) -> AskError:
        return AskError(400, "invalid_question", message)

    if not body.strip():
        raise invalid('Send a JSON body like {"question": "..."}.')
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        raise invalid("The request body is not valid JSON.") from None
    if not isinstance(payload, dict) or "question" not in payload:
        raise invalid('The request body must be a JSON object with a "question" field.')
    question = payload["question"]
    if not isinstance(question, str):
        raise invalid("The question must be a string.")
    question = question.strip()
    if not question:
        raise invalid("The question is empty.")
    if len(question) > max_chars:
        raise invalid(f"The question is longer than {max_chars} characters.")
    return question


def create_app(settings: Settings | None = None, llm: LLM | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    if llm is None:
        llm = make_llm(settings)
    data = _Data(settings)
    limiter = SlidingWindowLimiter(settings.rate_per_min, settings.rate_per_day)
    daily_cap = DailyCap(settings.daily_llm_call_cap)
    cache = LRUCache(settings.cache_entries)
    _configure_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        data.close()

    app = FastAPI(title="Ask the City", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        try:
            phrase = HTTPStatus(exc.status_code).phrase
        except ValueError:
            phrase = "HTTP error"
        code = phrase.lower().replace(" ", "_").replace("-", "_")
        message = exc.detail if isinstance(exc.detail, str) else phrase
        return error_response(exc.status_code, code, message)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return error_response(400, "invalid_request", "The request is not valid.")

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/meta")
    def meta():
        try:
            return _read_snapshot(settings)
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            return error_response(503, "meta_unavailable", "Snapshot info is not available.")

    @app.post("/ask")
    async def ask_route(request: Request):
        start = time.perf_counter()
        trace = AskTrace()
        question: str | None = None
        cached = False
        try:
            question = _parse_question(await _read_body(request), settings.max_question_chars)
            client_key = request.client.host if request.client else "unknown"
            if not limiter.hit(client_key):
                raise AskError(429, "rate_limited", RATE_LIMITED_MESSAGE)
            hit = cache.get(question)
            if hit is not None:
                cached = True
                trace.sql = hit["sql"]
                body = {**hit, "question": question, "cached": True,
                        "timing_ms": {"llm": 0, "query": 0}}
            else:
                if llm is None:
                    raise AskError(503, "llm_unavailable", LLM_UNAVAILABLE_MESSAGE)
                if not await run_in_threadpool(data.load):
                    raise AskError(
                        503, "data_unavailable", "The dataset is not available right now."
                    )
                body = await run_in_threadpool(
                    ask,
                    question,
                    llm,
                    data.con,
                    data.schema_card,
                    data.as_of,
                    settings.query_timeout_s,
                    daily_cap,
                    trace,
                )
                cache.put(question, body)
        except AskError as e:
            if trace.error is None:
                trace.error = f"{e.code}: {e.message}"[:300]
            _log_ask(question, e.status, e.code, cached, trace, start)
            return error_response(e.status, e.code, e.message)
        except Exception as e:
            trace.error = type(e).__name__
            _log_ask(question, 500, "internal_error", cached, trace, start)
            raise
        _log_ask(question, 200, "ok", cached, trace, start)
        return body

    return app


app = create_app()
