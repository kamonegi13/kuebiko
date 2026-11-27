#!/usr/bin/env bash
# 週次の抜き出しの Opus 裁定 (scripts/run_weekly_adjudicate.sh) を macOS LaunchAgent 化する (毎時 :50、
# 裁定していない週があるときだけ動く)。
#
# 使い方 (リポジトリ直下で):
#   bash scripts/install_weekly_adjudicate_launchagent.sh            # 導入 / 更新
#   bash scripts/install_weekly_adjudicate_launchagent.sh --uninstall
#
# なぜホスト側か: Opus はホストの claude-code-bridge 経由でしか呼べず、アプリのコンテナの週次ジョブからは
# 呼べない。CLAUDE.md §9 の「launchd 不使用」はパイプラインのスケジューラの話で、ホスト補助の常駐化は
# 公開サイトの配信・bridge と同じくこの LaunchAgent を正とする (利用者承認 2026-11-27)。
set -euo pipefail

LABEL="com.cti.kuebiko-weekly-adjudicate"
PLIST="$HOME/Library/LaunchAgents/${LABEL}.plist"
LOG="$HOME/Library/Logs/kuebiko-weekly-adjudicate.log"
REPO="$(cd "$(dirname "$0")/.." && pwd)"

if [[ "${1:-}" == "--uninstall" ]]; then
  launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
  rm -f "$PLIST"
  echo "uninstalled: $LABEL"
  exit 0
fi

NODE_BIN="$(dirname "$(command -v uv || echo /opt/homebrew/bin/uv)")"

mkdir -p "$HOME/Library/LaunchAgents"
cat >| "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>${LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>${REPO}/scripts/run_weekly_adjudicate.sh</string>
  </array>
  <key>WorkingDirectory</key><string>${REPO}</string>
  <!-- 毎時 :50。週次の抜き出し (月曜 07:40 JST) の後の最初の :50 に裁定が走る。
       分だけの指定なので Mac の時間帯に依存しない (CLAUDE.md §7 の LaunchAgent の約束)。 -->
  <key>StartCalendarInterval</key>
  <dict><key>Minute</key><integer>50</integer></dict>
  <key>RunAtLoad</key><false/>
  <key>StandardOutPath</key><string>${LOG}</string>
  <key>StandardErrorPath</key><string>${LOG}</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>TZ</key><string>Asia/Tokyo</string>
    <key>PATH</key>
    <!-- uv と docker (psql の照会) が LaunchAgent の既定 PATH に入らないため明示する -->
    <string>${NODE_BIN}:${HOME}/.local/bin:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin</string>
  </dict>
</dict>
</plist>
EOF

launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "installed: $LABEL (毎時 :50 / log: $LOG)"
launchctl print "gui/$(id -u)/${LABEL}" 2>/dev/null | grep -E "state|runs" | head -3 || true
