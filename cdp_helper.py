import asyncio
import json
import urllib.request

import websockets

CDP = 9333
_counter = [0]


def http_json(path):
    with urllib.request.urlopen(f"http://127.0.0.1:{CDP}{path}") as r:
        return json.load(r)


async def ws_cmd(ws, method, params=None):
    _counter[0] += 1
    msg = {"id": _counter[0], "method": method}
    if params:
        msg["params"] = params
    await ws.send(json.dumps(msg))
    while True:
        raw = await ws.recv()
        d = json.loads(raw)
        if d.get("id") == _counter[0]:
            if "error" in d:
                raise RuntimeError(method + ": " + str(d["error"]))
            return d.get("result", {})


async def get_page_ws(url_substr="5290"):
    bws = http_json("/json/version")["webSocketDebuggerUrl"]
    async with websockets.connect(bws, max_size=None) as bws_conn:
        await ws_cmd(bws_conn, "Target.setDiscoverTargets", {"discover": True})
        targets = http_json("/json")
        pages = [t for t in targets if t["type"] == "page" and url_substr in t.get("url", "")]
        if not pages:
            await ws_cmd(bws_conn, "Target.createTarget", {"url": "http://127.0.0.1:5290/?view=table"})
            for _ in range(20):
                await asyncio.sleep(0.3)
                targets = http_json("/json")
                pages = [t for t in targets if t["type"] == "page" and url_substr in t.get("url", "")]
                if pages:
                    break
        return pages[0]["webSocketDebuggerUrl"]


async def connect_page():
    url = await get_page_ws()
    ws = await websockets.connect(url, max_size=None)
    await ws_cmd(ws, "Page.enable")
    await ws_cmd(ws, "Runtime.enable")
    await ws_cmd(ws, "DOM.enable")
    return ws


async def reload_page(ws):
    await ws_cmd(ws, "Page.reload", {"ignoreCache": True})
    for _ in range(20):
        await asyncio.sleep(0.3)
        r = await ws_cmd(ws, "Runtime.evaluate", {"expression": "document.readyState", "returnByValue": True})
        if r["result"]["value"] == "complete":
            break


async def eval_js(ws, expr):
    r = await ws_cmd(ws, "Runtime.evaluate", {"expression": expr, "returnByValue": True})
    if "exceptionDetails" in r:
        raise RuntimeError("JS exception: " + str(r["exceptionDetails"])[:500])
    return r["result"].get("value")
