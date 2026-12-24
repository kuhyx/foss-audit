#!/usr/bin/env bash
# The full checks of the night run on kuhy's PC (the `nightly` bullet in
# CLAUDE.md). Every check runs even when one is red; red ones are named at the end.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

python3 -m venv .venv
.venv/bin/pip install -q -e '.[dev]'

# A throwaway home for the scan: it writes a memo and the cap snapshot, which in
# kuhy's home belong to the live app. The system packages it reads are real.
scan_home="$(mktemp -d)"
trap 'rm -rf "$scan_home"' EXIT

red=()
run() {
    echo "=== $*"
    "$@" || red+=("$*")
}
scan() {
    env -u XDG_CACHE_HOME -u XDG_CONFIG_HOME -u XDG_DATA_HOME -u XDG_STATE_HOME \
        HOME="$scan_home" .venv/bin/python -m foss_audit.scan --strict >/dev/null
}
in_app() {
    (cd app && "$@")
}

run .venv/bin/ruff format --check foss_audit tests
run .venv/bin/pytest
run scan
run pnpm run test
run pnpm run build
run in_app flutter analyze
run in_app flutter test

if ((${#red[@]})); then
    printf 'RED: %s\n' "${red[@]}"
    exit 1
fi
echo "all checks green"
