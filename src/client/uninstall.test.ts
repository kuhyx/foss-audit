import type { RemovalJob } from "../lib/schema.ts";

import { respond, route } from "../test/route.ts";
import { refresh } from "./scan.ts";
import { resetStore, store } from "./store.ts";
import { dismissRemoval, loadRemoval, resetRemoval, startRemoval } from "./uninstall.ts";

vi.mock("./scan.ts", () => ({ refresh: vi.fn() }));

const STARTED = "2026-12-14T18:00:00Z";

function job(patch: Partial<RemovalJob> = {}): RemovalJob {
  return { current: null, done: 0, finishedAt: null, results: [], running: true, startedAt: STARTED, total: 2, ...patch };
}

const DONE = job({
  done: 2,
  finishedAt: "2026-12-14T18:01:00Z",
  results: [
    { command: "sudo pacman -Rns --noconfirm a", id: "pacman:a", ok: true, output: "" },
    { command: "rm -rf ~/x", id: "nuget-cache:x", ok: false, output: "permission denied" },
  ],
  running: false,
});

function stub(replies: Parameters<typeof route>[1]): ReturnType<typeof vi.fn<typeof fetch>> {
  const mock = vi.fn<typeof fetch>();
  route(mock, replies);
  vi.stubGlobal("fetch", mock);
  return mock;
}

beforeEach(() => {
  vi.useFakeTimers();
  resetStore();
  localStorage.clear();
});

afterEach(() => {
  resetRemoval();
  vi.useRealTimers();
  vi.mocked(refresh).mockClear();
});

describe("uninstall", () => {
  it("posts only the ids, follows the run, then unchecks what went and reloads the scan", async () => {
    const mock = stub({ "/api/uninstall": [respond({ job: job() }, 202), respond({ job: job({ current: "pacman:a", done: 1 }) }), respond({ job: DONE })] });
    store.set({ selection: { anchor: null, ids: new Set(["pacman:a", "nuget-cache:x", "pipx:keep"]) } });
    await startRemoval(["pacman:a", "nuget-cache:x"]);
    const [, init] = mock.mock.calls[0] ?? [];
    expect(init?.method).toBe("POST");
    expect(JSON.parse(init?.body as string)).toEqual({ ids: ["pacman:a", "nuget-cache:x"] });
    expect(init?.headers).toEqual({ "Content-Type": "application/json" });
    expect(store.getState().removal).toEqual({ job: job(), kind: "job" });
    await vi.advanceTimersByTimeAsync(500);
    expect(store.getState().removal).toEqual({ job: job({ current: "pacman:a", done: 1 }), kind: "job" });
    expect(refresh).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(500);
    expect(store.getState().removal).toEqual({ job: DONE, kind: "job" });
    expect([...store.getState().selection.ids]).toEqual(["nuget-cache:x", "pipx:keep"]);
    expect(refresh).toHaveBeenCalledOnce();
    await vi.advanceTimersByTimeAsync(5000);
    expect(mock).toHaveBeenCalledTimes(3);
  });

  it("shows why a run could not start", async () => {
    stub({ "/api/uninstall": [respond({ error: "a removal is still running" }, 409)] });
    await startRemoval(["pacman:a"]);
    expect(store.getState().removal).toEqual({ kind: "error", message: "HTTP 409 from /api/uninstall: a removal is still running" });
  });

  it("shows a failed poll as an error and stops polling", async () => {
    const mock = stub({ "/api/uninstall": [respond({ job: job() }, 202), () => Promise.reject(new Error("down"))] });
    await startRemoval(["pacman:a"]);
    await vi.advanceTimersByTimeAsync(500);
    expect(store.getState().removal).toEqual({ kind: "error", message: "down" });
    await vi.advanceTimersByTimeAsync(5000);
    expect(mock).toHaveBeenCalledTimes(2);
  });

  it("picks up a run still going at page load and finishes it", async () => {
    stub({ "/api/uninstall": [respond({ job: job() }), respond({ job: DONE })] });
    await loadRemoval();
    expect(store.getState().removal).toEqual({ job: job(), kind: "job" });
    await vi.advanceTimersByTimeAsync(500);
    expect(store.getState().removal).toEqual({ job: DONE, kind: "job" });
    expect(refresh).toHaveBeenCalledOnce();
  });

  it("shows a finished run at load until it is dismissed, then never again", async () => {
    stub({ "/api/uninstall": [respond({ job: DONE })] });
    await loadRemoval();
    expect(store.getState().removal).toEqual({ job: DONE, kind: "job" });
    expect(refresh).not.toHaveBeenCalled();
    dismissRemoval();
    expect(store.getState().removal).toBeNull();
    await loadRemoval();
    expect(store.getState().removal).toBeNull();
  });

  it("has nothing to show without a run or without the route", async () => {
    stub({ "/api/uninstall": [respond({ job: null })] });
    await loadRemoval();
    expect(store.getState().removal).toBeNull();
    stub({ "/api/uninstall": [respond({ error: "no route /api/uninstall" }, 404)] });
    await loadRemoval();
    expect(store.getState().removal).toBeNull();
  });

  it("keeps a running job when asked to dismiss it, and drops an error", () => {
    store.set({ removal: { job: job(), kind: "job" } });
    dismissRemoval();
    expect(store.getState().removal).toEqual({ job: job(), kind: "job" });
    store.set({ removal: { kind: "error", message: "down" } });
    dismissRemoval();
    expect(store.getState().removal).toBeNull();
    expect(localStorage.getItem("foss-audit.removal-dismissed")).toBeNull();
  });
});
