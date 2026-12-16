#!/usr/bin/env bash
set -euo pipefail

ROLE="${1:-api}"

case "$ROLE" in
  api)
    alembic upgrade head
    exec uvicorn app.main:app --host "${API_HOST:-0.0.0.0}" --port "${API_PORT:-8000}"
    ;;
  scheduler)
    exec python -m app.scheduler.worker
    ;;
  dashboard)
    exec streamlit run dashboard/app.py --server.address 0.0.0.0 --server.port 8501 --server.headless true
    ;;
  *)
    exec "$@"
    ;;
esac
