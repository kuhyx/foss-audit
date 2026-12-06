#!/bin/bash
set -e
cd /home/kuhy/.cache/todoImplementer/a0aa663f-0/children/a0aa663f-1/wt
pkill -f "chromium --headless" 2>/dev/null || true
rm -rf /tmp/cdp-userdata
mkdir -p shots
# launch chromium with CDP
/usr/bin/chromium --headless=new --disable-extensions --mute-audio \
  --remote-debugging-port=9333 --window-size=1440,900 \
  --user-data-dir=/tmp/cdp-userdata --no-first-run \
  http://127.0.0.1:5192/?view=table > /tmp/chrome.log 2>&1 &
CHROME_PID=$!
# wait for CDP endpoint
for i in $(seq 1 40); do
  if curl -s --max-time 1 http://127.0.0.1:9333/json/version >/dev/null 2>&1; then break; fi
  sleep 0.5
done
echo "=== CDP ready ==="
# run python CDP test
.venv/bin/python cdp_c12.py
RC=$?
kill $CHROME_PID 2>/dev/null || true
wait $CHROME_PID 2>/dev/null || true
echo "=== shots ==="
ls -la shots/
exit $RC
