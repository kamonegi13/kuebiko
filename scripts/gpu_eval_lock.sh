#!/bin/bash
# 評価で GPU (Ollama) を使うときの排他 (11-28)。本番の毎時の収集と取り合わないよう、
# 1 本ずつ・毎時 :00-:20 は待つ。使い方: scripts/gpu_eval_lock.sh <command...>
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LOCK="$ROOT/data/.gpu_eval.lock"
while :; do
  m=$((10#$(date +%M)))
  if [ "$m" -ge 0 ] && [ "$m" -lt 20 ]; then sleep 60; continue; fi
  if mkdir "$LOCK" 2>/dev/null; then break; fi
  sleep 30
done
trap 'rmdir "$LOCK" 2>/dev/null' EXIT
"$@"
