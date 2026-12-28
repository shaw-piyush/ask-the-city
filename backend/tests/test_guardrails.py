import asyncio
import json
import logging

import duckdb
import pytest
from fastapi.testclient import TestClient

from app import pipeline
from app.config import Settings
from app.guard import GuardResult
from app.llm import AnthropicLLM, FakeLLM, LLMResult, TokenUsage, make_llm
from app.main import create_app
from tests.test_ask_api import (  # noqa: F401  (fixtures)
    BROKEN_SQL,
    GOOD_SQL,
    UNSAFE_SQL,
    answer,
    assert_error,
    make_client,
    open_client,
    post,
    settings,
)

# Config


def test_config_defaults():
    s = Settings()
    assert (s.rate_per_min, s.rate_per_day, s.daily_llm_call_cap) == (10, 60, 500)


def test_config_from_env(monkeypatch):
    monkeypatch.setenv("RATE_PER_MIN", "3")
    monkeypatch.setenv("RATE_PER_DAY", "7")
    monkeypatch.setenv("DAILY_LLM_CALL_CAP", "11")
    s = Settings.from_env()
    assert (s.rate_per_min, s.rate_per_day, s.daily_llm_call_cap) == (3, 7, 11)


def test_config_from_env_defaults(monkeypatch):
    for name in ("RATE_PER_MIN", "RATE_PER_DAY", "DAILY_LLM_CALL_CAP"):
        monkeypatch.delenv(name, raising=False)
    s = Settings.from_env()
    assert (s.rate_per_min, s.rate_per_day, s.daily_llm_call_cap) == (10, 60, 500)


# Rate limiting


def test_rate_limited_after_per_minute_limit(make_client):
    client, llm = make_client([answer(), answer()], rate_per_min=2)
    assert post(client, "q1").status_code == 200
    assert post(client, "q2").status_code == 200
    body = assert_error(post(client, "q3"), 429, "rate_limited")
    assert "testclient" not in body["message"]
    assert len(llm.calls) == 2


def test_daily_per_ip_limit(make_client):
    client, llm = make_client([answer(), answer()], rate_per_min=100, rate_per_day=2)
    assert post(client, "q1").status_code == 200
    assert post(client, "q2").status_code == 200
    assert_error(post(client, "q3"), 429, "rate_limited")
    assert len(llm.calls) == 2


def test_cache_hits_count_against_rate_limit(make_client):
    client, llm = make_client([answer()], rate_per_min=2)
    assert post(client, "q").status_code == 200
    assert post(client, "q").json()["cached"] is True
    assert_error(post(client, "q"), 429, "rate_limited")
    assert len(llm.calls) == 1


def test_invalid_questions_do_not_count_against_rate_limit(make_client):
    client, _ = make_client([answer()], rate_per_min=1)
    for _ in range(3):
        assert_error(post(client, ""), 400, "invalid_question")
    assert post(client, "q").status_code == 200


def test_rate_limit_comes_before_llm_check(settings, open_client):
    client = open_client(Settings(**{**settings.__dict__, "rate_per_min": 1}))
    assert_error(post(client, "q"), 503, "llm_unavailable")
    assert_error(post(client, "q"), 429, "rate_limited")


# Daily LLM call cap


def test_daily_cap_reached(make_client):
    client, llm = make_client([answer(), answer()], daily_llm_call_cap=1)
    assert post(client, "q1").status_code == 200
    assert_error(post(client, "q2"), 503, "daily_cap_reached")
    assert len(llm.calls) == 1


def test_daily_cap_blocks_repair_call(make_client):
    client, llm = make_client([answer(sql=BROKEN_SQL), answer()], daily_llm_call_cap=1)
    assert_error(post(client, "q"), 503, "daily_cap_reached")
    assert len(llm.calls) == 1


