#!/bin/bash
set -euo pipefail
cd /home/kuhy/.cache/todoImplementer/a0aa663f-0/children/a0aa663f-1/wt

# 1) kill stale chromium
pkill -f "chromium --headless" 2>/dev/null || true
rm -rf /tmp/cdp-userdata
mkdir -p shots

# 2) launch chromium with CDP
/usr/bin/chromium --headless=new --disable-extensions --mute-audio \
  --remote-debugging-port=9333 --window-size=1440,900 \
  --user-data-dir=/tmp/cdp-userdata --no-first-run \
  http://127.0.0.1:5192/?view=table > /tmp/chrome.log 2>&1 &
CHROME_PID=$!

# wait for CDP endpoint
for i in $(seq 1 30); do
  if curl -sf --max-time 2 http://127.0.0.1:9333/json/list >/tmp/cdp_targets.json 2>/dev/null; then
    echo "CDP ready after $i attempts"
    break
  fi
  sleep 1
done

cat /tmp/cdp_targets.json | python3 -m json.tool | head -30

# 3) run the cdp test
.venv/bin/python cdp_c12.py

# cleanup
kill $CHROME_PID 2>/dev/null || true
