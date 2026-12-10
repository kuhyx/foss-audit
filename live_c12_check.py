#!/usr/bin/env python3
"""Live check for C12: the detail panel closes on Escape and on its Close button,
and Escape with no panel open changes nothing.

Usage: python3 live_c12_check.py [UI port, default 5290] with Chromium on CDP
port 9333. Screenshots land in shots/. Exit 0 when both closes pass.
"""

from __future__ import annotations

import asyncio
import sys
from typing import Any

from cdp_helper import Cdp, connect_page, say

DEFAULT_PORT = 5290
FIND_ROW = """
(() => {
  const rows = [...document.querySelectorAll('.row[role="row"]')];
  const row = rows[1] || rows[0];
  if (!row) return null;
  const cell = row.querySelectorAll('[role="cell"]')[1] || row;
  const rect = cell.getBoundingClientRect();
  return {x: rect.x + rect.width / 2, y: rect.y + rect.height / 2, label: cell.textContent.trim() || 'row'};
})()
"""
FIND_CLOSE = """
(() => {
  const close = [...document.querySelectorAll('button[aria-label], button[title]')]
    .find(b => /close/i.test(b.getAttribute('aria-label') || '') || /close/i.test(b.title || ''));
  if (!close) return null;
  const rect = close.getBoundingClientRect();
  return {x: rect.x + rect.width / 2, y: rect.y + rect.height / 2,
          label: close.getAttribute('aria-label') || close.title};
})()
"""
PANEL = """
(() => {
  const dialog = document.querySelector('dialog[open]');
  const title = document.getElementById('panel-title');
  return {open: dialog !== null, title: dialog && title ? title.textContent.trim() : null};
})()
"""


def verdict(ok: bool) -> str:
    """PASS or FAIL."""
    return "PASS" if ok else "FAIL"


async def open_row(cdp: Cdp) -> dict[str, Any]:
    """Click a data row and return the panel state; exits 1 when no row or no panel."""
    row = await cdp.js(FIND_ROW)
    if not row:
        say("ERROR: no data row found")
        sys.exit(1)
    say(f"Clicking row: {row['label']} at ({row['x']:.0f},{row['y']:.0f})")
    await cdp.click(row["x"], row["y"])
    await asyncio.sleep(1)
    panel: dict[str, Any] = await cdp.js(PANEL)
    say(f"After row click: panel open={panel['open']}, title={panel['title']}")
    if not panel["open"]:
        say("ERROR: detail panel did not open")
        sys.exit(1)
    return panel


async def escape_closes(cdp: Cdp) -> bool:
    """Step 2: Escape closes the open panel."""
    say("Pressing Escape...")
    await cdp.escape()
    await asyncio.sleep(1)
    panel = await cdp.js(PANEL)
    say(f"After Escape: panel open={panel['open']}")
    say(f"C12 Escape close: {verdict(not panel['open'])}")
    return not panel["open"]


async def button_closes(cdp: Cdp) -> bool:
    """Step 3: the Close button closes the open panel."""
    close = await cdp.js(FIND_CLOSE)
    say(f"Close button: {close}")
    if not close:
        say("FAIL: no close button found")
        return False
    say(f"Clicking Close button at ({close['x']:.0f},{close['y']:.0f})")
    await cdp.click(close["x"], close["y"])
    await asyncio.sleep(1)
    panel = await cdp.js(PANEL)
    say(f"After Close button click: panel open={panel['open']}")
    say(f"C12 Close button: {verdict(not panel['open'])}")
    return not panel["open"]


async def main(port: int) -> bool:
    """Both closes on the UI at `port`; True when both pass."""
    cdp = await connect_page(port)
    try:
        await cdp.js(f"location.href = 'http://127.0.0.1:{port}/?view=table'")
        await asyncio.sleep(3)
        await open_row(cdp)
        await cdp.screenshot("c12_panel_open")
        esc_ok = await escape_closes(cdp)
        await open_row(cdp)
        btn_ok = await button_closes(cdp)
        # Step 4: Escape with nothing open must not throw or open anything.
        await cdp.escape()
        await asyncio.sleep(0.5)
        panel = await cdp.js(PANEL)
        say(f"Escape with no panel open: panel open={panel['open']} (should be false, no crash)")
    finally:
        await cdp.ws.close()
    say()
    say("=== SUMMARY ===")
    say(f"  C12 Esc close:    {verdict(esc_ok)}")
    say(f"  C12 Close button: {verdict(btn_ok)}")
    return esc_ok and btn_ok


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_PORT)) else 1)
