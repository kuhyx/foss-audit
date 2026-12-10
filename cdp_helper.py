"""Shared Chrome DevTools Protocol helpers for the root C12 debug scripts.

They drive a Chromium started with `--remote-debugging-port=9333` (see
full_c12.sh) and need the `websockets` package, which the system python3 has
and .venv does not: run them as `python3 <script>.py`.
"""

from __future__ import annotations

import asyncio
import base64
import json
import sys
import urllib.request
from pathlib import Path
from typing import Any

import websockets
from websockets.asyncio.client import ClientConnection

CDP = 9333
SHOTS = Path(__file__).resolve().parent / "shots"
REPLY_TIMEOUT = 15
SHIFT = 8
PAGE_WAIT_TRIES = 20


def say(line: str = "") -> None:
    """One line of script output."""
    sys.stdout.write(f"{line}\n")
    sys.stdout.flush()


def http_json(path: str) -> Any:
    """A DevTools HTTP endpoint (/json, /json/version) as parsed JSON."""
    with urllib.request.urlopen(f"http://127.0.0.1:{CDP}{path}") as response:
        return json.load(response)


def center(selector_js: str) -> str:
    """JS for the {x, y} centre of the element `selector_js` evaluates to, or null."""
    return (
        f"(() => {{ const e = {selector_js}; if (!e) return null; const r = e.getBoundingClientRect();"
        " return {x: r.x + r.width / 2, y: r.y + r.height / 2}; })()"
    )


def page_urls(url_part: str) -> list[str]:
    """Websocket URLs of the open pages whose URL contains `url_part`."""
    targets = http_json("/json")
    pages = [t for t in targets if t["type"] == "page" and url_part in t.get("url", "")]
    return [t["webSocketDebuggerUrl"] for t in pages]


class Cdp:
    """One page websocket: numbered commands, each awaited until its reply."""

    def __init__(self, ws: ClientConnection) -> None:
        self.ws = ws
        self.counter = 0

    async def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Send `method` and return its result; a CDP error raises."""
        self.counter += 1
        sent = self.counter
        message: dict[str, Any] = {"id": sent, "method": method}
        if params:
            message["params"] = params
        await self.ws.send(json.dumps(message))
        while True:
            reply = json.loads(await asyncio.wait_for(self.ws.recv(), timeout=REPLY_TIMEOUT))
            if reply.get("id") == sent:
                if "error" in reply:
                    raise RuntimeError(f"{method}: {reply['error']}")
                result: dict[str, Any] = reply.get("result", {})
                return result

    async def js(self, expression: str) -> Any:
        """The value of a page expression (promises awaited); a JS exception raises."""
        params = {"expression": expression, "returnByValue": True, "awaitPromise": True}
        result = await self.call("Runtime.evaluate", params)
        if "exceptionDetails" in result:
            raise RuntimeError("JS exception: " + str(result["exceptionDetails"])[:500])
        return result["result"].get("value")

    async def click(self, x: float, y: float, modifiers: int = 0) -> None:
        """A left click at page coordinates; `modifiers` is CDP's bit mask (SHIFT = 8)."""
        for kind in ("mousePressed", "mouseReleased"):
            params = {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1, "modifiers": modifiers}
            await self.call("Input.dispatchMouseEvent", params)

    async def click_at(self, center_js: str, modifiers: int = 0) -> bool:
        """Click the centre of the element `center_js` evaluates to ({x, y} or null)."""
        point = await self.js(center_js)
        if point is None:
            return False
        await self.click(point["x"], point["y"], modifiers)
        return True

    async def key(self, key: str, code: str, virtual_key: int) -> None:
        """Press and release one key."""
        for kind in ("keyDown", "keyUp"):
            params = {"type": kind, "key": key, "code": code, "windowsVirtualKeyCode": virtual_key}
            await self.call("Input.dispatchKeyEvent", params)

    async def escape(self) -> None:
        """Press and release Escape."""
        await self.key("Escape", "Escape", 27)

    async def screenshot(self, name: str) -> None:
        """Save the viewport as shots/<name>.png."""
        SHOTS.mkdir(exist_ok=True)
        result = await self.call("Page.captureScreenshot", {"format": "png"})
        (SHOTS / f"{name}.png").write_bytes(base64.b64decode(result["data"]))
        say(f"  [shot] shots/{name}.png")

    async def reload(self) -> None:
        """Reload without cache and wait until the document is complete."""
        await self.call("Page.reload", {"ignoreCache": True})
        for _ in range(PAGE_WAIT_TRIES):
            await asyncio.sleep(0.3)
            if await self.js("document.readyState") == "complete":
                return


async def page_ws(url_part: str, open_url: str) -> str:
    """The websocket URL of a page whose URL contains `url_part`, opening `open_url` if none is."""
    pages = page_urls(url_part)
    if pages:
        return pages[0]
    browser = Cdp(await websockets.connect(http_json("/json/version")["webSocketDebuggerUrl"], max_size=None))
    try:
        await browser.call("Target.createTarget", {"url": open_url})
    finally:
        await browser.ws.close()
    for _ in range(PAGE_WAIT_TRIES):
        await asyncio.sleep(0.3)
        pages = page_urls(url_part)
        if pages:
            return pages[0]
    raise RuntimeError(f"no page target for {open_url}")


async def connect_page(port: int) -> Cdp:
    """A Cdp on the foss-audit UI at 127.0.0.1:<port>, Page/Runtime/DOM enabled."""
    url = await page_ws(str(port), f"http://127.0.0.1:{port}/?view=table")
    cdp = Cdp(await websockets.connect(url, max_size=None, ping_interval=None))
    for domain in ("Page", "Runtime", "DOM"):
        await cdp.call(f"{domain}.enable")
    return cdp
