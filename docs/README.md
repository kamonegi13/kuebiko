# Kuebiko ドキュメント案内

このディレクトリ配下のうち、現行の運用・アーキテクチャ理解に必要な主要ドキュメントへの案内です。
開発・セキュリティの最上位規約はリポジトリルートの [AGENTS.md](../AGENTS.md)、脆弱性報告方針は [SECURITY.md](../SECURITY.md) を参照してください。

## 導入・運用

| 文書 | 内容 |
|---|---|
| [deployment.md](deployment.md) | Docker Compose サービス構成、ネットワーク・DB 権限分離、起動・更新・一時停止・復旧手順 |
| [mobile-access.md](mobile-access.md) | 閲覧専用インスタンス (`readonly`)、`write-relay`、Cloudflare Tunnel / Access、Tier0/1/2 境界、PWA |
| [local_overlay.md](local_overlay.md) | `config/local/` による運用者ローカル上書き層の設計と公開/非公開の線引き |

## アーキテクチャ・主要機能

| 文書 | 内容 |
|---|---|
| [model_tier_architecture.md](model_tier_architecture.md) | 能力ティア方式、中国系モデル 3 層 denylist、外部 LLM フォールバック設計 |
| [pir_system.md](pir_system.md) | PIR / SIR 定義、LLM 構造化、独立 2 レーン昇格・Spotlight との統合 |
| [stix_export.md](stix_export.md) | STIX 2.1 書き出し仕様（決定論 ID、独自拡張、単一 IOC 精査関門、被害者分離） |

## 品質・運用履歴

| 文書 | 内容 |
|---|---|
| [accuracy_targets.md](accuracy_targets.md) | 各処理工程の精度目標値と測定方針 |
| [llm_stack_history.md](llm_stack_history.md) | LLM モデル割当の変更履歴 |
| [changelog_flags.md](changelog_flags.md) | 実行時フラグの変更とロールバック履歴 |

---

> **補足**: `docs/` 配下のその他ファイル（`docs/design/`・`docs/handoff/`・`docs/history/` および日付付き設計書・監査記録）は、開発過程の設計検討・評価・履歴アーカイブであり、現行の実装と異なる場合があります。最新の実装・ジョブ定義・画面構成の正本（SSoT）はコード（`src/`・`frontend/src/components/nav.ts`・`config/runtime_flags.yaml`）を参照してください。
