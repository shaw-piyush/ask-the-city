import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { AskResponse } from "../api";
import { formatNumber } from "../format";
import {
  columnLabel,
  DATA_START_MONTH,
  fitLabel,
  horizontalHeight,
  isHorizontal,
  isNarrow,
  labelColumnWidth,
  MAX_VERTICAL_BARS,
  MIN_CHART_HEIGHT,
  numberValue,
  pivot,
  resolveChartType,
  toPoints,
} from "./chartData";
import DataTable from "./DataTable";
import { textWidth, TICK_FONT_SIZE } from "./textWidth";
import { useElementWidth } from "./useElementWidth";

export const PRIMARY = "#00338D";
/** Categorical palette for grouped bars, in order of use. */
export const SERIES_COLORS = [
  "#00338D",
  "#C60C30",
  "#5A7BBE",
  "#d97706",
  "#059669",
  "#9333ea",
  "#db2777",
  "#0891b2",
];
const GRID = "#E6EBF3";
/** Legend and tooltip text; some series colors are too light to read as text. */
const TEXT = "#1a1a1a";

const VALUE_AXIS = 64;
/** Gap between a label and its bar, plus a little slack at the outer edge. */
const LABEL_PADDING = 12;

export const PARTIAL_MONTH_NOTE = "May 2024 starts on May 11, when the dataset begins.";
export const TRUNCATED_NOTE = "Showing the first 500 rows.";

function tooltipValue(v: unknown): string {
  return typeof v === "number" ? formatNumber(v) : String(v ?? "");
}

/** Long labels wrap inside the tooltip instead of running off a phone screen. */
const TOOLTIP = {
  formatter: tooltipValue,
  wrapperStyle: { maxWidth: "min(260px, 55%)" },
  contentStyle: { whiteSpace: "normal" },
  itemStyle: { color: TEXT },
} as const;

const TICK = { fontSize: TICK_FONT_SIZE };
/** Slanted labels, for when they'd run into each other side by side. */
const SLANTED = { angle: -40, textAnchor: "end", height: 72 } as const;

const axisTick = (v: unknown) => (typeof v === "number" ? formatNumber(v) : String(v));

function LineView({ answer }: { answer: AskResponse }) {
  const data = toPoints(answer);
  return (
    <ResponsiveContainer width="100%" height={MIN_CHART_HEIGHT}>
      <LineChart data={data} margin={{ top: 8, right: 16, bottom: 8, left: 8 }}>
        <CartesianGrid stroke={GRID} vertical={false} />
        <XAxis dataKey="x" type="category" tick={TICK} />
        <YAxis tickFormatter={axisTick} width={VALUE_AXIS} tick={TICK} />
        <Tooltip {...TOOLTIP} />
        <Line
          dataKey="y"
          name={columnLabel(answer.chart.y ?? "")}
          stroke={PRIMARY}
          strokeWidth={2}
          dot={false}
          isAnimationActive={false}
        />
      </LineChart>
    </ResponsiveContainer>
  );
}

interface LabelTickProps {
  x?: number | string;
  y?: number | string;
  payload?: { value: string };
  maxWidth: number;
}

/** One-line category label, shortened to fit; the tooltip shows it in full. */
function LabelTick({ x, y, payload, maxWidth }: LabelTickProps) {
  return (
    <text
      x={x}
      y={y}
      dy="0.35em"
      textAnchor="end"
      fontSize={TICK_FONT_SIZE}
      className="recharts-cartesian-axis-tick-value"
    >
      {fitLabel(payload?.value ?? "", maxWidth, textWidth)}
    </text>
  );
}

