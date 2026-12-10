#!/usr/bin/env python3
"""cdp_c12.py against the worktree instance on 127.0.0.1:5290 (the fixed build)."""

from cdp_c12 import run

FIXED_PORT = 5290

if __name__ == "__main__":
    run(FIXED_PORT)
