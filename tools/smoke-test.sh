#!/usr/bin/env bash
# Wrapper; the test itself is tools/smoke_test.py (runs on Windows too).
exec python3 "$(dirname "$0")/smoke_test.py" "$@"
