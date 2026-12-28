export type ChartType = "line" | "bar" | "grouped_bar" | "table" | "number";

export interface ChartSpec {
  type: ChartType;
  x: string | null;
  y: string | null;
  series: string | null;
  title: string;
}

export type Cell = string | number | boolean | null;

/** A successful `POST /ask` response. `demos.json` is an array of these. */
export interface AskResponse {
  question: string;
  sql: string;
  chart: ChartSpec;
  columns: string[];
  rows: Cell[][];
  row_count: number;
  truncated: boolean;
  explanation: string;
  as_of: string;
  cached: boolean;
  timing_ms: { llm: number; query: number };
}

/** Every API error body has this shape. */
export interface ErrorBody {
  error: string;
  message: string;
}

/** Client-side codes for failures that never produced an API error body. */
export const NETWORK_ERROR = "network_error";
export const TIMEOUT = "timeout";
export const BAD_RESPONSE = "bad_response";

export type AskResult = { ok: true; answer: AskResponse } | { ok: false; error: ErrorBody };

export const ASK_TIMEOUT_MS = 60_000;

export const API_URL: string = (import.meta.env.VITE_API_URL ?? "").replace(/\/+$/, "");

const DEMO_HINT = "The demo questions still work.";

export function errorMessage(code: string, message: string): string {
  switch (code) {
    case "invalid_question":
    case "invalid_request":
      return "Questions need to be 1–300 characters.";
    case "cannot_answer":
      return `This data can't answer that: ${message}`;
    case "unsafe_sql":
      return "The generated query didn't pass the safety check. Try rephrasing.";
    case "query_failed":
      return "The generated query failed to run. Try rephrasing.";
    case "rate_limited":
      return "You've asked a lot of questions. Wait a minute, or try a demo question.";
    case "daily_cap_reached":
      return `Today's question limit is used up. ${DEMO_HINT}`;
    case "llm_unavailable":
      return `The language model is unavailable right now. ${DEMO_HINT}`;
    case "data_unavailable":
      return "The data is unavailable right now.";
    case NETWORK_ERROR:
    case TIMEOUT:
      return `Couldn't reach the server. ${DEMO_HINT}`;
    default:
      return "Something went wrong.";
  }
}

function isErrorBody(v: unknown): v is ErrorBody {
  return (
    typeof v === "object" &&
    v !== null &&
    typeof (v as ErrorBody).error === "string" &&
    typeof (v as ErrorBody).message === "string"
  );
}

/** Loads the precomputed demo answers. Throws if they can't be loaded. */
export async function loadDemos(): Promise<AskResponse[]> {
  const res = await fetch("/demos.json");
  if (!res.ok) throw new Error(`demos.json: HTTP ${res.status}`);
  const data: unknown = await res.json();
  if (!Array.isArray(data)) throw new Error("demos.json: not an array");
  return data as AskResponse[];
}

/**
 * Sends a question to the API. Resolves with the answer or a mapped error body;
 * network failures and the 60 s timeout become `network_error` and `timeout`.
 * Rejects only if the caller's own `signal` aborts the request.
 */
export async function askQuestion(question: string, signal?: AbortSignal): Promise<AskResult> {
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, ASK_TIMEOUT_MS);
  const onAbort = () => controller.abort();
  signal?.addEventListener("abort", onAbort);

  try {
    let res: Response;
    try {
      res = await fetch(`${API_URL}/ask`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question }),
        signal: controller.signal,
      });
    } catch (e) {
      if (timedOut) return { ok: false, error: { error: TIMEOUT, message: "" } };
      if (signal?.aborted) throw e;
      return { ok: false, error: { error: NETWORK_ERROR, message: "" } };
    }

    let body: unknown;
    try {
      body = await res.json();
    } catch (e) {
      if (timedOut) return { ok: false, error: { error: TIMEOUT, message: "" } };
      if (signal?.aborted) throw e;
      return { ok: false, error: { error: BAD_RESPONSE, message: "" } };
    }

    if (res.ok) return { ok: true, answer: body as AskResponse };
    if (isErrorBody(body)) return { ok: false, error: body };
    return { ok: false, error: { error: BAD_RESPONSE, message: "" } };
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", onAbort);
  }
}

/** Wakes the backend. Fire and forget: errors are ignored. */
export function ping(): Promise<void> {
  return fetch(`${API_URL}/health`).then(
    () => undefined,
    () => undefined,
  );
}
