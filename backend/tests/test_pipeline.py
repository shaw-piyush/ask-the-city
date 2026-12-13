import json
import threading
import time

import pytest

from app import db
from app.llm import FakeLLM, LLMAnswer, LLMOutputError, LLMUnavailable, RepairContext
from app.pipeline import AskError, ask

SCHEMA_CARD = "Table requests_311: test schema card."
AS_OF = "2026-10-19"
QUESTION = "How many requests of each type are there?"

GOOD_SQL = (
    "SELECT request_type, count(*) AS requests FROM requests_311 "
    "GROUP BY request_type ORDER BY request_type"
)
UNSAFE_SQL = "SELECT * FROM other_table"
BROKEN_SQL = "SELECT no_such_column FROM requests_311"
# Passes the guard; a 30-row table cross-joined 8 times runs far past any test timeout.
SLOW_SQL = "SELECT count(*) AS n FROM " + ", ".join(f"requests_311 t{i}" for i in range(8))

RESPONSE_KEYS = {
    "question", "sql", "chart", "columns", "rows", "row_count", "truncated",
    "explanation", "as_of", "cached", "timing_ms",
}


def answer(sql=GOOD_SQL, chart_type="bar", x="request_type", y="requests", cannot_answer=None,
           explanation="Counts requests per type."):
    return LLMAnswer(
        sql=None if cannot_answer else sql,
        chart_type=chart_type,
        x=x,
        y=y,
        series=None,
        title="Requests by type",
        explanation=explanation,
        cannot_answer=cannot_answer,
    )


@pytest.fixture
def con(fixture_db_path):
    c = db.connect(fixture_db_path)
    yield c
    c.close()


def run(llm, con, **kw):
    return ask(QUESTION, llm, con, SCHEMA_CARD, AS_OF, **kw)


def test_success_full_response(con):
    llm = FakeLLM([answer()])
    body = run(llm, con)
    assert set(body) == RESPONSE_KEYS
    assert body["question"] == QUESTION
    assert body["sql"] == GOOD_SQL
    assert body["chart"] == {
        "type": "bar", "x": "request_type", "y": "requests", "series": None,
        "title": "Requests by type",
    }
    assert body["columns"] == ["request_type", "requests"]
    assert len(body["rows"]) == body["row_count"] == 5
    assert sum(r[1] for r in body["rows"]) == 30
    assert body["truncated"] is False
    assert body["explanation"] == "Counts requests per type."
    assert body["as_of"] == AS_OF
    assert body["cached"] is False
    assert set(body["timing_ms"]) == {"llm", "query"}
    assert all(isinstance(v, int) and v >= 0 for v in body["timing_ms"].values())
    json.dumps(body)
    assert llm.calls == [(QUESTION, SCHEMA_CARD, None)]


def test_chart_note_appended_to_explanation(con):
    sql = (
        "SELECT case_number AS cat, (CAST(substr(case_number, 6) AS INTEGER) * 7) % 31 AS n "
        "FROM requests_311 ORDER BY cat"
    )
    body = run(FakeLLM([answer(sql=sql, x="cat", y="n")]), con)
    assert body["row_count"] == 25
    assert body["explanation"] == (
        "Counts requests per type. Showing the top 25 of 30 categories."
    )


def test_chart_fallback_applied(con):
    body = run(FakeLLM([answer(chart_type="line")]), con)
    assert body["chart"]["type"] == "bar"


def test_cannot_answer(con):
    llm = FakeLLM([answer(cannot_answer="The data starts in May 2024.")])
    with pytest.raises(AskError) as e:
        run(llm, con)
    assert (e.value.status, e.value.code, e.value.message) == (
        422, "cannot_answer", "The data starts in May 2024.",
    )
    assert len(llm.calls) == 1


def test_guard_rejection_then_repair(con):
    llm = FakeLLM([answer(sql=UNSAFE_SQL), answer()])
    body = run(llm, con)
    assert body["sql"] == GOOD_SQL
    assert len(llm.calls) == 2
    ctx = llm.calls[1][2]
    assert isinstance(ctx, RepairContext)
    assert ctx.previous_sql == UNSAFE_SQL
    assert "other_table" in ctx.error
    assert llm.calls[1][:2] == (QUESTION, SCHEMA_CARD)


