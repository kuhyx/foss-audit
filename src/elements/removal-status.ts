/**
 * The removal run under the selection bar (state.removal, table view only).
 *
 * Running: a bar, "🗑 done/total" and the item being removed. Finished: "✓ n"
 * removed, "✕ n" failed and, per failed item, its id, command and the end of
 * its output. Ids, commands and output are scan or machine content (`code`);
 * everything else is a glyph or a number.
 */
import type { AppState, RemovalState } from "../client/store.ts";
import type { RemovalJob, RemovalResult } from "../lib/schema.ts";

import { dismissRemoval } from "../client/actions.ts";
import { define, hasChanged, StoreElement } from "../client/store-element.ts";
import { html } from "../render/dom.ts";
import { GLYPH } from "../render/glyph.ts";

function bar(job: RemovalJob): HTMLElement {
  const fill = html("span");
  fill.style.width = `${job.total > 0 ? Math.min(100, (job.done / job.total) * 100) : 0}%`;
  return html(
    "div",
    {
      "aria-label": "Items removed",
      "aria-valuemax": job.total,
      "aria-valuemin": 0,
      "aria-valuenow": job.done,
      class: "scan-bar",
      role: "progressbar",
    },
    fill,
  );
}

function dismissButton(): HTMLButtonElement {
  const button = html("button", { "aria-label": "Dismiss", class: "link", title: "Dismiss", type: "button" }, GLYPH.close);
  button.addEventListener("click", () => {
    dismissRemoval();
  });
  return button;
}

function failure(result: RemovalResult): HTMLElement {
  return html(
    "li",
    {},
    html("code", { class: "removal-id" }, result.id),
    result.command === "" ? null : html("code", { class: "removal-command" }, result.command),
    html("code", { class: "removal-output" }, result.output.trim()),
  );
}

function running(job: RemovalJob): HTMLElement {
  return html(
    "section",
    { "aria-label": "Removal", "aria-live": "polite", class: "removal-status" },
    bar(job),
    html("span", { "aria-label": `${job.done} of ${job.total} items done`, class: "removal-count" }, `${GLYPH.remove} ${job.done}/${job.total}`),
    job.current === null ? null : html("code", { class: "removal-current" }, job.current),
  );
}

function finished(job: RemovalJob): HTMLElement {
  const failed = job.results.filter((result) => !result.ok);
  const removed = job.results.length - failed.length;
  return html(
    "section",
    { "aria-label": "Removal", class: "removal-status" },
    html("span", { "aria-label": `${removed} removed`, class: "removal-ok" }, `${GLYPH.yes} ${removed}`),
    html("span", { "aria-label": `${failed.length} failed`, class: "removal-failed" }, `${GLYPH.no} ${failed.length}`),
    dismissButton(),
    failed.length === 0 ? null : html("ul", { class: "removal-failures" }, ...failed.map((result) => failure(result))),
  );
}

function errorView(message: string): HTMLElement {
  return html(
    "section",
    { "aria-label": "Removal", class: "removal-status" },
    html("span", { "aria-hidden": "true", class: "removal-failed" }, GLYPH.warning),
    html("code", { class: "removal-output" }, message),
    dismissButton(),
  );
}

function view(removal: RemovalState): HTMLElement {
  if (removal.kind === "error") return errorView(removal.message);
  return removal.job.running ? running(removal.job) : finished(removal.job);
}

const shown = (state: AppState): null | RemovalState => (state.url.view === "table" ? state.removal : null);

export class RemovalStatus extends StoreElement {
  protected override update(state: AppState, previous: AppState | null): void {
    if (!hasChanged(state, previous, shown)) return;
    const removal = shown(state);
    if (removal === null) this.replaceChildren();
    else this.replaceChildren(view(removal));
  }
}

define("removal-status", RemovalStatus);
