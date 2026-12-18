#!/usr/bin/env bash
# Wrapper; versions come from prepress-pdf/scripts/doctor.py --json.
exec python3 "$(dirname "$0")/../prepress-pdf/scripts/doctor.py" --quick --json "$@"
