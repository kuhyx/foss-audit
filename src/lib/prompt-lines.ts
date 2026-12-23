/**
 * How a prompt tells about items, from every scan fact down to bare ids, and how it stays inside a todo note.
 *
 * A note is at most 15 KB of UTF-8 (kuhy, 2026-12-04) and every selected item has to be in it (kuhy, 2026-12-23:
 * "compress WITHOUT dropping any apps"). So a builder makes its prompt fuller to shorter and `firstFit` takes the
 * first that fits. When not even the ids fit, `POST /api/selection` keeps them in a file and the prompt names it.
 */
import type { Item, RemovableItem } from "./schema.ts";

import { EFFORT_LABELS, FIT_LABELS, hasTrackedDependants, VERDICT_LABELS } from "./verdict.ts";

/**
 * Under a todo note's cap (15 * 1024, todoImplementer `notesize.MAX_BYTES`), with room for a line of kuhy's own.
 */
export const MAX_PROMPT_BYTES = 15_000;
/**
 * One fact line's cap: an evidence or remove-command line can run to kilobytes.
 */
export const LINE_CHARS = 300;
/**
 * From most to least text kept of one evidence, alternatives or lock-in entry in a one-line item.
 */
export const ROW_CHARS = [200, 100, 50] as const;

export const SHORTENED =
  "(Shortened to fit a 15 KB note; no item is left out. All about one item, from the last scan: `jq '.items[] | select(.id == \"<id>\")' ~/.cache/foss-audit/scan.json`.)";

const ENCODER = new TextEncoder();

export function isNoteSized(text: string): boolean {
  return ENCODER.encode(text).length <= MAX_PROMPT_BYTES;
}

export function firstFit(prompts: Iterable<string>): string | undefined {
  for (const prompt of prompts) {
    if (isNoteSized(prompt)) return prompt;
  }
  return undefined;
}

export function cut(line: string, size = LINE_CHARS): string {
  return line.length <= size ? line : `${line.slice(0, size - 1).trimEnd()}…`;
}

/**
Everything the scanner does not call plain FOSS gets a prompt.
*/
export function isPromptCandidate(item: Item): boolean {
  return item.verdict !== "foss";
}

/**
 * Items with nothing to install in their place: firmware blobs (the kernel
 * needs them; there is no free build to swap in) and Steam library entries
 * (a purchased game or runtime is not replaced by installing something else).
 * Their prompt stops after the suggestion step.
 */
export function isResearchOnly(item: Item): boolean {
  return item.reason.startsWith("firmware blob") || item.source === "steam";
}

function orFallback(value: null | string, fallback: string): string {
  return value === null || value === "" ? fallback : value;
}

function alternativeLine(item: Item): string {
  const alt = item.alternative;
  if (alt === null) {
    return "curated alternatives: none yet";
  }
  const names = alt.names.length === 0 ? "none named" : alt.names.join(", ");
  const details = [
    `fit: ${FIT_LABELS[alt.fit]}`,
    `build-it effort: ${alt.effort === null ? "unknown" : EFFORT_LABELS[alt.effort]}`,
    ...(alt.effortReason === "" ? [] : [`why: ${alt.effortReason}`]),
    ...(alt.lockIn === "" ? [] : [`lock-in: ${alt.lockIn}`]),
  ];
  const installed = alt.installed.length === 0 ? "" : `; already installed: ${alt.installed.join(", ")}`;
  return `curated alternatives: ${names} (${details.join(", ")})${installed}`;
}

function requiredByLine(item: Item): string {
  if (item.requiredBy.length > 0) {
    return item.requiredBy.join(", ");
  }
  return hasTrackedDependants(item) ? "nothing" : `not tracked for ${item.source}`;
}

function removeLine(item: RemovableItem): string {
  return item.removeCommand === null ? "none known" : `\`${item.removeCommand}\` (do not run it)`;
}

