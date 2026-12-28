import type { AskResponse } from "./api";

/** Lowercase, straighten curly quotes, collapse whitespace, trim, and drop trailing question marks. */
export function normalize(question: string): string {
  return question
    .toLowerCase()
    .replace(/[‘’]/g, "'")
    .replace(/[“”]/g, '"')
    .replace(/\s+/g, " ")
    .trim()
    .replace(/\s*\?+$/, "");
}

export function findDemo(demos: AskResponse[], question: string): AskResponse | undefined {
  const key = normalize(question);
  if (!key) return undefined;
  return demos.find((d) => normalize(d.question) === key);
}
