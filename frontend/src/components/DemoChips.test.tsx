import { render, screen } from "@testing-library/react";
import type { AskResponse } from "../api";
import fixture from "../test/fixtures/demos.sample.json";
import userEvent from "@testing-library/user-event";
import DemoChips, { PICKER_PLACEHOLDER } from "./DemoChips";
import QuestionBox from "./QuestionBox";

const demos = fixture.answers as AskResponse[];

describe("DemoChips", () => {
  it("shows one button per demo, marks the selected one and reports clicks", () => {
    const onSelect = vi.fn();
    render(<DemoChips demos={demos} selected={demos[1]} disabled={false} onSelect={onSelect} />);
    const chips = screen.getAllByRole("button");
    expect(chips.map((c) => c.textContent)).toEqual(demos.map((d) => d.question));
    expect(chips.map((c) => c.getAttribute("aria-pressed"))).toEqual(
      demos.map((_, i) => String(i === 1)),
    );
    chips[2].click();
    expect(onSelect.mock.calls).toEqual([[demos[2]]]);
  });

  it("puts the theme classes on the selected chip and the Ask button", () => {
    render(
      <>
        <QuestionBox value="How many?" pending={false} onChange={() => {}} onSubmit={() => {}} />
        <DemoChips demos={demos} selected={demos[1]} disabled={false} onSelect={() => {}} />
      </>,
    );
    expect(screen.getByRole("button", { name: "Ask" }).className).toBe("ask-button");
    const chips = demos.map((d) => screen.getByRole("button", { name: d.question }));
    expect(chips.map((c) => c.className)).toEqual(
      demos.map((_, i) => (i === 1 ? "chip chip-selected" : "chip")),
    );
  });

  it("disables every chip", () => {
    render(<DemoChips demos={demos} selected={null} disabled onSelect={() => {}} />);
    for (const c of screen.getAllByRole<HTMLButtonElement>("button")) expect(c.disabled).toBe(true);
  });
});

describe("DemoChips phone picker", () => {
  it("lists every demo after a placeholder and shows the selected one", () => {
    render(<DemoChips demos={demos} selected={demos[1]} disabled={false} onSelect={() => {}} />);
    const picker = screen.getByRole<HTMLSelectElement>("combobox", { name: "Demo questions" });
    const options = Array.from(picker.options).map((o) => o.textContent);
    expect(options).toEqual([PICKER_PLACEHOLDER, ...demos.map((d) => d.question)]);
    expect(picker.value).toBe("1");
  });

  it("shows the placeholder when no demo is selected", () => {
    render(<DemoChips demos={demos} selected={null} disabled={false} onSelect={() => {}} />);
    expect(screen.getByRole<HTMLSelectElement>("combobox").value).toBe("");
  });

  it("reports the chosen demo", async () => {
    const onSelect = vi.fn();
    render(<DemoChips demos={demos} selected={null} disabled={false} onSelect={onSelect} />);
    await userEvent.selectOptions(screen.getByRole("combobox"), demos[2].question);
    expect(onSelect.mock.calls).toEqual([[demos[2]]]);
  });

  it("is disabled while a question is pending", () => {
    render(<DemoChips demos={demos} selected={null} disabled onSelect={() => {}} />);
    expect(screen.getByRole<HTMLSelectElement>("combobox").disabled).toBe(true);
  });
});
