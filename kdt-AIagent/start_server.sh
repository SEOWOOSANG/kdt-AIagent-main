#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

if [ -x "../.venv/bin/uvicorn" ]; then
  UVICORN="../.venv/bin/uvicorn"
elif [ -x ".venv/bin/uvicorn" ]; then
  UVICORN=".venv/bin/uvicorn"
else
  UVICORN="uvicorn"
fi

echo "Starting AI Agent server on http://localhost:8000 ..."
exec "$UVICORN" backend.main:app --host 0.0.0.0 --port 8000
