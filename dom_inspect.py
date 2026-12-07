#!/usr/bin/env python3
import asyncio
import json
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
        line = await ws.recv()
        obj = json.loads(line)
        if obj.get("id") == msg["id"]:
            return obj


async def evaluate(ws, expr):
    res = await ws_cmd(
        ws, "Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True}
    )
    return res["result"]


async def main():
    pages = [t for t in list_targets() if t.get("type") == "page" and "5290" in t.get("url", "")]
    target = pages[0]
    async with websockets.connect(target["webSocketDebuggerUrl"]) as ws:
        await ws_cmd(ws, "Runtime.enable")

        # what is the DOM?
        out = await evaluate(
            ws,
            """
        (() => {
          const rows = document.querySelectorAll('[role=row], tr, [data-row]');
          const firstRows = [...rows].slice(0, 3).map(r => {
            const b = r.getBoundingClientRect();
            return {tag: r.tagName, role: r.getAttribute('role'), x: b.x, y: b.y, w: b.width, h: b.height, text: (r.textContent||'').slice(0,60)};
          });
          const dialog = document.querySelector('[role=dialog]');
          return {rowCount: rows.length, firstRows, hasDialog: !!dialog, dialogHTML: dialog ? dialog.outerHTML.slice(0,200) : null};
        })()
        """,
        )
        print(json.dumps(out, indent=2))


asyncio.run(main())
