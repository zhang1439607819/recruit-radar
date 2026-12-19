#!/usr/bin/env bash
# Optional helper: register Recruit_app as a macOS user LaunchAgent (starts on login).
# Usage:
#   bash scripts/install_launchd.sh install    # install & start
#   bash scripts/install_launchd.sh uninstall  # stop & remove
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
LABEL="com.recruitapp.radar"
PLIST="$HOME/Library/LaunchAgents/${LABEL}.plist"
LOG_DIR="${APP_DIR}/data/logs"

action="${1:-install}"

if [ "$action" = "uninstall" ]; then
  launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
  rm -f "$PLIST"
  echo "已卸载开机自启服务: $LABEL"
  exit 0
fi

if [ ! -x "${APP_DIR}/.venv/bin/uvicorn" ]; then
  echo "未找到 ${APP_DIR}/.venv/bin/uvicorn，请先创建并安装 .venv 依赖。" >&2
  exit 1
fi

mkdir -p "$HOME/Library/LaunchAgents" "$LOG_DIR"

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>${LABEL}</string>
  <key>WorkingDirectory</key>
  <string>${APP_DIR}/backend</string>
  <key>ProgramArguments</key>
  <array>
    <string>${APP_DIR}/.venv/bin/uvicorn</string>
    <string>app.main:app</string>
    <string>--host</string>
    <string>127.0.0.1</string>
    <string>--port</string>
    <string>8000</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>${LOG_DIR}/stdout.log</string>
  <key>StandardErrorPath</key>
  <string>${LOG_DIR}/stderr.log</string>
</dict>
</plist>
EOF

launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "已启用 macOS 常驻服务: http://127.0.0.1:8000"
echo "日志目录: ${LOG_DIR}"
echo "如需卸载请运行: bash scripts/install_launchd.sh uninstall"
