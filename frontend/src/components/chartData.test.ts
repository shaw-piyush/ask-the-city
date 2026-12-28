import type { AskResponse } from "../api";
import fixture from "../test/fixtures/demos.sample.json";
import {
  columnLabel,
  fitLabel,
  horizontalHeight,
  isHorizontal,
  labelColumnWidth,
  pivot,
  resolveChartType,
  toPoints,
  type Point,
} from "./chartData";

const answers = fixture.answers as AskResponse[];
const byType = (t: string) => answers.find((a) => a.chart.type === t)!;
const pts = (labels: string[]): Point[] => labels.map((x) => ({ x, y: 1 }));

describe("resolveChartType", () => {
  it("keeps each fixture's chart type", () => {
    for (const a of answers) expect(resolveChartType(a)).toBe(a.chart.type);
  });

  it.each([
    ["line", { x: "nope" }],
    ["bar", { y: "nope" }],
    ["grouped_bar", { series: "nope" }],
    ["number", { y: "nope" }],
  ])("%s with a missing column falls back to table", (type, change) => {
    const a = byType(type);
    expect(resolveChartType({ ...a, chart: { ...a.chart, ...change } })).toBe("table");
  });

  it("number with no rows falls back to table", () => {
    expect(resolveChartType({ ...byType("number"), rows: [] })).toBe("table");
  });
});

describe("isHorizontal", () => {
  it("is vertical for up to 8 short labels", () => {
    expect(isHorizontal(pts(["a", "b", "c", "d", "e", "f", "g", "h"]))).toBe(false);
    expect(isHorizontal(pts(["exactly12chr"]))).toBe(false);
  });

  it("is horizontal for 9 categories or a label over 12 characters", () => {
    expect(isHorizontal(pts(Array.from({ length: 9 }, (_, i) => `type${i}`)))).toBe(true);
    expect(isHorizontal(pts(["thirteen chrs"]))).toBe(true);
  });
});

describe("isHorizontal with tiny labels", () => {
  const labels = (n: number) => pts(Array.from({ length: n }, (_, i) => String(i)));

  it("stays vertical for up to 31 bars", () => {
    expect(isHorizontal(labels(24))).toBe(false);
    expect(isHorizontal(labels(31))).toBe(false);
  });

  it("is horizontal past 31 bars or when one label is longer than 3 characters", () => {
    expect(isHorizontal(labels(32))).toBe(true);
    expect(isHorizontal(pts([...Array(8).fill("abc"), "abcd"]))).toBe(true);
  });
});

describe("horizontal bar layout", () => {
  it("gives labels 40% of a narrow chart and 200 px of a wide one", () => {
    expect(labelColumnWidth(340)).toBe(136);
    expect(labelColumnWidth(639)).toBe(256);
    expect(labelColumnWidth(640)).toBe(200);
    expect(labelColumnWidth(0)).toBe(200);
  });

  it("grows with the bar count but never below the minimum", () => {
    expect(horizontalHeight(3)).toBe(320);
    expect(horizontalHeight(15)).toBe(520);
  });

  it("shortens labels only when they don't fit", () => {
    const measure = (s: string) => s.length;
    expect(fitLabel("Pothole", 7, measure)).toBe("Pothole");
    expect(fitLabel("Pothole Issue", 9, measure)).toBe("Pothole…");
    expect(fitLabel("Pothole", 0, measure)).toBe("…");
  });
});

describe("columnLabel", () => {
  it.each([
    ["last_30", "Last 30"],
    ["request_type", "Request type"],
    ["requests", "Requests"],
  ])("%s -> %s", (column, label) => {
    expect(columnLabel(column)).toBe(label);
  });
});

describe("toPoints", () => {
  it("keeps row order and stringifies x", () => {
    const a: AskResponse = {
      ...byType("bar"),
      columns: ["hour", "requests"],
      chart: { type: "bar", x: "hour", y: "requests", series: null, title: "t" },
      rows: [
        [3, 10],
        [0, 20],
      ],
    };
    expect(toPoints(a)).toEqual([
      { x: "3", y: 10 },
      { x: "0", y: 20 },
    ]);
  });
});

describe("pivot", () => {
  it("makes one group per x and one key per series, filling gaps with null", () => {
    const a: AskResponse = {
      ...byType("grouped_bar"),
      rows: [
        ["2024", "Closed", 5],
        ["2024", "Open", 1],
        ["2025", "Open", 2],
      ],
    };
    expect(pivot(a)).toEqual({
      series: ["Closed", "Open"],
      data: [
        { x: "2024", s0: 5, s1: 1 },
        { x: "2025", s0: null, s1: 2 },
      ],
    });
  });

  it("reads columns by name, not position", () => {
    const g = byType("grouped_bar"); // columns: year, status, requests
    const result = pivot(g);
    expect(result.series).toEqual(["Closed", "Open"]);
    expect(result.data[0]).toEqual({ x: "2024", s0: 50000, s1: 1200 });
  });
});