function BarView({ answer }: { answer: AskResponse }) {
  const [ref, width] = useElementWidth<HTMLDivElement>();
  const data = toPoints(answer);
  const name = columnLabel(answer.chart.y ?? "");
  const labelWidth = labelColumnWidth(width);
  const slot = (width - VALUE_AXIS - 24) / data.length;
  const slanted =
    width > 0 && data.length <= MAX_VERTICAL_BARS && data.some((p) => textWidth(p.x) + 4 > slot);
  return (
    <div ref={ref}>
      {isHorizontal(data) ? (
        <ResponsiveContainer width="100%" height={horizontalHeight(data.length)}>
          <BarChart data={data} layout="vertical" margin={{ top: 8, right: 16, bottom: 8, left: 0 }}>
            <CartesianGrid stroke={GRID} horizontal={false} />
            <XAxis type="number" tickFormatter={axisTick} tick={TICK} />
            <YAxis
              type="category"
              dataKey="x"
              width={labelWidth}
              interval={0}
              tick={
                isNarrow(width) ? <LabelTick maxWidth={labelWidth - LABEL_PADDING} /> : TICK
              }
            />
            <Tooltip {...TOOLTIP} />
            <Bar dataKey="y" name={name} fill={PRIMARY} isAnimationActive={false} />
          </BarChart>
        </ResponsiveContainer>
      ) : (
        <ResponsiveContainer width="100%" height={MIN_CHART_HEIGHT}>
          <BarChart data={data} margin={{ top: 8, right: 16, bottom: 8, left: 8 }}>
            <CartesianGrid stroke={GRID} vertical={false} />
            <XAxis
              type="category"
              dataKey="x"
              interval={data.length > MAX_VERTICAL_BARS ? "equidistantPreserveStart" : 0}
              tick={TICK}
              {...(slanted ? SLANTED : {})}
            />
            <YAxis tickFormatter={axisTick} width={VALUE_AXIS} tick={TICK} />
            <Tooltip {...TOOLTIP} />
            <Bar dataKey="y" name={name} fill={PRIMARY} isAnimationActive={false} />
          </BarChart>
        </ResponsiveContainer>
      )}
    </div>
  );
}

function GroupedBarView({ answer }: { answer: AskResponse }) {
  const { series, data } = pivot(answer);
  return (
    <ResponsiveContainer width="100%" height={MIN_CHART_HEIGHT}>
      <BarChart data={data} margin={{ top: 8, right: 16, bottom: 8, left: 8 }}>
        <CartesianGrid stroke={GRID} vertical={false} />
        <XAxis type="category" dataKey="x" interval={0} tick={TICK} />
        <YAxis tickFormatter={axisTick} width={VALUE_AXIS} tick={TICK} />
        <Tooltip {...TOOLTIP} />
        <Legend formatter={(name) => <span style={{ color: TEXT }}>{name}</span>} />
        {series.map((s, k) => (
          <Bar
            key={k}
            dataKey={`s${k}`}
            name={s}
            fill={SERIES_COLORS[k % SERIES_COLORS.length]}
            isAnimationActive={false}
          />
        ))}
      </BarChart>
    </ResponsiveContainer>
  );
}

function NumberView({ answer }: { answer: AskResponse }) {
  const v = numberValue(answer);
  return (
    <figure className="number-view" aria-label={answer.chart.title}>
      <span className="number-value">
        {typeof v === "number" ? formatNumber(v) : String(v ?? "—")}
      </span>
    </figure>
  );
}

/** Draws the answer's chart, falling back to the table when the spec doesn't fit the result. */
export default function ChartView({ answer }: { answer: AskResponse }) {
  const type = resolveChartType(answer);
  const partialMonth = type === "line" && toPoints(answer)[0]?.x === DATA_START_MONTH;
  return (
    <div className="chart-view" data-chart-type={type}>
      {type === "line" && <LineView answer={answer} />}
      {type === "bar" && <BarView answer={answer} />}
      {type === "grouped_bar" && <GroupedBarView answer={answer} />}
      {type === "number" && <NumberView answer={answer} />}
      {type === "table" && <DataTable columns={answer.columns} rows={answer.rows} />}
      {partialMonth && <p className="chart-note">{PARTIAL_MONTH_NOTE}</p>}
      {answer.truncated && <p className="chart-note">{TRUNCATED_NOTE}</p>}
    </div>
  );
}
