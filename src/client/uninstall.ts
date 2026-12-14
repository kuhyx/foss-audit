/**
 * Runs the checked items' remove commands on the backend (POST /api/uninstall)
 * and follows the run (GET /api/uninstall) into `state.removal`.
 *
 * The browser sends ids only; the server looks up each command in its own
 * scan. A finished run unchecks every item it removed and reloads the scan
 * (the server rescans when a run ends). A page opened during a run picks it
 * up; a finished run stays shown until dismissed, and a dismissed one is not
 * shown again after a reload (its start time is remembered).
 */
import type { RemovalJob } from "../lib/schema.ts";

import { parseRemoval } from "../lib/schema.ts";
import { setRows } from "../lib/selection.ts";
import { refresh } from "./scan.ts";
import { store } from "./store.ts";

const POLL_MS = 500;
const DISMISSED_KEY = "foss-audit.removal-dismissed";

const session: { timer: ReturnType<typeof setTimeout> | undefined } = { timer: undefined };

function messageOf(error: unknown): string {
  return Error.isError(error) ? error.message : String(error);
}

async function readJob(response: Response): Promise<null | RemovalJob> {
  const body = (await response.json()) as unknown;
  if (!response.ok) {
    const error: unknown = typeof body === "object" && body !== null ? Reflect.get(body, "error") : undefined;
    const reason = typeof error === "string" ? `: ${error}` : "";
    throw new Error(`HTTP ${response.status} from /api/uninstall${reason}`);
  }
  return parseRemoval(body);
}

function dismissed(): null | string {
  try {
    return localStorage.getItem(DISMISSED_KEY);
  } catch {
    return null;
  }
}

function finish(job: RemovalJob): void {
  const removed = job.results.filter((result) => result.ok).map((result) => result.id);
  store.set({ selection: setRows(store.getState().selection, removed, false) });
  refresh();
}

function show(job: RemovalJob): void {
  const before = store.getState().removal;
  store.set({ removal: { job, kind: "job" } });
  const wasRunning = before?.kind === "job" && before.job.running;
  if (job.running) schedule();
  else if (wasRunning) finish(job);
}

function schedule(): void {
  clearTimeout(session.timer);
  session.timer = setTimeout(() => void poll(), POLL_MS);
}

async function poll(): Promise<void> {
  try {
    const job = await readJob(await fetch("/api/uninstall"));
    if (job !== null) show(job);
  } catch (error) {
    store.set({ removal: { kind: "error", message: messageOf(error) } });
  }
}

/**
Starts removing `ids` now; a run already going or a refusal shows as an error.
*/
export async function startRemoval(ids: readonly string[]): Promise<void> {
  try {
    const response = await fetch("/api/uninstall", {
      body: JSON.stringify({ ids }),
      headers: { "Content-Type": "application/json" },
      method: "POST",
    });
    const job = await readJob(response);
    if (job !== null) show(job);
  } catch (error) {
    store.set({ removal: { kind: "error", message: messageOf(error) } });
  }
}

/**
At startup: show a run still going, or a finished one not yet dismissed.
*/
export async function loadRemoval(): Promise<void> {
  try {
    const job = await readJob(await fetch("/api/uninstall"));
    if (job === null || (!job.running && dismissed() === job.startedAt)) return;
    store.set({ removal: { job, kind: "job" } });
    if (job.running) schedule();
  } catch {
    // An older backend without the route: there is simply no run to show.
  }
}

export function dismissRemoval(): void {
  const current = store.getState().removal;
  if (current?.kind === "job" && current.job.running) return;
  if (current?.kind === "job") {
    try {
      localStorage.setItem(DISMISSED_KEY, current.job.startedAt);
    } catch {
      // Private mode: it shows again after a reload, nothing worse.
    }
  }
  store.set({ removal: null });
}

/**
For tests: stop polling.
*/
export function resetRemoval(): void {
  clearTimeout(session.timer);
  session.timer = undefined;
}
