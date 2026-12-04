import { buildHeader, buildHeaderCheckbox } from "./table-rows.ts";
import { GLYPH } from "./glyph.ts";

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
});
