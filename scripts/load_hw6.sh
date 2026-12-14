#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
exec python3 scripts/load_hw6.py "$@"
