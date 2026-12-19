#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if command -v lsof >/dev/null && lsof -nP -iTCP:8000 -sTCP:LISTEN >/dev/null; then
  echo "8000 端口已被占用。请在旧终端按 Ctrl+C 停止服务，再执行 bash start.sh 以加载新版接口。"
  exit 1
fi
npm --prefix web run build
cd backend
exec env ACCOUNT_MODE=true ../.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir app
