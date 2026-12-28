import type { AskResponse } from "./api";
import { findDemo, normalize } from "./demos";
import fixture from "./test/fixtures/demos.sample.json";

const demos = fixture.answers as AskResponse[];
const monthly = demos[0];

describe("normalize", () => {
  it("lowercases, collapses whitespace and drops a trailing question mark", () => {
    expect(normalize("  How MANY   requests\tper month?  ")).toBe("how many requests per month");
  });
});

describe("curly quotes", () => {
  it("become straight ones", () => {
    expect(normalize("What’s ‘open’ and “closed”?")).toBe("what's 'open' and \"closed\"");
  });

  it("don't stop a demo from matching", () => {
    const demo = { ...monthly, question: "What's the median days-to-close by request type?" };
    expect(findDemo([demo], "What’s the median days-to-close by request type?")).toBe(demo);
  });
});

describe("findDemo", () => {
  it("matches the exact question", () => {
    expect(findDemo(demos, monthly.question)).toBe(monthly);
  });

  it("ignores case", () => {
    expect(findDemo(demos, monthly.question.toUpperCase())).toBe(monthly);
  });

  it("ignores extra spaces", () => {
    const spaced = `   ${monthly.question.split(" ").join("    ")}  `;
    expect(findDemo(demos, spaced)).toBe(monthly);
  });

  it("ignores a missing or doubled trailing question mark", () => {
    expect(findDemo(demos, monthly.question.replace(/\?$/, ""))).toBe(monthly);
    expect(findDemo(demos, `${monthly.question}?`)).toBe(monthly);
  });

  it("does not match a near miss", () => {
    expect(findDemo(demos, monthly.question.replace("each month", "each week"))).toBeUndefined();
    expect(findDemo(demos, monthly.question.replace("311 ", ""))).toBeUndefined();
  });

  it("does not match an empty question", () => {
    expect(findDemo(demos, "  ? ")).toBeUndefined();
  });
});
