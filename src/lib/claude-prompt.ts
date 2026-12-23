/**
 * Copyable prompts that hand one non-FOSS item (or all of them) to a Claude
 * session: 0. research, 1. suggest, 2. install a FOSS alternative.
 *
 * The prompt is written in kuhy's backlog-note format (what / where / must /
 * done / verify) so his spec gate accepts it without a grilling round, and it
 * carries every scan fact so the receiving session does not have to rescan,
 * shortened as far as a 15 KB todo note needs (prompt-lines.ts).
 * Removing the original is always left to him: the prompt only quotes the
 * remove command, exactly like the UI.
 */
import type { RemovableItem } from "./schema.ts";

import {
  candidateRules,
  cut,
  factLines,
  fileLine,
  firstFit,
  idLines,
  isPromptCandidate,
  isResearchOnly,
  LINE_CHARS,
  ROW_CHARS,
  rowLine,
  SHORTENED,
  shortLine,
} from "./prompt-lines.ts";
import { VERDICT_LABELS } from "./verdict.ts";

export const REPO = "~/src/foss-audit";
export const SCAN = ".venv/bin/python -m foss_audit.scan";

export const RESEARCH_STEP =
  "- 0. research: find the current FOSS options for it (pacman, AUR, flatpak, upstream), including the curated ones listed for it. Verify each licence from a primary source (LICENSE file or upstream page) and check the project is still maintained.";

export function suggestStep(stop: string): string {
  return `- 1. suggest: rank up to 3 candidates with fit (drop-in / good / partial / none), build-it effort (S / M / L / XL), lock-in and what I would lose. Update the matching entry in ${REPO}/data/curated/ (or add one), run the backend tests, commit it in that repo, then ${stop}.`;
}

export const INSTALL_STEP =
  "- 2. install: install the alternative I pick, migrate config/data where that is cheap, and show it actually running.";

/**
 * Step 2b: once the replacement runs, ban the original so nothing installs it
 * again (kuhy, 2026-12-10). Not before: a ban while a manifest still pins it
 * makes `uv sync` fail. Not for false alarms (step 0 proved it free) or for
 * research-only items (a banned firmware blob would block its own upgrades).
 * The ban list is enforced only for pip-like and pacman-like managers, so the
 * step says so instead of promising more.
 */
export const BLOCK_STEP = `- 2b. block: once the alternative runs, ban the original so it is not installed again: from ${REPO}, \`.venv/bin/python -m foss_audit.banned ban '<name>' --reason '<why; replaced by X> (kuhy, <date>)'\`, then commit data/curated/30-banned.json. Skip it for items step 0 showed are FOSS after all and for research-only items. The ban is enforced for pip/uv/uvx/pipx/poetry and pacman/yay/paru (shims, pacman hook, Claude Bash hook) only; for any other source (npm, cargo, Maven, browser caches, Steam) still add the rule, and name the manifest line or install command that would bring it back.`;

/**
Prompt for a single item; see the module comment for the format.
*/
export function buildItemPrompt(item: RemovableItem): string {
  const facts = factLines(item);
  const shorter = [2000, 1000, LINE_CHARS].map((size) => [SHORTENED, ...facts.map((line) => cut(line, size))]);
  const prompts = [facts, ...shorter].map((known) => renderItem(item, known));
  return firstFit(prompts) ?? prompts.slice(-1).join("");
}

