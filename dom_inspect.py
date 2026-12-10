#!/usr/bin/env python3
"""Print the first table rows and the open dialog of the foss-audit UI, as JSON.

Usage: python3 dom_inspect.py [UI port, default 5290] with Chromium on CDP port 9333.
"""

from __future__ import annotations

import asyncio
import json
import sys

from cdp_helper import connect_page, say

DEFAULT_PORT = 5290
INSPECT = """
(() => {
  const rows = document.querySelectorAll('[role=row], tr, [data-row]');
  const firstRows = [...rows].slice(0, 3).map(r => {
    const b = r.getBoundingClientRect();
    return {tag: r.tagName, role: r.getAttribute('role'), x: b.x, y: b.y, w: b.width, h: b.height,
            text: (r.textContent || '').slice(0, 60)};
  });
  const dialog = document.querySelector('dialog[open], [role=dialog]');
  return {rowCount: rows.length, firstRows, hasDialog: !!dialog,
          dialogHTML: dialog ? dialog.outerHTML.slice(0, 200) : null};
})()
"""


async def main(port: int) -> None:
    """Print what INSPECT finds on the UI at `port`."""
    cdp = await connect_page(port)
    try:
        say(json.dumps(await cdp.js(INSPECT), indent=2))
    finally:
        await cdp.ws.close()


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_PORT))
