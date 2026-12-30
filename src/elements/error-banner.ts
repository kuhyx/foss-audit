import type { AppState } from "../client/store.ts";

import { dismissBanner } from "../client/actions.ts";
import { selectBannerMessages } from "../client/selectors.ts";
import { define, hasChanged, StoreElement } from "../client/store-element.ts";
import { html } from "../render/dom.ts";
import { glyph, GLYPH } from "../render/glyph.ts";

const RESCAN_FAILED = "Rescan failed: ";

// The row's own sign: its tone colors it.
function sign(): SVGSVGElement {
  const namespace = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(namespace, "svg");
  const attributes = Object.entries({ "aria-hidden": "true", fill: "currentColor", viewBox: "0 0 24 24" });
  for (const [name, value] of attributes) {
    svg.setAttribute(name, value);
  }
  const path = document.createElementNS(namespace, "path");
  path.setAttribute("d", "M1 21h22L12 2 1 21zm12-3h-2v-2h2v2zm0-4h-2v-4h2v4z");
  svg.append(path);
  return svg;
}

// ⚠ (or ⟳ ⚠ for a failed rescan) then the error itself, which is the backend's diagnostic (kept).
function item(message: string): HTMLElement {
  const isRescan = message.startsWith(RESCAN_FAILED);
  const mark = isRescan ? glyph(`${GLYPH.rescan} ${GLYPH.warning}`, "Rescan failed:") : glyph(GLYPH.warning, "Error:");
  return html("li", {}, mark, " ", isRescan ? message.slice(RESCAN_FAILED.length) : message);
}

// Scanner errors and a failed rescan: a warning above the data, which still shows.
export class ErrorBanner extends StoreElement {
  protected override update(state: AppState, previous: AppState | null): void {
    if (!hasChanged(state, previous, selectBannerMessages)) return;
    const messages = selectBannerMessages(state);
    if (messages.length === 0) {
      this.teardown();
      return;
    }
    const dismiss = html("button", { "aria-label": "Dismiss", class: "icon-btn", title: "Dismiss", type: "button" }, GLYPH.close);
    dismiss.addEventListener("click", dismissBanner);
    const list = html("ul", {}, ...messages.map((message) => item(message)));
    const row = html("div", { class: "list-row is-warning", role: "alert" }, sign(), list, dismiss);
    this.replaceChildren(html("div", { class: "card" }, row));
  }
}

define("error-banner", ErrorBanner);
