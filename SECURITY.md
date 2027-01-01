# Security Policy

## 脆弱性の報告 (Reporting a Vulnerability)

セキュリティ上の脆弱性や機密露出の懸念を発見した場合は、公開 Issue には投稿せず、GitHub の **[Private Vulnerability Reporting](https://github.com/kamonegi13/kuebiko/security/advisories/new)** から非公開で報告してください。

報告に含めていただきたい情報:
- 該当するパス・エンドポイント・設定条件
- 再現手順（可能であれば最小の PoC）
- 想定される影響範囲

> 個人運用プロジェクトのため、確認および修正対応はベストエフォートで行います。

## サポート対象

- `main` ブランチ（ローリング更新）のみを対象とします。過去のコミットに対するバックポートは原則行いません。

## 設計上のセキュリティ前提

Kuebiko は **個人運用（single-analyst）のセルフホスト基盤** として設計されています。以下の前提から逸脱する構成はサポート対象外です。

- **管理面の外部非公開**: full インスタンス (`127.0.0.1:8001`) はローカルホスト専用であり、直接インターネットへ公開する構成は想定していません。
- **3 層分離と権限最小化**: 外部閲覧は `readonly` インスタンス + `write-relay` + `kuebiko_ro` 最小権限ロール + Cloudflare Access JWT 検証（fail-closed）で境界を分離します。詳細は [docs/mobile-access.md](docs/mobile-access.md) を参照してください。
- **ローカル LLM 既定とモデル出所方針**: 既定はローカル Ollama を使用し、中国系 LLM / Embedding モデルはコード所有の 3 層 denylist で除外します。詳細は [docs/model_tier_architecture.md](docs/model_tier_architecture.md) と [AGENTS.md](AGENTS.md) §4 を参照してください。
- **シークレットと本文の保護**: 認証情報は `.env` のみで保持し、ログ・UI レスポンス・コミット・公開面へ出力しません。収集記事の生本文は外部公開面へ再配布しません。

## 開発・報告時の衛生ルール

Issue や PR に運用固有の情報（実ドメイン、Webhook URL、API キー、IMAP 認証情報、私的 PIR 内容、収集記事の生本文）を貼り付けないでください。テスト用サンプルのドメインには `.example`（例: `kuebiko.example`）を使用してください。
