#!/usr/bin/env bash
# Spustí Kinosál přímo z této složky (bez instalace)
DIR="$(cd "$(dirname "$0")" && pwd)"
bash "$DIR/tools/deps.sh"
exec python3 "$DIR/kinosal.py" "$@"
