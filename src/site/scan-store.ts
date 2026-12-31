/**
 * The browser version's data layer: the last classified paste, kept in this
 * browser only, and the `/api` routes answered from it.
 */
import type { RemoveInfo } from "../lib/schema.ts";

export interface Result {
  readonly items: readonly unknown[];
  readonly removes: Readonly<Record<string, RemoveInfo>>;
}

export interface Saved extends Result {
  readonly generatedAt: string;
  /**
  Parsed rows per kind of paste, so a second kind adds to the first.
  */
  readonly rows: Readonly<Record<string, unknown>>;
}

const KEY = "foss-audit.paste";

export function readSaved(): null | Saved {
  try {
    const text = localStorage.getItem(KEY);
    return text === null ? null : (JSON.parse(text) as Saved);
  } catch {
    return null;
  }
}

/**
False when the browser refuses (storage full or blocked).
*/
export function writeSaved(saved: null | Saved): boolean {
  try {
    if (saved === null) localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, JSON.stringify(saved));
    return true;
  } catch {
    return false;
  }
}

function reply(body: unknown, status = 200): Response {
  return Response.json(body, { status });
}

function scanBody(shown: Result, generatedAt: string, isSample: boolean): unknown {
  return {
    durationMs: 0,
    errors: [],
    generatedAt,
    host: isSample ? "sample" : "browser",
    items: shown.items,
    scanning: false,
  };
}

/**
What the backend would answer for `path`, from the saved paste or else the sample.
*/
export async function answer(path: string, body: string, sample: () => Promise<Result>): Promise<Response> {
  const saved = readSaved();
  const shown = saved ?? (await sample());
  const generatedAt = saved?.generatedAt ?? new Date().toISOString();
  const route = path.split("?", 1)[0];
  if (route === "/api/scan") return reply(scanBody(shown, generatedAt, saved === null));
  if (route === "/api/remove") {
    const { ids } = JSON.parse(body) as { ids: string[] };
    const found = ids.flatMap((id) => {
      const info = shown.removes[id];
      return info === undefined ? [] : [[id, info] as const];
    });
    return reply(Object.fromEntries(found));
  }
  if (route === "/api/selection") return reply({ path: null }); // no disk here: the prompt names every id itself
  if (route === "/api/uninstall") return reply({ job: null });
  return reply({ error: "not available in the browser" }, 404);
}