/**
The scan facts for one item, as `- ` bullet lines.
*/
export function factLines(item: RemovableItem): string[] {
  return [
    `- id: \`${item.id}\`, source: ${item.source}, version: ${orFallback(item.version, "unknown")}`,
    `- verdict: ${VERDICT_LABELS[item.verdict]}; evidence: ${orFallback(item.reason, "none recorded")}`,
    `- licence: ${orFallback(item.license, "none found")}`,
    `- homepage: ${orFallback(item.url, "unknown")}`,
    `- required by: ${requiredByLine(item)}`,
    `- ${alternativeLine(item)}`,
    `- remove command: ${removeLine(item)}`,
  ];
}

function marks(item: Item): string[] {
  return [...(isResearchOnly(item) ? ["research only"] : []), ...(item.unranked ? ["unranked: yes"] : [])];
}

function alternativeParts(item: Item, size: number, hasReasons: boolean): string[] {
  const alt = item.alternative;
  if (alt === null) return ["alternatives: none yet"];
  return [
    `alternatives: ${alt.names.length === 0 ? "none named" : cut(alt.names.join(", "), size)}`,
    `fit: ${FIT_LABELS[alt.fit]}`,
    `effort: ${alt.effort === null ? "unknown" : EFFORT_LABELS[alt.effort]}`,
    ...(hasReasons && alt.effortReason !== "" ? [`why: ${cut(alt.effortReason, size)}`] : []),
    ...(hasReasons && alt.lockIn !== "" ? [`lock-in: ${cut(alt.lockIn, size)}`] : []),
    ...(alt.installed.length === 0 ? [] : [`already installed: ${cut(alt.installed.join(", "), size)}`]),
  ];
}

/**
 * All that helps to choose, on one line. An item whose group names the alternative does not repeat it.
 */
export function rowLine(item: Item, size: number, isSharedAlt = false): string {
  const parts = [
    ...marks(item),
    VERDICT_LABELS[item.verdict],
    ...[cut(item.reason, size), item.license, item.url].filter((part) => part !== null && part !== ""),
    ...(isSharedAlt ? [] : alternativeParts(item, size, true)),
  ];
  return `- \`${item.id}\`: ${parts.join("; ")}`;
}

/**
The alternatives and the two ratings, without evidence or reasons.
*/
export function shortLine(item: Item, isSharedAlt = false): string {
  const parts = [...marks(item), ...(isSharedAlt ? [] : alternativeParts(item, 60, false))];
  return parts.length === 0 ? `- \`${item.id}\`` : `- \`${item.id}\`: ${parts.join("; ")}`;
}

/**
What decides whether an already FOSS item is still used, on one line.
*/
export function usageLine(item: RemovableItem): string {
  return `- \`${item.id}\`: required by: ${cut(requiredByLine(item), 100)}; remove command: ${cut(removeLine(item), 100)}`;
}

/**
 * Ids per source, as `- <source>: <name>, <name>`: the shortest way to name every item.
 */
export function idLines(items: readonly Item[]): string[] {
  const bySource = new Map<string, string[]>();
  for (const { id } of items) {
    const colon = id.indexOf(":");
    const [source, name] = [id.slice(0, colon), id.slice(colon + 1)];
    const names = bySource.get(source) ?? [];
    names.push(/[\s,]/u.test(name) ? `\`${name}\`` : name);
    bySource.set(source, names);
  }
  return ["(An id is `<source>:<name>`.)", ...bySource.entries().map(([source, names]) => `- ${source}: ${names.join(", ")}`)];
}

/**
 * What the per-item lines would have marked, as rules, for items that are only named.
 */
export function candidateRules(items: readonly Item[]): string[] {
  const research = items.some((item) => isResearchOnly(item))
    ? ["Research only: every `steam` item, and every item whose `reason` starts with `firmware blob`."]
    : [];
  const unranked = items.some((item) => item.unranked) ? ["Marked `unranked: yes`: every item whose entry has `unranked` true."] : [];
  return [...research, ...unranked];
}

/**
 * The ids a prompt can point to in a file, in the order its line numbers count: to replace first, then FOSS.
 */
export function listedIds(items: readonly Item[]): string[] {
  const replace = items.filter((item) => isPromptCandidate(item));
  return [...replace, ...items.filter((item) => !isPromptCandidate(item))].map((item) => item.id);
}

export function fileLine(count: number, before: number, path: string): string {
  return `${String(count)} items: lines ${String(before + 1)} to ${String(before + count)} of \`${path}\`, one id per line.`;
}
