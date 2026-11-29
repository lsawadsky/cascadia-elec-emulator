#!/usr/bin/env bash
# Start the Cascadia emulator: http://127.0.0.1:8642
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || { python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt; }
exec .venv/bin/python -m emulator.server "$@"
