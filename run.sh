#!/usr/bin/env sh
# One command: install deps (if needed) and start Rhea's radar at http://127.0.0.1:8000
set -e
cd "$(dirname "$0")"
python -m pip install -q -r requirements.txt
python -m uvicorn radar.app:app --host 127.0.0.1 --port "${PORT:-8000}"
