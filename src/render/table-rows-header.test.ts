import { GLYPH } from "./glyph.ts";
import { buildHeader, buildHeaderCheckbox } from "./table-rows.ts";

// A column added to COLUMNS without an entry in HEADER_GLYPHS.
vi.mock("../lib/columns.ts", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/columns.ts")>();
  return {
    ...actual,
    COLUMNS: [...actual.COLUMNS, { header: "Extra", id: "extra", sortKey: () => "", text: () => "" }],
  };
});

describe("buildHeader", () => {
  it("gives a column with no header glyph the name glyph", () => {
    const header = buildHeader(buildHeaderCheckbox());
    const extra = header.querySelector<HTMLElement>('[data-column="extra"]');
    expect(extra?.getAttribute("aria-label")).toBe("Extra");
    expect(extra?.querySelector(".icon")?.textContent).toBe(GLYPH.name);
  });

  it("names every real column's glyph on hover in one word (textgate allows only that), none for a tipless one", () => {
    const header = buildHeader(buildHeaderCheckbox());
    const buttons = [...header.querySelectorAll<HTMLElement>(".th-button")];
    const real = buttons.filter((button) => button.dataset.column !== "extra");
    expect(real.length).toBeGreaterThan(0);
    for (const button of real) expect(button.title).toMatch(/^[A-Za-z-]{1,20}$/u);
    expect(header.querySelector('[data-column="extra"]')?.hasAttribute("title")).toBe(false);
  });
});
