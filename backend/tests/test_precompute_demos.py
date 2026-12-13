import json
import re
from pathlib import Path

import pytest

from app import db
from app.llm import FakeLLM, LLMAnswer
from scripts import precompute_demos
from scripts.precompute_demos import DEMO_QUESTIONS, DemoFailed, main, run

DESIGN_MD = Path(__file__).resolve().parents[2] / "DESIGN.md"
SCHEMA_CARD = "Table requests_311: test schema card."
AS_OF = "2026-10-19"

GOOD_SQL = (
    "SELECT request_type, count(*) AS requests FROM requests_311 "
    "GROUP BY request_type ORDER BY request_type"
)
RESPONSE_KEYS = [
    "question", "sql", "chart", "columns", "rows", "row_count", "truncated",
    "explanation", "as_of", "cached", "timing_ms",
]


def good():
    return LLMAnswer(
        sql=GOOD_SQL, chart_type="bar", x="request_type", y="requests", series=None,
        title="Requests by type", explanation="Counts requests per type.", cannot_answer=None,
    )


def refusal():
    return LLMAnswer(
        sql=None, chart_type="table", x=None, y=None, series=None, title="No answer",
        explanation="", cannot_answer="The data can't answer this.",
    )


@pytest.fixture
def con(fixture_db_path):
    c = db.connect(fixture_db_path)
    yield c
    c.close()


@pytest.fixture
def cli_env(monkeypatch, tmp_path, fixture_db_path):
    """Point the CLI's settings at the fixture DB and temp files, with a fake key."""
    card = tmp_path / "schema_card.md"
    card.write_text(SCHEMA_CARD)
    snapshot = tmp_path / "snapshot.json"
    snapshot.write_text(json.dumps({
        "row_count": 30,
        "created_at_range": ["2026-09-20T09:00:00", "2026-10-19T13:00:00"],
        "source_url": "https://example.invalid/311",
    }))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    monkeypatch.setenv("DB_PATH", str(fixture_db_path))
    monkeypatch.setenv("SCHEMA_CARD_PATH", str(card))
    monkeypatch.setenv("SNAPSHOT_PATH", str(snapshot))


def use_fake(monkeypatch, script):
    llm = FakeLLM(script)
    monkeypatch.setattr(precompute_demos, "make_llm", lambda settings: llm)
    return llm


def test_demo_questions_match_design_md():
    text = DESIGN_MD.read_text()
    section = text.split("## 3.", 1)[1].split("\n## ", 1)[0]
    rows = re.findall(r"^\|\s*(\d+)\s*\|\s*(.+?)\s*\|\s*[^|]+\|\s*$", section, re.MULTILINE)
    assert [int(n) for n, _ in rows] == list(range(1, 11))
    assert DEMO_QUESTIONS == [q for _, q in rows]


def test_run_writes_ten_answers_in_order(con, tmp_path):
    out = tmp_path / "nested" / "dir" / "demos.json"
    llm = FakeLLM([good() for _ in DEMO_QUESTIONS])
    results = run(llm, con, SCHEMA_CARD, AS_OF, out)

    written = json.loads(out.read_text())
    assert written == results
    assert len(written) == 10
    assert [r["question"] for r in written] == DEMO_QUESTIONS
    for r in written:
        assert list(r) == RESPONSE_KEYS
        assert r["cached"] is False
        assert r["as_of"] == AS_OF
    assert [c[0] for c in llm.calls] == DEMO_QUESTIONS
    assert list(tmp_path.rglob("*.tmp")) == []


def test_run_failure_raises_and_writes_nothing(con, tmp_path):
    out = tmp_path / "demos.json"
    llm = FakeLLM([good(), good(), good(), refusal()])
    with pytest.raises(DemoFailed) as exc:
        run(llm, con, SCHEMA_CARD, AS_OF, out)
    assert exc.value.question == DEMO_QUESTIONS[3]
    assert exc.value.code == "cannot_answer"
    assert len(llm.calls) == 4
    assert list(tmp_path.iterdir()) == []


def test_cli_success(cli_env, monkeypatch, tmp_path, capsys):
    use_fake(monkeypatch, [good() for _ in DEMO_QUESTIONS])
    out = tmp_path / "public" / "demos.json"
    assert main(["--out", str(out)]) == 0
    written = json.loads(out.read_text())
    assert [r["question"] for r in written] == DEMO_QUESTIONS
    assert all(r["as_of"] == "2026-10-19" for r in written)


def test_cli_failing_question_exits_nonzero_without_file(cli_env, monkeypatch, tmp_path, capsys):
    use_fake(monkeypatch, [good(), refusal()])
    out = tmp_path / "demos.json"
    assert main(["--out", str(out)]) != 0
    err = capsys.readouterr().err
    assert DEMO_QUESTIONS[1] in err
    assert "cannot_answer" in err
    assert not out.exists()
    assert list(tmp_path.glob("*.tmp")) == [] and list(tmp_path.glob(".*.tmp")) == []


def test_cli_failure_leaves_existing_file_untouched(cli_env, monkeypatch, tmp_path):
    use_fake(monkeypatch, [good() for _ in range(9)] + [refusal()])
    out = tmp_path / "demos.json"
    out.write_text('["old"]\n')
    assert main(["--out", str(out)]) != 0
    assert out.read_text() == '["old"]\n'
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "demos.json", "schema_card.md", "snapshot.json",
    ]


def test_cli_without_key_exits_before_other_work(cli_env, monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("ANTHROPIC_API_KEY")

    def fail(*args, **kwargs):
        raise AssertionError("no work should happen without a key")

    monkeypatch.setattr(precompute_demos, "make_llm", fail)
    monkeypatch.setattr(precompute_demos.db, "connect", fail)
    out = tmp_path / "demos.json"
    assert main(["--out", str(out)]) != 0
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err
    assert not out.exists()


def test_default_output_path():
    backend = Path(precompute_demos.__file__).resolve().parents[1]
    assert precompute_demos.DEFAULT_OUT == backend.parent / "frontend" / "public" / "demos.json"


def test_cli_failure_prints_underlying_cause(cli_env, monkeypatch, tmp_path, capsys):
    from app.llm import LLMOutputError

    use_fake(monkeypatch, [good(), LLMOutputError("the answer was cut off at the 1500-token output limit")])
    out = tmp_path / "demos.json"
    assert main(["--out", str(out)]) != 0
    err = capsys.readouterr().err
    assert "llm_unavailable" in err
    assert "cause: LLMOutputError: the answer was cut off" in err
    assert not out.exists()
