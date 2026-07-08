#!/bin/bash
# Launch the MediaControl menu-bar service.
DIR="$(cd "$(dirname "$0")" && pwd)"
PY="$DIR/.venv/bin/python"
[ -x "$PY" ] || PY="python3"
exec "$PY" "$DIR/mediacontrol.py"
