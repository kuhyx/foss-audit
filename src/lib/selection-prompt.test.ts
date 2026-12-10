import { CHROME, FIRMWARE, ITEMS, makeItem, PARTIAL, STEAM_GAME, UNRAR } from "../test/fixtures.ts";
import { buildBulkPrompt } from "./claude-prompt.ts";
import { buildSelectionPrompt, groupItems, LINE_CHARS, MAX_PROMPT_BYTES } from "./selection-prompt.ts";

const BASH = makeItem();
const CHROME_BETA = { ...CHROME, id: "aur:google-chrome-beta", name: "google-chrome-beta" };

function maven(artifact: string, group = "com.google.android.gms") {
  return makeItem({ name: `${group}:${artifact}`, removeCommand: null, source: "maven-cache", verdict: "nonfree" });
}

function npm(name: string) {
  return makeItem({ name, source: "npm-cache", verdict: "nonfree" });
}

function headings(text: string): string[] {
  return text.split("\n").filter((line) => line.startsWith("### "));
}

describe("groupItems", () => {
  it("groups by shared curated alternative first, then namespace, else alone", () => {
    const gmsBase = maven("play-services-base");
    const gmsAds = maven("play-services-ads");
    const firebase = maven("firebase-core", "com.google.firebase");
    const groups = groupItems([CHROME, gmsBase, npm("@sentry/core"), CHROME_BETA, gmsAds, firebase, npm("@sentry/node"), UNRAR]);
    expect(groups.map((group) => [group.label, group.items.map((item) => item.name)])).toEqual([
      ["shared alternative Chromium, Firefox", ["google-chrome", "google-chrome-beta"]],
      ["namespace com.google.android.gms", ["com.google.android.gms:play-services-base", "com.google.android.gms:play-services-ads"]],
      ["namespace @sentry", ["@sentry/core", "@sentry/node"]],
      ["com.google.firebase:firebase-core", ["com.google.firebase:firebase-core"]],
      ["unrar", ["unrar"]],
    ]);
  });

  it("does not group by an alternative only one item has, or one with no names", () => {
    const unnamed = { ...UNRAR, alternative: { ...UNRAR.alternative!, names: [] } };
    const unnamed2 = { ...unnamed, id: "pacman:unrar2", name: "unrar2" };
    expect(groupItems([CHROME, unnamed, unnamed2]).map((group) => group.items.length)).toEqual([1, 1, 1]);
  });
});

