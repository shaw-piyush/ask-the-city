import { useEffect, useRef, useState } from "react";
import { askQuestion, loadDemos, ping, type AskResponse, type ErrorBody } from "./api";
import AnswerPanel from "./components/AnswerPanel";
import DemoChips from "./components/DemoChips";
import HowItWorks from "./components/HowItWorks";
import QuestionBox from "./components/QuestionBox";
import { findDemo } from "./demos";

export const GITHUB_URL = "https://github.com/shaw-piyush/ask-the-city";
export const DATA_SOURCE_URL = "https://data.buffalony.gov/d/3tj7-3tdz";

export const WAKING_AFTER_MS = 5000;
export const THINKING = "Thinking…";
export const WAKING =
  "The free server is waking up. This can take up to 30 seconds the first time.";
export const DEMOS_FAILED = "The demo questions couldn't be loaded. You can still ask your own.";

type View = { answer: AskResponse; precomputed: boolean } | { error: ErrorBody };

export default function App() {
  const [demos, setDemos] = useState<AskResponse[]>([]);
  const [demosFailed, setDemosFailed] = useState(false);
  const [question, setQuestion] = useState("");
  const [view, setView] = useState<View | null>(null);
  const [pending, setPending] = useState(false);
  const [waking, setWaking] = useState(false);
  const asked = useRef(false);
  const request = useRef<AbortController | null>(null);

  useEffect(() => {
    let ignore = false;
    void ping();
    loadDemos().then(
      (loaded) => {
        if (ignore) return;
        setDemos(loaded);
        // Don't replace the answer to a question asked before the demos arrived.
        if (loaded.length > 0 && !asked.current) setView({ answer: loaded[0], precomputed: true });
      },
      () => {
        if (!ignore) setDemosFailed(true);
      },
    );
    return () => {
      ignore = true;
      request.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (!pending) return;
    const timer = setTimeout(() => setWaking(true), WAKING_AFTER_MS);
    return () => {
      clearTimeout(timer);
      setWaking(false);
    };
  }, [pending]);

  function selectDemo(demo: AskResponse) {
    setQuestion("");
    setView({ answer: demo, precomputed: true });
  }

  async function submit(text: string) {
    const demo = findDemo(demos, text);
    if (demo) {
      setView({ answer: demo, precomputed: true });
      return;
    }
    asked.current = true;
    const controller = new AbortController();
    request.current = controller;
    setPending(true);
    try {
      const result = await askQuestion(text, controller.signal);
      setView(
        result.ok ? { answer: result.answer, precomputed: false } : { error: result.error },
      );
    } catch (e) {
      if (!controller.signal.aborted) throw e;
    } finally {
      setPending(false);
    }
  }

  const selected = view && "answer" in view && view.precomputed ? view.answer : null;

  return (
    <>
      <header className="header">
        <div className="header-inner">
          <h1>Ask the City</h1>
          <p>
            Ask questions about Buffalo's 311 service requests in plain English. An LLM writes the
            SQL; you see the chart and the query.
          </p>
          <ul className="dataset" aria-label="Dataset">
            <li>216K requests</li>
            <li>May 11, 2024 – Dec 8, 2026</li>
            <li>Buffalo Open Data</li>
          </ul>
        </div>
      </header>
      <div className="page">
        <main className="main">
          <QuestionBox value={question} pending={pending} onChange={setQuestion} onSubmit={submit} />
          {demos.length > 0 && (
            <DemoChips demos={demos} selected={selected} disabled={pending} onSelect={selectDemo} />
          )}
          {demosFailed && <p className="notice">{DEMOS_FAILED}</p>}
          <div className="results" aria-live="polite">
            {pending && <p className="status">{waking ? WAKING : THINKING}</p>}
            {view && (
              <div className={pending ? "result dimmed" : "result"} aria-busy={pending}>
                <AnswerPanel {...view} />
              </div>
            )}
          </div>
        </main>
        <HowItWorks />
        <footer className="footer">
          <a href={GITHUB_URL}>GitHub</a>
          <a href={DATA_SOURCE_URL}>Data source</a>
        </footer>
      </div>
    </>
  );
}
