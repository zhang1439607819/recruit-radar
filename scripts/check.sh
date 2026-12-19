#!/usr/bin/env bash
# Run the same checks locally and in CI after installing dependencies.
set -euo pipefail
cd "$(dirname "$0")/.."
target="${1:-all}"
case "$target" in
  all|backend|web) ;;
  *) echo "Usage: bash scripts/check.sh [all|backend|web]" >&2; exit 2 ;;
esac

if [[ "$target" != web ]]; then
  (
    python_bin=python3
    if [[ -x .venv/bin/python ]]; then python_bin="$PWD/.venv/bin/python"; fi
    tmp="$(mktemp -d "${TMPDIR:-/tmp}/radar-check.XXXXXXXX")"
    trap 'rm -rf -- "$tmp"' EXIT
    export DATABASE_PATH="$tmp/check.db" RULES_PATH="$PWD/rules/rules.yaml"
    export ACCOUNT_MODE=false SCHEDULER_ENABLED=false EMBEDDING_PROVIDER=local
    export LLM_API_KEY='' EMBEDDING_API_KEY='' PUSH_CHANNEL=none
    export GUGU_API_APPID='' GUGU_API_APPKEY='' SERVERCHAN_SENDKEY=''
    export WXPUSHER_APP_TOKEN='' WXPUSHER_UIDS='' PUSHPLUS_TOKEN=''
    cd backend
    "$python_bin" -m pytest -q --tb=short
    "$python_bin" -m app.pipeline.eval_benchmark
  )
fi

if [[ "$target" != backend ]]; then
  npm --prefix web test
  npm --prefix web run evaluate -- --check
  npm --prefix web run build
  test -s web/dist/index.html
fi
