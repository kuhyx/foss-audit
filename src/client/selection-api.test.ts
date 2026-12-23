import { buildBulkPrompt } from "../lib/claude-prompt.ts";
import { isNoteSized } from "../lib/prompt-lines.ts";
import { buildSelectionPrompt } from "../lib/selection-prompt.ts";
import { CHROME, makeItem } from "../test/fixtures.ts";
import { respond } from "../test/route.ts";
import { fitPrompt } from "./selection-api.ts";

const FILE = "/home/kuhy/.local/share/foss-audit/selections/ab.txt";
const FOSS = Array.from({ length: 3000 }, (_, n) => makeItem({ name: `package-${String(n)}` }));

function stub(reply: Response) {
  const mock = vi.fn<typeof fetch>().mockResolvedValue(reply);
  vi.stubGlobal("fetch", mock);
  return mock;
}

describe("fitPrompt", () => {
  it("asks the server for nothing while every id fits in the note", async () => {
    const mock = stub(respond({ path: FILE }));
    expect(await fitPrompt([CHROME], buildSelectionPrompt)).toBe(buildSelectionPrompt([CHROME]));
    expect(mock).not.toHaveBeenCalled();
  });

  it("saves the ids, the items to replace first, and names their lines", async () => {
    const mock = stub(respond({ path: FILE }));
    const text = await fitPrompt([...FOSS, CHROME], buildSelectionPrompt);
    const [url, init] = mock.mock.calls[0]!;
    const { ids } = JSON.parse(init!.body as string) as { ids: string[] };
    expect(url).toBe("/api/selection");
    expect(ids).toEqual([CHROME.id, ...FOSS.map((item) => item.id)]);
    expect(text).toContain(`3000 items: lines 2 to 3001 of \`${FILE}\`, one id per line.`);
    expect(text).toContain("#### google-chrome (`aur:google-chrome`)");
    expect(isNoteSized(text)).toBe(true);
  });

  it("does the same for the summary view's prompt", async () => {
    stub(respond({ path: FILE }));
    const text = await fitPrompt(FOSS.map((item) => ({ ...item, verdict: "nonfree" as const })), buildBulkPrompt);
    expect(text).toContain(`3000 items: lines 1 to 3000 of \`${FILE}\``);
    expect(isNoteSized(text)).toBe(true);
  });

  it("names every id itself where there is no disk (the browser version)", async () => {
    stub(respond({ path: null }));
    const text = await fitPrompt(FOSS, buildSelectionPrompt);
    expect(text).toContain("package-0, package-1,");
    expect(text).toContain("package-2999");
  });

  it("rejects when the ids could not be saved", async () => {
    stub(respond({ error: "disk full" }, 500));
    await expect(fitPrompt(FOSS, buildSelectionPrompt)).rejects.toThrow("HTTP 500 from /api/selection");
  });
});
