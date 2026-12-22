/**
 * The browser version's bootstrap. Imported before client/main.ts, so every
 * `/api` call the app makes is answered in the page.
 */
import { startPastePanel } from "./paste-panel.ts";
import { answer, type Result } from "./scan-store.ts";

export const DATA_URL = `${import.meta.env.BASE_URL}data/`;

const realFetch = globalThis.fetch.bind(globalThis);
let sample: Promise<Result> | undefined;

async function loadSample(): Promise<Result> {
  sample ??= realFetch(`${DATA_URL}sample.json`).then(async (r) => (await r.json()) as Result);
  return sample;
}

globalThis.fetch = async (input, init): Promise<Response> => {
  if (typeof input !== "string" || !input.startsWith("/api/")) return realFetch(input, init);
  return answer(input, typeof init?.body === "string" ? init.body : "", loadSample);
};

startPastePanel(DATA_URL);