def test_repair_calls_count_against_daily_cap(make_client):
    client, llm = make_client(
        [answer(sql=UNSAFE_SQL), answer(), answer(), answer()], daily_llm_call_cap=3
    )
    assert post(client, "q1").status_code == 200  # 2 calls
    assert post(client, "q2").status_code == 200  # 1 call
    assert_error(post(client, "q3"), 503, "daily_cap_reached")
    assert len(llm.calls) == 3


def test_failed_calls_count_against_daily_cap(make_client):
    client, llm = make_client(
        [answer(cannot_answer="Not in the data."), answer()], daily_llm_call_cap=1
    )
    assert_error(post(client, "q1"), 422, "cannot_answer")
    assert_error(post(client, "q2"), 503, "daily_cap_reached")
    assert len(llm.calls) == 1


# Cache


def test_cache_hit(make_client):
    client, llm = make_client([answer()], daily_llm_call_cap=1)
    first = post(client, "Which districts have the most requests?").json()
    assert first["cached"] is False
    r = post(client, "  which DISTRICTS have the   most requests? ")
    assert r.status_code == 200
    body = r.json()
    assert body["cached"] is True
    assert body["question"] == "which DISTRICTS have the   most requests?"
    assert body["timing_ms"] == {"llm": 0, "query": 0}
    for key in ("sql", "chart", "columns", "rows", "row_count", "truncated", "explanation", "as_of"):
        assert body[key] == first[key]
    assert len(llm.calls) == 1
    # The only daily slot went to the first call; the cache hit did not need one.
    assert_error(post(client, "a new question"), 503, "daily_cap_reached")


def test_errors_are_not_cached(make_client):
    client, llm = make_client([answer(cannot_answer="Not in the data."), answer()])
    assert_error(post(client, "q"), 422, "cannot_answer")
    r = post(client, "q")
    assert r.status_code == 200 and r.json()["cached"] is False
    assert len(llm.calls) == 2


def test_cache_eviction_via_api(make_client):
    client, llm = make_client([answer(), answer(), answer()], cache_entries=1)
    post(client, "q1")
    post(client, "q2")
    assert post(client, "q1").json()["cached"] is False
    assert len(llm.calls) == 3


# LLM construction


def test_no_api_key_gives_llm_unavailable(monkeypatch, settings):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    for name in ("DB_PATH", "SCHEMA_CARD_PATH", "SNAPSHOT_PATH"):
        monkeypatch.setenv(name, str(getattr(settings, name.lower())))
    with TestClient(create_app()) as client:
        assert_error(post(client, "q"), 503, "llm_unavailable")


def test_make_llm_without_key():
    assert make_llm(Settings()) is None
    assert make_llm(Settings(anthropic_api_key="")) is None


def test_make_llm_with_fake_key():
    s = Settings(anthropic_api_key="not-a-real-key", llm_model="test-model",
                 max_output_tokens=123, llm_timeout_s=7.5)
    llm = make_llm(s)
    assert isinstance(llm, AnthropicLLM)
    assert (llm.model, llm.max_tokens, llm.timeout_s) == ("test-model", 123, 7.5)
    assert llm._client.max_retries == 0


def test_create_app_with_key_starts_without_network(settings):
    s = Settings(**{**settings.__dict__, "anthropic_api_key": "not-a-real-key"})
    with TestClient(create_app(s)) as client:
        assert client.get("/health").json() == {"status": "ok"}


# Body size


def test_body_over_4kb_rejected(make_client):
    client, llm = make_client([])
    body = json.dumps({"question": "q", "pad": "x" * 5000})
    r = client.post("/ask", content=body, headers={"Content-Type": "application/json"})
    assert_error(r, 413, "invalid_question")
    assert llm.calls == []


def test_body_of_exactly_4kb_accepted(make_client):
    client, _ = make_client([answer()])
    body = json.dumps({"question": "q"}).encode()
    body += b" " * (4096 - len(body))
    assert len(body) == 4096
    r = client.post("/ask", content=body, headers={"Content-Type": "application/json"})
    assert r.status_code == 200


