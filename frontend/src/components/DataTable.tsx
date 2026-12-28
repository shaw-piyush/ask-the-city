import type { Cell } from "../api";
import { formatNumber } from "../format";
import { columnLabel } from "./chartData";

interface Props {
  columns: string[];
  rows: Cell[][];
}

function display(c: Cell): string {
  if (c === null) return "—";
  if (typeof c === "number") return formatNumber(c);
  return String(c);
}

/** True when the column's first non-null value is a number. */
function isNumeric(rows: Cell[][], column: number): boolean {
  return typeof rows.find((r) => r[column] !== null)?.[column] === "number";
}

/** Plain table for up to 500 rows; numbers right-aligned, header sticks while scrolling. */
export default function DataTable({ columns, rows }: Props) {
  return (
    <div className="table-scroll" tabIndex={0} role="region" aria-label="Result table">
      <table className="data-table">
        <thead>
          <tr>
            {columns.map((c, i) => (
              <th key={i} scope="col" className={isNumeric(rows, i) ? "num" : undefined}>
                {columnLabel(c)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {r.map((c, j) => (
                <td key={j} className={typeof c === "number" ? "num" : undefined}>
                  {display(c)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
