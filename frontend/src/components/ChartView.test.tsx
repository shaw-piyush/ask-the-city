import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import type { AskResponse } from "../api";
import fixture from "../test/fixtures/demos.sample.json";
import ChartView, { PARTIAL_MONTH_NOTE, TRUNCATED_NOTE } from "./ChartView";

const answers = fixture.answers as AskResponse[];
const byType = (t: string) => answers.find((a) => a.chart.type === t)!;

function renderChart(answer: AskResponse) {
  const { container } = render(<ChartView answer={answer} />);
  return container.querySelector(".chart-view") as HTMLElement;
}

describe("ChartView", () => {
  it("draws a line chart with the partial-month note", () => {
    const view = renderChart(byType("line"));
    expect(view.dataset.chartType).toBe("line");
    expect(view.querySelector(".recharts-line-curve")).not.toBeNull();
    expect(screen.getByText(PARTIAL_MONTH_NOTE)).toBeTruthy();
  });

  it("omits the partial-month note when the line starts later", () => {
    const a = byType("line");
    renderChart({ ...a, rows: a.rows.slice(1) });
    expect(screen.queryByText(PARTIAL_MONTH_NOTE)).toBeNull();
  });

  it("draws one bar per row, horizontal for long labels", () => {
    const a = byType("bar");
    const view = renderChart(a);
    expect(view.dataset.chartType).toBe("bar");
    expect(view.querySelectorAll(".recharts-bar-rectangle")).toHaveLength(a.rows.length);
    expect(
      view.querySelector(".recharts-yAxis-tick-labels .recharts-cartesian-axis-tick-value")
        ?.textContent,
    ).toBe(a.rows[0][0]);
  });

  it("keeps short-label bars vertical", () => {
    const a: AskResponse = {
      ...byType("bar"),
      columns: ["status", "requests"],
      chart: { type: "bar", x: "status", y: "requests", series: null, title: "By status" },
      rows: [
        ["Closed", 199970],
        ["New", 6425],
        ["In Progress", 1500],
      ],
      row_count: 3,
    };
    const view = renderChart(a);
    expect(view.querySelectorAll(".recharts-bar-rectangle")).toHaveLength(3);
    const xTicks = [
      ...view.querySelectorAll(".recharts-xAxis-tick-labels .recharts-cartesian-axis-tick-value"),
    ];
    expect(xTicks.map((t) => t.textContent)).toEqual(["Closed", "New", "In Progress"]);
  });

  it("keeps 24 hour bars vertical", () => {
    const a: AskResponse = {
      ...byType("bar"),
      columns: ["hour_of_day", "requests"],
      chart: { type: "bar", x: "hour_of_day", y: "requests", series: null, title: "By hour" },
      rows: Array.from({ length: 24 }, (_, h) => [h, 100 + h]),
      row_count: 24,
    };
    const view = renderChart(a);
    expect(view.querySelectorAll(".recharts-bar-rectangle")).toHaveLength(24);
    expect(view.querySelector(".recharts-xAxis-tick-labels")?.textContent).toMatch(/^012/);
  });

  it("shortens long labels to one line at phone width", () => {
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(343);
    const a = byType("bar");
    const long = "Housing or Building Violations(Exterior)";
    const view = renderChart({ ...a, rows: [[long, 5], ["Pothole", 3]], row_count: 2 });
    const labels = [
      ...view.querySelectorAll(".recharts-yAxis-tick-labels .recharts-cartesian-axis-tick-value"),
    ].map((t) => t.textContent!);
    expect(labels).toHaveLength(2);
    expect(labels[0]).toMatch(/^Housing or .*…$/);
    expect(long.startsWith(labels[0].slice(0, -1))).toBe(true);
    expect(labels[1]).toBe("Pothole");
    expect(view.querySelectorAll(".recharts-yAxis-tick-labels tspan")).toHaveLength(0);
  });

  it("slants vertical labels only when they would collide", () => {
    const a: AskResponse = {
      ...byType("bar"),
      columns: ["weekday", "requests"],
      chart: { type: "bar", x: "weekday", y: "requests", series: null, title: "By weekday" },
      rows: ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"].map(
        (d) => [d, 10],
      ),
      row_count: 7,
    };
    const width = vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(343);
    expect(renderChart(a).querySelectorAll('text[transform*="rotate(-40"]')).toHaveLength(7);
    cleanup();
    width.mockReturnValue(900);
    expect(renderChart(a).querySelectorAll('text[transform*="rotate"]')).toHaveLength(0);
  });

  it("shows the full label in the tooltip", async () => {
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(343);
    const a = byType("bar");
    const long = "Housing or Building Violations (Exterior), Commercial";
    const view = renderChart({ ...a, rows: [[long, 5]], row_count: 1 });
    expect(view.querySelector(".recharts-yAxis-tick-labels")?.textContent).toContain("…");
    fireEvent.mouseMove(view.querySelector(".recharts-wrapper")!, { clientX: 400, clientY: 200 });
    expect(await screen.findByText(long)).toBeTruthy();
  });

  it("pivots grouped bars into one group per x and one bar per series", () => {
    const view = renderChart(byType("grouped_bar"));
    expect(view.dataset.chartType).toBe("grouped_bar");
    const groups = view.querySelectorAll(".recharts-bar");
    expect(groups).toHaveLength(2);
    expect(view.querySelectorAll(".recharts-bar-rectangle")).toHaveLength(6);
    const xTicks = [
      ...view.querySelectorAll(".recharts-xAxis-tick-labels .recharts-cartesian-axis-tick-value"),
    ];
    expect(xTicks.map((t) => t.textContent)).toEqual(["2024", "2025", "2026"]);
    const legend = view.querySelector(".recharts-legend-wrapper") as HTMLElement;
    expect(within(legend).getByText("Closed")).toBeTruthy();
    expect(within(legend).getByText("Open")).toBeTruthy();
  });

  it("shows a number answer as one formatted value labelled by the title", () => {
    const a = byType("number");
    renderChart(a);
    const fig = screen.getByRole("figure", { name: a.chart.title });
    expect(fig.textContent).toBe("215,992");
  });

  it("renders a table with headers and every row", () => {
    const a = byType("table");
    renderChart(a);
    const table = screen.getByRole("table");
    const headers = within(table)
      .getAllByRole("columnheader")
      .map((h) => h.textContent);
    expect(headers).toEqual(["Request type", "Last 30", "Prior 30", "Change"]);
    expect(within(table).getAllByRole("row")).toHaveLength(a.rows.length + 1);
  });

  it("falls back to the table when the spec names a missing column", () => {
    const a = byType("bar");
    const view = renderChart({ ...a, chart: { ...a.chart, y: "no_such_column" } });
    expect(view.dataset.chartType).toBe("table");
    expect(screen.getByRole("table")).toBeTruthy();
  });

  it("shows the truncation note", () => {
    renderChart({ ...byType("table"), truncated: true });
    expect(screen.getByText(TRUNCATED_NOTE)).toBeTruthy();
  });
});
