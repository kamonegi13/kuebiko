#!/usr/bin/env bash
# 外部バックアップ LaunchAgent (io.kuebiko.offsite-backup) の導入スクリプト (M5 / HO-01)。
#
# 使い方:
#   bash scripts/install_offsite_backup_launchagent.sh            # 導入 / 更新
#   bash scripts/install_offsite_backup_launchagent.sh --verify   # 導入済み plist の検証
#   bash scripts/install_offsite_backup_launchagent.sh --uninstall
set -euo pipefail

LABEL="io.kuebiko.offsite-backup"
PLIST="$HOME/Library/LaunchAgents/${LABEL}.plist"
REPO="${KUEBIKO_REPO:-$(cd "$(dirname "$0")/.." && pwd)}"
SCRIPT="${REPO}/scripts/offsite_backup.sh"
LOG="$HOME/Library/Logs/kuebiko-offsite-backup.log"

render_plist() {
  cat <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>${LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>${SCRIPT}</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
    <key>KUEBIKO_REPO</key><string>${REPO}</string>
  </dict>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Minute</key><integer>20</integer>
  </dict>
  <key>RunAtLoad</key><false/>
  <key>StandardOutPath</key><string>${LOG}</string>
  <key>StandardErrorPath</key><string>${LOG}</string>
  <key>ProcessType</key><string>Background</string>
</dict>
</plist>
EOF
}

verify_plist() {
  if [[ ! -f "$PLIST" ]]; then
    echo "not installed: $PLIST" >&2
    return 2
  fi
  if ! diff -u <(render_plist) "$PLIST" >/dev/null 2>&1; then
    echo "plist differs: $PLIST" >&2
    return 1
  fi
  if ! launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then
    echo "not loaded in launchd: $LABEL" >&2
    return 3
  fi
  return 0
}

case "${1:-}" in
  --uninstall)
    launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
    rm -f "$PLIST"
    echo "uninstalled: $LABEL"
    exit 0
    ;;
  --verify)
    verify_plist
    echo "ok: $LABEL"
    exit 0
    ;;
esac

if [[ ! -f "$SCRIPT" ]]; then
  echo "script not found: $SCRIPT" >&2
  exit 1
fi
chmod +x "$SCRIPT"
mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
render_plist > "$PLIST"
launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
verify_plist
echo "installed: $LABEL (hourly at :20)"
