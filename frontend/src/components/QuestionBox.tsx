import { useRef, type FormEvent } from "react";

export const MAX_QUESTION_LENGTH = 300;

interface Props {
  value: string;
  pending: boolean;
  onChange: (value: string) => void;
  onSubmit: (question: string) => void;
}

export default function QuestionBox({ value, pending, onChange, onSubmit }: Props) {
  const input = useRef<HTMLInputElement>(null);
  const question = value.trim();
  const blocked = pending || question === "";

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (blocked) return;
    // The Ask button is about to be disabled, which would drop focus if it was clicked.
    input.current?.focus();
    onSubmit(question);
  }

  return (
    <form className="question-box" onSubmit={handleSubmit}>
      <input
        ref={input}
        type="text"
        aria-label="Your question"
        aria-describedby="question-count"
        placeholder="Ask about Buffalo 311 requests"
        autoComplete="off"
        enterKeyHint="go"
        maxLength={MAX_QUESTION_LENGTH}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
      <button type="submit" className="ask-button" disabled={blocked}>
        Ask
      </button>
      <span id="question-count" className="question-count">
        {value.length}/{MAX_QUESTION_LENGTH}
      </span>
    </form>
  );
}
