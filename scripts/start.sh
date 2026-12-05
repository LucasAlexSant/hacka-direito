#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/.."
# Data do cenário da demonstração. Outra data pode ser definida em LEXGRAPH_DATE antes de iniciar.
: "${LEXGRAPH_DATE:=2026-12-05}"
export LEXGRAPH_DATE
if [ ! -x .venv/bin/uvicorn ]; then
    python3 -m venv .venv
    .venv/bin/python -m pip install -r backend/requirements.txt
fi
if ! .venv/bin/python -c "import duckdb, pypdf" 2>/dev/null; then
    .venv/bin/python -m pip install -r backend/requirements.txt
fi
if [ ! -x frontend/node_modules/.bin/vite ]; then
    npm ci --prefix frontend
fi
.venv/bin/python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 &
lexgraph_backend=$!
trap 'kill "$lexgraph_backend" 2>/dev/null || true' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
npm run dev --prefix frontend

