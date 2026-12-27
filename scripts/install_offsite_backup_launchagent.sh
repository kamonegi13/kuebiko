#!/usr/bin/env bash
# 外部バックアップ & 月次復元訓練 LaunchAgent の導入スクリプト (M5 / HO-01 / HO-06)。
#
# 導入する LaunchAgent:
#   - io.kuebiko.offsite-backup     (毎時 :20 — offsite_backup.sh)
#   - io.kuebiko.restore-rehearsal  (毎時 :25 — restore_rehearsal.sh --scheduled、JST 2〜5 時 かつ 28 日超のみ実行)
#
# 使い方:
#   bash scripts/install_offsite_backup_launchagent.sh                   # 両方を導入 / 更新
#   bash scripts/install_offsite_backup_launchagent.sh --rehearsal-only  # 復元訓練だけ導入
#   bash scripts/install_offsite_backup_launchagent.sh --verify          # 検証
#   bash scripts/install_offsite_backup_launchagent.sh --uninstall       # 両方を削除
set -euo pipefail

REPO="${KUEBIKO_REPO:-$(cd "$(dirname "$0")/.." && pwd)}"
OFFSITE_LABEL="io.kuebiko.offsite-backup"
REHEARSAL_LABEL="io.kuebiko.restore-rehearsal"
OFFSITE_PLIST="$HOME/Library/LaunchAgents/${OFFSITE_LABEL}.plist"
REHEARSAL_PLIST="$HOME/Library/LaunchAgents/${REHEARSAL_LABEL}.plist"
OFFSITE_SCRIPT="${REPO}/scripts/offsite_backup.sh"
REHEARSAL_SCRIPT="${REPO}/scripts/restore_rehearsal.sh"

render_offsite_plist() {
  cat <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>${OFFSITE_LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>${OFFSITE_SCRIPT}</string>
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
  <key>StandardOutPath</key><string>${HOME}/Library/Logs/kuebiko-offsite-backup.log</string>
  <key>StandardErrorPath</key><string>${HOME}/Library/Logs/kuebiko-offsite-backup.log</string>
  <key>ProcessType</key><string>Background</string>
</dict>
</plist>
EOF
}

render_rehearsal_plist() {
  cat <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>${REHEARSAL_LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>${REHEARSAL_SCRIPT}</string>
    <string>--scheduled</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
    <key>KUEBIKO_REPO</key><string>${REPO}</string>
  </dict>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Minute</key><integer>25</integer>
  </dict>
  <key>RunAtLoad</key><false/>
  <key>StandardOutPath</key><string>${HOME}/Library/Logs/kuebiko-restore-rehearsal.log</string>
  <key>StandardErrorPath</key><string>${HOME}/Library/Logs/kuebiko-restore-rehearsal.log</string>
  <key>ProcessType</key><string>Background</string>
</dict>
</plist>
EOF
}

verify_one() {
  local label="$1" plist="$2" render_fn="$3"
  if [[ ! -f "$plist" ]]; then
    echo "not installed: $plist" >&2
    return 2
  fi
  if ! diff -u <("$render_fn") "$plist" >/dev/null 2>&1; then
    echo "plist differs: $plist" >&2
    return 1
  fi
  if ! launchctl print "gui/$(id -u)/$label" >/dev/null 2>&1; then
    echo "not loaded in launchd: $label" >&2
    return 3
  fi
  return 0
}

install_one() {
  local label="$1" plist="$2" script="$3" render_fn="$4"
  if [[ ! -f "$script" ]]; then
    echo "script not found: $script" >&2
    exit 1
  fi
  chmod +x "$script"
  mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
  "$render_fn" > "$plist"
  launchctl bootout "gui/$(id -u)" "$plist" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$plist"
  verify_one "$label" "$plist" "$render_fn"
  echo "installed: $label"
}

case "${1:-}" in
  --uninstall)
    launchctl bootout "gui/$(id -u)" "$OFFSITE_PLIST" 2>/dev/null || true
    launchctl bootout "gui/$(id -u)" "$REHEARSAL_PLIST" 2>/dev/null || true
    rm -f "$OFFSITE_PLIST" "$REHEARSAL_PLIST"
    echo "uninstalled: $OFFSITE_LABEL, $REHEARSAL_LABEL"
    exit 0
    ;;
  --verify)
    verify_one "$OFFSITE_LABEL" "$OFFSITE_PLIST" render_offsite_plist
    verify_one "$REHEARSAL_LABEL" "$REHEARSAL_PLIST" render_rehearsal_plist
    echo "ok: $OFFSITE_LABEL, $REHEARSAL_LABEL"
    exit 0
    ;;
  --rehearsal-only)
    install_one "$REHEARSAL_LABEL" "$REHEARSAL_PLIST" "$REHEARSAL_SCRIPT" render_rehearsal_plist
    exit 0
    ;;
esac

install_one "$OFFSITE_LABEL" "$OFFSITE_PLIST" "$OFFSITE_SCRIPT" render_offsite_plist
install_one "$REHEARSAL_LABEL" "$REHEARSAL_PLIST" "$REHEARSAL_SCRIPT" render_rehearsal_plist
