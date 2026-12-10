#!/bin/bash
# Live C12 check (cdp_c12.py) against a running foss-audit UI, default the
# deployed one on 127.0.0.1:5190: starts its own headless Chromium on CDP port
# 9333 with a throwaway profile, runs the check, stops that Chromium only.
# Usage: ./full_c12.sh [UI port]. Needs python3 with `websockets` (the system one).
set -euo pipefail
cd "$(dirname "$0")"
port="${1:-5190}"

curl -sf -o /dev/null "http://127.0.0.1:${port}/" || { echo "no UI on 127.0.0.1:${port}"; exit 1; }
profile=$(mktemp -d /tmp/cdp-c12.XXXXXX)
/usr/bin/chromium --headless=new --disable-extensions --mute-audio \
	--remote-debugging-port=9333 --window-size=1440,900 \
	--user-data-dir="$profile" --no-first-run \
	"http://127.0.0.1:${port}/?view=table" >/tmp/chrome-c12.log 2>&1 &
chrome=$!
trap 'kill "$chrome" 2>/dev/null || true; wait "$chrome" 2>/dev/null || true; rm -rf "$profile"' EXIT

for _ in $(seq 1 40); do
	curl -sf -m 1 -o /dev/null http://127.0.0.1:9333/json/version && break
	sleep 0.25
done
python3 cdp_c12.py "$port"
