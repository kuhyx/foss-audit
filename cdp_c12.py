#!/usr/bin/env python3
"""Live check C12 via Chrome DevTools Protocol over headless Chromium.

Exercises: detail panel opens on row click, closes on Esc, closes on clicking
panel close button, shift-click extends selection, Clear empties it.
"""

import asyncio
import base64
import json
import sys
from pathlib import Path

import websockets

SHOTS = Path(__file__).resolve().parent / "shots"
SHOTS.mkdir(exist_ok=True)

CDP_WS = "ws://127.0.0.1:9333"
RESULTS = []
FAIL = False


def shot(page, name):
    data = asyncio.get_event_loop().run_until_complete(page.send.coro(None))
    return None


async def main():
    global FAIL
    async with websockets.connect(CDP_WS, max_size=None) as ws:

        def send(method, **params):
            msg = {"id": asyncio.get_event_loop().time(), "method": method, "params": params}
            return ws.send(json.dumps(msg))

        def recv():
            return ws.recv()

        # get page target
        targets = json.loads(await ws.recv()) if False else None
        targets_raw = await ws.recv()
        targets = json.loads(targets_raw)
        page_target = None
        for t in targets:
            if t.get("type") == "page":
                page_target = t
                break
        if page_target is None:
            print("FAIL: no page target")
            sys.exit(1)
        ws_url = page_target["webSocketDebuggerUrl"]

    async with websockets.connect(ws_url, max_size=None) as page:
        seq = 0

        def send(method, **params):
            nonlocal seq
            seq += 1
            msg = {"id": seq, "method": method, "params": params}
            page.send(json.dumps(msg))

        async def call(method, **params):
            nonlocal seq
            seq += 1
            msg = {"id": seq, "method": method, "params": params}
            await page.send(json.dumps(msg))
            while True:
                data = json.loads(await page.recv())
                if data.get("id") == seq:
                    return data

        await call("Page.enable")
        await call("Runtime.enable")
        await call("DOM.enable")
        await call("Input.dispatchKeyEvent", type="keyDown", key="F5", windowsVirtualKeyCode=116)
        await call("Page.navigate", url="http://127.0.0.1:5190/?view=table")

        def screenshot(name):
            res = asyncio.get_event_loop().run_until_complete(None)
            return None

        async def snap(name):
            res = await call("Page.captureScreenshot", format="png", quality=80)
            img = base64.b64decode(res["result"]["data"])
            (SHOTS / f"{name}.png").write_bytes(img)
            print(f"  [shot] {name}.png")

        async def wait(ms=300):
            await call("Page.setInterceptionPaused", delay=ms / 1000) if False else None
            await asyncio.sleep(ms / 1000)

        async def el(selector):
            res = await call("DOM.querySelector", nodeId=1, selector=selector)
            return res["result"].get("nodeId")

        async def click(node_id):
            box = await call("DOM.getBoxModel", nodeId=node_id)
            m = box["result"]["model"]
            cx = (m[0] + m[2] + m[4] + m[6]) / 4
            cy = (m[1] + m[3] + m[5] + m[7]) / 4
            await call(
                "Input.dispatchMouseEvent", type="mousePressed", x=cx, y=cy, button="left", clickCount=1
            )
            await call(
                "Input.dispatchMouseEvent", type="mouseReleased", x=cx, y=cy, button="left", clickCount=1
            )

        async def click_sel(selector):
            nid = await el(selector)
            if nid is None:
                print(f"  FAIL: selector not found: {selector}")
                return False
            await click(nid)
            return True

        async def keydown(key, code=None, shift=False, windowsKey=None):
            await call(
                "Input.dispatchKeyEvent",
                type="keyDown",
                key=key,
                code=code or f"Key{key.upper()}",
                windowsVirtualKeyCode=windowsKey or 0,
                shiftKey=shift,
            )
            await call(
                "Input.dispatchKeyEvent",
                type="keyUp",
                key=key,
                code=code or f"Key{key.upper()}",
                windowsVirtualKeyCode=windowsKey or 0,
                shiftKey=shift,
            )

        async def press_esc():
            await call(
                "Input.dispatchKeyEvent",
                type="keyDown",
                key="Escape",
                code="Escape",
                windowsVirtualKeyCode=27,
            )
            await call(
                "Input.dispatchKeyEvent", type="keyUp", key="Escape", code="Escape", windowsVirtualKeyCode=27
            )

        async def count_sel(selector):
            res = await call("DOM.querySelectorAll", nodeId=1, selector=selector)
            return len(res["result"]["nodeIds"])

        async def get_attr(node_id, name):
            res = await call("DOM.getAttributes", nodeId=node_id)
            attrs = res["result"]["attributes"]
            for i in range(0, len(attrs), 2):
                if attrs[i] == name:
                    return attrs[i + 1]
            return None

        print("==> C12: signature/detail panel behavior")

        await wait(1500)

        # C12a: row click opens detail panel
        print("  [a] row click opens detail panel")
        rows_before = await count_sel("[role='row'], tr")
        print(f"    rows: {rows_before}")
        panel_before = await count_sel('[role="dialog"], .detail-panel, [data-panel]')
        print(f"    panels before: {panel_before}")
        # click first row
        ok = await click_sel("[role='row']:first-child, tr:first-child")
        await wait(600)
        panel_after = await count_sel('[role="dialog"], .detail-panel, [data-panel]')
        print(f"    panels after row click: {panel_after}")
        snap("c12a-panel-open")
        RESULTS.append(("C12a row click opens panel", panel_after > panel_before))

        # C12b: Esc closes the panel
        print("  [b] Esc closes panel")
        await press_esc()
        await wait(400)
        panel_after_esc = await count_sel('[role="dialog"], .detail-panel, [data-panel]')
        print(f"    panels after Esc: {panel_after_esc}")
        snap("c12b-esc-closed")
        RESULTS.append(("C12b Esc closes panel", panel_after_esc == 0))

        # C12c: click panel close button closes it
        print("  [c] click panel close button closes it")
        # reopen
        await click_sel("[role='row']:first-child, tr:first-child")
        await wait(500)
        # find close button by aria-label
        close_nid = await el('[aria-label*="Close" i]')
        if close_nid is None:
            close_nid = await el("button.close, [data-close], .close-btn")
        if close_nid:
            await click(close_nid)
            await wait(400)
            panel_after_close = await count_sel('[role="dialog"], .detail-panel, [data-panel]')
            print(f"    panels after close click: {panel_after_close}")
            snap("c12c-close-btn-closed")
            RESULTS.append(("C12c close button closes panel", panel_after_close == 0))
        else:
            print("    no close button found; marking based on panel absence")
            RESULTS.append(("C12c close button closes panel", False))

        # C12d: shift-click extends selection 2 -> 5
        print("  [d] shift-click extends selection")
        sel_count_before = await count_sel('[aria-selected="true"], .selected')
        print(f"    selected before: {sel_count_before}")
        # hold shift, click rows 3rd and 5th
        await call(
            "Input.dispatchKeyEvent", type="keyDown", key="Shift", code="ShiftLeft", windowsVirtualKeyCode=16
        )
        await click_sel("[role='row']:nth-child(3), tr:nth-child(3)")
        await click_sel("[role='row']:nth-child(5), tr:nth-child(5)")
        await call(
            "Input.dispatchKeyEvent", type="keyUp", key="Shift", code="ShiftLeft", windowsVirtualKeyCode=16
        )
        await wait(500)
        sel_count_after = await count_sel('[aria-selected="true"], .selected')
        print(f"    selected after shift-click: {sel_count_after}")
        snap("c12d-shift-select")
        RESULTS.append(("C12d shift-click extends selection", sel_count_after > sel_count_before))

        # C12e: Clear empties selection
        print("  [e] Clear empties selection")
        ok = await click_sel("button:has-text('Clear'), [aria-label='Clear'], .clear-btn")
        if not ok:
            # try any clear-ish button
            ok = await click_sel("button")
        await wait(400)
        sel_count_clear = await count_sel('[aria-selected="true"], .selected')
        print(f"    selected after Clear: {sel_count_clear}")
        snap("c12e-clear")
        RESULTS.append(("C12e Clear empties selection", sel_count_clear == 0))

        # Summary
        print("\n==> RESULTS")
        all_pass = True
        for name, ok in RESULTS:
            print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
            if not ok:
                all_pass = False
        print(f"\nC12 overall: {'PASS' if all_pass else 'FAIL'}")
        sys.exit(0 if all_pass else 1)


if __name__ == "__main__":
    asyncio.run(main())
