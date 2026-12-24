import { clearSelection, setFilter, setRowsChecked } from "../client/actions.ts";
import { resetStore, store } from "../client/store.ts";
import { resetRemoval } from "../client/uninstall.ts";
import { DEFAULT_FILTER } from "../lib/filter.ts";
import { buildRemoveScript } from "../lib/remove-script.ts";
import { buildSelectionPrompt } from "../lib/selection-prompt.ts";
import { CHROME, makeItem } from "../test/fixtures.ts";
import { postedIds, stubRemove } from "../test/remove-stub.ts";
import { respond } from "../test/route.ts";
import { click, find, mount, paintedWords, showTable } from "../test/table-setup.ts";
import { ARM_MS } from "./selection-bar.ts";

const BASH = makeItem();

function copy(bar: ParentNode, prefix: string): HTMLElement {
  const found = [...bar.querySelectorAll<HTMLElement>(":scope .selection-bar button")].find((button) => button.getAttribute("aria-label")?.startsWith(prefix) === true);
  if (found === undefined) throw new Error(`no ${prefix} button`);
  return found;
}

beforeEach(() => {
  resetStore();
  showTable([CHROME, BASH]);
});

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

describe("selection-bar", () => {
  it("is empty with nothing selected, and off the table view", () => {
    const bar = mount("selection-bar");
    expect(bar.childElementCount).toBe(0);
    setRowsChecked([CHROME.id], true);
    expect(bar.querySelector(".selection-bar")).not.toBeNull();
    showTable([CHROME, BASH], { view: "wins" });
    expect(bar.childElementCount).toBe(0);
  });

  it("counts the selection and clears it", () => {
    const bar = mount("selection-bar");
    setRowsChecked([CHROME.id, BASH.id], true);
    expect(find(bar, ".selection-count").textContent).toBe('2');
    expect(find(bar, ".selection-bar > .icon-btn").getAttribute('aria-label')).toBe('Clear');
    expect(find(bar, ".selection-bar > .icon-btn").getAttribute("title")).toBe("Clear");
    expect(find(bar, "section").getAttribute("aria-label")).toBe("Selection");
    click(find(bar, ".selection-bar > .icon-btn"));
    expect(bar.childElementCount).toBe(0);
  });

  it("follows the count and keeps its elements while the selection changes", () => {
    const bar = mount("selection-bar");
    setRowsChecked([CHROME.id], true);
    const section = find(bar, "section");
    setRowsChecked([BASH.id], true);
    expect(find(bar, "section")).toBe(section);
    expect(copy(bar, "Copy Claude prompt").textContent).toBe("⧉ ✦");
    expect(copy(bar, "Copy remove commands").textContent).toBe("⧉ 🗑");
    expect(paintedWords(bar)).toEqual([]);
    clearSelection();
    expect(bar.childElementCount).toBe(0);
  });

  it("fetches nothing on selection, then exactly the selected ids when a copy button is used", async () => {
    const mock = stubRemove([CHROME, BASH]);
    const writeText = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
    const bar = mount("selection-bar");
    setRowsChecked([CHROME.id, BASH.id], true);
    expect(mock).not.toHaveBeenCalled();
    click(copy(bar, "Copy Claude prompt"));
    await vi.waitFor(() => {
      expect(copy(bar, "Copy Claude prompt").nextElementSibling?.getAttribute('aria-label')).toBe('Copied');
    });
    expect(writeText).toHaveBeenLastCalledWith(buildSelectionPrompt([CHROME, BASH]));
    click(copy(bar, "Copy remove commands"));
    await vi.waitFor(() => {
      expect(writeText).toHaveBeenCalledTimes(2);
    });
    expect(writeText).toHaveBeenLastCalledWith(buildRemoveScript([CHROME, BASH]));
    expect(postedIds(mock)).toEqual([[CHROME.id, BASH.id]]);
  });

  it("copies what is checked at click time, filtered out rows included", async () => {
    stubRemove([CHROME, BASH]);
    const writeText = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
    const bar = mount("selection-bar");
    setRowsChecked([CHROME.id], true);
    setFilter({ ...DEFAULT_FILTER, query: "bash" });
    expect(find(bar, ".selection-count").textContent).toBe("1");
    click(copy(bar, "Copy remove commands"));
    await vi.waitFor(() => {
      expect(writeText).toHaveBeenCalledWith(buildRemoveScript([CHROME]));
    });
  });

  it("says so, and copies nothing, when the remove commands cannot be loaded", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockRejectedValue(new Error("down")));
    const writeText = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
    const bar = mount("selection-bar");
    setRowsChecked([CHROME.id], true);
    click(copy(bar, "Copy remove commands"));
    await vi.waitFor(() => {
      expect(copy(bar, "Copy remove commands").nextElementSibling?.getAttribute('aria-label')).toBe('Could not load the remove commands');
    });
    expect(writeText).not.toHaveBeenCalled();
  });
});

