import { errorMessage, type AskResponse, type ErrorBody } from "../api";
import { formatNumber } from "../format";
import ChartView from "./ChartView";
import SqlPanel from "./SqlPanel";

export type AnswerPanelProps =
  | { answer: AskResponse; precomputed?: boolean }
  | { error: ErrorBody };

/** "31 rows · answered in 1.5 s · precomputed" */
export function metaLine(answer: AskResponse, precomputed: boolean): string {
  const n = answer.row_count;
  const seconds = (answer.timing_ms.llm + answer.timing_ms.query) / 1000;
  const parts = [
    `${formatNumber(n)} ${n === 1 ? "row" : "rows"}`,
    `answered in ${seconds.toFixed(1)} s`,
  ];
  if (precomputed) parts.push("precomputed");
  else if (answer.cached) parts.push("cached");
  return parts.join(" · ");
}

export default function AnswerPanel(props: AnswerPanelProps) {
  if ("error" in props) {
    return (
      <section className="answer-panel answer-error">
        <p>{errorMessage(props.error.error, props.error.message)}</p>
      </section>
    );
  }
  const { answer, precomputed = false } = props;
  return (
    <section className="answer-panel">
      <h2 className="answer-title">{answer.chart.title}</h2>
      <ChartView answer={answer} />
      <p className="answer-explanation">{answer.explanation}</p>
      <SqlPanel key={answer.sql} sql={answer.sql} />
      <p className="answer-meta">{metaLine(answer, precomputed)}</p>
    </section>
  );
}
