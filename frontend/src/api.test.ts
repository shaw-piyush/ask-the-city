import {
  ASK_TIMEOUT_MS,
  BAD_RESPONSE,
  NETWORK_ERROR,
  TIMEOUT,
  askQuestion,
  errorMessage,
  loadDemos,
  ping,
  type AskResponse,
} from "./api";
import fixture from "./test/fixtures/demos.sample.json";

const answer = fixture.answers[1] as AskResponse;

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function mockFetch(impl: (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>) {
  const fn = vi.fn(impl);
  vi.stubGlobal("fetch", fn);
  return fn;
}

/** A fetch that never settles until its signal aborts. */
function hangingFetch() {
  return mockFetch(
    (_input, init) =>
      new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () =>
          reject(new DOMException("The operation was aborted.", "AbortError")),
        );
      }),
  );
}

describe("askQuestion", () => {
  it("returns the answer on a 200 response", async () => {
    const fetch = mockFetch(async () => jsonResponse(answer));
    const result = await askQuestion(answer.question);
    expect(result).toEqual({ ok: true, answer });

    expect(fetch).toHaveBeenCalledTimes(1);
    const [url, init] = fetch.mock.calls[0];
    expect(String(url)).toMatch(/\/ask$/);
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual({ question: answer.question });
  });

  it.each(fixture.errors)("returns the error body for $error", async (body) => {
    mockFetch(async () => jsonResponse(body, 422));
    expect(await askQuestion("q")).toEqual({ ok: false, error: body });
  });

  it("maps a non-JSON error body to bad_response", async () => {
    mockFetch(async () => new Response("<html>502 Bad Gateway</html>", { status: 502 }));
    const result = await askQuestion("q");
    expect(result).toEqual({ ok: false, error: { error: BAD_RESPONSE, message: "" } });
    if (!result.ok) {
      expect(errorMessage(result.error.error, result.error.message)).toBe("Something went wrong.");
    }
  });

  it("maps a JSON error body of the wrong shape to bad_response", async () => {
    mockFetch(async () => jsonResponse({ detail: "nope" }, 500));
    expect(await askQuestion("q")).toEqual({ ok: false, error: { error: BAD_RESPONSE, message: "" } });
  });

  it("maps a network failure to network_error", async () => {
    mockFetch(async () => {
      throw new TypeError("Failed to fetch");
    });
    const result = await askQuestion("q");
    expect(result).toEqual({ ok: false, error: { error: NETWORK_ERROR, message: "" } });
    if (!result.ok) {
      expect(errorMessage(result.error.error, result.error.message)).toBe(
        "Couldn't reach the server. The demo questions still work.",
      );
    }
  });

  it("times out after 60 seconds", async () => {
    vi.useFakeTimers();
    const fetch = hangingFetch();
    const pending = askQuestion("q");

    await vi.advanceTimersByTimeAsync(ASK_TIMEOUT_MS - 1);
    expect(fetch.mock.calls[0][1]?.signal?.aborted).toBe(false);
    await vi.advanceTimersByTimeAsync(1);

    const result = await pending;
    expect(result).toEqual({ ok: false, error: { error: TIMEOUT, message: "" } });
    if (!result.ok) {
      expect(errorMessage(result.error.error, result.error.message)).toBe(
        "Couldn't reach the server. The demo questions still work.",
      );
    }
  });

  it("rejects when the caller aborts", async () => {
    hangingFetch();
    const controller = new AbortController();
    const pending = askQuestion("q", controller.signal);
    controller.abort();
    await expect(pending).rejects.toThrow(/abort/i);
  });
});

describe("errorMessage", () => {
  it.each([
    ["invalid_question", "Questions need to be 1–300 characters."],
    ["invalid_request", "Questions need to be 1–300 characters."],
    ["unsafe_sql", "The generated query didn't pass the safety check. Try rephrasing."],
    ["query_failed", "The generated query failed to run. Try rephrasing."],
    ["rate_limited", "You've asked a lot of questions. Wait a minute, or try a demo question."],
    ["daily_cap_reached", "Today's question limit is used up. The demo questions still work."],
    ["llm_unavailable", "The language model is unavailable right now. The demo questions still work."],
    ["data_unavailable", "The data is unavailable right now."],
    [NETWORK_ERROR, "Couldn't reach the server. The demo questions still work."],
    [TIMEOUT, "Couldn't reach the server. The demo questions still work."],
    ["internal_server_error", "Something went wrong."],
    [BAD_RESPONSE, "Something went wrong."],
  ])("maps %s", (code, expected) => {
    expect(errorMessage(code, "raw server text")).toBe(expected);
  });

  it("shows the model's reason for cannot_answer", () => {
    expect(errorMessage("cannot_answer", "There is no weather data.")).toBe(
      "This data can't answer that: There is no weather data.",
    );
  });
});

describe("loadDemos", () => {
  it("returns the demo answers", async () => {
    const fetch = mockFetch(async () => jsonResponse(fixture.answers));
    expect(await loadDemos()).toEqual(fixture.answers);
    expect(String(fetch.mock.calls[0][0])).toBe("/demos.json");
  });

  it("throws when the file is missing", async () => {
    mockFetch(async () => new Response("not found", { status: 404 }));
    await expect(loadDemos()).rejects.toThrow();
  });

  it("throws when the file is not an array", async () => {
    mockFetch(async () => jsonResponse({ answers: [] }));
    await expect(loadDemos()).rejects.toThrow();
  });
});

describe("ping", () => {
  it("calls /health", async () => {
    const fetch = mockFetch(async () => jsonResponse({ status: "ok" }));
    await ping();
    expect(String(fetch.mock.calls[0][0])).toMatch(/\/health$/);
  });

  it("ignores errors", async () => {
    mockFetch(async () => {
      throw new TypeError("Failed to fetch");
    });
    await expect(ping()).resolves.toBeUndefined();
  });
});
