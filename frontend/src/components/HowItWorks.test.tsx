import { render, screen } from "@testing-library/react";
import HowItWorks from "./HowItWorks";

it("lists the steps in order", () => {
  render(<HowItWorks />);
  expect(screen.getByRole("heading", { name: "How it works" })).toBeTruthy();
  const steps = screen.getAllByRole("listitem").map((s) => s.textContent);
  expect(steps[0]).toBe("Your question");
  expect(steps.at(-1)).toBe("Chart");
});
