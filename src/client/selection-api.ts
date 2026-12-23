// POST /api/selection: keeps the ids of a selection too big for a todo note in a file the prompt can name.
import type { RemovableItem } from "../lib/schema.ts";

import { isNoteSized, listedIds } from "../lib/prompt-lines.ts";
import { parseSelection } from "../lib/schema.ts";

async function saveSelection(ids: readonly string[]): Promise<null | string> {
  const response = await fetch("/api/selection", {
    body: JSON.stringify({ ids }),
    headers: { "Content-Type": "application/json" },
    method: "POST",
  });
  if (!response.ok) throw new Error(`HTTP ${String(response.status)} from /api/selection`);
  return parseSelection(await response.json());
}

/**
 * The prompt `build` makes of `items`, never with an item missing. A failed save rejects: the copy button then
 * says so instead of copying a note that is over the cap.
 */
export async function fitPrompt(
  items: readonly RemovableItem[],
  build: (items: readonly RemovableItem[], path?: string) => string,
): Promise<string> {
  const text = build(items);
  if (isNoteSized(text)) return text;
  const path = await saveSelection(listedIds(items));
  return path === null ? text : build(items, path);
}
