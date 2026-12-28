# Step 4: frontend plan and task list

Status: approved, queued. Each task below is one PR covering two parts, so the frontend takes three nightly runs. Do them in order; each depends on the ones before it.

Source of truth for product decisions: [DESIGN.md](../DESIGN.md). The API contract is in [step3-backend-plan.md](step3-backend-plan.md). This file covers only the frontend.

## Goal

A recruiter opens the link and understands the project within 10 seconds, without typing anything. That means a chart is already on screen when the page loads, the 10 demo questions are one click away and load instantly, and the SQL behind every chart is one click away.

## Design

### Page layout (single page, no router)

```
+------------------------------------------------------------------+
| Ask the City                                                      |
| Ask questions about Buffalo's 311 service requests in plain       |
| English. An LLM writes the SQL; you see the chart and the query.  |
| 216K requests · May 11, 2024 – Dec 8, 2026 · Buffalo Open Data    |
+------------------------------------------------------------------+
| [ Ask a question about Buffalo 311 requests...      ] [Ask]  0/300|
| Try: (chip) (chip) (chip) ... all 10 demo questions               |
+------------------------------------------------------------------+
| Chart title                                                       |
| [ chart ]                                                         |
| One-line explanation from the model.                             |
| > Show SQL  (collapsed; monospace, Copy button)                  |
| 31 rows · answered in 1.5 s · cached / precomputed               |
+------------------------------------------------------------------+
| How it works: question -> Claude writes SQL -> SQL guard checks   |
| it -> read-only DuckDB runs it -> chart.   GitHub · Data source   |
+------------------------------------------------------------------+
```

- On first load, demo 1 (requests per month) is already selected and rendered from `demos.json`, so the page never opens empty.
- Clicking a chip renders that demo from `demos.json`: no API call, no cost, works while the backend is asleep.
- A typed question that matches a demo question (lowercased, whitespace collapsed, trailing `?` dropped) is also served from `demos.json`.
- Anything else goes to `POST {VITE_API_URL}/ask`.
- Works at 375 px wide; recruiters often open links on a phone.

### Data flow

| Source | When | Notes |
|---|---|---|
| `/demos.json` (static, same origin) | page load | Array of `/ask` responses. If it fails to load, show the question box only, with a short notice. |
| `GET {API}/health` | page load, fire and forget | Wakes the free-tier backend while the recruiter reads the demo. Errors are ignored. |
| `POST {API}/ask` | user submits a non-demo question | Client timeout 60 s (cold start up to ~30 s, plus up to two 20 s LLM calls). |

`VITE_API_URL` is the only config. It is public by design: the API key lives only on the backend, and the frontend never holds a secret.

### Loading and error states

- While a question is pending: disable the Ask button and the chips, keep the previous chart visible but dimmed, and show "Thinking…".
- If the request is still pending after 5 s: "The free server is waking up. This can take up to 30 seconds the first time."
- Errors replace the answer panel with a message and, where it helps, a pointer to the demo chips. The backend's `{error, message}` body is used as follows:

| Code | Shown to the user |
|---|---|
| `invalid_question`, `invalid_request` | "Questions need to be 1–300 characters." |
| `cannot_answer` | "This data can't answer that: {message}" (the model's reason) |
| `unsafe_sql` | "The generated query didn't pass the safety check. Try rephrasing." |
| `query_failed` | "The generated query failed to run. Try rephrasing." |
| `rate_limited` | "You've asked a lot of questions. Wait a minute, or try a demo question." |
| `daily_cap_reached` | "Today's question limit is used up. The demo questions still work." |
| `llm_unavailable` | "The language model is unavailable right now. The demo questions still work." |
| `data_unavailable` | "The data is unavailable right now." |
| network error or timeout | "Couldn't reach the server. The demo questions still work." |
| anything else | "Something went wrong." |

The frontend never shows raw server text other than the `cannot_answer` reason, and renders every string as text (no `dangerouslySetInnerHTML`).

### Charts

One `ChartView` component that switches on `chart.type`. The backend has already validated the spec, so the frontend trusts `x`, `y` and `series` to be real columns but still falls back to the table if one is missing.

| Type | Rendering |
|---|---|
| `line` | Recharts line, x as category in the given order. |
| `bar` | Recharts bar. Horizontal when there are more than 8 categories or any label is longer than 12 characters (request types are long); vertical otherwise. Keeps the row order the backend sent. |
| `grouped_bar` | Rows pivoted by `series` into one bar group per `x`. |
| `number` | One large formatted value with the title as its label. |
| `table` | Plain HTML table, numbers right-aligned, sticky header, scrolls after ~15 rows. Up to 500 rows. |

- Numbers use American formatting via `Intl.NumberFormat('en-US', { maximumFractionDigits: 2 })`: `215,992`, `139.89`. The locale is fixed to `en-US`, not the viewer's browser locale, so every visitor sees the same format (a browser set to `en-IN` would otherwise show `2,15,992`).
- Tooltips on line and bar charts. No legends unless there is a `series`.
- One accent color for single-series charts; a small categorical palette for `grouped_bar`. Colors and spacing follow the dataviz rules (checked for contrast in light mode).
- Data note: when a line chart's first x value is `2024-05`, show "May 2024 starts on May 11, when the dataset begins." under the chart. (The first month is partial but still the highest, which looks like a bug otherwise.)
- If `truncated` is true: "Showing the first 500 rows."

### Stack

- Vite + React + TypeScript (strict), Recharts for charts, plain CSS (one global stylesheet with CSS variables, plus a CSS module per component where it helps). No UI kit.
  - Why not MUI: it adds a lot of bundle weight and a generic look for a one-page dashboard, and every part of plain CSS is easy to explain in an interview.
- Vitest + React Testing Library + jsdom for tests.
- Node 24 LTS (`.nvmrc`). All dependencies pinned to exact versions; `package-lock.json` committed.
- Deployed on Vercel in step 6 (root directory `frontend/`).

### Testing rules (all tasks)

- No test makes a network call. `fetch` is mocked in every test that needs it.
- Tests use a small fixture file (`src/test/fixtures/demos.sample.json`) with one answer per chart type, plus a few error bodies. They do not depend on the real `demos.json`.
- Recharts needs a width in jsdom: tests mock `ResponsiveContainer` to a fixed size in the test setup file.
- `npm test` and `npm run build` from `frontend/` must pass at the end of every task. CI runs both.

### Layout

```
frontend/
  public/
    demos.json            (generated by backend/scripts/precompute_demos.py; already committed)
  src/
    main.tsx
    App.tsx               page layout and state
    api.ts                types, loadDemos, askQuestion, ping, error mapping
    demos.ts              question normalization and demo lookup
    components/
      QuestionBox.tsx
      DemoChips.tsx
      AnswerPanel.tsx
      ChartView.tsx
      DataTable.tsx
      SqlPanel.tsx
      HowItWorks.tsx
    styles/
      global.css
    test/
      setup.ts
      fixtures/demos.sample.json
  index.html
  package.json
  tsconfig.json
  vite.config.ts
  .nvmrc
```

## Tasks

### F1. Frontend skeleton and API client

Part A, skeleton:
- Vite React TypeScript project in `frontend/`, keeping the existing `public/demos.json`.
- Exact-pinned dependencies: react, react-dom, recharts; dev: vite, typescript, vitest, @testing-library/react, @testing-library/user-event, jsdom.
- Scripts: `dev`, `build` (runs `tsc --noEmit` then `vite build`), `test` (`vitest run`).
- `App.tsx` renders the header text, an empty main area and the footer with links to the GitHub repo and the data source.
- `src/test/setup.ts` with the `ResponsiveContainer` mock.
- CI: the `frontend` job in `.github/workflows/tests.yml` already exists (added by Piyush; runs `npm ci`, `npm test`, `npm run build` with Node from `.nvmrc`, and skips until `frontend/package.json` exists). Do not edit `.github/`.

Part B, API client and demo lookup:
- `api.ts`: TypeScript types for the `/ask` response and the error body, matching the step 3 contract exactly; `loadDemos()`, `askQuestion(question, signal)` with the 60 s timeout, `ping()`; `errorMessage(code, message)` implementing the error table above.
- `demos.ts`: `normalize(question)` and `findDemo(demos, question)`.
- `format.ts`: `formatNumber(n)` using the fixed `en-US` formatter.

Done when: a test renders `App` and finds the title and the data-source link; tests cover a 200 response, every error code in the table, a non-JSON error body, a network failure, a timeout, demo matching (case, extra spaces, trailing `?`, and a near-miss that must not match), and `formatNumber` (`215992` -> `215,992`, `139.885` -> `139.89`, `0.5` -> `0.5`, and the same output when the test environment's default locale is changed); the existing `frontend` CI job runs its steps on the PR and passes.

### F2. Charts and answer panel

Part A, charts:
- `ChartView.tsx` and `DataTable.tsx` implementing the chart rules above, including horizontal bars, the `grouped_bar` pivot, number formatting via `formatNumber`, the May 2024 note and the truncation note.

Part B, answer panel:
- `AnswerPanel.tsx` with the title, `ChartView`, explanation, `SqlPanel` (collapsed by default, Copy button using `navigator.clipboard`, "Copied" feedback) and the meta line (row count, time from `timing_ms`, "precomputed" for demos or "cached" when `cached` is true).
- Error variant that shows the mapped message.

Done when: a test renders each of the five chart types from the fixture and checks the key output (bar count, the formatted number, table headers and row count, pivoted groups); a spec with a missing column falls back to the table; tests cover expand and collapse of the SQL, copy (clipboard mocked), the meta line for a demo, a cached answer and a live answer, and the error variant.

### F3. Page wiring and polish

Part A, page wiring:
- `QuestionBox` (300-character limit with a counter, Enter submits, empty input can't be submitted), `DemoChips`, and `App` state: demo 1 selected on load, chip clicks, typed demo questions served locally, other questions sent to `/ask`, the 5 s "waking up" message, `ping()` on load.
- Results region is `aria-live="polite"`; focus stays on the input after submit.

Part B, visual polish and responsive pass:
- Final spacing, type scale and colors; layout at 375 px, 768 px and 1280 px; visible keyboard focus; colors meet WCAG AA contrast.
- `HowItWorks.tsx`: the one-line flow strip.
- Page `<title>`, meta description and a simple favicon.

Done when: tests cover the initial demo render, a chip click (no fetch call), a typed demo question (no fetch call), a free-text question (one fetch call, answer rendered), an error response, the waking-up message (fake timers), and that the Ask button is disabled while a question is pending; `npm run build` passes and the bundle stays under 300 KB gzipped (reported in the PR); the PR includes screenshots at 375 px and 1280 px.

### F4. End-to-end check (manual, Piyush)

Run the backend (`uvicorn app.main:app` with `ALLOWED_ORIGINS=http://localhost:5173` and the API key set) and the frontend (`VITE_API_URL=http://localhost:8000 npm run dev`). Click through all 10 chips, then ask 3 free-text questions, including one the data can't answer. Report anything that looks wrong.

## Cut from step 4

- Map view: tempting, but it needs a map library and tile provider, plus a geo-aggregation query, and it doesn't improve the eval number or the 10-second test.
- Chat history, follow-up questions, login, saved queries, dark mode.
- Shareable links (`?q=`): small, but not needed for the demo video or the README. Revisit in step 6 if there's time.
- Streaming responses: answers are one JSON object; the "Thinking…" state is enough.

## Not in step 4

The eval harness and the 50-question set (step 5), and deployment config: Vercel project, production `ALLOWED_ORIGINS`, uvicorn `--proxy-headers` for per-IP rate limiting behind the host's proxy (step 6).