function renderItem(item: RemovableItem, known: readonly string[]): string {
  const isResearch = isResearchOnly(item);
  const title = isResearch
    ? `Research FOSS alternatives to ${item.name}`
    : `Replace ${item.name} with a FOSS alternative`;
  const steps = isResearch
    ? [RESEARCH_STEP, suggestStep("stop: this item is research only, there is no install step")]
    : [RESEARCH_STEP, suggestStep("stop and ask me which one to install"), INSTALL_STEP, BLOCK_STEP];
  const installDone = isResearch
    ? []
    : [
        `- 2: a rescan lists the chosen alternative under \`alternative.installed\` for \`${item.id}\`, and its launch output is shown.`,
        `- 2b: unless step 0 found it FOSS, data/curated/30-banned.json has a committed ban rule matching \`${item.name}\`.`,
      ];

  return [
    title,
    "",
    "## what",
    `\`${item.name}\` is ${VERDICT_LABELS[item.verdict].toLowerCase()} per foss-audit. Research FOSS alternatives, suggest the best one${isResearch ? " (research only: nothing gets installed)" : ", then install it"}.`,
    "## where",
    `This Arch Linux machine. Scanner and curated verdicts: ${REPO} (data/curated/).`,
    "## known",
    ...known,
    "## must",
    ...steps,
    `- must not: remove, disable or uninstall ${item.name}; when it is time, print its remove command for me instead.`,
    "- must not: install anything before I have picked from step 1.",
    "## done",
    "- 0: every candidate listed with its licence and a source link.",
    `- 1: data/curated/ updated and committed, \`.venv/bin/python -m pytest -q\` green, and \`${SCAN} | jq '.items[] | select(.id == "${item.id}") | .alternative'\` shows the new entry.`,
    ...installDone,
    "## verify",
    `On this machine, from ${REPO}: the jq command above after a rescan.`,
  ].join("\n");
}

/**
 * One prompt for every candidate in `items`, worked through one at a time so a
 * single session never installs a batch of things nobody picked. Over the note
 * cap only if not even the ids fit and there is no `path` that lists them.
 */
export function buildBulkPrompt(items: readonly RemovableItem[], path?: string): string {
  const candidates = items.filter((item) => isPromptCandidate(item));
  function facts(size: number): string[] {
    return candidates.flatMap((item) => {
      const mode = isResearchOnly(item) ? "research only" : "research, suggest, install";
      return ["", `### ${item.name} (\`${item.id}\`): ${mode}`, ...factLines(item).map((line) => cut(line, size))];
    });
  }
  const rules = candidateRules(candidates);
  const inline = [
    [SHORTENED, ...facts(LINE_CHARS)],
    ...ROW_CHARS.map((size) => [SHORTENED, ...candidates.map((item) => rowLine(item, size))]),
    [SHORTENED, ...candidates.map((item) => shortLine(item))],
    [SHORTENED, ...rules, ...idLines(candidates)],
  ];
  const prompts = [facts(Infinity), ...inline].map((known) => renderBulk(candidates.length, known));
  const last = path === undefined ? prompts.slice(-1).join("") : renderBulk(candidates.length, [SHORTENED, ...rules, fileLine(candidates.length, 0, path)]);
  return firstFit(prompts) ?? last;
}

function renderBulk(count: number, known: readonly string[]): string {
  return [
    `Replace ${String(count)} non-FOSS items with FOSS alternatives`,
    "",
    "## what",
    "For every item listed under `## known`, research FOSS alternatives, suggest the best one, then install it unless the item is marked research only (firmware blobs, Steam library entries).",
    "## where",
    `This Arch Linux machine. Scanner and curated verdicts: ${REPO} (data/curated/).`,
    "## must",
    "- Work one item at a time, in the order listed: steps 0 and 1 for an item, then wait for my pick before step 2.",
    RESEARCH_STEP,
    suggestStep("stop and ask me which one to install (or move on, for research-only items)"),
    INSTALL_STEP,
    BLOCK_STEP,
    "- must not: remove, disable or uninstall any of them; print their remove commands for me instead.",
    "- must not: install anything before I have picked from step 1.",
    "- optional: skip items whose curated entry is already settled and whose alternative is already installed; list them at the end instead.",
    "## done",
    "- every item has a data/curated/ entry with verified licences, committed in that repo with `.venv/bin/python -m pytest -q` green.",
    `- every installable item I picked shows its alternative under \`alternative.installed\` in \`${SCAN}\`.`,
    "- every item I picked for that is still non-free has a committed ban rule in data/curated/30-banned.json.",
    "## verify",
    `On this machine, from ${REPO}: \`${SCAN} | jq '.items[] | select(.verdict != "foss") | {id, alternative}'\`.`,
    "## known",
    ...known,
  ].join("\n");
}
