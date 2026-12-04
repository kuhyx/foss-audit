#!/bin/bash

# ============================================================================
# Run `ruff format` for the pre-commit hook.
#
# Prefers the project venv (.venv/bin/ruff, created by `uv sync`) and falls
# back to a ruff on PATH. The venv is gitignored, so a fresh clone or a git
# worktree has none -- the hook used to hard-fail there with
# "Executable `.venv/bin/ruff` not found".
#
# Usage:
#   scripts/ruff_format.sh <file> [<file> ...]   # pre-commit passes these
# ============================================================================

set -euo pipefail

ruff_bin=".venv/bin/ruff"
if [ ! -x "$ruff_bin" ]; then
  if command -v ruff >/dev/null 2>&1; then
    ruff_bin="$(command -v ruff)"
  else
    echo "ruff not found: run 'uv sync' to create .venv, or install ruff on PATH" >&2
    exit 1
  fi
fi

exec "$ruff_bin" format "$@"
