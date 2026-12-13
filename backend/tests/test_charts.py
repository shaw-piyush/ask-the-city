import copy

import pytest

from app import db
from app.charts import ChartSpec, validate_chart
from app.db import QueryResult
from app.llm import LLMAnswer


def answer(chart_type, x=None, y=None, series=None, title="T"):
    return LLMAnswer(
        sql="SELECT 1",
        chart_type=chart_type,
        x=x,
        y=y,
        series=series,
        title=title,
        explanation="e",
        cannot_answer=None,
    )


def result(columns, rows):
    return QueryResult(columns=columns, rows=rows, row_count=len(rows), truncated=False, ms=1.0)


def spec(outcome):
    c = outcome.chart
    return (c.type, c.x, c.y, c.series)


BY_TYPE = result(["request_type", "n"], [["Pothole Issue", 5], ["Graffiti", 3]])
MONTHLY = result(["month", "n"], [["2024-05", 4], ["2024-06", 7]])


# Valid choices pass through


def test_valid_bar_kept():
    out = validate_chart(answer("bar", "request_type", "n", title="By type"), BY_TYPE)
    assert spec(out) == ("bar", "request_type", "n", None)
    assert out.chart.title == "By type"
    assert out.note is None
    assert out.result.rows == BY_TYPE.rows


@pytest.mark.parametrize(
    "rows",
    [
        [["2024-05", 4], ["2024-06", 7]],
        [["2024-05-01", 4], ["2024-05-02", 7]],
        [["2024-05-01T00:00:00", 4], ["2024-05-02T00:00:00", 7]],
        [["2024-05-01T08:30:00-04:00", 4], ["2024-05-02 09:15:00", 7]],
    ],
)
def test_line_with_dates_kept(rows):
    out = validate_chart(answer("line", "month", "n"), result(["month", "n"], rows))
    assert spec(out) == ("line", "month", "n", None)


def test_line_with_series_kept():
    r = result(["month", "type", "n"], [["2024-05", "A", 1], ["2024-05", "B", 2], ["2024-06", "A", 3]])
    out = validate_chart(answer("line", "month", "n", "type"), r)
    assert spec(out) == ("line", "month", "n", "type")


def test_grouped_bar_kept():
    r = result(["district", "status", "n"], [["A", "Closed", 1], ["A", "New", 2], ["B", "Closed", 3]])
    out = validate_chart(answer("grouped_bar", "district", "n", "status"), r)
    assert spec(out) == ("grouped_bar", "district", "n", "status")


def test_table_always_valid_and_fields_cleared():
    out = validate_chart(answer("table", "request_type", "n", "n"), BY_TYPE)
    assert spec(out) == ("table", None, None, None)


def test_number_case():
    r = result(["total"], [[42]])
    out = validate_chart(answer("number", y="total"), r)
    assert spec(out) == ("number", None, "total", None)


def test_number_with_float_and_no_y():
    out = validate_chart(answer("number"), result(["avg_days"], [[3.25]]))
    assert spec(out) == ("number", None, "avg_days", None)


# Line date check


def test_line_day_of_week_falls_back_to_bar():
    r = result(["weekday", "n"], [["Monday", 4], ["Tuesday", 2], ["Wednesday", 9]])
    out = validate_chart(answer("line", "weekday", "n"), r)
    assert spec(out) == ("bar", "weekday", "n", None)


@pytest.mark.parametrize("bad", ["2024-13", "2024-02-30", "20240501", "May 2024", None])
def test_line_bad_date_values_fall_back_to_bar(bad):
    r = result(["month", "n"], [["2024-05", 1], [bad, 2]])
    out = validate_chart(answer("line", "month", "n"), r)
    assert out.chart.type == "bar"


def test_line_numeric_x_falls_back_to_bar_then_table():
    # bar is validated too: numeric x + numeric y is still a valid bar
    r = result(["year", "n"], [[2024, 1], [2025, 2]])
    out = validate_chart(answer("line", "year", "n"), r)
    assert spec(out) == ("bar", "year", "n", None)


