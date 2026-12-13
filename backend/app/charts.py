import re
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

from app.db import QueryResult
from app.llm import LLMAnswer

ChartType = Literal["line", "bar", "grouped_bar", "table", "number"]

MAX_BAR_CATEGORIES = 25

_PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_DATE_PREFIX_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")


class ChartSpec(BaseModel):
    type: ChartType
    x: str | None
    y: str | None
    series: str | None
    title: str


@dataclass
class ChartOutcome:
    chart: ChartSpec
    result: QueryResult
    note: str | None = None


def _values(result: QueryResult, col: str) -> list:
    i = result.columns.index(col)
    return [row[i] for row in result.rows]


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_numeric(result: QueryResult, col: str) -> bool:
    """All non-null values are numbers, and there is at least one."""
    vals = [v for v in _values(result, col) if v is not None]
    return bool(vals) and all(_is_number(v) for v in vals)


def _is_text(result: QueryResult, col: str) -> bool:
    vals = [v for v in _values(result, col) if v is not None]
    return bool(vals) and all(isinstance(v, str) for v in vals)


def _looks_temporal(v) -> bool:
    if not isinstance(v, str):
        return False
    if _PERIOD_RE.match(v):
        return True
    if not _DATE_PREFIX_RE.match(v):
        return False
    try:
        if len(v) == 10:
            date.fromisoformat(v)
        else:
            datetime.fromisoformat(v)
    except ValueError:
        return False
    return True


def _is_temporal(result: QueryResult, col: str) -> bool:
    vals = _values(result, col)
    return bool(vals) and all(_looks_temporal(v) for v in vals)


def _valid(chart_type: str, x, y, series, result: QueryResult) -> bool:
    if chart_type == "table":
        return True
    if chart_type == "number":
        return (
            len(result.rows) == 1
            and len(result.columns) == 1
            and _is_numeric(result, result.columns[0])
        )
    if x is None or y is None or x == y:
        return False
    if not _is_numeric(result, y):
        return False
    if chart_type == "line":
        return _is_temporal(result, x)
    if chart_type == "bar":
        return True
    if chart_type == "grouped_bar":
        return series is not None and series not in (x, y)
    return False


def _fallback(answer: LLMAnswer, result: QueryResult) -> ChartSpec:
    cols = result.columns
    if _valid("number", None, None, None, result):
        return ChartSpec(type="number", x=None, y=cols[0], series=None, title=answer.title)
    if len(cols) == 2:
        for x, y in ((cols[0], cols[1]), (cols[1], cols[0])):
            if _is_text(result, x) and _is_numeric(result, y):
                return ChartSpec(type="bar", x=x, y=y, series=None, title=answer.title)
    return ChartSpec(type="table", x=None, y=None, series=None, title=answer.title)


def _choose(answer: LLMAnswer, result: QueryResult) -> ChartSpec:
    if not result.rows:
        return ChartSpec(type="table", x=None, y=None, series=None, title=answer.title)
    named = [c for c in (answer.x, answer.y, answer.series) if c is not None]
    if any(c not in result.columns for c in named):
        return _fallback(answer, result)

    chart_type = answer.chart_type
    if chart_type == "line" and not _valid("line", answer.x, answer.y, answer.series, result):
        chart_type = "bar"
    if not _valid(chart_type, answer.x, answer.y, answer.series, result):
        return _fallback(answer, result)

    if chart_type == "table":
        return ChartSpec(type="table", x=None, y=None, series=None, title=answer.title)
    if chart_type == "number":
        return ChartSpec(type="number", x=None, y=result.columns[0], series=None, title=answer.title)
    series = answer.series if chart_type in ("line", "grouped_bar") else None
    return ChartSpec(type=chart_type, x=answer.x, y=answer.y, series=series, title=answer.title)


def _sorted_by(values: list) -> bool:
    """Non-null values are in ascending or descending order."""
    vals = [v for v in values if v is not None]
    pairs = list(zip(vals, vals[1:]))
    return all(a <= b for a, b in pairs) or all(a >= b for a, b in pairs)


def _top_bars(chart: ChartSpec, result: QueryResult) -> tuple[QueryResult, str | None]:
    """Cut a bar chart to MAX_BAR_CATEGORIES rows.

    If the rows already come sorted by y, the query's order wins and the first
    rows are kept. Otherwise the rows with the largest y are kept, in their
    original order.
    """
    n = len(result.rows)
    if chart.type != "bar" or n <= MAX_BAR_CATEGORIES:
        copy = replace(result, columns=list(result.columns), rows=[list(r) for r in result.rows])
        return copy, None
    yi = result.columns.index(chart.y)
    if _sorted_by([row[yi] for row in result.rows]):
        keep = list(range(MAX_BAR_CATEGORIES))
        note = f"Showing the first {MAX_BAR_CATEGORIES} of {n} rows."
    else:
        order = sorted(
            range(n),
            key=lambda i: (result.rows[i][yi] is None, -(result.rows[i][yi] or 0)),
        )
        keep = sorted(order[:MAX_BAR_CATEGORIES])
        note = f"Showing the top {MAX_BAR_CATEGORIES} of {n} categories."
    rows = [list(result.rows[i]) for i in keep]
    trimmed = replace(result, columns=list(result.columns), rows=rows, row_count=len(rows))
    return trimmed, note


def validate_chart(answer: LLMAnswer, result: QueryResult) -> ChartOutcome:
    """Check the model's chart choice against the result, falling back when it doesn't fit.

    Returns a possibly trimmed copy of the result; the input is not modified.
    """
    chart = _choose(answer, result)
    trimmed, note = _top_bars(chart, result)
    return ChartOutcome(chart=chart, result=trimmed, note=note)
