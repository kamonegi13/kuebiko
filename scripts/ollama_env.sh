#!/usr/bin/env bash
# Ollama の常駐設定を launchctl 環境変数で固定する (HO-09 / HO-13 / M4)。
#
# ログイン時 (LaunchAgent io.kuebiko.ollama-env) または手動で実行する:
#   1. launchctl setenv OLLAMA_NUM_PARALLEL 1
#   2. .env に OLLAMA_CONTEXT_LENGTH_EXPECTED があれば OLLAMA_CONTEXT_LENGTH を固定
#   3. 古いローテートログ (~/.ollama/logs/server-[2-9].log) を削除 (HO-13)
#   4. 既に起動中の Ollama の server config が期待と違えば再起動して反映
export TZ=Asia/Tokyo
set -uo pipefail

REPO="${KUEBIKO_REPO:-$(cd "$(dirname "$0")/.." && pwd)}"
ENV_FILE="${KUEBIKO_ENV_FILE:-${REPO}/.env}"
OLLAMA_LOG="${OLLAMA_SERVER_LOG:-${HOME}/.ollama/logs/server.log}"
OLLAMA_URL="${KUEBIKO_OLLAMA_URL:-http://127.0.0.1:11434}"

log() {
  echo "$(date '+%F %T') [ollama_env] $*"
}

# 1. OLLAMA_NUM_PARALLEL=1 を固定
launchctl setenv OLLAMA_NUM_PARALLEL 1
log "setenv OLLAMA_NUM_PARALLEL=1"

# 2. OLLAMA_CONTEXT_LENGTH_EXPECTED が .env にあれば反映
EXPECTED_CTX=""
if [[ -f "$ENV_FILE" ]]; then
  raw_ctx="$(grep -E '^OLLAMA_CONTEXT_LENGTH_EXPECTED=' "$ENV_FILE" | tail -n 1 | cut -d= -f2- | tr -d '[:space:]')"
  if [[ "$raw_ctx" =~ ^[0-9]+$ ]]; then
    EXPECTED_CTX="$raw_ctx"
  fi
fi

if [[ -n "$EXPECTED_CTX" ]]; then
  launchctl setenv OLLAMA_CONTEXT_LENGTH "$EXPECTED_CTX"
  log "setenv OLLAMA_CONTEXT_LENGTH=${EXPECTED_CTX}"
fi

# 3. 古い Ollama ログ (server-[2-9].log) を削除 (HO-13)
if [[ -d "${HOME}/.ollama/logs" ]]; then
  rm -f "${HOME}/.ollama/logs"/server-[2-9].log 2>/dev/null || true
fi

# 4. 起動中の Ollama が期待設定と違えば再起動する
if curl -sf --max-time 3 "${OLLAMA_URL}/api/tags" >/dev/null 2>&1; then
  config_line=""
  if [[ -f "$OLLAMA_LOG" ]]; then
    config_line="$(head -n 200 "$OLLAMA_LOG" | grep 'msg="server config"' | tail -n 1 || true)"
  fi
  needs_restart=0
  if [[ -n "$config_line" ]]; then
    if [[ "$config_line" != *"OLLAMA_NUM_PARALLEL:1"* ]]; then
      needs_restart=1
    fi
    if [[ -n "$EXPECTED_CTX" && "$config_line" != *"OLLAMA_CONTEXT_LENGTH:${EXPECTED_CTX}"* ]]; then
      needs_restart=1
    fi
  fi
  if [[ "$needs_restart" -eq 1 ]]; then
    log "server config mismatch; restarting Ollama"
    osascript -e 'quit app "Ollama"' >/dev/null 2>&1 || pkill -TERM -x Ollama >/dev/null 2>&1 || true
    sleep 10
    open -g -a Ollama >/dev/null 2>&1 || true
    log "restarted Ollama"
  else
    log "Ollama already matches expected settings (or config line unavailable)"
  fi
fi
