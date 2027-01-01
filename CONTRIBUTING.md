# Contributing to kuebiko

個人運用の CTI ツールですが、Issue や PR は歓迎します。小さく、検証可能で、意図が明確な変更を好みます。

> 個人プロジェクトのため、レビューおよび対応はベストエフォートで行います。開発規約・アーキテクチャ方針の最上位ガイドは [AGENTS.md](AGENTS.md) を参照してください。

## 開発環境

```bash
uv sync                                  # Python 3.12+ / uv
cd frontend && npm install               # React SPA (Vite)
```

任意で同梱の Git フックを有効化すると、コミット／プッシュ前に自動検証が走ります:

```bash
git config core.hooksPath scripts/githooks
```

## PR を出す前のチェック

CI (`.github/workflows/ci.yml`) および `scripts/githooks/pre-push` と同じ検査を通してください:

```bash
uv run ruff check src tests
uv run ruff format --check src tests
uv run mypy src/ tests/                  # strict (pyproject.toml 既定、tests/ も対象)
uv run pytest tests/unit/gates -q        # 構造・リンク・衛生関門
uv run pytest tests/unit -q
cd frontend && npx tsc --noEmit && npx vitest run
```

## コーディング・テスト規約 (詳細: [AGENTS.md](AGENTS.md) §3 / §7)

- **新規モジュールはテストとセットで**: `tests/unit/` 配下に外部通信・`.env`・`data/` から隔離した単体テストを追加する（カバレッジ目標 80%+）。
- **型と不変性**: パブリック関数に型ヒント必須。`dataclass(frozen=True)` / Pydantic frozen を優先。
- **サイズと可読性**: 関数 50 行以下・ファイル 400 行目安・ネスト 4 段以下・マジックナンバー禁止。
- **置き換えの完了条件**: 旧経路やフラグを廃止する場合は、同じ PR で読み手・テスト・ドキュメント・設定定義をすべて整理する。
- **言語**: コメント・ドキュメントは日本語可、コード識別子は英語。

## 絶対の制約（違反する PR は却下）

- **中国系 LLM / Embedding を使用・許可するコードを入れない** ([AGENTS.md](AGENTS.md) §4。3 層 denylist はコード所有であり config 化しない)。
- **シークレット・実ドメイン・運用固有情報を入れない**: コード・コメント・コミットメッセージ・テスト fixture に実ドメインや個人ホームパスを含めない（サンプルには `kuebiko.example` や RFC 5737 アドレスを使用）。
- **記事生本文・認証情報をログに出さない**: 機密マスクを迂回するロギングや API レスポンスを追加しない。
- **外部 LLM への無断送信を行わない**: 既定はローカル LLM とし、利用者が明示割当した場合のみ外部プロバイダを使用する。

## セキュリティ報告

脆弱性や機密露出の懸念は公開 Issue ではなく [SECURITY.md](SECURITY.md) の手順に従い、GitHub の [Private Vulnerability Reporting](https://github.com/kamonegi13/kuebiko/security/advisories/new) から報告してください。
