import json

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.llm import FakeLLM, LLMAnswer, LLMOutputError, LLMUnavailable

SNAPSHOT = {
    "row_count": 30,
    "created_at_range": ["2026-09-20 09:00", "2026-10-19 13:00"],
    "source_url": "https://example.test/d/abc",
}
SCHEMA_CARD = "Table requests_311: test schema card."
GOOD_SQL = (
    "SELECT council_district, count(*) AS requests FROM requests_311 "
    "GROUP BY council_district ORDER BY council_district"
)
UNSAFE_SQL = "SELECT * FROM information_schema.tables"
BROKEN_SQL = "SELECT no_such_column FROM requests_311"


def answer(sql=GOOD_SQL, cannot_answer=None):
    return LLMAnswer(
        sql=None if cannot_answer else sql,
        chart_type="bar",
        x="council_district",
        y="requests",
        series=None,
        title="Requests by district",
        explanation="Counts requests per council district.",
        cannot_answer=cannot_answer,
    )


@pytest.fixture
def settings(tmp_path, fixture_db_path):
    snap = tmp_path / "snapshot.json"
    snap.write_text(json.dumps(SNAPSHOT))
    card = tmp_path / "schema_card.md"
    card.write_text(SCHEMA_CARD)
    return Settings(db_path=fixture_db_path, snapshot_path=snap, schema_card_path=card)


@pytest.fixture
def open_client():
    """Start apps with their lifespan so each closes its database connection afterwards."""
    from app.main import create_app

    clients = []

    def start(settings, llm=None):
        client = TestClient(create_app(settings, llm=llm))
        client.__enter__()
        clients.append(client)
        return client

    yield start
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def make_client(settings, open_client):
    def make(script, **overrides):
        llm = FakeLLM(script)
        s = Settings(**{**settings.__dict__, **overrides})
        return open_client(s, llm), llm

    return make


def post(client, question):
    return client.post("/ask", json={"question": question})


def assert_error(r, status, code):
    assert r.status_code == status, r.json()
    body = r.json()
    assert set(body) == {"error", "message"}
    assert body["error"] == code
    assert isinstance(body["message"], str) and body["message"]
    return body


def test_success(make_client):
    client, llm = make_client([answer()])
    r = post(client, "  Which districts have the most requests?  ")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {
        "question", "sql", "chart", "columns", "rows", "row_count", "truncated",
        "explanation", "as_of", "cached", "timing_ms",
    }
    assert body["question"] == "Which districts have the most requests?"
    assert body["sql"] == GOOD_SQL
    assert body["chart"]["type"] == "bar"
    assert body["columns"] == ["council_district", "requests"]
    assert body["rows"] == [["ELLICOTT", 7], ["FILLMORE", 8], ["LOVEJOY", 8], ["NIAGARA", 7]]
    assert body["row_count"] == 4 and body["truncated"] is False
    assert body["as_of"] == "2026-10-19"
    assert body["cached"] is False
    assert set(body["timing_ms"]) == {"llm", "query"}
    assert llm.calls[0][:2] == ("Which districts have the most requests?", SCHEMA_CARD)


def test_cannot_answer(make_client):
    client, llm = make_client([answer(cannot_answer="The data starts in May 2024.")])
    body = assert_error(post(client, "How many requests in 2019?"), 422, "cannot_answer")
    assert body["message"] == "The data starts in May 2024."
    assert len(llm.calls) == 1


def test_guard_rejection_then_repair(make_client):
    client, llm = make_client([answer(sql=UNSAFE_SQL), answer()])
    r = post(client, "q")
    assert r.status_code == 200 and r.json()["sql"] == GOOD_SQL
    assert len(llm.calls) == 2
    assert llm.calls[1][2].previous_sql == UNSAFE_SQL


def test_two_guard_rejections(make_client):
    client, llm = make_client([answer(sql=UNSAFE_SQL), answer(sql=UNSAFE_SQL)])
    assert_error(post(client, "q"), 422, "unsafe_sql")
    assert len(llm.calls) == 2


def test_sql_error_then_repair(make_client):
    client, llm = make_client([answer(sql=BROKEN_SQL), answer()])
    r = post(client, "q")
    assert r.status_code == 200
    assert "no_such_column" in llm.calls[1][2].error


def test_two_sql_errors(make_client):
    client, llm = make_client([answer(sql=BROKEN_SQL), answer(sql=BROKEN_SQL)])
    assert_error(post(client, "q"), 422, "query_failed")
    assert len(llm.calls) == 2


def test_repair_answer_cannot_answer(make_client):
    client, _ = make_client([answer(sql=BROKEN_SQL), answer(cannot_answer="No such field.")])
    body = assert_error(post(client, "q"), 422, "cannot_answer")
    assert body["message"] == "No such field."


def test_llm_unavailable(make_client):
    client, _ = make_client([LLMUnavailable("provider down")])
    body = assert_error(post(client, "q"), 503, "llm_unavailable")
    assert "provider down" not in body["message"]


def test_llm_output_error(make_client):
    client, llm = make_client([LLMOutputError("bad"), answer()])
    body = assert_error(post(client, "q"), 503, "llm_unavailable")
    assert "invalid answer" in body["message"]
    assert len(llm.calls) == 1


def test_no_llm_configured(settings, open_client):
    client = open_client(settings)
    assert_error(post(client, "q"), 503, "llm_unavailable")


def test_no_llm_and_no_data_files(tmp_path, open_client):
    client = open_client(Settings(db_path=tmp_path / "missing.duckdb"))
    assert_error(post(client, "q"), 503, "llm_unavailable")


def test_missing_database(make_client, tmp_path):
    client, llm = make_client([answer()], db_path=tmp_path / "missing.duckdb")
    assert_error(post(client, "q"), 503, "data_unavailable")
    assert llm.calls == []


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"content": b"not json", "headers": {"Content-Type": "application/json"}},
        {"content": b"{\"question\": ", "headers": {"Content-Type": "application/json"}},
        {"json": ["a list"]},
        {"json": {"q": "wrong key"}},
        {"json": {"question": None}},
        {"json": {"question": 42}},
        {"json": {"question": ["a", "b"]}},
        {"json": {"question": ""}},
        {"json": {"question": "   \n\t "}},
        {"json": {"question": "x" * 301}},
    ],
    ids=[
        "missing-body", "non-json", "truncated-json", "not-an-object", "no-question",
        "null", "number", "list", "empty", "whitespace", "too-long",
    ],
)
def test_invalid_question(make_client, kwargs):
    client, llm = make_client([])
    body = assert_error(client.post("/ask", **kwargs), 400, "invalid_question")
    assert "detail" not in body
    assert llm.calls == []


def test_question_of_300_chars_accepted(make_client):
    client, _ = make_client([answer()])
    assert post(client, "x" * 300).status_code == 200


def test_unknown_route_uses_error_body(make_client):
    client, _ = make_client([])
    assert_error(client.get("/nope"), 404, "not_found")
    assert_error(client.get("/ask"), 405, "method_not_allowed")


def test_requests_share_one_connection(make_client):
    client, llm = make_client([answer(), answer()])
    assert post(client, "q").status_code == 200
    assert post(client, "another q").status_code == 200
    assert len(llm.calls) == 2
