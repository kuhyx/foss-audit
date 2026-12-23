import { CHROME, FIRMWARE, ITEMS, makeAlternative, OWN_SCRIPT, PARTIAL, STEAM_GAME, UNRAR } from "../test/fixtures.ts";
import { buildBulkPrompt, buildItemPrompt } from "./claude-prompt.ts";
import { isNoteSized, isPromptCandidate, isResearchOnly, SHORTENED } from "./prompt-lines.ts";

describe("isPromptCandidate", () => {
  it("takes every item that is not plain FOSS", () => {
    expect(isPromptCandidate(CHROME)).toBe(true);
    expect(isPromptCandidate(PARTIAL)).toBe(true);
    expect(isPromptCandidate(OWN_SCRIPT)).toBe(false);
  });
});

describe("isResearchOnly", () => {
  it("stops firmware and Steam library items after the suggestion step", () => {
    expect(isResearchOnly({ ...FIRMWARE, reason: "firmware blob: amdgpu" })).toBe(true);
    expect(isResearchOnly(STEAM_GAME)).toBe(true);
    expect(isResearchOnly(CHROME)).toBe(false);
  });
});

describe("buildItemPrompt", () => {
  const prompt = buildItemPrompt(CHROME);

  it("is a backlog note: imperative title plus every labelled section", () => {
    expect(prompt.split("\n", 1)[0]).toBe("Replace google-chrome with a FOSS alternative");
    for (const heading of ["## what", "## where", "## known", "## must", "## done", "## verify"]) {
      expect(prompt).toContain(heading);
    }
  });

  it("carries the scan facts so the session does not have to rescan", () => {
    expect(prompt).toContain("`aur:google-chrome`");
    expect(prompt).toContain("custom:chrome");
    expect(prompt).toContain("https://www.google.com/chrome");
    expect(prompt).toContain("Chromium");
    expect(prompt).toContain("ungoogled-chromium-bin");
    expect(prompt).toContain("Google Sync");
    expect(prompt).toContain("`sudo pacman -Rns google-chrome` (do not run it)");
    expect(prompt).toContain("required by: nothing\n");
  });

  it("has the three steps, stops for a choice, and never removes the original", () => {
    expect(prompt).toMatch(/0\. research/u);
    expect(prompt).toMatch(/1\. suggest/u);
    expect(prompt).toMatch(/2\. install/u);
    expect(prompt).toMatch(/stop and ask me which one to install/u);
    expect(prompt).toMatch(/must not: remove, disable or uninstall google-chrome/u);
    expect(prompt).toContain("data/curated/");
  });

  it("names dependants and says when there is no curated entry", () => {
    const text = buildItemPrompt({ ...UNRAR, alternative: null, license: "", url: null });
    expect(text).toContain("required by: file-roller");
    expect(buildItemPrompt(STEAM_GAME)).toContain("required by: not tracked for steam");
    expect(text).toContain("curated alternatives: none yet");
    expect(text).toContain("licence: none found");
    expect(text).toContain("homepage: unknown");
  });

  it("lists curated names with their fit even when none is installed", () => {
    const text = buildItemPrompt({ ...CHROME, alternative: makeAlternative({ effort: "M", installed: [], names: [] }) });
    expect(text).toContain("curated alternatives: none named (fit: Drop-in, build-it effort: M");
    expect(text).not.toContain("already installed");
  });

  it("drops the install step for research-only items", () => {
    const text = buildItemPrompt(STEAM_GAME);
    expect(text.split("\n", 1)[0]).toBe("Research FOSS alternatives to Some Game");
    expect(text).not.toMatch(/2\. install/u);
    expect(text).toMatch(/research only/u);
  });

  it("bans the original once its replacement runs, except for research-only items", () => {
    const text = buildItemPrompt(CHROME);
    expect(text).toContain("- 2b. block: once the alternative runs, ban the original");
    expect(text).toContain("python -m foss_audit.banned ban '<name>' --reason");
    expect(text).toContain(`has a committed ban rule matching \`${CHROME.name}\``);
    expect(text).toMatch(/Skip it for items step 0 showed are FOSS after all/u);
    expect(text).toMatch(/enforced for pip\/uv\/uvx\/pipx\/poetry and pacman\/yay\/paru/u);
    expect(buildItemPrompt(STEAM_GAME)).not.toMatch(/2b\. block|ban rule/u);
  });

  it("handles a missing remove command and version", () => {
    const text = buildItemPrompt({ ...CHROME, removeCommand: null, version: null });
    expect(text).toContain("remove command: none known\n");
    expect(text).toContain("version: unknown");
  });
});

describe("buildBulkPrompt", () => {
  it("covers every candidate once and skips FOSS items", () => {
    const candidates = ITEMS.filter(isPromptCandidate);
    const text = buildBulkPrompt(ITEMS);
    expect(text.split("\n", 1)[0]).toBe(`Replace ${String(candidates.length)} non-FOSS items with FOSS alternatives`);
    for (const item of candidates) {
      expect(text).toContain(`### ${item.name} (\`${item.id}\`)`);
    }
    expect(text).not.toContain(`(\`${OWN_SCRIPT.id}\`)`);
    expect(text).toMatch(/one item at a time/u);
    expect(text).toMatch(/must not: remove, disable or uninstall any of them/u);
    expect(text).toContain("- 2b. block:");
    expect(text).toContain("still non-free has a committed ban rule");
  });

  // The summary view's "all non-FOSS" button: selection prompts must not
  // change a byte of it.
  it("is byte-identical to the pre-selection output", () => {
    expect(buildBulkPrompt(ITEMS)).toMatchSnapshot();
  });
});

describe("the 15 KB note cap", () => {
  it("cuts the longest lines of a single item only as far as needed", () => {
    const needed = Array.from({ length: 2000 }, (_, n) => `package-${String(n)}`);
    const text = buildItemPrompt({ ...CHROME, requiredBy: needed });
    expect(isNoteSized(text)).toBe(true);
    expect(text).toContain(SHORTENED);
    expect(text).toContain("package-100,");
    expect(text).toContain("- homepage: https://www.google.com/chrome");
    expect(buildItemPrompt(CHROME)).not.toContain(SHORTENED);
  });

  it.each([20, 60, 150, 400])("keeps every one of %i items in the bulk prompt", (n) => {
    const items = Array.from({ length: n }, (_, index) => ({ ...CHROME, id: `aur:app${String(index)}.`, reason: "e".repeat(900) }));
    const text = buildBulkPrompt(items);
    expect(isNoteSized(text)).toBe(true);
    expect(items.filter((item) => !text.includes(`app${item.id.slice(7)}`))).toEqual([]);
  });

  it("points to the saved list when not even the ids fit", () => {
    const items = Array.from({ length: 3000 }, (_, n) => ({ ...CHROME, id: `aur:app-${String(n)}` }));
    expect(buildBulkPrompt(items, "/x/list.txt")).toContain("3000 items: lines 1 to 3000 of `/x/list.txt`, one id per line.");
    expect(isNoteSized(buildBulkPrompt(items, "/x/list.txt"))).toBe(true);
    expect(buildBulkPrompt(items)).toContain("app-2999");
  });
});
