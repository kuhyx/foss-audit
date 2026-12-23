import { beforeEach, describe, expect, it } from "vitest";

import { answer, readSaved, writeSaved } from "./scan-store.ts";

const info = { removeCommand: "pip uninstall a", removeVia: "" };
const sample = () => Promise.resolve({ items: [], removes: { "pip-user:a": info } });

async function body(path: string, sent = ""): Promise<unknown> {
  const response = await answer(path, sent, sample);
  return response.json();
}

describe("browser data layer", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it("shows the sample until something is pasted", async () => {
    expect(await body("/api/scan")).toMatchObject({ host: "sample", scanning: false });
  });

  it("shows the saved paste after that, and the sample again once forgotten", async () => {
    expect(writeSaved({ generatedAt: "2026-01-01T00:00:00Z", items: [], removes: {}, rows: {} })).toBe(true);
    expect(await body("/api/scan?refresh=1")).toMatchObject({ generatedAt: "2026-01-01T00:00:00Z", host: "browser" });
    writeSaved(null);
    expect(readSaved()).toBeNull();
  });

  it("answers remove commands for known ids only, and never runs one", async () => {
    expect(await body("/api/remove", JSON.stringify({ ids: ["pip-user:a", "x"] }))).toEqual({ "pip-user:a": info });
    expect(await body("/api/uninstall")).toEqual({ job: null });
    expect(await body("/api/selection", JSON.stringify({ ids: ["pip-user:a"] }))).toEqual({ path: null });
    const unknown = await answer("/api/scan/nothing", "", sample);
    expect(unknown.status).toBe(404);
  });
});
