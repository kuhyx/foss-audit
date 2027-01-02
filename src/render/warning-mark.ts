// The ⚠ mark of a warning line (silent: the line's own label is spoken).
import { html } from "./dom.ts";

export function warningMark(): HTMLElement {
  return html("span", { "aria-hidden": "true", class: "warning-mark" }, "⚠");
}