describe("selection-bar run button", () => {
  function run(bar: ParentNode): HTMLButtonElement {
    return find<HTMLButtonElement>(bar, ".run-remove");
  }

  function stubUninstall(): ReturnType<typeof vi.fn<typeof fetch>> {
    const mock = vi.fn<typeof fetch>(async () =>
      respond({ job: { current: null, done: 0, finishedAt: null, results: [], running: true, startedAt: "s", total: 2 } }, 202),
    );
    vi.stubGlobal("fetch", mock);
    return mock;
  }

  afterEach(() => {
    resetRemoval();
    vi.useRealTimers();
  });

  it("needs a second click to run, then posts exactly the checked ids", async () => {
    const mock = stubUninstall();
    const bar = mount("selection-bar");
    setRowsChecked([CHROME.id, BASH.id], true);
    expect(run(bar).textContent).toBe("🗑 ▶");
    expect(run(bar).title).toBe("Remove");
    expect(run(bar).getAttribute("aria-label")).toBe("Remove 2 selected items now: runs their remove commands on this machine");
    click(run(bar));
    expect(mock).not.toHaveBeenCalled();
    expect(run(bar).textContent).toBe("✓ 🗑");
    expect(run(bar).title).toBe("Confirm");
    expect(run(bar).classList.contains("armed")).toBe(true);
    expect(paintedWords(bar)).toEqual([]);
    click(run(bar));
    await vi.waitFor(() => {
      expect(mock).toHaveBeenCalledOnce();
    });
    const [url, init] = mock.mock.calls[0] ?? [];
    expect(url).toBe("/api/uninstall");
    expect(JSON.parse(init?.body as string)).toEqual({ ids: [CHROME.id, BASH.id] });
    await vi.waitFor(() => {
      expect(run(bar).disabled).toBe(true);
    });
    expect(run(bar).classList.contains("armed")).toBe(false);
  });

  it("disarms after ARM_MS and when the selection changes", () => {
    vi.useFakeTimers();
    const mock = stubUninstall();
    const bar = mount("selection-bar");
    setRowsChecked([CHROME.id], true);
    click(run(bar));
    vi.advanceTimersByTime(ARM_MS);
    expect(run(bar).textContent).toBe("🗑 ▶");
    click(run(bar));
    setRowsChecked([BASH.id], true);
    expect(run(bar).textContent).toBe("🗑 ▶");
    expect(mock).not.toHaveBeenCalled();
  });

  it("is off while a run goes", () => {
    const bar = mount("selection-bar");
    setRowsChecked([CHROME.id], true);
    store.set({ removal: { job: { current: null, done: 0, finishedAt: null, results: [], running: true, startedAt: "s", total: 1 }, kind: "job" } });
    expect(run(bar).disabled).toBe(true);
    store.set({ removal: null });
    expect(run(bar).disabled).toBe(false);
  });
});
