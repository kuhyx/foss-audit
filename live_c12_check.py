#!/usr/bin/env python3
"""
Live check for C12: detail panel (signature) closes via Escape key and Close button.
Drives headless Chromium over CDP against the worktree instance on 127.0.0.1:5290.
"""

import asyncio
import json
import sys
import urllib.request

import websockets

CDP = 9333
_counter = [0]


def list_targets():
    with urllib.request.urlopen(f"http://127.0.0.1:{CDP}/json") as r:
        return json.load(r)


async def ws_cmd(ws, method, params=None):
    _counter[0] += 1
    msg = {"id": _counter[0], "method": method}
    if params:
        msg["params"] = params
    await ws.send(json.dumps(msg))
    while True:
        raw = await asyncio.wait_for(ws.recv(), timeout=15)
        msg = json.loads(raw)
        if msg.get("id") == _counter[0]:
            if "error" in msg:
                raise RuntimeError(f"{method} -> {msg['error']}")
            return msg.get("result", {})


async def js(ws, expr):
    res = await ws_cmd(
        ws, "Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True}
    )
    return res.get("result", {}).get("value")


async def find_row(ws):
    """Return {x,y,label} for a clickable data row, or None."""
    return await js(
        ws,
        """
    (() => {
      const rows = [...document.querySelectorAll('[role="row"], .row, tr')];
      const dataRows = rows.filter(r => {
        const name = r.querySelector('a, .name, [data-name], td:nth-child(2), th:nth-child(2)');
        return name && name.textContent.trim() !== 'Name';
      });
      if (!dataRows.length) return null;
      const row = dataRows[1] || dataRows[0];
      const rect = row.getBoundingClientRect();
      const name = row.querySelector('a, .name, [data-name], td:nth-child(2), th:nth-child(2)');
      return {x: rect.x + rect.width/2, y: rect.y + rect.height/2,
              label: (name && name.textContent.trim()) || 'row'};
    })()
    """,
    )


async def find_close_btn(ws):
    """Return {x,y} for the 'Close details' button, or None."""
    return await js(
        ws,
        """
    (() => {
      const btns = [...document.querySelectorAll('button[aria-label], button[title]')];
      const close = btns.find(b => /close/i.test(b.getAttribute('aria-label')||'') || /close/i.test(b.title||''));
      if (!close) return null;
      const rect = close.getBoundingClientRect();
      return {x: rect.x + rect.width/2, y: rect.y + rect.height/2,
              label: close.getAttribute('aria-label')||close.title};
    })()
    """,
    )


async def check_panel(ws):
    return await js(
        ws,
        """
    (() => {
      const dlg = document.querySelector('dialog[aria-label="Details"]');
      if (!dlg) return {open: false, title: null};
      const title = document.getElementById('panel-title');
      return {open: dlg.hasAttribute('open'), title: title ? title.textContent.trim() : null};
    })()
    """,
    )


async def shot(ws, path):
    res = await ws_cmd(ws, "Page.captureScreenshot", {"format": "png"})
    import base64

    data = base64.b64decode(res["data"])
    with open(path, "wb") as f:
        f.write(data)
    print(f"  screenshot: {path}")


async def click(ws, x, y):
    await ws_cmd(
        ws,
        "Input.dispatchMouseEvent",
        {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1},
    )
    await ws_cmd(
        ws,
        "Input.dispatchMouseEvent",
        {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1},
    )


async def press_escape(ws):
    await ws_cmd(
        ws,
        "Input.dispatchKeyEvent",
        {"type": "keyDown", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27},
    )
    await ws_cmd(
        ws,
        "Input.dispatchKeyEvent",
        {"type": "keyUp", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27},
    )


def save_page(url):
    return [
        t["webSocketDebuggerUrl"]
        for t in list_targets()
        if t.get("type") == "page" and "5290" in t.get("url", "")
    ]


async def main():
    targets = [
        t["webSocketDebuggerUrl"]
        for t in list_targets()
        if t.get("type") == "page" and "5290" in t.get("url", "")
    ]
    if not targets:
        print("ERROR: no 5290 page target")
        sys.exit(2)
    ws_url = targets[0]
    print(f"Connecting to: {ws_url}")

    async with websockets.connect(ws_url, max_size=2**26, ping_interval=None) as ws:
        await ws_cmd(ws, "Runtime.enable")
        await ws_cmd(ws, "DOM.enable")
        await ws_cmd(ws, "Page.enable")

        # Navigate to ensure we're on the table view
        await js(ws, "location.href = 'http://127.0.0.1:5290/?view=table'")
        await asyncio.sleep(3)

        # Ensure table view
        await js(ws, "document.querySelector('[data-view-button=\"table\"]')?.click()")
        await asyncio.sleep(1)

        # --- Step 1: click a row to open the detail panel ---
        row = await find_row(ws)
        if not row:
            print("ERROR: no data row found")
            sys.exit(1)
        print(f"Clicking row: {row['label']} at ({row['x']:.0f},{row['y']:.0f})")
        await click(ws, row["x"], row["y"])
        await asyncio.sleep(1)

        panel1 = await check_panel(ws)
        print(f"After row click: panel open={panel1['open']}, title={panel1.get('title')}")

        if not panel1["open"]:
            print("ERROR: detail panel did not open")
            sys.exit(1)
        await shot(
            ws, "/home/kuhy/.cache/todoImplementer/a0aa663f-0/children/a0aa663f-1/shots/c12_panel_open.png"
        )

        # --- Step 2: press Escape to close the panel ---
        print("Pressing Escape...")
        await press_escape(ws)
        await asyncio.sleep(1)

        panel2 = await check_panel(ws)
        print(f"After Escape: panel open={panel2['open']}")

        esc_ok = not panel2["open"]
        print(f"C12 Escape close: {'PASS' if esc_ok else 'FAIL'}")

        # --- Step 3: click a row again, then click the Close button ---
        row2 = await find_row(ws)
        if not row2:
            print("ERROR: no data row for step 3")
            sys.exit(1)
        print(f"Clicking row: {row2['label']} at ({row2['x']:.0f},{row2['y']:.0f})")
        await click(ws, row2["x"], row2["y"])
        await asyncio.sleep(1)

        panel3 = await check_panel(ws)
        print(f"After row click (step3): panel open={panel3['open']}, title={panel3.get('title')}")

        if not panel3["open"]:
            print("ERROR: panel did not re-open")
            sys.exit(1)

        close_btn = await find_close_btn(ws)
        print(f"Close button: {close_btn}")
        if close_btn:
            print(f"Clicking Close button at ({close_btn['x']:.0f},{close_btn['y']:.0f})")
            await click(ws, close_btn["x"], close_btn["y"])
            await asyncio.sleep(1)

            panel4 = await check_panel(ws)
            print(f"After Close button click: panel open={panel4['open']}")
            btn_ok = not panel4["open"]
            print(f"C12 Close button: {'PASS' if btn_ok else 'FAIL'}")
        else:
            print("FAIL: no close button found")
            btn_ok = False

        # --- Step 4: Escape again from main (no panel open) ---
        await press_escape(ws)
        await asyncio.sleep(0.5)
        panel5 = await check_panel(ws)
        print(f"Escape with no panel open: panel open={panel5['open']} (should be false, no crash)")

        print()
        print("=== SUMMARY ===")
        print(f"  C12 Esc close:    {'PASS' if esc_ok else 'FAIL'}")
        print(f"  C12 Close button: {'PASS' if btn_ok else 'FAIL'}")

        sys.exit(0 if (esc_ok and btn_ok) else 1)


if __name__ == "__main__":
    asyncio.run(main())
