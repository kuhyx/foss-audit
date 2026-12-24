/**
 * The `?` shortcut sheet: a modal `<dialog>` with the shared look, so a
 * click on it outside `.help` closes it. Esc is keyboard.ts's.
 */
import type { AppState } from "../client/store.ts";

import { closeHelp } from "../client/actions.ts";
import { define, hasChanged, StoreElement } from "../client/store-element.ts";
import { SHORTCUTS } from "../lib/views.ts";
import { html } from "../render/dom.ts";

// Painted form of each SHORTCUTS row: key-cap symbol, then the action as glyphs.
// SHORTCUTS keeps the words (spoken here, printed on the docs pages).
const PICTURES: Readonly<Record<string, readonly [string, string]>> = {
  "/": ["/", "⌕"],
  "?": ["?", "⌨"],
  "↑ ↓": ["↑ ↓", "▦ ↕"],
  Enter: ["⏎", "▶"],
  Esc: ["⎋", "✕"],
  "PgUp PgDn": ["⇞ ⇟", "▦ ⇕"],
};

function sheet(): HTMLElement {
  const close = html("button", { "aria-label": "Close", autofocus: true, class: "icon-btn", title: "Close", type: "button" }, "✕");
  close.addEventListener("click", closeHelp);
  const rows = SHORTCUTS.map(([key, what]) => {
    const [cap, action] = PICTURES[key] ?? [key, "•"];
    return html(
      "div",
      { class: "help-row" },
      html("dt", {}, html("kbd", { "aria-label": key }, cap)),
      html("dd", {}, html("span", { "aria-label": what, role: "img" }, action)),
    );
  });
  return html(
    "div",
    { class: "help" },
    html("h2", {}, html("span", { "aria-label": "Keyboard shortcuts" }, "⌨")),
    html("dl", {}, ...rows),
    html(
      "p",
      { "aria-label": "Every filter, the sort and the open row live in the URL, so the address bar is always a shareable link.", class: "muted" },
      "⧉",
    ),
    close,
  );
}

export class HelpOverlay extends StoreElement {
  #dialog: HTMLDialogElement | null = null;

  #open(): void {
    const dialog = html("dialog", { "aria-label": "Keyboard shortcuts", class: "help-dialog" }, sheet());
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) closeHelp();
    });
    dialog.addEventListener("cancel", (event) => {
      event.preventDefault();
      closeHelp();
    });
    this.replaceChildren(dialog);
    this.#dialog = dialog;
    dialog.showModal();
    dialog.querySelector<HTMLElement>("[autofocus]")?.focus();
  }

  protected override teardown(): void {
    this.#dialog?.close();
    this.#dialog = null;
    super.teardown();
  }

  protected override update(state: AppState, previous: AppState | null): void {
    // Only over the app: a modal on the hidden app would make the error screen inert.
    const isOpen = (s: AppState): boolean => s.helpOpen && s.scan.kind === "ready";
    if (!hasChanged(state, previous, isOpen)) return;
    if (isOpen(state)) this.#open();
    else this.teardown();
  }
}

define("help-overlay", HelpOverlay);
