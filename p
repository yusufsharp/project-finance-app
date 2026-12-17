#!/bin/sh
set -eu
cd "$(dirname "$0")"
export TMPDIR="$PWD/output/lab"
mkdir -p "$TMPDIR"
exec podman --root "$TMPDIR/storage" --runroot "$XDG_RUNTIME_DIR/kopilka" "$@"
