import type { AskResponse, Cell, ChartSpec } from "../api";

/** Bars turn horizontal past this many categories or this label length. */
export const MAX_VERTICAL_BARS = 8;
export const MAX_VERTICAL_LABEL = 12;
/** Tiny labels (hours, days of the month) stay vertical up to this many bars. */
export const TINY_LABEL = 3;
export const MAX_TINY_BARS = 31;

/** Below this chart width the label column is a share of the chart, not a fixed size. */
export const NARROW_CHART = 640;
export const LABEL_COLUMN = 200;
export const NARROW_LABEL_SHARE = 0.4;

export const MIN_CHART_HEIGHT = 320;
export const BAR_ROW_HEIGHT = 32;

export const DATA_START_MONTH = "2024-05";

export type Point = { x: string; y: number | null };

export interface Pivot {
  /** Series values in order of first appearance; bar `i` reads key `s<i>`. */
  series: string[];
  data: Array<Record<string, string | number | null>>;
}

export function cellLabel(c: Cell): string {
  return c === null ? "" : String(c);
}

function toNumber(c: Cell): number | null {
  return typeof c === "number" ? c : null;
}

/**
 * Returns the chart to draw, or "table" when the spec names a column the
 * result doesn't have (or a number chart has no value to show).
 */
export function resolveChartType(answer: AskResponse): ChartSpec["type"] {
  const { chart, columns, rows } = answer;
  const has = (col: string | null) => col !== null && columns.includes(col);
  switch (chart.type) {
    case "line":
    case "bar":
      return has(chart.x) && has(chart.y) ? chart.type : "table";
    case "grouped_bar":
      return has(chart.x) && has(chart.y) && has(chart.series) ? "grouped_bar" : "table";
    case "number":
      return has(chart.y) && rows.length > 0 ? "number" : "table";
    default:
      return "table";
  }
}

/** One point per row, in the order the backend sent. */
export function toPoints(answer: AskResponse): Point[] {
  const xi = answer.columns.indexOf(answer.chart.x ?? "");
  const yi = answer.columns.indexOf(answer.chart.y ?? "");
  return answer.rows.map((r) => ({ x: cellLabel(r[xi]), y: toNumber(r[yi]) }));
}

/** "last_30" -> "Last 30" */
export function columnLabel(column: string): string {
  const words = column.replace(/_+/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** 0 means not measured yet, which counts as wide. */
export function isNarrow(chartWidth: number): boolean {
  return chartWidth > 0 && chartWidth < NARROW_CHART;
}

/** Width of the label column of a horizontal bar chart. */
export function labelColumnWidth(chartWidth: number): number {
  return isNarrow(chartWidth) ? Math.round(chartWidth * NARROW_LABEL_SHARE) : LABEL_COLUMN;
}

export function horizontalHeight(bars: number): number {
  return Math.max(MIN_CHART_HEIGHT, bars * BAR_ROW_HEIGHT + 40);
}

/** Shortens a label with an ellipsis until `measure` says it fits in `maxWidth`. */
export function fitLabel(
  label: string,
  maxWidth: number,
  measure: (text: string) => number,
): string {
  if (measure(label) <= maxWidth) return label;
  for (let n = label.length - 1; n > 0; n--) {
    const text = `${label.slice(0, n).trimEnd()}…`;
    if (measure(text) <= maxWidth) return text;
  }
  return "…";
}

export function isHorizontal(points: Point[]): boolean {
  if (points.length <= MAX_TINY_BARS && points.every((p) => p.x.length <= TINY_LABEL)) return false;
  return points.length > MAX_VERTICAL_BARS || points.some((p) => p.x.length > MAX_VERTICAL_LABEL);
}

/** Pivots long rows (x, series, y) into one object per x with one key per series. */
export function pivot(answer: AskResponse): Pivot {
  const { columns, rows, chart } = answer;
  const xi = columns.indexOf(chart.x ?? "");
  const yi = columns.indexOf(chart.y ?? "");
  const si = columns.indexOf(chart.series ?? "");
  const series: string[] = [];
  const byX = new Map<string, Record<string, string | number | null>>();
  for (const r of rows) {
    const x = cellLabel(r[xi]);
    const s = cellLabel(r[si]);
    let k = series.indexOf(s);
    if (k === -1) k = series.push(s) - 1;
    let group = byX.get(x);
    if (!group) {
      group = { x };
      byX.set(x, group);
    }
    group[`s${k}`] = toNumber(r[yi]);
  }
  const data = [...byX.values()];
  for (const group of data) {
    series.forEach((_, k) => {
      if (!(`s${k}` in group)) group[`s${k}`] = null;
    });
  }
  return { series, data };
}

export function numberValue(answer: AskResponse): Cell {
  const yi = answer.columns.indexOf(answer.chart.y ?? "");
  return answer.rows[0]?.[yi] ?? null;
}
