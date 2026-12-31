/**
 * Runs foss_audit/web.py on a paste, in Pyodide. Loaded on the first paste:
 * the page paints and shows the sample without it.
 */
import type { Result, Saved } from "./scan-store.ts";

const PYODIDE = "/apps/shared/pyodide/";

interface Pyodide {
  FS: { mkdirTree: (path: string) => void; writeFile: (path: string, text: string) => void };
  globals: { get: (name: string) => (...arguments_: string[]) => string };
  runPython: (code: string) => void;
}

type Handle = (text: string, rows: string) => string;

export type Outcome = (Result & { added: number; rows: Saved["rows"] }) | { error: string };

let engine: Promise<Handle> | undefined;

async function start(dataUrl: string): Promise<Handle> {
  const url = `${PYODIDE}pyodide.mjs`;
  const module = (await import(/* @vite-ignore */ url)) as {
    loadPyodide: (options: { indexURL: string }) => Promise<Pyodide>;
  };
  const [python, response] = await Promise.all([
    module.loadPyodide({ indexURL: PYODIDE }),
    fetch(`${dataUrl}py.json`),
  ]);
  const { catalog, files } = (await response.json()) as { catalog: string; files: Record<string, string> };
  python.FS.mkdirTree("/app/foss_audit");
  for (const [name, text] of Object.entries(files)) python.FS.writeFile(`/app/foss_audit/${name}`, text);
  python.runPython('import sys; sys.path.insert(0, "/app"); from foss_audit.web import handle');
  const handle = python.globals.get("handle");
  return (text, rows) => handle(text, rows, catalog);
}

export async function classify(dataUrl: string, text: string, rows: Saved["rows"]): Promise<Outcome> {
  engine ??= start(dataUrl);
  try {
    const handle = await engine;
    return JSON.parse(handle(text, JSON.stringify(rows))) as Outcome;
  } catch (error) {
    engine = undefined;
    throw error;
  }
}
