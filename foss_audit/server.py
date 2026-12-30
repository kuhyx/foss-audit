"""Local HTTP API for the UI: /api/scan, /api/scan/progress, /api/health, POST /api/remove, /api/uninstall.

Binds 127.0.0.1 only. /api/scan never waits for a scan: it serves the last
result (memory, saved in ~/.cache/foss-audit/scan.json) with `scanning` set
while a background rescan runs, or 202 when there is none yet. A rescan starts
at startup, on ?refresh=1|full, and on a plain request when the last one ended
over STALE_AFTER_SEC ago, unless one runs (cold ~30 s).

/api/scan items leave out removeCommand/removeVia (most of the bytes);
POST /api/remove {"ids": [...]} returns them per id for the served result.

--scan-file PATH serves a saved `python -m foss_audit.scan` result instead:
loaded at startup (a bad file is a usage error), re-read on ?refresh=1, never
scanned live, never written to ~/.cache. The E2E flow relies on it.

POST /api/uninstall {"ids": [...]} runs those items' remove commands (the
served scan's, by id; foss_audit.remove_run) in the background; GET
/api/uninstall shows the run. It needs a JSON body from a localhost page (a
foreign site can not send one without a CORS preflight, which is refused),
is off with --scan-file, and rescans when the run ends.

POST /api/selection {"ids": [...]} saves the ids for a prompt that is too short
to name them all (foss_audit.selection_file) and returns {"path": "..."}; the
same localhost-page rule holds, as it writes a file.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from foss_audit.progress import ScanProgress
from foss_audit.remove_run import Removal
from foss_audit.scan import run_scan
from foss_audit.scan_store import load_saved, load_scan_file, save_atomic
from foss_audit.selection_file import save_selection
from foss_audit.server_body import EncodedScan, accepts_gzip

DEFAULT_PORT = 5191
DEFAULT_STORE = Path.home() / ".cache/foss-audit/scan.json"
REFRESH_MODES = frozenset({"1", "full"})
LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})
MAX_BODY = 16 * 1024 * 1024  # 12k ids are ~0.6 MB; this only stops a runaway client
STALE_AFTER_SEC = 300  # what a terminal removed shows up on the next page load after this


def uptime() -> float:
    """Seconds since boot, sleep included (time.monotonic stops while the PC sleeps)."""
    return time.clock_gettime(time.CLOCK_BOOTTIME)


class ScanCache:
    """The last result plus the background rescan's state; `store` None keeps memory only."""

    def __init__(self, scan_file: Path | None = None, store: Path | None = None) -> None:
        self._lock = threading.Lock()
        self._served: EncodedScan | None = None
        self._scanning = False
        self._ended = 0.0  # uptime() at the last rescan's end, also of one that crashed
        self._again = False  # something was removed while a rescan ran: it may have missed that
        self._error: str | None = None
        self._scan_file = scan_file
        self._store = store
        self.progress = ScanProgress()

    def start(self) -> None:
        """Load the scan file (OSError/ValueError if bad), else the saved result and rescan."""
        with self._lock:
            if self._scan_file is not None:
                self._serve(load_scan_file(self._scan_file))
                return
            saved = load_saved(self._store) if self._store is not None else None
            self._served = None if saved is None else self._encode(saved)
            self._start_rescan()

    def encoded(self, *, refresh: bool, full: bool = False) -> tuple[EncodedScan, bool] | None:
        """The result to serve now and whether a rescan runs (None before the first).

        `refresh` starts one, and so does a last one that ended over STALE_AFTER_SEC ago.
        """
        with self._lock:
            if self._scan_file is not None:
                if refresh or self._served is None:
                    self._serve(load_scan_file(self._scan_file))
            elif refresh or self._stale():
                self._start_rescan(full)
            return None if self._served is None else (self._served, self._scanning)

    def get(self, *, refresh: bool, full: bool = False) -> dict[str, Any] | None:
        current = self.encoded(refresh=refresh, full=full)
        return None if current is None else {**current[0].result, "scanning": current[1]}

    @property
    def live(self) -> bool:
        """Scanning this machine, not serving a saved file: only then may removals run."""
        return self._scan_file is None

    def rescan(self) -> None:
        """Scan what is installed now: a rescan that already runs is followed by another."""
        with self._lock:
            if self._scan_file is None:
                self._again = self._scanning
                self._start_rescan()

    def removes(self, ids: list[str]) -> dict[str, dict[str, Any]]:
        """The remove fields of `ids` in the served result (nothing before the first one)."""
        with self._lock:
            served = self._served
        return {} if served is None else served.removes(ids)

    @staticmethod
    def _encode(result: dict[str, Any]) -> EncodedScan:
        encoded = EncodedScan(result)
        encoded.prewarm()
        return encoded

    def _serve(self, result: dict[str, Any]) -> None:
        self._served = self._encode(result)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            generated = None if self._served is None else self._served.result.get("generatedAt")
            return {
                "scanning": self._scanning,
                "generatedAt": generated,
                **self.progress.snapshot(),
                "error": self._error,
            }

    def _stale(self) -> bool:
        """False before the first rescan ends. Counted from the end: a scan on a busy PC can take
        longer than STALE_AFTER_SEC, and the page that waited for it would start the next one."""
        return self._ended > 0 and uptime() - self._ended > STALE_AFTER_SEC

    def _start_rescan(self, full: bool = False) -> None:
        if self._scanning:
            return
        self._scanning, self._error = True, None
        self.progress.begin(0)
        threading.Thread(target=self._rescan, args=(full,), daemon=True).start()

    def _rescan(self, full: bool) -> None:
        try:
            result = run_scan(progress=self.progress, full=full)
        except Exception as exc:  # noqa: BLE001 - a crashed rescan keeps the old result
            with self._lock:
                self._error = f"{type(exc).__name__}: {exc}"
                self._finish()
            return
        self._save(result)
        with self._lock:
            self._serve(result)
            self._finish()

    def _finish(self) -> None:
        self._scanning, self._ended = False, uptime()
        if self._again:
            self._again = False
            self._start_rescan()

    def _save(self, result: dict[str, Any]) -> None:
        if self._store is None:
            return
        try:
            save_atomic(self._store, result)
        except OSError as exc:
            sys.stderr.write(f"foss-audit: could not save {self._store}: {exc}\n")