def test_line_non_numeric_y_uses_fallback_order():
    r = result(["month", "label"], [["2024-05", "a"], ["2024-06", "b"]])
    out = validate_chart(answer("line", "month", "label"), r)
    assert spec(out) == ("table", None, None, None)


def test_line_check_on_executor_output(fixture_db_path):
    con = db.connect(fixture_db_path)
    try:
        dated = db.run_query(
            con, "SELECT date_trunc('month', created_at) AS m, count(*) AS n FROM requests_311 GROUP BY 1 ORDER BY 1"
        )
        dow = db.run_query(
            con, "SELECT dayname(created_at) AS d, count(*) AS n FROM requests_311 GROUP BY 1 ORDER BY 1"
        )
        period = db.run_query(
            con, "SELECT strftime(created_at, '%Y-%m') AS m, count(*) AS n FROM requests_311 GROUP BY 1 ORDER BY 1"
        )
    finally:
        con.close()
    assert validate_chart(answer("line", "m", "n"), dated).chart.type == "line"
    assert validate_chart(answer("line", "m", "n"), period).chart.type == "line"
    assert validate_chart(answer("line", "d", "n"), dow).chart.type == "bar"


# Fallback paths


def test_unknown_column_falls_back_to_bar():
    out = validate_chart(answer("bar", "type", "count"), BY_TYPE)
    assert spec(out) == ("bar", "request_type", "n", None)


def test_unknown_series_falls_back():
    out = validate_chart(answer("grouped_bar", "request_type", "n", "status"), BY_TYPE)
    assert spec(out) == ("bar", "request_type", "n", None)


def test_fallback_bar_with_numeric_column_first():
    r = result(["n", "request_type"], [[5, "Pothole Issue"], [3, "Graffiti"]])
    out = validate_chart(answer("line", "x", "y"), r)
    assert spec(out) == ("bar", "request_type", "n", None)


def test_fallback_to_number():
    out = validate_chart(answer("bar", "nope", "total"), result(["total"], [[7]]))
    assert spec(out) == ("number", None, "total", None)


def test_fallback_to_table():
    r = result(["a", "b", "c"], [["x", 1, 2]])
    out = validate_chart(answer("bar", "a", "missing"), r)
    assert spec(out) == ("table", None, None, None)


def test_bar_with_text_y_falls_back():
    r = result(["district", "status"], [["A", "Closed"], ["B", "New"]])
    out = validate_chart(answer("bar", "district", "status"), r)
    assert spec(out) == ("table", None, None, None)


def test_bar_missing_x_falls_back():
    out = validate_chart(answer("bar", None, "n"), BY_TYPE)
    assert spec(out) == ("bar", "request_type", "n", None)


def test_grouped_bar_without_series_falls_back():
    r = result(["district", "status", "n"], [["A", "Closed", 1], ["B", "New", 2]])
    out = validate_chart(answer("grouped_bar", "district", "n"), r)
    assert spec(out) == ("table", None, None, None)


def test_number_needs_one_row():
    r = result(["total"], [[1], [2]])
    out = validate_chart(answer("number", y="total"), r)
    assert spec(out) == ("table", None, None, None)


def test_number_needs_one_column():
    r = result(["total", "other"], [[1, 2]])
    out = validate_chart(answer("number", y="total"), r)
    assert spec(out) == ("table", None, None, None)


def test_number_needs_numeric_value():
    out = validate_chart(answer("number", y="label"), result(["label"], [["abc"]]))
    assert spec(out) == ("table", None, None, None)


def test_bool_is_not_numeric():
    out = validate_chart(answer("number", y="flag"), result(["flag"], [[True]]))
    assert out.chart.type == "table"


