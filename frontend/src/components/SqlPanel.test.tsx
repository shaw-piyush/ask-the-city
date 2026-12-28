import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import SqlPanel from "./SqlPanel";

const SQL = "SELECT count(*) AS requests FROM requests_311";

function mockClipboard(writeText: (s: string) => Promise<void>) {
  const fn = vi.fn(writeText);
  Object.defineProperty(navigator, "clipboard", { value: { writeText: fn }, configurable: true });
  return fn;
}

describe("SqlPanel", () => {
  it("starts collapsed, then expands and collapses", async () => {
    const user = userEvent.setup();
    render(<SqlPanel sql={SQL} />);
    const toggle = screen.getByRole("button", { name: "Show SQL" });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByText(SQL)).toBeNull();

    await user.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    expect(toggle.textContent).toBe("Hide SQL");
    expect(screen.getByText(SQL).tagName).toBe("CODE");

    await user.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByText(SQL)).toBeNull();
  });

  it("copies the SQL and shows Copied, then resets", async () => {
    const user = userEvent.setup();
    render(<SqlPanel sql={SQL} />);
    await user.click(screen.getByRole("button", { name: "Show SQL" }));
    // userEvent installs its own clipboard on setup, so mock after it.
    const writeText = mockClipboard(async () => {});
    vi.useFakeTimers();
    await act(async () => {
      screen.getByRole("button", { name: "Copy" }).click();
    });
    expect(writeText).toHaveBeenCalledWith(SQL);
    expect(screen.getByRole("button", { name: "Copied" })).toBeTruthy();
    act(() => {
      vi.advanceTimersByTime(2000);
    });
    expect(screen.getByRole("button", { name: "Copy" })).toBeTruthy();
  });

  it("says so when the clipboard refuses", async () => {
    const user = userEvent.setup();
    render(<SqlPanel sql={SQL} />);
    await user.click(screen.getByRole("button", { name: "Show SQL" }));
    mockClipboard(async () => {
      throw new Error("denied");
    });
    await act(async () => {
      screen.getByRole("button", { name: "Copy" }).click();
    });
    expect(screen.getByRole("button", { name: "Copy failed" })).toBeTruthy();
  });
});
