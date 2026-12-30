import type { AskResponse } from "../api";

interface Props {
  demos: AskResponse[];
  selected: AskResponse | null;
  disabled: boolean;
  onSelect: (demo: AskResponse) => void;
}

export const PICKER_PLACEHOLDER = "Try an example question…";

// Chips on wider screens, a native dropdown on phones. CSS shows one of the two,
// so the phone gets the platform's own picker instead of a sideways-scrolling row.
export default function DemoChips({ demos, selected, disabled, onSelect }: Props) {
  const selectedIndex = selected ? demos.indexOf(selected) : -1;
  return (
    <>
      <div className="demo-chips" role="group" aria-label="Demo questions">
        <span className="demo-chips-label">Try:</span>
        {demos.map((d) => (
          <button
            key={d.question}
            type="button"
            className={d === selected ? "chip chip-selected" : "chip"}
            aria-pressed={d === selected}
            disabled={disabled}
            onClick={() => onSelect(d)}
          >
            {d.question}
          </button>
        ))}
      </div>
      <div className="demo-picker">
        <select
          aria-label="Demo questions"
          value={selectedIndex >= 0 ? String(selectedIndex) : ""}
          disabled={disabled}
          onChange={(e) => {
            const demo = demos[Number(e.target.value)];
            if (e.target.value !== "" && demo) onSelect(demo);
          }}
        >
          <option value="" disabled>
            {PICKER_PLACEHOLDER}
          </option>
          {demos.map((d, i) => (
            <option key={d.question} value={String(i)}>
              {d.question}
            </option>
          ))}
        </select>
      </div>
    </>
  );
}