def test_chunked_body_over_4kb_rejected(make_client):
    client, _ = make_client([])

    def chunks():
        yield b'{"question": "q", "pad": "'
        for _ in range(10):
            yield b"x" * 1000
        yield b'"}'

    r = client.post("/ask", content=chunks(), headers={"Content-Type": "application/json"})
    assert "content-length" not in {k.lower() for k in r.request.headers}
    assert_error(r, 413, "invalid_question")


def _raw_post(app, headers, chunk_count, chunk_size=1024):
    """Drive the ASGI app directly so we can count how much of the body it reads."""
    reads = 0
    sent = []

    async def receive():
        nonlocal reads
        reads += 1
        return {"type": "http.request", "body": b"x" * chunk_size,
                "more_body": reads < chunk_count}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": "POST", "scheme": "http", "path": "/ask", "raw_path": b"/ask",
        "query_string": b"", "root_path": "", "headers": headers,
        "client": ("testclient", 50000), "server": ("testserver", 80),
    }
    asyncio.run(app(scope, receive, send))
    status = next(m["status"] for m in sent if m["type"] == "http.response.start")
    return status, reads


def test_body_without_content_length_stops_reading(settings):
    app = create_app(settings, llm=FakeLLM([]))
    status, reads = _raw_post(app, [(b"host", b"testserver")], chunk_count=1000)
    assert status == 413
    assert reads == 5  # 5 KB read, then it stops


def test_large_content_length_rejected_before_reading(settings):
    app = create_app(settings, llm=FakeLLM([]))
    headers = [(b"host", b"testserver"), (b"content-length", b"1000000")]
    status, reads = _raw_post(app, headers, chunk_count=1000)
    assert status == 413
    assert reads == 0


# Error message trimming


def test_unsafe_sql_message_keeps_first_line_cut_to_200(make_client, monkeypatch):
    reason = "first line " + "y" * 300 + "\nsecond line"
    monkeypatch.setattr(pipeline, "check_sql", lambda sql: GuardResult(False, reason))
    client, llm = make_client([answer(), answer()])
    body = assert_error(post(client, "q"), 422, "unsafe_sql")
    assert body["message"] == "The generated SQL was rejected as unsafe: " + reason[:200]
    assert "second line" not in body["message"]
    assert llm.calls[1][2].error == reason


def test_query_failed_message_keeps_first_line_cut_to_200(make_client, monkeypatch):
    error = "Binder Error: " + "z" * 300 + "\nLINE 1: SELECT ..."

    def fail(*args, **kwargs):
        raise duckdb.BinderException(error)

    monkeypatch.setattr(pipeline, "run_query", fail)
    client, llm = make_client([answer(), answer()])
    body = assert_error(post(client, "q"), 422, "query_failed")
    assert body["message"] == "The query failed: " + error[:200]
    assert "LINE 1" not in body["message"]
    assert "LINE 1" in llm.calls[1][2].error


def test_real_duckdb_error_is_one_line(make_client):
    client, llm = make_client([answer(sql=BROKEN_SQL), answer(sql=BROKEN_SQL)])
    body = assert_error(post(client, "q"), 422, "query_failed")
    assert "\n" not in body["message"]
    assert "no_such_column" in body["message"]
    assert len(body["message"]) <= len("The query failed: ") + 200
    assert "\n" in llm.calls[1][2].error


# Logging


class UsageLLM(FakeLLM):
    def answer(self, question, schema_card, repair_context=None):
        result = super().answer(question, schema_card, repair_context)
        return LLMResult(result.answer, TokenUsage(10, 5, 3, 2))


def _ask_lines(caplog):
    return [json.loads(r.getMessage()) for r in caplog.records if r.name == "ask_the_city"]


