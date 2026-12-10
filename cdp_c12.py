#!/usr/bin/env python3
"""Live check C12 over the Chrome DevTools Protocol: the detail panel opens on a
row click and closes on Esc and on its Close button; shift-click extends the
checkbox selection; Clear empties it.

Usage: python3 cdp_c12.py [UI port, default 5190] with Chromium on CDP port 9333
(full_c12.sh starts both). Screenshots land in shots/. Exit 0 when all pass.
"""

from __future__ import annotations

import asyncio
import sys

from cdp_helper import SHIFT, Cdp, center, connect_page, say

PANEL = "document.querySelectorAll('dialog[open]').length"
CHECKED = "document.querySelectorAll('.row[role=row] input.check:checked').length"
CLOSE = "document.querySelector('button[aria-label^=\"Close details\"]')"
CLEAR = "document.querySelector('button[aria-label=\"Clear\"]')"
DEFAULT_PORT = 5190
SHIFT_FROM, SHIFT_TO = 2, 5


def row_cell(n: int) -> str:
    """JS for the name cell of data row `n` (0-based)."""
    return f"document.querySelectorAll('.row[role=row]')[{n}]?.querySelectorAll('[role=cell]')[1]"


def row_check(n: int) -> str:
    """JS for the checkbox of data row `n` (0-based)."""
    return f"document.querySelectorAll('.row[role=row] input.check')[{n}]"


async def count(cdp: Cdp, expression: str) -> int:
    """A count the page computes."""
    return int(await cdp.js(expression))


async def settle(seconds: float = 0.5) -> None:
    """Let the UI react before the next look."""
    await asyncio.sleep(seconds)


async def open_panel(cdp: Cdp) -> bool:
    """C12a: a row click opens the detail panel."""
    before = await count(cdp, PANEL)
    await cdp.click_at(center(row_cell(1)))
    await settle()
    after = await count(cdp, PANEL)
    say(f"    panels before: {before}, after row click: {after}")
    await cdp.screenshot("c12a-panel-open")
    return after > before


async def esc_closes(cdp: Cdp) -> bool:
    """C12b: Esc closes the panel."""
    await cdp.escape()
    await settle()
    after = await count(cdp, PANEL)
    say(f"    panels after Esc: {after}")
    await cdp.screenshot("c12b-esc-closed")
    return after == 0


async def close_button_closes(cdp: Cdp) -> bool:
    """C12c: the panel's Close button closes it."""
    await cdp.click_at(center(row_cell(1)))
    await settle()
    if not await cdp.click_at(center(CLOSE)):
        say("    no Close button found")
        return False
    await settle()
    after = await count(cdp, PANEL)
    say(f"    panels after Close click: {after}")
    await cdp.screenshot("c12c-close-btn-closed")
    return after == 0


async def shift_extends(cdp: Cdp) -> bool:
    """C12d: checking a row, then shift-clicking a later one, checks the whole range."""
    await cdp.click_at(center(row_check(SHIFT_FROM)))
    await settle(0.3)
    await cdp.click_at(center(row_check(SHIFT_TO)), modifiers=SHIFT)
    await settle()
    checked = await count(cdp, CHECKED)
    say(f"    checked after shift-click: {checked}")
    await cdp.screenshot("c12d-shift-select")
    return checked == SHIFT_TO - SHIFT_FROM + 1


async def clear_empties(cdp: Cdp) -> bool:
    """C12e: Clear empties the selection."""
    if not await cdp.click_at(center(CLEAR)):
        say("    no Clear button found")
        return False
    await settle()
    checked = await count(cdp, CHECKED)
    say(f"    checked after Clear: {checked}")
    await cdp.screenshot("c12e-clear")
    return checked == 0


STEPS = (
    ("C12a row click opens panel", open_panel),
    ("C12b Esc closes panel", esc_closes),
    ("C12c close button closes panel", close_button_closes),
    ("C12d shift-click extends selection", shift_extends),
    ("C12e Clear empties selection", clear_empties),
)


async def check(port: int) -> bool:
    """Run every step against the UI on `port`; True when all pass."""
    cdp = await connect_page(port)
    try:
        await cdp.reload()
        await settle(1.5)
        say(f"==> C12: detail panel and selection on 127.0.0.1:{port}")
        results = []
        for name, step in STEPS:
            say(f"  {name}")
            results.append((name, await step(cdp)))
    finally:
        await cdp.ws.close()
    say("\n==> RESULTS")
    for name, ok in results:
        say(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    passed = all(ok for _, ok in results)
    say(f"\nC12 overall: {'PASS' if passed else 'FAIL'}")
    return passed


def run(port: int) -> None:
    """Exit 0 when every C12 step passes on `port`, 1 otherwise."""
    sys.exit(0 if asyncio.run(check(port)) else 1)


if __name__ == "__main__":
    run(int(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_PORT)
