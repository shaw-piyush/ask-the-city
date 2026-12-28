import { useEffect, useId, useRef, useState } from "react";

const COPIED_MS = 2000;

type CopyState = "idle" | "copied" | "failed";

/** The query behind the chart: collapsed by default, with a Copy button. */
export default function SqlPanel({ sql }: { sql: string }) {
  const [open, setOpen] = useState(false);
  const [copy, setCopy] = useState<CopyState>("idle");
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const id = useId();

  useEffect(() => () => clearTimeout(timer.current), []);

  async function onCopy() {
    clearTimeout(timer.current);
    try {
      await navigator.clipboard.writeText(sql);
      setCopy("copied");
    } catch {
      setCopy("failed");
    }
    timer.current = setTimeout(() => setCopy("idle"), COPIED_MS);
  }

  return (
    <div className="sql-panel">
      <button
        type="button"
        className="sql-toggle"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen((o) => !o)}
      >
        {open ? "Hide SQL" : "Show SQL"}
      </button>
      {open && (
        <div id={id} className="sql-body">
          <pre>
            <code>{sql}</code>
          </pre>
          <button type="button" className="sql-copy" onClick={onCopy}>
            {copy === "copied" ? "Copied" : copy === "failed" ? "Copy failed" : "Copy"}
          </button>
        </div>
      )}
    </div>
  );
}
