import { showRow, showSort } from "./table-rows.ts";

describe("showSort", () => {
  it("marks a header button that has no sort-mark span without failing", () => {
    const header = document.createElement("div");
    header.innerHTML = '<div class="th"><button class="th-button" data-column="name"></button></div>';
    showSort(header, { desc: true, id: "name" });
    expect(header.querySelector(".th")?.getAttribute("aria-sort")).toBe("descending");
  });
});

describe("showRow", () => {
  it("sets selection and the tab stop on a row that has no checkbox", () => {
    const row = document.createElement("div");
    showRow(row, { isActive: true, isChecked: true, isSelected: true });
    expect(row.getAttribute("aria-selected")).toBe("true");
    expect(row.tabIndex).toBe(0);
  });
});
