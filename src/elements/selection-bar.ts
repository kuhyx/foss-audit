import type { AppState } from "../client/store.ts";
import type { RemovableItem } from "../lib/schema.ts";
import type { CopyButton } from "./copy-button.ts";

import { clearSelection, removeNow } from "../client/actions.ts";
import { withRemoves } from "../client/remove-api.ts";
import { fitPrompt } from "../client/selection-api.ts";
import { selectCheckedItems } from "../client/selectors.ts";
import { define, hasChanged, StoreElement } from "../client/store-element.ts";
import { store } from "../client/store.ts";
import { buildRemoveScript } from "../lib/remove-script.ts";
import { buildSelectionPrompt } from "../lib/selection-prompt.ts";
import { numberFormat } from "../lib/verdict.ts";
import { html } from "../render/dom.ts";
import { GLYPH } from "../render/glyph.ts";
import "./copy-button.ts";

// The first click only arms the run button; a second click within ARM_MS runs it.
export const ARM_MS = 5000;

interface Bar {
  readonly count: Text;
  readonly prompt: CopyButton;
  readonly run: HTMLButtonElement;
  readonly script: CopyButton;
}

function isRunning(state: AppState): boolean {
  return state.removal?.kind === "job" && state.removal.job.running;
}

function checkedWithRemoves(): Promise<RemovableItem[]> {
  return withRemoves(selectCheckedItems(store.getState()));
}

// The commands are fetched when a copy button is used, for whatever is checked at that moment; nothing is ever run.
function copyButton({ build, spoken }: { build: () => Promise<string>; spoken: string; }): CopyButton {
  const button = document.createElement("copy-button");
  button.setAttribute("label", spoken);
  button.build = build;
  return button;
}

export class SelectionBar extends StoreElement {
  #armed: ReturnType<typeof setTimeout> | undefined;
  #bar: Bar | null = null;

  #disarm(): void {
    clearTimeout(this.#armed);
    this.#armed = undefined;
    if (this.#bar !== null) this.#paintRun(this.#bar, store.getState());
  }

  // Idle: "🗑 ▶" (Remove); armed: "✓ 🗑" (Confirm), warning-coloured; off while a run goes.
  #paintRun(bar: Bar, state: AppState): void {
    const count = numberFormat.format(selectCheckedItems(state).length);
    const isArmed = this.#armed !== undefined;
    bar.run.textContent = isArmed ? `${GLYPH.yes} ${GLYPH.remove}` : `${GLYPH.remove} ${GLYPH.run}`;
    bar.run.title = isArmed ? "Confirm" : "Remove";
    bar.run.setAttribute(
      "aria-label",
      isArmed ? `Confirm: remove ${count} selected items now` : `Remove ${count} selected items now: runs their remove commands on this machine`,
    );
    bar.run.classList.toggle("armed", isArmed);
    bar.run.classList.toggle("btn-primary", isArmed);
    bar.run.disabled = isRunning(state);
  }

  #runClicked(): void {
    if (this.#armed === undefined) {
      this.#armed = setTimeout(() => {
        this.#disarm();
      }, ARM_MS);
      if (this.#bar !== null) this.#paintRun(this.#bar, store.getState());
      return;
    }
    const ids = selectCheckedItems(store.getState()).map((item) => item.id);
    this.#disarm();
    removeNow(ids);
  }

  #build(): Bar {
    const count = document.createTextNode("");
    const clear = html("button", { "aria-label": "Clear", class: "icon-btn", title: "Clear", type: "button" }, "✕");
    clear.addEventListener("click", () => {
      clearSelection();
    });
    const prompt = copyButton({
      build: async () => fitPrompt(await checkedWithRemoves(), buildSelectionPrompt),
      spoken: "Copy Claude prompt: one per selected item",
    });
    const script = copyButton({
      build: async () => buildRemoveScript(await checkedWithRemoves()),
      spoken: "Copy remove commands: a shell script for every selected item (not run)",
    });
    const run = html("button", { class: "btn run-remove", type: "button" });
    run.addEventListener("click", () => {
      this.#runClicked();
    });
    this.replaceChildren(
      html(
        "section",
        { "aria-label": "Selection", class: "selection-bar" },
        html("span", { class: "selection-count" }, count),
        clear,
        prompt,
        script,
        run,
      ),
    );
    return { count, prompt, run, script };
  }

  protected override teardown(): void {
    clearTimeout(this.#armed);
    this.#armed = undefined;
    this.#bar = null;
    super.teardown();
  }

  protected override update(state: AppState, previous: AppState | null): void {
    const checked = state.url.view === "table" ? selectCheckedItems(state) : [];
    if (checked.length === 0) {
      if (this.#bar !== null) this.teardown();
      return;
    }
    const isSelectionSame = this.#bar !== null && !hasChanged(state, previous, selectCheckedItems);
    if (isSelectionSame && !hasChanged(state, previous, isRunning)) return;
    // A changed selection disarms: the confirm click must be for what was armed.
    if (!isSelectionSame) {
      clearTimeout(this.#armed);
      this.#armed = undefined;
    }
    const bar = this.#bar ?? this.#build();
    this.#bar = bar;
    this.#paintRun(bar, state);
    const count = numberFormat.format(checked.length);
    bar.count.data = count;
    // The count is painted once, in .selection-count; the buttons are glyphs.
    bar.prompt.setAttribute("button-text", `${GLYPH.copy} ${GLYPH.claude}`);
    bar.script.setAttribute("button-text", `${GLYPH.copy} ${GLYPH.remove}`);
  }
}

define("selection-bar", SelectionBar);