def test_log_line_fields(settings, open_client, caplog):
    caplog.set_level(logging.DEBUG)
    llm = UsageLLM([answer(sql=UNSAFE_SQL), answer()])
    client = open_client(settings, llm)
    r = client.post("/ask", json={"question": "Which districts?"},
                    headers={"X-Private-Header": "header-secret-value"})
    assert r.status_code == 200
    [line] = _ask_lines(caplog)
    assert line["question"] == "Which districts?"
    assert line["sql"] == GOOD_SQL
    assert line["outcome"] == "ok" and line["status"] == 200
    assert line["cached"] is False and line["llm_calls"] == 2
    assert set(line["timing_ms"]) == {"llm", "query", "total"}
    assert line["usage"] == {
        "input_tokens": 20, "output_tokens": 10,
        "cache_read_input_tokens": 6, "cache_creation_input_tokens": 4,
    }
    assert "testclient" not in caplog.text
    assert "header-secret-value" not in caplog.text


def test_one_log_line_per_request(make_client, caplog):
    caplog.set_level(logging.DEBUG)
    client, _ = make_client([answer(), answer(sql=BROKEN_SQL), answer(sql=BROKEN_SQL)],
                            rate_per_min=3)
    post(client, "q1")
    post(client, "q1")
    post(client, "q2")
    client.post("/ask", content=b"x" * 5000)
    post(client, "q3")
    lines = _ask_lines(caplog)
    assert [(x["status"], x["outcome"], x["cached"]) for x in lines] == [
        (200, "ok", False),
        (200, "ok", True),
        (422, "query_failed", False),
        (413, "invalid_question", False),
        (429, "rate_limited", False),
    ]
    assert lines[1]["sql"] == GOOD_SQL and lines[1]["llm_calls"] == 0
    assert lines[2]["sql"] == BROKEN_SQL and lines[2]["llm_calls"] == 2
    assert lines[3]["question"] is None
    assert "testclient" not in caplog.text


def test_max_output_tokens_default_and_env(monkeypatch):
    monkeypatch.delenv("MAX_OUTPUT_TOKENS", raising=False)
    assert Settings.from_env().max_output_tokens == 1500
    monkeypatch.setenv("MAX_OUTPUT_TOKENS", "2000")
    assert Settings.from_env().max_output_tokens == 2000


def test_invalid_llm_answer_logs_reason_and_billed_tokens(settings, open_client, caplog):
    from app.llm import LLMOutputError

    caplog.set_level(logging.DEBUG)
    err = LLMOutputError("invalid answer: chart_type: Input should be 'line'",
                         usage=TokenUsage(300, 40, 8000, 0))
    client = open_client(settings, FakeLLM([err]))
    r = client.post("/ask", json={"question": "weather?"})
    assert r.status_code == 503 and r.json()["error"] == "llm_unavailable"
    [line] = _ask_lines(caplog)
    assert line["error"] == "LLMOutputError: invalid answer: chart_type: Input should be 'line'"
    assert line["usage"]["input_tokens"] == 300
    assert line["usage"]["output_tokens"] == 40
    assert line["usage"]["cache_read_input_tokens"] == 8000


def test_refusal_with_null_chart_fields_returns_cannot_answer(settings, open_client, caplog):
    from app.llm import LLMAnswer

    caplog.set_level(logging.DEBUG)
    refusal = LLMAnswer.model_validate({
        "sql": None, "chart_type": None, "x": None, "y": None, "series": None,
        "title": None, "explanation": None, "cannot_answer": "No weather data.",
    })
    client = open_client(settings, FakeLLM([refusal]))
    r = client.post("/ask", json={"question": "weather?"})
    assert r.status_code == 422
    assert r.json() == {"error": "cannot_answer", "message": "No weather data."}
    [line] = _ask_lines(caplog)
    assert line["error"] == "cannot_answer: No weather data."


def test_ok_log_line_has_no_error(make_client, caplog):
    caplog.set_level(logging.DEBUG)
    client, _ = make_client([answer()])
    post(client, "q1")
    [line] = _ask_lines(caplog)
    assert line["error"] is None
