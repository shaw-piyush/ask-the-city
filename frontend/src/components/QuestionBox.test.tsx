import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import QuestionBox, { MAX_QUESTION_LENGTH } from "./QuestionBox";

function Harness({ onSubmit, pending = false }: { onSubmit: (q: string) => void; pending?: boolean }) {
  const [value, setValue] = useState("");
  return <QuestionBox value={value} pending={pending} onChange={setValue} onSubmit={onSubmit} />;
}

const input = () => screen.getByRole<HTMLInputElement>("textbox", { name: "Your question" });
const ask = () => screen.getByRole<HTMLButtonElement>("button", { name: "Ask" });

describe("QuestionBox", () => {
  it("counts characters and stops at the limit", async () => {
    const user = userEvent.setup();
    render(<Harness onSubmit={() => {}} />);
    expect(screen.getByText("0/300")).toBeTruthy();
    await user.click(input());
    await user.paste("x".repeat(MAX_QUESTION_LENGTH + 20));
    expect(input().value).toHaveLength(MAX_QUESTION_LENGTH);
    expect(screen.getByText("300/300")).toBeTruthy();
  });

  it("submits the trimmed question on Enter", async () => {
    const onSubmit = vi.fn();
    const user = userEvent.setup();
    render(<Harness onSubmit={onSubmit} />);
    await user.type(input(), "  How many potholes? {Enter}");
    expect(onSubmit.mock.calls).toEqual([["How many potholes?"]]);
  });

  it("doesn't submit an empty or blank question", async () => {
    const onSubmit = vi.fn();
    const user = userEvent.setup();
    render(<Harness onSubmit={onSubmit} />);
    expect(ask().disabled).toBe(true);
    await user.type(input(), "   {Enter}");
    expect(ask().disabled).toBe(true);
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("doesn't submit while a question is pending", async () => {
    const onSubmit = vi.fn();
    const user = userEvent.setup();
    render(<Harness onSubmit={onSubmit} pending />);
    await user.type(input(), "How many potholes?{Enter}");
    expect(ask().disabled).toBe(true);
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("keeps focus on the input after a click on Ask", async () => {
    const user = userEvent.setup();
    render(<Harness onSubmit={() => {}} />);
    await user.type(input(), "How many potholes?");
    await user.click(ask());
    expect(document.activeElement).toBe(input());
  });
});
