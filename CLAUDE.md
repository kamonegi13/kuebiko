# CLAUDE.md — kuebiko (Claude Code 用)

@AGENTS.md

---

## Claude Code 固有の事項

上の AGENTS.md (全エージェント共通のガイド、旧 CLAUDE.md) をすべて読み込んでいる。**ルールの追加・変更は AGENTS.md に書く**。ここには Claude Code にしか効かない事項だけを書く。

- **このリポジトリでの役割** (AGENTS.md §14): 2026-12-24 から作業環境は Antigravity に一本化し、Claude は主に bridge 経由で呼ばれる。この会話を使うのは、利用者が直接頼んだときだけ。
- **私的な文脈**: `CLAUDE.local.md` (git 管理外) を併読する。その内容をコード・コミット・公開文書へ書き戻さない。
- **記録 (memory)**: Claude Code の自動記録 (`~/.claude/projects/<project>/memory/`) は非公開。Antigravity にも読ませるため `scripts/sync_agent_config.sh` が `.agents/memory` へリンクする。
- **サブエージェントのモデル**: 組み込みのエージェントには `model` を明示する (探索 = haiku・実装/調査 = sonnet・計画 = opus)。