@pytest.mark.parametrize("chart_type", ["line", "bar", "grouped_bar", "number", "table"])
def test_empty_result_gives_table(chart_type):
    out = validate_chart(answer(chart_type, "request_type", "n", "n"), result(["request_type", "n"], []))
    assert spec(out) == ("table", None, None, None)
    assert out.note is None


# 25-category cut


def many(n):
    return result(["cat", "n"], [[f"c{i:02d}", (i * 7) % n] for i in range(n)])


def test_bar_cut_to_top_25_in_original_order():
    r = many(31)
    out = validate_chart(answer("bar", "cat", "n"), r)
    assert out.chart.type == "bar"
    assert len(out.result.rows) == 25 and out.result.row_count == 25
    expected = [row for row in r.rows if row[1] >= 6]
    assert out.result.rows == expected
    assert out.note == "Showing the top 25 of 31 categories."


def test_bar_cut_puts_nulls_last():
    rows = [[f"c{i}", None if i < 5 else (i * 7) % 30] for i in range(30)]
    out = validate_chart(answer("bar", "cat", "n"), result(["cat", "n"], rows))
    assert all(row[1] is not None for row in out.result.rows)
    assert len(out.result.rows) == 25
    assert out.note == "Showing the top 25 of 30 categories."


def test_bar_cut_sorted_ascending_keeps_first_25():
    # A "fewest requests" query: rows come back sorted by y ascending.
    r = result(["cat", "n"], [[f"c{i:02d}", i + 1] for i in range(30)])
    out = validate_chart(answer("bar", "cat", "n"), r)
    assert out.result.rows == r.rows[:25]
    assert [row[1] for row in out.result.rows] == list(range(1, 26))
    assert out.result.row_count == 25
    assert out.note == "Showing the first 25 of 30 rows."


def test_bar_cut_sorted_descending_keeps_first_25():
    r = result(["cat", "n"], [[f"c{i:02d}", 100 - i] for i in range(31)])
    out = validate_chart(answer("bar", "cat", "n"), r)
    assert out.result.rows == r.rows[:25]
    assert out.note == "Showing the first 25 of 31 rows."


def test_bar_cut_sorted_with_ties_and_nulls_keeps_first_25():
    values = [1, 1, None, 2, 3, 3, None] + list(range(4, 27))
    r = result(["cat", "n"], [[f"c{i:02d}", v] for i, v in enumerate(values)])
    out = validate_chart(answer("bar", "cat", "n"), r)
    assert out.result.rows == r.rows[:25]
    assert out.note == f"Showing the first 25 of {len(values)} rows."


def test_exactly_25_bars_not_cut():
    out = validate_chart(answer("bar", "cat", "n"), many(25))
    assert len(out.result.rows) == 25 and out.note is None


def test_fallback_bar_is_cut_too():
    out = validate_chart(answer("line", "x", "y"), many(30))
    assert out.chart.type == "bar"
    assert len(out.result.rows) == 25
    assert out.note == "Showing the top 25 of 30 categories."


def test_other_types_not_cut():
    r = result(["d", "s", "n"], [[f"d{i}", "A", i] for i in range(40)])
    out = validate_chart(answer("grouped_bar", "d", "n", "s"), r)
    assert len(out.result.rows) == 40 and out.note is None
    out = validate_chart(answer("table"), many(40))
    assert len(out.result.rows) == 40 and out.note is None


# Input untouched


def test_input_result_not_mutated():
    r = many(31)
    before = copy.deepcopy(r)
    out = validate_chart(answer("bar", "cat", "n"), r)
    assert r == before
    assert out.result is not r
    out.result.rows[0][0] = "changed"
    assert r == before


def test_input_not_mutated_without_cut():
    before = copy.deepcopy(BY_TYPE)
    out = validate_chart(answer("bar", "request_type", "n"), BY_TYPE)
    out.result.rows.append(["x", 1])
    assert BY_TYPE == before


def test_chart_spec_fields():
    assert set(ChartSpec.model_fields) == {"type", "x", "y", "series", "title"}
