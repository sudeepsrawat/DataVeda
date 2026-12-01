#!/usr/bin/env sh
# One command: create .venv (first run), install deps, start the radar at http://127.0.0.1:8000
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  (python3 -m venv .venv 2>/dev/null || python -m venv .venv)
fi
if [ -x .venv/bin/python ]; then PY=.venv/bin/python; else PY=.venv/Scripts/python; fi
"$PY" -m pip install -q -r requirements.txt
exec "$PY" -m uvicorn radar.app:app --host 127.0.0.1 --port "${PORT:-8000}"
