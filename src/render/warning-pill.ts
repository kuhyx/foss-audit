// The ⚠ badge of a warning line (silent: the line's own label is spoken).
import { html } from "./dom.ts";

export function warningPill(): HTMLElement {
  return html("span", { "aria-hidden": "true", class: "pill is-warning" }, "⚠");
}
