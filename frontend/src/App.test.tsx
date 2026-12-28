import { act, fireEvent, render, screen } from "@testing-library/react";
import type { AskResponse } from "./api";
import App, { DATA_SOURCE_URL, DEMOS_FAILED, THINKING, WAKING, WAKING_AFTER_MS } from "./App";
import fixture from "./test/fixtures/demos.sample.json";

const demos = fixture.answers as AskResponse[];
const live: AskResponse = {
  ...demos[3],
  question: "How many graffiti requests were there?",
  chart: { ...demos[3].chart, title: "Graffiti requests" },
};

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

interface Handlers {
  ask?: () => Promise<Response>;
  demos?: () => Promise<Response>;
}

function mockFetch({ ask, demos: demoFile }: Handlers = {}) {
  const fn = vi.fn((url: string, _init?: RequestInit): Promise<Response> => {
    if (url.endsWith("/demos.json")) return demoFile?.() ?? Promise.resolve(json(demos));
    if (url.endsWith("/health")) return Promise.reject(new TypeError("asleep"));
    if (url.endsWith("/ask") && ask) return ask();
    throw new Error(`unexpected fetch: ${url}`);
  });
  vi.stubGlobal("fetch", fn);
  return {
    count: (path: string) => fn.mock.calls.filter(([url]) => url.endsWith(path)).length,
    askBodies: () =>
      fn.mock.calls.filter(([url]) => url.endsWith("/ask")).map(([, init]) => init?.body),
  };
}

function deferred<T>() {
  let resolve!: (v: T) => void;
  const promise = new Promise<T>((r) => (resolve = r));
  return { promise, resolve };
}

// Taken before any test installs fake timers.
const realSetTimeout = globalThis.setTimeout;
const flush = () => act(async () => void (await new Promise((r) => realSetTimeout(r, 0))));

async function renderApp() {
  const view = render(<App />);
  await flush();
  return view;
}

const input = () => screen.getByRole<HTMLInputElement>("textbox", { name: "Your question" });
const askButton = () => screen.getByRole<HTMLButtonElement>("button", { name: "Ask" });
const chip = (d: AskResponse) => screen.getByRole<HTMLButtonElement>("button", { name: d.question });
const title = (name: string) => screen.queryByRole("heading", { level: 2, name });

async function submit(question: string) {
  input().focus();
  fireEvent.change(input(), { target: { value: question } });
  fireEvent.submit(input().form!);
  await flush();
}

describe("App", () => {
  it("renders the title and the data-source link", async () => {
    mockFetch();
    await renderApp();
    expect(screen.getByRole("heading", { level: 1, name: "Ask the City" })).toBeTruthy();
    const link = screen.getByRole("link", { name: "Data source" });
    expect(link.getAttribute("href")).toBe(DATA_SOURCE_URL);
  });

  it("starts on demo 1 and pings the backend once", async () => {
    const calls = mockFetch();
    const { container } = await renderApp();
    expect(title(demos[0].chart.title)).toBeTruthy();
    expect(chip(demos[0]).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByText(/precomputed/)).toBeTruthy();
    expect(container.querySelector(".results")?.getAttribute("aria-live")).toBe("polite");
    expect(calls.count("/health")).toBe(1);
    expect(calls.count("/ask")).toBe(0);
  });

  it("shows a clicked demo without calling the API", async () => {
    const calls = mockFetch();
    await renderApp();
    fireEvent.click(chip(demos[1]));
    expect(title(demos[1].chart.title)).toBeTruthy();
    expect(title(demos[0].chart.title)).toBeNull();
    expect(chip(demos[1]).getAttribute("aria-pressed")).toBe("true");
    expect(calls.count("/ask")).toBe(0);
  });

  it("answers a typed demo question without calling the API", async () => {
    const calls = mockFetch();
    await renderApp();
    await submit(`  ${demos[1].question.toUpperCase().replace("?", "")} `);
    expect(title(demos[1].chart.title)).toBeTruthy();
    expect(calls.count("/ask")).toBe(0);
  });

  it("sends any other question to the API once and shows the answer", async () => {
    const reply = deferred<Response>();
    const calls = mockFetch({ ask: () => reply.promise });
    const { container } = await renderApp();
    await submit(live.question);

    expect(askButton().disabled).toBe(true);
    for (const d of demos) expect(chip(d).disabled).toBe(true);
    expect(screen.getByText(THINKING)).toBeTruthy();
    expect(title(demos[0].chart.title)).toBeTruthy();
    expect(container.querySelector(".result")?.className).toContain("dimmed");
    expect(document.activeElement).toBe(input());

    reply.resolve(json(live));
    await flush();
    expect(title("Graffiti requests")).toBeTruthy();
    expect(screen.queryByText(THINKING)).toBeNull();
    expect(screen.queryByText(/precomputed/)).toBeNull();
    expect(container.querySelector(".result")?.className).not.toContain("dimmed");
    expect(askButton().disabled).toBe(false);
    expect(chip(demos[0]).disabled).toBe(false);
    expect(document.activeElement).toBe(input());
    expect(calls.askBodies()).toEqual([JSON.stringify({ question: live.question })]);
  });

  it("replaces the answer with the mapped message on an error, then recovers", async () => {
    mockFetch({
      ask: async () => json({ error: "daily_cap_reached", message: "raw server text" }, 429),
    });
    await renderApp();
    await submit(live.question);
    expect(
      screen.getByText("Today's question limit is used up. The demo questions still work."),
    ).toBeTruthy();
    expect(screen.queryByText(/raw server text/)).toBeNull();
    expect(title(demos[0].chart.title)).toBeNull();
    fireEvent.click(chip(demos[0]));
    expect(title(demos[0].chart.title)).toBeTruthy();
  });

  it("says the server is waking up after 5 s", async () => {
    let reply = deferred<Response>();
    mockFetch({ ask: () => reply.promise });
    await renderApp();
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    await submit(live.question);
    act(() => void vi.advanceTimersByTime(WAKING_AFTER_MS - 1));
    expect(screen.getByText(THINKING)).toBeTruthy();
    act(() => void vi.advanceTimersByTime(1));
    expect(screen.getByText(WAKING)).toBeTruthy();
    expect(screen.queryByText(THINKING)).toBeNull();
    reply.resolve(json(live));
    await flush();
    expect(screen.queryByText(WAKING)).toBeNull();

    reply = deferred<Response>();
    await submit("Another question");
    expect(screen.getByText(THINKING)).toBeTruthy();
  });

  it("keeps the question box and shows a notice when the demos can't load", async () => {
    mockFetch({ demos: async () => new Response("", { status: 404 }), ask: async () => json(live) });
    await renderApp();
    expect(screen.getByText(DEMOS_FAILED)).toBeTruthy();
    expect(screen.queryByRole("group", { name: "Demo questions" })).toBeNull();
    await submit(live.question);
    expect(title("Graffiti requests")).toBeTruthy();
  });

  it("doesn't replace a live answer when the demos arrive late", async () => {
    const file = deferred<Response>();
    mockFetch({ demos: () => file.promise, ask: async () => json(live) });
    await renderApp();
    await submit(live.question);
    file.resolve(json(demos));
    await flush();
    expect(chip(demos[0])).toBeTruthy();
    expect(title("Graffiti requests")).toBeTruthy();
  });
});
