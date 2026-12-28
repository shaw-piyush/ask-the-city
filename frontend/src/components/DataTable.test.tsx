import { render, screen, within } from "@testing-library/react";
import DataTable from "./DataTable";

describe("DataTable", () => {
  it("formats numbers, right-aligns them and shows nulls as a dash", () => {
    render(
      <DataTable
        columns={["request_type", "median_days", "open"]}
        rows={[
          ["Christmas Tree Removal", 139.885, null],
          ["Pothole Issue", 215992, true],
        ]}
      />,
    );
    const rows = within(screen.getByRole("table")).getAllByRole("row");
    const cells = within(rows[1]).getAllByRole("cell");
    expect(cells.map((c) => c.textContent)).toEqual(["Christmas Tree Removal", "139.89", "—"]);
    expect(cells[1].className).toBe("num");
    expect(cells[0].className).toBe("");
    expect(
      within(rows[2])
        .getAllByRole("cell")
        .map((c) => c.textContent),
    ).toEqual(["Pothole Issue", "215,992", "true"]);
  });

  it("shows column names as words, right-aligned over numbers", () => {
    render(
      <DataTable
        columns={["request_type", "last_30"]}
        rows={[
          ["Pothole Issue", null],
          ["Graffiti", 4],
        ]}
      />,
    );
    const headers = screen.getAllByRole("columnheader");
    expect(headers.map((h) => h.textContent)).toEqual(["Request type", "Last 30"]);
    expect(headers.map((h) => h.className)).toEqual(["", "num"]);
  });

  it("renders 500 rows", () => {
    const rows = Array.from({ length: 500 }, (_, i) => [`t${i}`, i]);
    render(<DataTable columns={["t", "n"]} rows={rows} />);
    expect(screen.getAllByRole("row")).toHaveLength(501);
  });
});