def test_two_guard_rejections(con):
    llm = FakeLLM([answer(sql=UNSAFE_SQL), answer(sql="DROP TABLE requests_311")])
    with pytest.raises(AskError) as e:
        run(llm, con)
    assert (e.value.status, e.value.code) == (422, "unsafe_sql")
    assert len(llm.calls) == 2


def test_sql_error_then_repair(con):
    llm = FakeLLM([answer(sql=BROKEN_SQL), answer()])
    body = run(llm, con)
    assert body["sql"] == GOOD_SQL
    ctx = llm.calls[1][2]
    assert ctx.previous_sql == BROKEN_SQL
    assert "no_such_column" in ctx.error


def test_two_sql_errors(con):
    llm = FakeLLM([answer(sql=BROKEN_SQL), answer(sql="SELECT 1 / 'x' FROM requests_311")])
    with pytest.raises(AskError) as e:
        run(llm, con)
    assert (e.value.status, e.value.code) == (422, "query_failed")
    assert len(llm.calls) == 2


def test_timeout_then_repair(con):
    slow = SLOW_SQL
    llm = FakeLLM([answer(sql=slow), answer()])
    body = run(llm, con, timeout_s=0.2)
    assert body["sql"] == GOOD_SQL
    assert "timed out" in llm.calls[1][2].error


def test_guard_rejection_then_sql_error_shares_budget(con):
    llm = FakeLLM([answer(sql=UNSAFE_SQL), answer(sql=BROKEN_SQL)])
    with pytest.raises(AskError) as e:
        run(llm, con)
    assert e.value.code == "query_failed"
    assert len(llm.calls) == 2


def test_sql_error_then_guard_rejection_shares_budget(con):
    llm = FakeLLM([answer(sql=BROKEN_SQL), answer(sql=UNSAFE_SQL)])
    with pytest.raises(AskError) as e:
        run(llm, con)
    assert e.value.code == "unsafe_sql"
    assert len(llm.calls) == 2


def test_repair_answer_cannot_answer(con):
    llm = FakeLLM([answer(sql=UNSAFE_SQL), answer(cannot_answer="Not in this data.")])
    with pytest.raises(AskError) as e:
        run(llm, con)
    assert (e.value.code, e.value.message) == ("cannot_answer", "Not in this data.")
    assert len(llm.calls) == 2


def test_llm_unavailable(con):
    llm = FakeLLM([LLMUnavailable("down")])
    with pytest.raises(AskError) as e:
        run(llm, con)
    assert (e.value.status, e.value.code) == (503, "llm_unavailable")


def test_llm_unavailable_on_repair(con):
    llm = FakeLLM([answer(sql=UNSAFE_SQL), LLMUnavailable("down")])
    with pytest.raises(AskError) as e:
        run(llm, con)
    assert e.value.code == "llm_unavailable"


def test_llm_output_error_no_repair(con):
    llm = FakeLLM([LLMOutputError("bad"), answer()])
    with pytest.raises(AskError) as e:
        run(llm, con)
    assert (e.value.status, e.value.code) == (503, "llm_unavailable")
    assert "invalid answer" in e.value.message
    assert len(llm.calls) == 1


def test_timeout_only_interrupts_own_query(con):
    """A timeout in one request does not stop another request's queries on the same connection."""
    slow = SLOW_SQL
    errors: list[str] = []
    other_results: list[dict] = []
    stop = threading.Event()

    def slow_request():
        try:
            run(FakeLLM([answer(sql=slow), answer(sql=slow)]), con, timeout_s=0.3)
        except AskError as e:
            errors.append(e.code)

    def other_requests():
        while not stop.is_set():
            other_results.append(run(FakeLLM([answer()]), con))
            time.sleep(0.01)

    t1 = threading.Thread(target=slow_request)
    t2 = threading.Thread(target=other_requests)
    t2.start()
    t1.start()
    t1.join()
    stop.set()
    t2.join()
    assert errors == ["query_failed"]
    assert len(other_results) > 5
    assert all(r["row_count"] == 5 for r in other_results)
