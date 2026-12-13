"""Run the demo questions through the pipeline and write their answers to demos.json.

Usage, from backend/:

    python -m scripts.precompute_demos [--out PATH]

Needs ANTHROPIC_API_KEY and the built database. Every question must succeed, or
nothing is written and any existing output file is left as it was.
"""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

import duckdb

from app import db
from app.config import BACKEND_DIR, Settings
from app.llm import LLM, make_llm
from app.pipeline import AskError, ask

DEFAULT_OUT = BACKEND_DIR.parent / "frontend" / "public" / "demos.json"

# DESIGN.md section 3, verbatim and in order.
DEMO_QUESTIONS = [
    "How many 311 requests were filed each month since May 2024?",
    "What are the 10 most common request types?",
    "Which council districts have the most pothole requests?",
    "How have missed garbage pickup requests changed month by month?",
    "How many requests are New, In Progress, or Closed?",
    "Which day of the week gets the most requests?",
    "What hours of the day see the most requests?",
    "Compare pothole requests this spring vs. last spring",
    "What's the median days-to-close by request type?",
    "Last 30 days vs. the 30 days before: which types grew most?",
]


class DemoFailed(Exception):
    """A demo question ended in an error response."""

    def __init__(self, question: str, code: str, message: str):
        super().__init__(f"{question!r} failed with {code}: {message}")
        self.question = question
        self.code = code
        self.message = message


def _write_atomic(out_path: Path, results: list[dict]) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=out_path.parent, prefix=f".{out_path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, out_path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def run(
    llm: LLM,
    con: duckdb.DuckDBPyConnection,
    schema_card: str,
    as_of: str,
    out_path: Path,
) -> list[dict]:
    """Answer every demo question, then write all answers to `out_path`.

    Calls the pipeline directly, so rate limits, the daily cap and the cache do not
    apply. Stops at the first failing question and raises DemoFailed without writing.
    """
    results = []
    for question in DEMO_QUESTIONS:
        try:
            results.append(ask(question, llm, con, schema_card, as_of))
        except AskError as e:
            raise DemoFailed(question, e.code, e.message) from e
    _write_atomic(Path(out_path), results)
    return results


def _as_of(snapshot_path: Path) -> str:
    snap = json.loads(snapshot_path.read_text())
    return snap["created_at_range"][-1][:10]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Precompute the demo answers.")
    parser.add_argument(
        "--out", type=Path, default=DEFAULT_OUT, help=f"output file (default: {DEFAULT_OUT})"
    )
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    if not settings.anthropic_api_key:
        print("ANTHROPIC_API_KEY is not set; it is needed to answer the demo questions.",
              file=sys.stderr)
        return 1
    llm = make_llm(settings)

    try:
        schema_card = settings.schema_card_path.read_text()
        as_of = _as_of(settings.snapshot_path)
        con = db.connect(settings.db_path)
    except (OSError, ValueError, KeyError, IndexError, TypeError, duckdb.Error) as e:
        print(f"Could not load the dataset ({e}). Build it with `python -m etl.build` first.",
              file=sys.stderr)
        return 1

    try:
        results = run(llm, con, schema_card, as_of, args.out)
    except DemoFailed as e:
        print(f"Demo question failed: {e.question}\n  {e.code}: {e.message}", file=sys.stderr)
        cause = e.__cause__.__cause__ if e.__cause__ is not None else None
        if cause is not None:
            print(f"  cause: {type(cause).__name__}: {cause}", file=sys.stderr)
        print(f"Nothing was written to {args.out}.", file=sys.stderr)
        return 1
    finally:
        con.close()

    print(f"Wrote {len(results)} demo answers to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
