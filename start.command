#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
    python3 -m venv .venv
fi
if ! .venv/bin/python -c 'from clinic.main import app' >/dev/null 2>&1; then
    .venv/bin/python -m pip install -r requirements.txt
fi
.venv/bin/python -m clinic.manage setup
.venv/bin/python -m clinic.manage demo
echo 'Кабинет врача: http://127.0.0.1:8765/ · Вход: doctor · Остановка: Ctrl+C'
exec .venv/bin/python -m uvicorn clinic.main:app --host 127.0.0.1 --port 8765 --no-proxy-headers --no-access-log
