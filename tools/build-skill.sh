#!/usr/bin/env bash
# Wrapper; the build itself is tools/build_skill.py (runs on Windows too).
exec python3 "$(dirname "$0")/build_skill.py" "$@"
