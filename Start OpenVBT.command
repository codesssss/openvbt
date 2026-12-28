#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
PY="${OPENVBT_PYTHON:-}"
if [ -z "$PY" ]; then
  if [ -x ".venv/bin/python" ]; then
    PY=".venv/bin/python"
  elif command -v python3 >/dev/null 2>&1; then
    PY="$(command -v python3)"
  else
    echo "Python 3 not found. Please install Python 3.10+." >&2
    exit 1
  fi
fi
exec "$PY" serve.py --warm --open
