import { screen } from "@testing-library/dom";

import "./help-overlay.ts";
import { store } from "../client/store.ts";
import { mount, resetDocument, showScan, stubDialog } from "../test/elements.ts";

// A shortcut added to SHORTCUTS without a picture in PICTURES.
vi.mock("../lib/views.ts", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/views.ts")>();
  return { ...actual, SHORTCUTS: [...actual.SHORTCUTS, ["Ctrl+K", "open the palette"]] };
});

beforeEach(() => {
  resetDocument();
  stubDialog();
  showScan("table");
});

describe("help-overlay without a picture", () => {
  it("shows a shortcut with no picture in its own words, with a bullet for the action", () => {
    mount("help-overlay");
    store.set({ helpOpen: true });
    expect(screen.getByLabelText("Ctrl+K")).toHaveTextContent("Ctrl+K");
    expect(screen.getByRole("img", { name: "open the palette" })).toHaveTextContent("•");
  });
});
