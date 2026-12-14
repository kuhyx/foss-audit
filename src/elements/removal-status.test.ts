import type { RemovalJob } from "../lib/schema.ts";

import "./removal-status.ts";
import { resetStore, store } from "../client/store.ts";
import { CHROME } from "../test/fixtures.ts";
import { click, find, mount, paintedWords, showTable } from "../test/table-setup.ts";

const RUNNING: RemovalJob = {
  current: "pacman:a",
  done: 1,
  finishedAt: null,
  results: [{ command: "sudo pacman -Rns --noconfirm a", id: "pacman:a", ok: true, output: "" }],
  running: true,
  startedAt: "2026-12-14T18:00:00Z",
  total: 4,
};

const DONE: RemovalJob = {
  ...RUNNING,
  current: null,
  done: 2,
  finishedAt: "2026-12-14T18:01:00Z",
  results: [
    ...RUNNING.results,
    { command: "rm -rf ~/x", id: "nuget-cache:x", ok: false, output: "rm: permission denied\n" },
  ],
  running: false,
};

beforeEach(() => {
  resetStore();
  localStorage.clear();
  showTable([CHROME]);
});

afterEach(() => {
  document.body.replaceChildren();
});

describe("removal-status", () => {
  it("is empty without a run, and off the table view", () => {
    const status = mount("removal-status");
    expect(status.childElementCount).toBe(0);
    store.set({ removal: { job: RUNNING, kind: "job" } });
    expect(status.childElementCount).toBe(1);
    showTable([CHROME], { view: "wins" });
    expect(status.childElementCount).toBe(0);
  });

  it("shows a running job's count, bar and current item, with no words", () => {
    const status = mount("removal-status");
    store.set({ removal: { job: RUNNING, kind: "job" } });
    expect(find(status, ".removal-count").textContent).toBe("🗑 1/4");
    expect(find(status, ".removal-count").getAttribute("aria-label")).toBe("1 of 4 items done");
    expect(find(status, "[role=progressbar]").getAttribute("aria-valuenow")).toBe("1");
    expect(find(status, ".scan-bar > span").style.width).toBe("25%");
    expect(find(status, ".removal-current").textContent).toBe("pacman:a");
    expect(status.querySelector("button")).toBeNull();
    expect(paintedWords(status).filter((word) => !["pacman"].includes(word))).toEqual([]);
  });

  it("sums up a finished job, lists each failure, and dismisses", () => {
    const status = mount("removal-status");
    store.set({ removal: { job: DONE, kind: "job" } });
    expect(find(status, ".removal-ok").textContent).toBe("✓ 1");
    expect(find(status, ".removal-failed").textContent).toBe("✕ 1");
    const failures = status.querySelectorAll(":scope .removal-failures li");
    expect(failures).toHaveLength(1);
    expect([...(failures[0]?.querySelectorAll("code") ?? [])].map((code) => code.textContent)).toEqual([
      "nuget-cache:x",
      "rm -rf ~/x",
      "rm: permission denied",
    ]);
    const dismiss = find(status, "button");
    expect(dismiss.getAttribute("title")).toBe("Dismiss");
    click(dismiss);
    expect(store.getState().removal).toBeNull();
    expect(status.childElementCount).toBe(0);
  });

  it("has no failure list when everything went", () => {
    const status = mount("removal-status");
    store.set({ removal: { job: { ...DONE, results: RUNNING.results }, kind: "job" } });
    expect(status.querySelector(".removal-failures")).toBeNull();
  });

  it("shows why a run could not start", () => {
    const status = mount("removal-status");
    store.set({ removal: { kind: "error", message: "HTTP 409 from /api/uninstall: a removal is still running" } });
    expect(find(status, "code").textContent).toContain("still running");
    click(find(status, "button"));
    expect(store.getState().removal).toBeNull();
  });
});
