#!/bin/bash
# The C12 check against the worktree UI on 127.0.0.1:5192; see full_c12.sh.
exec "$(dirname "$0")/full_c12.sh" 5192 "$@"
