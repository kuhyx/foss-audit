#!/bin/bash
# Build the browser version for https://kuhy.duckdns.org/apps/foss-audit/.
# The same UI with no backend: pasted package lists are classified by
# foss_audit/web.py in Pyodide. No scan of this machine goes into the build.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
[[ -d node_modules ]] || pnpm install --frozen-lockfile
rm -rf build/site
SITE_APP=1 pnpm run build
# Docs pages, sitemap and agent files describe the local tool's own site.
find build/site -mindepth 1 -maxdepth 1 \
  ! -name index.html ! -name _astro ! -name assets ! -name favicon.svg -exec rm -rf {} +
mkdir -p build/site/data
python3 scripts/site_data.py build/site/data
