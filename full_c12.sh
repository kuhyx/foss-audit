#!/bin/bash
set -euo pipefail
cd /home/kuhy/.cache/todoImplementer/a0aa663f-0/children/a0aa663f-1/wt

echo "==> killing stale procs"
pkill -f "chromium --headless" 2>/dev/null || true
pkill -f "foss_audit.server" 2>/dev/null || true
pkill -f "astro dev" 2>/dev/null || true
rm -rf /tmp/cdp-userdata /tmp/api.log /tmp/ui.log /tmp/chrome.log
mkdir -p shots

echo "==> launching API server"
nohup .venv/bin/python -m foss_audit.server --port 5191 --scan-file fixtures/e2e_scan.json > /tmp/api.log 2>&1 &

echo "==> launching UI server"
nohup npx astro dev --host 127.0.0.1 --port 5190 > /tmp/ui.log 2>&1 &

echo "==> waiting for servers"
for i in $(seq 1 40); do
  api=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:5191/api/health 2>/dev/null || echo 000)
  ui=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:5190/ 2>/dev/null || echo 000)
  if [ "$api" = "200" ] && [ "$ui" = "200" ]; then break; fi
  if [ "$i" -eq 40 ]; then echo "servers not up: api=$api ui=$ui"; tail -20 /tmp/api.log /tmp/ui.log; exit 1; fi
  python3 -c "import time;time.sleep(0.25)"
done
echo "servers up: api=$api ui=$ui"

echo "==> launching chromium with CDP"
nohup /usr/bin/chromium --headless=new --disable-extensions --mute-audio \
  --remote-debugging-port=9333 --window-size=1440,900 \
  --user-data-dir=/tmp/cdp-userdata --no-first-run \
  http://127.0.0.1:5190/?view=table > /tmp/chrome.log 2>&1 &

for i in $(seq 1 40); do
  r=$(curl -s http://127.0.0.1:9333/json/list 2>/dev/null || echo "")
  if [ -n "$r" ]; then break; fi
  if [ "$i" -eq 40 ]; then echo "cdp not up"; tail -20 /tmp/chrome.log; exit 1; fi
  python3 -c "import time;time.sleep(0.25)"
done
echo "CDP targets: $(echo "$r" | python3 -c 'import sys,json; print(len(json.load(sys.stdin)))')"

echo "==> running CDP test"
python3 cdp_c12.py

echo "==> cleanup"
pkill -f "chromium --headless" 2>/dev/null || true
echo "DONE"