describe("buildSelectionPrompt", () => {
  const prompt = buildSelectionPrompt([CHROME, BASH, CHROME_BETA]);

  it("is a backlog note that counts what to replace and what is already FOSS", () => {
    expect(prompt.split("\n", 1)[0]).toBe("Work through 3 selected items: 2 to replace, 1 already FOSS");
    for (const heading of ["## what", "## where", "## must", "## done", "## verify", "## known"]) {
      expect(prompt).toContain(heading);
    }
  });

  it("puts the gate once per group and keeps research, suggest, install", () => {
    expect(headings(prompt)).toEqual([
      "### Group 1 of 1: shared alternative Chromium, Firefox (2 items)",
      "### already FOSS: confirm it is still used; if not, print its remove command",
    ]);
    expect(prompt).toMatch(/one group at a time/u);
    expect(prompt).toMatch(/whole group/u);
    expect(prompt).toMatch(/0\. research/u);
    expect(prompt).toMatch(/2\. install/u);
    expect(prompt).toContain("#### google-chrome (`aur:google-chrome`): research, suggest, install");
  });

  it("lists FOSS items with their facts but no research or install steps", () => {
    const foss = prompt.slice(prompt.indexOf("### already FOSS"));
    expect(foss).toContain("#### bash (`pacman:bash`)\n");
    expect(foss).toContain("- id: `pacman:bash`, source: pacman, version: 5.2.0-1");
    expect(foss).toContain("- remove command: `sudo pacman -Rns bash` (do not run it)");
    expect(foss).not.toMatch(/research|install it/u);
  });

  it("carries every fact line, plus removeVia when it is set", () => {
    const text = buildSelectionPrompt([{ ...UNRAR, removeVia: "~/src/sufler via torch" }, PARTIAL]);
    expect(text).toContain("- required by: file-roller");
    expect(text).toContain("- licence: custom:unrar");
    expect(text).toContain("- remove command: `sudo pacman -Rns unrar` (do not run it)\n- remove via: ~/src/sufler via torch");
    expect(text).toContain("#### unar (`pacman:unar`): research, suggest, install");
    expect(text.match(/remove via:/gu)).toHaveLength(1);
  });

  it("keeps the must-not rules", () => {
    expect(prompt).toMatch(/must not: remove, disable or uninstall any of them/u);
    expect(prompt).toMatch(/must not: install anything for a group before I have picked/u);
  });

  it("marks research-only items inside a group", () => {
    const text = buildSelectionPrompt([STEAM_GAME, FIRMWARE]);
    expect(text).toContain("#### Some Game (`steam:Some Game`): research only");
    expect(text).toContain("### Group 2 of 2: linux-firmware");
    expect(text.split("\n", 1)[0]).toBe("Work through 2 selected items: 2 to replace, 0 already FOSS");
    expect(text).not.toContain("### already FOSS");
  });

  it("asks for a ban rule on whatever stays non-free after the install", () => {
    expect(prompt).toContain("- 2b. block: once the alternative runs, ban the original");
    expect(prompt).toContain("still non-free has a committed ban rule in data/curated/30-banned.json");
  });

  it("drops the replace steps when only FOSS items are selected", () => {
    const text = buildSelectionPrompt([BASH]);
    expect(text).toContain("### already FOSS");
    expect(text).not.toMatch(/0\. research|### Group|2b\. block/u);
    expect(text).toMatch(/must not: remove, disable or uninstall any of them/u);
  });
});

describe("unranked items", () => {
  const RANK_STEP = /3\. rank/u;

  it("add a rank step that fills every column and inserts the id into the ranking lists", () => {
    const text = buildSelectionPrompt([CHROME, PARTIAL]);
    expect(text).toMatch(RANK_STEP);
    expect(text).toContain("version, licence, homepage, alternative, fit, effort, lock-in");
    expect(text).toContain("`ranking.fit` and `ranking.effort`");
    expect(text).toContain("data/curated/");
    expect(text).toContain("`ranking.reasons`");
    expect(text).toMatch(/renumber nothing by hand/u);
    expect(text.match(/- unranked: yes/gu)).toHaveLength(1);
    expect(text).toContain("every unranked item is in `ranking.fit` and `ranking.effort`");
  });

  it("leave the prompt without a rank step when every item is ranked or already FOSS", () => {
    const text = buildSelectionPrompt([CHROME, BASH]);
    expect(text).not.toMatch(RANK_STEP);
    expect(text).not.toContain("unranked");
  });

  it("do not touch the summary view's bulk prompt", () => {
    expect(buildBulkPrompt([PARTIAL])).not.toContain("unranked");
  });
});

describe("the summary view's bulk prompt", () => {
  it("still covers only the non-FOSS items", () => {
    const text = buildBulkPrompt(ITEMS);
    expect(text).not.toContain("already FOSS");
    expect(text).not.toContain("(`pacman:bash`)");
  });
});

describe("the 15 KB note cap", () => {
  const encoder = new TextEncoder();
  const bytes = (text: string): number => encoder.encode(text).length;
  const long = (n: number) =>
    makeItem({ id: `pacman:big${String(n)}`, name: `big${String(n)}`, reason: "e".repeat(2000), verdict: "nonfree" });

  it("cuts a long fact line and names a shared alternative once per group", () => {
    const text = buildSelectionPrompt([{ ...CHROME, reason: "x".repeat(5000) }, CHROME_BETA]);
    expect(text).not.toContain("x".repeat(LINE_CHARS));
    expect(text).toContain("…");
    expect(text.match(/- curated alternatives:/gu)).toHaveLength(1);
    expect(headings(text)[0]).toBe("### Group 1 of 1: shared alternative Chromium, Firefox (2 items)");
  });

  it("keeps the first items of a selection over 15 KB and says how many were left out", () => {
    const items = Array.from({ length: 200 }, (_, n) => long(n));
    const text = buildSelectionPrompt(items);
    expect(bytes(text)).toBeLessThanOrEqual(MAX_PROMPT_BYTES);
    const kept = text.match(/^#### /gmu)?.length ?? 0;
    expect(kept).toBeGreaterThan(5);
    expect(text).toContain(`### ${String(200 - kept)} more selected items left out`);
    expect(text.split("\n", 1)[0]).toBe(`Work through ${String(kept)} selected items: ${String(kept)} to replace, 0 already FOSS`);
  });

  it("leaves a small selection whole", () => {
    expect(buildSelectionPrompt([CHROME, BASH])).not.toContain("left out");
  });
});
