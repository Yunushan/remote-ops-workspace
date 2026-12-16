#!/bin/sh
# Opt-in hooks run at the repository root. Do not leak Git's temporary index
# or transport context to tests that create their own repositories.
set -eu
for name in $(git rev-parse --local-env-vars); do
    unset "$name"
done
for python in .venv/Scripts/python.exe .venv/bin/python; do
    if [ -x "$python" ]; then
        exec "$python" scripts/local_ci.py "$1" </dev/null
    fi
done
echo "Local CI requires a .venv in this checkout. See docs/VERIFYING.md." >&2
exit 2
