/**
 * The dialog that takes a paste or a dropped file (markup in
 * components/site-app/PastePanel.astro). Like the rest of the app it shows
 * glyphs, commands and data, no prose.
 */
import { classify } from "./classify.ts";
import { readSaved, writeSaved } from "./scan-store.ts";

function need<T extends Element>(selector: string, type: new () => T): T {
  const found = document.querySelector(selector);
  if (!(found instanceof type)) throw new TypeError(`${selector} is missing`);
  return found;
}

export function startPastePanel(dataUrl: string): void {
  const dialog = need("#paste", HTMLDialogElement);
  const area = need("#paste-text", HTMLTextAreaElement);
  const status = need("#paste-status", HTMLElement);
  const file = need("#paste-file", HTMLInputElement);
  const run = need("#paste-run", HTMLButtonElement);

  const say = (glyph: string, label: string, detail = ""): void => {
    const mark = document.createElement("span");
    mark.setAttribute("aria-label", label);
    mark.setAttribute("role", "img");
    mark.textContent = glyph;
    const code = document.createElement("code");
    code.textContent = detail;
    status.replaceChildren(mark, " ", code);
  };

  // A reload is the whole refresh: every view reads the new scan from the start.
  const show = (): void => {
    globalThis.location.assign(globalThis.location.pathname);
  };

  async function submit(): Promise<void> {
    if (area.value.trim() === "") return;
    run.disabled = true;
    say("⟳", "Sorting");
    try {
      const outcome = await classify(dataUrl, area.value, readSaved()?.rows ?? {});
      if ("error" in outcome) {
        say("⚠", "Not recognised", outcome.error);
      } else {
        const { items, removes, rows } = outcome;
        if (writeSaved({ generatedAt: new Date().toISOString(), items, removes, rows })) show();
        else say("⚠", "Too big to keep in this browser", "storage full or blocked");
      }
    } catch (error) {
      say("⚠", "Could not start the classifier", String(error));
    } finally {
      run.disabled = false;
    }
  }

  async function take(chosen: File | undefined): Promise<void> {
    if (chosen === undefined) return;
    area.value = await chosen.text();
    await submit();
  }

  need("#paste-open", HTMLButtonElement).addEventListener("click", () => {
    dialog.showModal();
  });
  need("#paste-close", HTMLButtonElement).addEventListener("click", () => {
    dialog.close();
  });
  need("#paste-reset", HTMLButtonElement).addEventListener("click", () => {
    writeSaved(null);
    show();
  });
  run.addEventListener("click", () => void submit());
  file.addEventListener("change", () => void take(file.files?.[0]));
  globalThis.addEventListener("dragover", (event) => {
    event.preventDefault();
  });
  globalThis.addEventListener("drop", (event) => {
    event.preventDefault();
    dialog.open || dialog.showModal();
    const dropped = event.dataTransfer?.files[0];
    if (dropped) void take(dropped);
    else area.value = event.dataTransfer?.getData("text") ?? "";
  });
}
