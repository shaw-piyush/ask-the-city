import time
from dataclasses import dataclass
from typing import Protocol

import duckdb

from app.charts import validate_chart
from app.db import QueryResult, QueryTimeout, run_query
from app.guard import check_sql
from app.llm import (
    LLM,
    LLMAnswer,
    LLMOutputError,
    LLMResult,
    LLMUnavailable,
    RepairContext,
    TokenUsage,
)

LLM_UNAVAILABLE_MESSAGE = (
    "The language model is not available right now. Try again later, or pick a demo question."
)
LLM_INVALID_MESSAGE = "The language model returned an invalid answer. Try rephrasing the question."
DAILY_CAP_MESSAGE = (
    "Today's question limit has been reached. Try again tomorrow, or pick a demo question."
)
ERROR_DETAIL_CHARS = 200


class AskError(Exception):
    """A request that ends in an API error response."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class CallCap(Protocol):
    def try_acquire(self) -> bool: ...


@dataclass
class AskTrace:
    """What one question cost: LLM calls, tokens, timings and the last SQL tried."""

    llm_ms: float = 0.0
    query_ms: float = 0.0
    llm_calls: int = 0
    sql: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0
    error: str | None = None

    def add_usage(self, usage: "TokenUsage") -> None:
        self.input_tokens += usage.input_tokens
        self.output_tokens += usage.output_tokens
        self.cache_read_input_tokens += usage.cache_read_input_tokens
        self.cache_creation_input_tokens += usage.cache_creation_input_tokens


def _first_line(text: str, limit: int = ERROR_DETAIL_CHARS) -> str:
    lines = text.strip().splitlines()
    return (lines[0].strip() if lines else "")[:limit]


def _call_llm(
    llm: LLM,
    question: str,
    schema_card: str,
    repair_context: RepairContext | None,
    trace: AskTrace,
    daily_cap: CallCap | None,
) -> LLMAnswer:
    if daily_cap is not None and not daily_cap.try_acquire():
        raise AskError(503, "daily_cap_reached", DAILY_CAP_MESSAGE)
    trace.llm_calls += 1
    start = time.perf_counter()
    try:
        result: LLMResult = llm.answer(question, schema_card, repair_context)
    except LLMUnavailable as e:
        trace.error = _error_detail(e)
        raise AskError(503, "llm_unavailable", LLM_UNAVAILABLE_MESSAGE) from e
    except LLMOutputError as e:
        trace.error = _error_detail(e)
        if e.usage is not None:
            trace.add_usage(e.usage)
        raise AskError(503, "llm_unavailable", LLM_INVALID_MESSAGE) from e
    finally:
        trace.llm_ms += (time.perf_counter() - start) * 1000
    trace.add_usage(result.usage)
    return result.answer


def _error_detail(e: Exception) -> str:
    """`ClassName: first line of the message`, short enough for one log line."""
    return f"{type(e).__name__}: {_first_line(str(e))}"


def _run(
    cur: duckdb.DuckDBPyConnection, sql: str, timeout_s: float, trace: AskTrace
) -> QueryResult:
    start = time.perf_counter()
    try:
        return run_query(cur, sql, timeout_s=timeout_s)
    finally:
        trace.query_ms += (time.perf_counter() - start) * 1000


def ask(
    question: str,
    llm: LLM,
    con: duckdb.DuckDBPyConnection,
    schema_card: str,
    as_of: str,
    timeout_s: float = 5.0,
    daily_cap: CallCap | None = None,
    trace: AskTrace | None = None,
) -> dict:
    """Answer a question end to end and return the `/ask` response body.

    Makes at most two LLM calls: the first answer, plus one repair if the SQL is
    rejected by the guard or fails to run. Raises AskError for every error outcome.
    Each call runs its query on its own cursor, so a timeout interrupt only stops
    this request's query.

    If `daily_cap` is given, a slot is taken before every LLM call (repairs too), and
    503 `daily_cap_reached` is raised when none is left. Pass a `trace` to read the
    call count, token usage and timings afterwards, including when AskError is raised.
    """
    trace = trace if trace is not None else AskTrace()
    answer = _call_llm(llm, question, schema_card, None, trace, daily_cap)
    repaired = False
    cur = con.cursor()
    try:
        while True:
            if answer.cannot_answer is not None:
                raise AskError(422, "cannot_answer", answer.cannot_answer)
            sql = answer.sql
            trace.sql = sql
            guard = check_sql(sql)
            if not guard.ok:
                if repaired:
                    raise AskError(
                        422,
                        "unsafe_sql",
                        "The generated SQL was rejected as unsafe: "
                        + _first_line(guard.reason or "rejected"),
                    )
                repair = RepairContext(previous_sql=sql, error=guard.reason or "rejected")
            else:
                try:
                    result = _run(cur, sql, timeout_s, trace)
                    break
                except QueryTimeout as e:
                    prefix, detail = "The query timed out: ", str(e)
                except duckdb.Error as e:
                    prefix, detail = "The query failed: ", str(e)
                if repaired:
                    raise AskError(422, "query_failed", prefix + _first_line(detail))
                repair = RepairContext(previous_sql=sql, error=prefix + detail)
            answer = _call_llm(llm, question, schema_card, repair, trace, daily_cap)
            repaired = True
    finally:
        cur.close()

    outcome = validate_chart(answer, result)
    explanation = answer.explanation
    if outcome.note:
        explanation = f"{explanation} {outcome.note}" if explanation else outcome.note
    return {
        "question": question,
        "sql": sql,
        "chart": outcome.chart.model_dump(),
        "columns": outcome.result.columns,
        "rows": outcome.result.rows,
        "row_count": outcome.result.row_count,
        "truncated": outcome.result.truncated,
        "explanation": explanation,
        "as_of": as_of,
        "cached": False,
        "timing_ms": {"llm": round(trace.llm_ms), "query": round(trace.query_ms)},
    }
