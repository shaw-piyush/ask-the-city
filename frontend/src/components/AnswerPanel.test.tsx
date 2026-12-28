import { render, screen } from "@testing-library/react";
import type { AskResponse, ErrorBody } from "../api";
import fixture from "../test/fixtures/demos.sample.json";
import AnswerPanel, { metaLine } from "./AnswerPanel";

const answer = fixture.answers[0] as AskResponse; // line, 6 rows, 1455 + 15 ms

describe("AnswerPanel", () => {
  it("shows the title, chart, explanation, collapsed SQL and meta line", () => {
    const { container } = render(<AnswerPanel answer={answer} precomputed />);
    expect(screen.getByRole("heading", { level: 2, name: answer.chart.title })).toBeTruthy();
    expect(container.querySelector(".chart-view")).not.toBeNull();
    expect(screen.getByText(answer.explanation)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Show SQL" })).toBeTruthy();
    expect(screen.queryByText(answer.sql)).toBeNull();
    expect(screen.getByText("6 rows · answered in 1.5 s · precomputed")).toBeTruthy();
  });

  it("meta line for a cached answer", () => {
    render(<AnswerPanel answer={{ ...answer, cached: true }} />);
    expect(screen.getByText("6 rows · answered in 1.5 s · cached")).toBeTruthy();
  });

  it("meta line for a live answer", () => {
    render(<AnswerPanel answer={answer} />);
    expect(screen.getByText("6 rows · answered in 1.5 s")).toBeTruthy();
  });

  it("meta line uses the singular and thousands separators", () => {
    expect(metaLine({ ...answer, row_count: 1 }, false)).toBe("1 row · answered in 1.5 s");
    expect(
      metaLine({ ...answer, row_count: 1500, timing_ms: { llm: 12000, query: 345 } }, false),
    ).toBe("1,500 rows · answered in 12.3 s");
  });

  it.each(fixture.errors as ErrorBody[])("error variant for $error", (body) => {
    const { container } = render(<AnswerPanel error={body} />);
    expect(container.querySelector(".answer-error")).not.toBeNull();
    expect(screen.queryByRole("heading")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("error variant shows the mapped message, not raw server text", () => {
    render(<AnswerPanel error={{ error: "rate_limited", message: "Too many requests." }} />);
    expect(
      screen.getByText("You've asked a lot of questions. Wait a minute, or try a demo question."),
    ).toBeTruthy();
    expect(screen.queryByText(/Too many requests/)).toBeNull();
  });

  it("error variant includes the cannot_answer reason", () => {
    render(<AnswerPanel error={{ error: "cannot_answer", message: "No weather data." }} />);
    expect(screen.getByText("This data can't answer that: No weather data.")).toBeTruthy();
  });
});
