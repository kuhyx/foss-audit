import { screen } from "@testing-library/dom";
import userEvent from "@testing-library/user-event";

import type { Item } from "../lib/schema.ts";

import "./detail-panel.ts";
import { store } from "../client/store.ts";
import { mount, resetDocument, showScan } from "../test/elements.ts";
import { CHROME, DEAD_LAUNCHER, FIRMWARE, makeAlternative, makeScan, MYSTERY, OWN_SCRIPT, STEAM_GAME, UNRAR } from "../test/fixtures.ts";
import { postedIds, stubRemove } from "../test/remove-stub.ts";

const VIA = { ...CHROME, id: "aur:via", removeVia: "~/src/sufler via torch" };

// Mounts the panel in the table view with `item` open.
function open(item: Item, extra: readonly Item[] = []): HTMLElement {
  showScan("table", makeScan({ items: [item, ...extra] }), item.id);
  return mount("detail-panel");
}

function dialog(): HTMLDialogElement | null {
  return document.querySelector("dialog.panel");
}

beforeEach(() => {
  resetDocument();
  stubRemove([CHROME, UNRAR, STEAM_GAME, OWN_SCRIPT, MYSTERY, DEAD_LAUNCHER, VIA]);
});

describe("detail-panel", () => {
  it("is an open, non-modal <dialog> with every field, the alternative and the remove command", async () => {
    open(CHROME);
    expect(dialog()).toHaveAttribute("open");
    expect(screen.getByRole("heading", { name: "google-chrome" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Non-free" })).toBeInTheDocument();
    expect(screen.getAllByText("custom:chrome")).toHaveLength(2);
    expect(screen.getByRole("link", { name: "https://www.google.com/chrome" })).toHaveAttribute("target", "_blank");
    expect(screen.getByText("aur:google-chrome")).toBeInTheDocument();
    expect(screen.getByLabelText("Nothing depends on it.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "FOSS alternative" })).toBeInTheDocument();
    expect(screen.getByText("Chromium")).toBeInTheDocument();
    expect(screen.getByLabelText("Already installed")).toBeInTheDocument();
    expect(screen.getByText("ungoogled-chromium-bin")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Fit: Drop-in" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Effort: XL · infeasible" })).toBeInTheDocument();
    expect(screen.getByText("Google Sync")).toBeInTheDocument();
    expect(await screen.findByText("sudo pacman -Rns google-chrome")).toBeInTheDocument();
    expect(document.querySelector(".panel copy-button")).not.toBeNull();
  });

  it("keeps the bars and puts the rank number beside them, never painting the reason", () => {
    open(CHROME, [UNRAR, STEAM_GAME, FIRMWARE]);
    expect(screen.getByRole("img", { name: "Fit: Drop-in" })).toBeInTheDocument();
    const numbers = screen.getAllByRole("img", { name: "rank 2 of 4" });
    expect(numbers.map((number) => number.textContent)).toEqual(["2", "2"]);
    expect(numbers[0]).toHaveAttribute("aria-description", "a browser engine is a huge build");
    expect(dialog()?.textContent).not.toContain("huge build");
  });

  it("shows the warning glyph beside the bars of an unranked item", () => {
    open({ ...UNRAR, effortRank: null, fitRank: null, unranked: true });
    expect(screen.getByRole("img", { name: "Fit: Good" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Fit: not ranked yet" })).toHaveTextContent("⚠");
    expect(screen.getByRole("img", { name: "Effort: not ranked yet" })).toHaveTextContent("⚠");
  });

  it("shows the warning glyph alone when an unranked item has no alternative", () => {
    open(MYSTERY);
    expect(screen.getByRole("heading", { name: "FOSS alternative" })).toBeInTheDocument();
    expect(screen.getByLabelText("No named alternative in the curated list.")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Fit: not ranked yet" })).toHaveTextContent("⚠");
  });

  it("shows a dash for the rank of a to-replace item without rank fields", () => {
    open(DEAD_LAUNCHER);
    expect(screen.getByRole("heading", { name: "FOSS alternative" })).toBeInTheDocument();
    expect(screen.queryByRole("img", { name: /rank/u })).toBeNull();
  });

  it("does not take focus when it opens", () => {
    const row = document.createElement("button");
    document.body.append(row);
    row.focus();
    open(CHROME);
    expect(document.activeElement).toBe(row);
  });

  it("renders nothing without a selection, on the summary view, or for an unknown id", () => {
    showScan("table", makeScan({ items: [CHROME] }));
    const element = mount("detail-panel");
    expect(element).toBeEmptyDOMElement();
    showScan("summary", makeScan({ items: [CHROME] }), CHROME.id);
    expect(element).toBeEmptyDOMElement();
    showScan("table", makeScan({ items: [CHROME] }), "aur:gone");
    expect(element).toBeEmptyDOMElement();
    showScan("wins", makeScan({ items: [CHROME] }), CHROME.id);
    expect(dialog()).not.toBeNull();
  });

  it("closes when the selection is cleared", () => {
    const element = open(CHROME);
    store.set({ url: { ...store.getState().url, selected: null } });
    expect(element).toBeEmptyDOMElement();
  });

  it("fetches the remove command of its one item only, with a placeholder meanwhile", async () => {
    const mock = stubRemove([CHROME]);
    open(CHROME);
    expect(screen.getByTestId("remove-loading")).toBeInTheDocument();
    await screen.findByText("sudo pacman -Rns google-chrome");
    expect(screen.queryByTestId("remove-loading")).toBeNull();
    expect(postedIds(mock)).toEqual([[CHROME.id]]);
  });

  it("keeps the same dialog and does not refetch on an unrelated update", async () => {
    const mock = stubRemove([CHROME]);
    open(CHROME);
    await screen.findByText("sudo pacman -Rns google-chrome");
    const before = dialog();
    store.set({ helpOpen: true });
    expect(dialog()).toBe(before);
    expect(mock).toHaveBeenCalledOnce();
  });

  it("shows an error line when the remove command cannot be loaded", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockRejectedValue(new Error("backend down")));
    open(CHROME);
    expect(await screen.findByRole('alert')).toHaveAttribute('aria-label', 'Could not load the remove command: backend down');
    expect(screen.queryByRole("button", { name: "Copy" })).toBeNull();
  });

  it("says there is no command when the backend no longer knows the item", async () => {
    stubRemove([]);
    open(CHROME);
    expect(await screen.findByLabelText("No remove command")).toBeInTheDocument();
  });

  it("fetches again for the next item and shows loading, not the old command", async () => {
    open(CHROME, [UNRAR]);
    await screen.findByText("sudo pacman -Rns google-chrome");
    store.set({ url: { ...store.getState().url, selected: UNRAR.id } });
    expect(screen.queryByText("sudo pacman -Rns google-chrome")).toBeNull();
    expect(await screen.findByText("sudo pacman -Rns unrar")).toBeInTheDocument();
  });

  it("copies a Claude prompt for a non-FOSS item", async () => {
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
    open(CHROME);
    await user.click(screen.getByRole("button", { name: /^Copy Claude prompt/u }));
    await screen.findByLabelText('Copied');
    const prompt = String(writeText.mock.calls[0]?.[0]);
    expect(prompt).toMatch(/^Replace google-chrome with a FOSS alternative\n/u);
    expect(prompt).toContain("`sudo pacman -Rns google-chrome` (do not run it)");
  });

  it("offers no Claude prompt for FOSS items", () => {
    open(OWN_SCRIPT);
    expect(screen.queryByRole("button", { name: /^Copy Claude prompt/u })).toBeNull();
  });

  it("warns when other packages still need it", () => {
    open(UNRAR);
    expect(screen.getByRole("img", { name: /by 1 package:/u })).toBeInTheDocument();
    expect(screen.getByText("file-roller")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "dependency" })).toBeInTheDocument();
  });

  it("pluralises the dependant count", () => {
    open({ ...UNRAR, requiredBy: ["a", "b"] });
    expect(screen.getByRole("img", { name: /by 2 packages:/u })).toBeInTheDocument();
  });

  it("lists the projects that use a cached package", () => {
    open({ ...UNRAR, id: "pub-cache:unrar", requiredBy: ["~/src/todo"], source: "pub-cache" });
    expect(screen.getByRole("heading", { name: "Used by" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /by 1 project:/u })).toBeInTheDocument();
  });

  it("says a cached package no project names may be transitive", () => {
    open({ ...UNRAR, id: "maven-cache:unrar", requiredBy: [], source: "maven-cache" });
    expect(screen.getByRole("img", { name: /No ~\/src lockfile or build file names it/u })).toBeInTheDocument();
  });

  it("says dependants are untracked outside pacman/AUR", () => {
    open(STEAM_GAME);
    expect(screen.getByRole("img", { name: /Not tracked: .* not steam\./u })).toBeInTheDocument();
  });

  it("handles absent values: no alternative, url, version, licence or command", async () => {
    open({ ...OWN_SCRIPT, license: "", orphan: true, version: null });
    expect(screen.queryByRole("heading", { name: "FOSS alternative" })).toBeNull();
    expect(screen.getAllByText("—").length).toBeGreaterThanOrEqual(3);
    expect(screen.getByRole("img", { name: /yes: nothing requires it/u })).toBeInTheDocument();
    expect(await screen.findByLabelText("No remove command")).toBeInTheDocument();
  });

  it("explains the remove command's shape under it when removeVia is set", async () => {
    open(VIA, [CHROME]);
    expect(await screen.findByTestId("remove-via")).toHaveTextContent("~/src/sufler via torch");
    store.set({ url: { ...store.getState().url, selected: CHROME.id } });
    await screen.findByText("sudo pacman -Rns google-chrome");
    expect(screen.queryByTestId("remove-via")).toBeNull();
  });

  it("flags own code, untracked files and dead launchers", () => {
    open(OWN_SCRIPT, [MYSTERY, DEAD_LAUNCHER]);
    expect(screen.getByRole("img", { name: "yes: kuhy's own" })).toBeInTheDocument();
    store.set({ url: { ...store.getState().url, selected: MYSTERY.id } });
    expect(screen.getByRole("img", { name: /yes: in ~\/\.local\/bin/u })).toBeInTheDocument();
    store.set({ url: { ...store.getState().url, selected: DEAD_LAUNCHER.id } });
    expect(screen.getByRole("img", { name: /yes: the \.desktop file's Exec target no longer exists/u })).toBeInTheDocument();
  });

  it("shows the drop-safety percentage with its evidence, or a dash without one", () => {
    open({ ...UNRAR, dropReason: "named in ~/.zshrc", dropSafety: 30 }, [CHROME]);
    expect(screen.getByRole("img", { name: "30% safe to drop" })).toHaveTextContent("30%");
    expect(screen.getByText("named in ~/.zshrc")).toBeInTheDocument();
    store.set({ url: { ...store.getState().url, selected: CHROME.id } });
    expect(screen.queryByRole("img", { name: /safe to drop/u })).toBeNull();
  });

  it("shows the percentage alone when the evidence is empty", () => {
    open({ ...UNRAR, dropSafety: 90 });
    expect(screen.getByRole("img", { name: "90% safe to drop" }).parentElement?.tagName).toBe("DD");
  });

  it("explains an alternative with no names and nothing installed", () => {
    open({ ...CHROME, alternative: makeAlternative({ names: [] }) });
    expect(screen.getByLabelText("No named alternative in the curated list.")).toBeInTheDocument();
    expect(screen.queryByLabelText("Already installed")).toBeNull();
  });

  it("closes from its button: clears sel in the store and the URL", async () => {
    const user = userEvent.setup();
    const element = open(CHROME);
    await user.click(screen.getByRole("button", { name: "Close details (Esc)" }));
    expect(store.getState().url.selected).toBeNull();
    expect(globalThis.location.search).not.toContain("sel=");
    expect(element).toBeEmptyDOMElement();
  });

  it("turns the dialog's own cancel (Esc) into the close action", () => {
    open(CHROME);
    const cancel = new Event("cancel", { cancelable: true });
    dialog()?.dispatchEvent(cancel);
    expect(cancel.defaultPrevented).toBe(true);
    expect(store.getState().url.selected).toBeNull();
  });
});
