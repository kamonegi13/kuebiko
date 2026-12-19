#!/usr/bin/env bash
# Antigravity と Claude Code で設定・記録を共用するための同期 (冪等、読み取り元は変更しない)。
#
#   bash scripts/sync_agent_config.sh            # 実行
#   bash scripts/sync_agent_config.sh --dry-run  # 何を作るかだけ表示
#
# 作るもの (すべて .agents/ 配下 = git 管理外。絶対パスのリンクと私的な記録を含むため):
#   .agents/rules/10-user-global-rules.md  利用者の共通ルール (~/.claude/rules の主要なもの) を 1 つに連結
#   .agents/memory                          Claude Code の記録 (memory) へのシンボリックリンク
#
# Antigravity は AGENTS.md を読み、さらに .agents/rules/*.md (直下の .md だけ) を読む。
# 最上位ガイドは AGENTS.md (リポジトリ直下、git 管理)。ここは「端末ローカルの共有物」だけを扱う。
set -euo pipefail

DRY=0
[[ "${1:-}" == "--dry-run" ]] && DRY=1

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CLAUDE_HOME="${CLAUDE_HOME:-$HOME/.claude}"
RULES_SRC="$CLAUDE_HOME/rules"
# Claude Code は作業ディレクトリの絶対パスの "/" を "-" にして記録の置き場を決める
PROJECT_KEY="$(printf '%s' "$ROOT" | sed 's#/#-#g')"
MEMORY_SRC="$CLAUDE_HOME/projects/$PROJECT_KEY/memory"
OUT="$ROOT/.agents"

# 連結する共通ルール (Claude Code 固有の agents / hooks / performance は除く)
RULE_FILES=(
  common/coding-style.md
  common/testing.md
  common/git-workflow.md
  common/security.md
  common/code-review.md
  python/coding-style.md
  python/testing.md
  typescript/coding-style.md
)

run() { if [[ $DRY -eq 1 ]]; then echo "[dry-run] $*"; else "$@"; fi; }

echo "ROOT        : $ROOT"
echo "ルールの元  : $RULES_SRC"
echo "memory の元 : $MEMORY_SRC"

run mkdir -p "$OUT/rules"

# --- 1. 共通ルールを 1 ファイルに連結 (毎回作り直す = 元の変更に追随) ---
if [[ -d "$RULES_SRC" ]]; then
  tmp="$(mktemp)"
  {
    echo "# 利用者の共通ルール (Claude Code の ~/.claude/rules から生成。直接編集しない)"
    echo
    echo "> scripts/sync_agent_config.sh が連結した。変更するなら元のファイルを直して再実行する。"
    echo "> このリポジトリのルールは AGENTS.md が優先する (矛盾したら AGENTS.md)。"
    for f in "${RULE_FILES[@]}"; do
      if [[ -f "$RULES_SRC/$f" ]]; then
        echo; echo "---"; echo; echo "<!-- source: rules/$f -->"; echo
        cat "$RULES_SRC/$f"
      else
        echo "(skip: $f が無い)" >&2
      fi
    done
  } > "$tmp"
  if [[ $DRY -eq 1 ]]; then
    echo "[dry-run] $OUT/rules/10-user-global-rules.md を作る ($(wc -c < "$tmp") bytes)"; rm -f "$tmp"
  else
    mv "$tmp" "$OUT/rules/10-user-global-rules.md"
    echo "作成: .agents/rules/10-user-global-rules.md ($(wc -c < "$OUT/rules/10-user-global-rules.md") bytes)"
  fi
else
  echo "skip: $RULES_SRC が無い (共通ルールは同期しない)" >&2
fi

# --- 2. Claude Code の記録 (memory) へのリンク ---
if [[ -d "$MEMORY_SRC" ]]; then
  run ln -sfn "$MEMORY_SRC" "$OUT/memory"
  echo "リンク: .agents/memory -> $MEMORY_SRC (索引は .agents/memory/MEMORY.md)"
else
  echo "skip: $MEMORY_SRC が無い (memory は共有しない)" >&2
fi

echo "完了。Antigravity では AGENTS.md と .agents/rules/ が読まれる。"