CACHE = ScanCache()


def rescan_after_removal() -> None:
    """Looks CACHE up per call: main() (and each test) binds a new one."""
    CACHE.rescan()


REMOVAL = Removal(on_done=rescan_after_removal)


def is_local(url: str | None) -> bool:
    """True for an http://127.0.0.1|localhost|[::1][:port] origin or a bare such host."""
    if not url:
        return False
    host = urlparse(url if "//" in url else f"//{url}").hostname or ""
    return (f"[{host}]" if ":" in host else host) in LOCAL_HOSTS


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        url = urlparse(self.path)
        if url.path == "/api/health":
            self._send(HTTPStatus.OK, {"ok": True})
        elif url.path == "/api/scan":
            mode = parse_qs(url.query).get("refresh", ["0"])[0]
            current = CACHE.encoded(refresh=mode in REFRESH_MODES, full=mode == "full")
            if current is None:
                self._send(HTTPStatus.ACCEPTED, {"scanning": True})
            else:
                zipped = accepts_gzip(self.headers.get("Accept-Encoding"))
                self._respond(
                    HTTPStatus.OK, current[0].parts(scanning=current[1], zipped=zipped), zipped=zipped
                )
        elif url.path == "/api/scan/progress":
            self._send(HTTPStatus.OK, CACHE.snapshot())
        elif url.path == "/api/uninstall":
            self._send(HTTPStatus.OK, {"job": REMOVAL.snapshot()})
        else:
            self._send(HTTPStatus.NOT_FOUND, {"error": f"no route {url.path}"})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path not in ("/api/remove", "/api/selection", "/api/uninstall"):
            self._send(HTTPStatus.NOT_FOUND, {"error": f"no route {path}"})
            return
        try:
            ids = self._read_ids()
        except ValueError as err:
            self._send(HTTPStatus.BAD_REQUEST, {"error": str(err)})
            return
        if path == "/api/remove":
            self._send(HTTPStatus.OK, CACHE.removes(ids))
        elif path == "/api/selection":
            self._selection(ids)
        else:
            self._uninstall(ids)

    def _selection(self, ids: list[str]) -> None:
        refused = self._refusal()
        if refused is not None:
            self._send(HTTPStatus.FORBIDDEN, {"error": refused})
            return
        try:
            self._send(HTTPStatus.OK, {"path": save_selection(ids)})
        except ValueError as err:
            self._send(HTTPStatus.BAD_REQUEST, {"error": str(err)})
        except OSError as err:
            self._send(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"could not save the selection: {err}"})

    def _uninstall(self, ids: list[str]) -> None:
        refused = self._refusal()
        if refused is not None:
            self._send(HTTPStatus.FORBIDDEN, {"error": refused})
            return
        if not CACHE.live:
            self._send(HTTPStatus.CONFLICT, {"error": "serving a saved scan file: nothing is removed"})
            return
        found = CACHE.removes(ids)
        commands = {item_id: found[item_id]["removeCommand"] for item_id in ids if item_id in found}
        job = REMOVAL.start([item_id for item_id in ids if item_id in found], commands)
        if job is None:
            self._send(HTTPStatus.CONFLICT, {"error": "a removal is still running"})
            return
        self._send(HTTPStatus.ACCEPTED, {"job": job})

    def _refusal(self) -> str | None:
        """Why this request may not run commands or write a file, or None: JSON from a localhost page only."""
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            return "Content-Type must be application/json"
        if not is_local(self.headers.get("Host")):
            return "Host must be localhost"
        if not is_local(self.headers.get("Origin")):
            return "Origin must be a localhost page"
        return None

    def _read_ids(self) -> list[str]:
        """The `ids` of a JSON body `{"ids": [str, ...]}`; ValueError says what is wrong."""
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_BODY:
            raise ValueError(f"body missing or too large (limit {MAX_BODY} bytes)")
        try:
            body = json.loads(self.rfile.read(length))
        except ValueError as err:  # a UnicodeDecodeError is one
            raise ValueError(f"body is not JSON: {err}") from err
        ids = body.get("ids") if isinstance(body, dict) else None
        if not isinstance(ids, list) or not all(isinstance(item, str) for item in ids):
            raise ValueError('body must be {"ids": [string, ...]}')
        return ids

    def _send(self, status: HTTPStatus, body: dict[str, Any]) -> None:
        self._respond(status, (json.dumps(body).encode(),), zipped=False)

    def _respond(self, status: HTTPStatus, parts: tuple[bytes, ...], *, zipped: bool) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(sum(len(part) for part in parts)))
        self.send_header("Cache-Control", "no-store")
        if zipped:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.end_headers()
        for part in parts:
            self.wfile.write(part)

    def log_message(self, fmt: str, *args: object) -> None:
        """Quiet per-request logging; run.sh prints its own status lines."""


def main() -> None:
    """Parse --port / --scan-file, start the cache and serve forever."""
    global CACHE  # noqa: PLW0603 - the handler reads the module-level cache
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--scan-file", type=Path, help="serve this saved scan instead of scanning live")
    args = parser.parse_args()
    CACHE = ScanCache(scan_file=args.scan_file, store=DEFAULT_STORE)
    try:
        CACHE.start()
    except (OSError, ValueError) as err:
        parser.error(f"--scan-file {args.scan_file}: {err}")
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    sys.stdout.write(f"foss-audit API on http://127.0.0.1:{args.port}/api/scan\n")
    sys.stdout.flush()
    server.serve_forever()


if __name__ == "__main__":
    main()
