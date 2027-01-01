<p align="center">
  <img src="frontend/public/pwa/icon-192.png" alt="Kuebiko logo" width="76" />
</p>

<h1 align="center">Kuebiko (久延毘古)</h1>

<p align="center">
  <strong>Self-Hosted Local-LLM CTI Workbench / 日本向け脅威インテリジェンス収集・構造化・情勢分析基盤</strong>
</p>

<p align="center">
  <a href="https://github.com/kamonegi13/kuebiko/actions/workflows/ci.yml"><img src="https://github.com/kamonegi13/kuebiko/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT" /></a>
  <img src="https://img.shields.io/badge/Python-3.12%2B-3776AB.svg" alt="Python 3.12+" />
</p>

<p align="center">
  <a href="#english-summary">English Summary</a> ·
  <a href="#必要環境--クイックスタート">クイックスタート</a> ·
  <a href="docs/README.md">ドキュメント案内</a> ·
  <a href="SECURITY.md">Security</a>
</p>

> [!IMPORTANT]
> **個人運用 (single-analyst) 向けのセルフホスト基盤です。** 管理面 (`127.0.0.1:8001`) はローカルホスト専用であり、直接インターネットへ公開しない前提で設計しています（外部閲覧は権限・ネットワークを分離した閲覧専用面または静的公開面を使用します）。

公開情報源（RSS・一次ソース Web・任意 Grok 等）から脅威情報を継続収集し、既定ローカル LLM で要約・構造化・重複排除を行います。
「日本向け CTI 軸」と「運用者定義の PIR / SIR」の **独立 2 レーン** で重要事象を昇格させ、事象ニュースと証拠接地の ACH 情勢台帳を構築します。
成果物は **Discord BLUF 配信**・**React SPA ワークベンチ**・**STIX 2.1** へ出力し、日々のトリアージから週次の情勢評価までを一貫支援します。

![Kuebiko ダッシュボード — Morning Triage / Event News / Notable Vulnerabilities (合成データ / Sample data)](docs/assets/ui-dashboard.webp)

---

## English Summary

**Kuebiko** is a self-hosted Cyber Threat Intelligence (CTI) workbench built and operated for single-analyst, Japan-focused CTI workflows. It continuously collects public reporting, removes URL and cross-lingual semantic duplicates, promotes relevant items through two independent lanes (Japan-focused CTI criteria **or** operator-defined PIR/SIR matches), and synthesizes them into multi-source event news, evidence-grounded ACH situation ledgers, and STIX 2.1 bundles.

- **Outputs:** Discord BLUF alerts/briefings, a React SPA analyst workbench, and validated STIX 2.1 exports
- **LLMs:** Local Ollama models by default with a code-owned 3-layer denylist for Chinese-origin models; optional external integrations are documented under [External data flows](#外部送信の一覧)
- **Security:** Separated local admin (`127.0.0.1`), read-only remote (`write-relay` + read-only DB role + Cloudflare Access), and optional static public surfaces
- **Language:** The Web UI, generated reports, and detailed documentation are primarily in **Japanese**

Start with [Quick Start](#必要環境--クイックスタート), [Deployment Guide](docs/deployment.md), or [Security Policy](SECURITY.md).

---

## アナリストの 4 導線

収集量をそのまま流すのではなく、判断の粒度と所要時間（想定）に応じて 4 つの導線に分離しています。

| 導線 | 想定時間 | 使う面 | 得られる判断 |
|---|---|---|---|
| **速報アラート** | 約 1 分 | Discord push | 緊急脆弱性・国内実害など即応が必要な事象の把握 |
| **朝トリアージ** | 約 5 分 | ダッシュボード / 朝刊ブリーフ | 2 レーン必読（国内実害・悪用中脆弱性・戦域並走・新 TTP / SIR 一致）の確認 |
| **週次マクロ ⇄ ミクロ** | 約 15 分 | 脅威状況 / 事象ニュース / 週次深掘り | 情勢台帳の仮説推移・根拠の支持/反証・長期トレンドの点検 |
| **随時深掘り・連携** | 随時 | 分析チャット / ニュース検索 / STIX 2.1 | 蓄積データへの根拠付き照会、TIP / OpenCTI / MISP 向け STIX 書き出し |

![脅威状況・情勢台帳 — ACH 改訂推移と接地証拠 (合成データ / Sample data)](docs/assets/ui-threat-situation.webp)

### Discord BLUF 出力例（合成データ / Sample data）

> **🔴 ExampleNet 公開エッジ機器の認証回避脆弱性 (CVE-2099-0001) — 実環境悪用を確認**
> **BLUF:** 架空ベンダ ExampleNet 製エッジゲートウェイの認証回避に対し、複数センサーで悪用試行を観測。管理面の外部遮断と緊急パッチ適用が最優先。
> - **影響・根拠:** 独立 3 媒体が報道（一次アドバイザリあり）／ 精査済み IOC: `192.0.2.44`, `edge-gw.example`
> - **被害状況:** 確定 1 組織（架空電力 A 社・保守ポータル試行、制御系影響なし）／ 主張のみ 2 組織（未確認として分離）
> - **詳細 / STIX:** `https://kuebiko.example/app/eventnews`

<details>
<summary>事象ニュース画面を見る（複数報道統合・被害者の「確定 / 主張のみ」分離）</summary>

![事象ニュース一覧 — 複数報道統合と被害確定・主張分離 (合成データ / Sample data)](docs/assets/ui-eventnews.webp)

</details>

---

## 主な機能

- **独立 2 レーン昇格**: 「日本向け CTI 4 軸（国内実害・KEV/悪用中脆弱性・海外軍事×サイバー並走・大規模新 TTP）」と「運用者定義の PIR / SIR 一致」を独立 OR 条件で昇格し、見逃しを防止。
- **マルチソース収集と 2 段重複排除**: RSS、sitemap / HTML スクレイパ、任意の Grok レポート、被害公表・KEV・MITRE ATT&CK を統一取込し、URL 正規化 SHA-256 と多言語ベクトル類似度で重複排除。
- **構造化 CTI と単一精査関門**: 単一 IOC 精査関門（構文検証＋LLM 検証・棄却ノイズの再浮上防止）、被害組織の「確定 (`confirmed`) / 主張のみ (`claimed_only`)」分離、本文裏付け付き TTP 抽出、MITRE 同期アクター辞書。
- **PIR / SIR 駆動と差分 Spotlight**: 自然文の情報要求を LLM で構造化し、評価・総括文脈・差分起動の縦断 Spotlight に連動（詳細: [docs/pir_system.md](docs/pir_system.md)）。
- **事象ニュースと証拠接地 ACH 情勢台帳**: 同一事象の複数報道を独立媒体数付きで統合。情勢台帳は「観測（未読）」と「判断（ACH 評価済み証拠）」を状態分離し、支持・反証・確度上限を開示。
- **分析ワークベンチと STIX 2.1**: React SPA（概観 / インテリジェンス / コンテンツ / 運用 / 設定）から検索・分析チャット・ジョブ管理・設定版履歴を提供し、記事・事象・情勢・アクター単位で検証済み STIX 2.1 を書き出し（詳細: [docs/stix_export.md](docs/stix_export.md)）。

---

## 仕組み（アーキテクチャ）

設計の背骨は **単方向の情報フロー（収集 → 事実台帳 → 評価・判断 → 製品 → 提示）** と **SSoT の一元化**（運用設定は PostgreSQL `config_store` で版管理し、稼働アプリは Git を触らない）です。

### 処理フロー (Intelligence Flow)

```mermaid
flowchart TB
    SRC["公開情報源群<br/>RSS / Web Scraper / Grok / KEV / MITRE / 被害公表"]
    DEDUP["収集・本文抽出・2段重複排除<br/>URL SHA-256 + Embedding"]
    TRIAGE["独立 2 レーン昇格 &amp; 要約<br/>Lane A (日本CTI軸) OR Lane B (PIR/SIR)"]
    CTI["構造化 CTI 精査<br/>単一 IOC 関門 / 被害確定・主張分離 / TTP裏付け"]
    FACT[("事実の台帳 (PostgreSQL)<br/>articles / entities / local_kb")]
    EVNEWS["事象ニュース統合<br/>複数報道・独立媒体数"]
    LEDGER[("情勢台帳 &amp; ACH<br/>situations / revisions / grounded evidence")]
    OUT_DC["Discord BLUF<br/>速報・朝夕ブリーフ (push)"]
    OUT_UI["React SPA<br/>トリアージ・分析チャット・運用"]
    OUT_STIX["STIX 2.1<br/>OpenCTI / MISP 連携"]
    OUT_PUB["静的公開面 (任意)<br/>要約・出典 URL のみ"]

    SRC --> DEDUP --> TRIAGE --> CTI --> FACT
    TRIAGE -. "緊急 push" .-> OUT_DC
    FACT --> EVNEWS
    FACT --> LEDGER
    EVNEWS --> OUT_UI
    LEDGER --> OUT_DC
    LEDGER --> OUT_UI
    FACT --> OUT_STIX
    LEDGER --> OUT_STIX
    EVNEWS --> OUT_PUB
```

### 信頼境界と書込経路 (Trust Boundaries & Write Paths)

```mermaid
flowchart TB
    subgraph T1["Tier 1: 遠隔閲覧面 (Cloudflare Tunnel + Access)"]
        MOBILE["外出先端末"] -->|"JWT 検証 (fail-closed)"| TUN["tunnel"]
        TUN --> RO["readonly (READ_ONLY=1)<br/>.env 非マウント"]
        RO -->|"許可 3 経路のみ"| RELAY["write-relay (狭域中継)"]
    end

    subgraph T2["Tier 2: ローカル管理面 (127.0.0.1 専用)"]
        ADMIN["ローカルブラウザ<br/>(127.0.0.1:8001)"] --> FULL["kuebiko<br/>(Full UI + API + Scheduler)"]
        FULL -->|"RW"| PG[("PostgreSQL 16")]
        FULL -->|"localhost:11434"| OLLAMA["Host Ollama (Metal)"]
    end

    subgraph T0["Tier 0: 任意の静的公開面"]
        STATIC["任意の静的ホスティング<br/>(要約・出典 URL のみ)"]
        PUBLIC["一般閲覧者"] -->|"HTTPS 閲覧"| STATIC
    end

    RO -->|"RO 専用ロール (kuebiko_ro)"| PG
    RELAY --> FULL
    FULL -. "要約・URL のみ定期書き出し" .-> STATIC
```

<details>
<summary>情勢台帳の証拠状態遷移を見る（観測と判断の分離）</summary>

```mermaid
flowchart TB
    A["割当 (未読)<br/>決定論 matcher で観測記録"] -->|"定時 ACH へ供給"| B["読了・未引用<br/>prompt 供給済み / 引用なし"]
    A -->|"弱い証拠ゲート"| W["弱い証拠<br/>評価読み取りから除外"]
    B -->|"逐語引用で採用"| C["評価済み (接地証拠)<br/>支持 / 反証 / 中立 + 本文抜粋"]
    C --> D["改訂 (Revision)<br/>確度上限を較正し UI・STIX へ開示"]
```

</details>

サービスとネットワークの対応表・バックアップ・復旧手順は [docs/deployment.md](docs/deployment.md)、コード構造は [AGENTS.md](AGENTS.md) を参照してください。

---

## セキュリティと外部送信

- **ローカル LLM 既定とモデル出所方針**: 既定ではホストネイティブ Ollama のみで推論・埋込を実行します。中国系 LLM / Embedding モデルはコード所有の **3 層 denylist**（選択肢除外 / 保存時検証 / クライアント構築時検証）で遮断します（詳細: [docs/model_tier_architecture.md](docs/model_tier_architecture.md)）。
- **権限・ネットワーク分離と非再配布**: 管理面 (`kuebiko`) と閲覧専用面 (`readonly`) はネットワーク・DB 権限 (`kuebiko_ro`)・マウント (`.env` 非マウント) を分離し、記事生本文は公開面へ再配布しません（詳細: [docs/mobile-access.md](docs/mobile-access.md) / [SECURITY.md](SECURITY.md)）。

### 外部送信の一覧

| 送信先 / 外部経路 | 送るデータ | 既定 | 無効化 / 制御方法 |
|---|---|---|---|
| 購読先 RSS / 一次ソース Web | HTTP GET（中立 UA、URL 取得） | ON | 購読ソース画面で個別無効化 |
| 外部 CTI 辞書・脆弱性フィード (MITRE / KEV / EPSS / ransomware.live) | HTTP GET（公開データ取得のみ） | ON | ジョブ管理画面で該当ジョブを無効化 |
| Discord Webhook | 要約・BLUF・運用通知（記事生本文なし） | Webhook 設定時のみ | `.env` の Webhook を空にする／チャンネル `push=false` |
| Grok 取得 (IMAP / ブラウザ) | メール受信・ログインセッション Cookie | OFF（未設定時） | IMAP 未設定・ジョブ無効化 |
| 外部 LLM (Anthropic API / Claude Code sidecar) | 明示割当したティアのプロンプトのみ（埋込は常時ローカル） | OFF | API キー未設定・全ティアをローカル Ollama に割当 |
| Cloudflare Tunnel / 任意の静的公開面 | 閲覧用レスポンス / 要約・出典 URL のみ | 任意設定 | `tunnel` 未起動・`MOBILE_TUNNEL_DEFAULT_ENABLED=0` |

---

## 必要環境 & クイックスタート

| 項目 | 要件・目安 |
|---|---|
| OS / ハードウェア | **macOS (Apple Silicon Metal 推奨)**。26B〜31B 級ローカルモデルを運用する場合は統合メモリ **32 GB 以上** を推奨（32 GB 環境では全生成ティアに同一モデル 1 本を割り当てて同時常駐を回避。小型モデルへの縮小も可能）。Linux / 非 Metal 環境は GPU または外部 LLM 割当を推奨 |
| ランタイム | [Ollama](https://ollama.com/)（ホストネイティブ）、[OrbStack](https://orbstack.dev/) 推奨 / Docker Compose、PostgreSQL 16（compose 内蔵） |
| 開発ツール | Python 3.12+ / [uv](https://docs.astral.sh/uv/)、Node.js（React SPA ビルド・テスト用） |

```bash
# 1. リポジトリ取得
git clone https://github.com/kamonegi13/kuebiko.git kuebiko
cd kuebiko

# 2. ホスト側 Ollama 起動と公開モデル取得
brew install ollama && brew services start ollama
ollama pull gemma4:26b
ollama pull snowflake-arctic-embed2

# 3. 初回セットアップ (.env 雛形生成・POSTGRES_PASSWORD 自動設定・data/ 作成)
bash scripts/setup.sh
vim .env   # 必要に応じて Discord Webhook 等を設定

# 4. ビルド & 起動 (postgres → kuebiko → write-relay → readonly の順で起動)
docker compose up -d --build kuebiko readonly

# 5. 初回モデル割当 (コード既定は非公開 SFT 枠を参照するため、公開モデル環境では起動直後に必須)
curl -fsS -X POST http://127.0.0.1:8001/api/v1/model-tiers \
  -H 'Content-Type: application/json' \
  -d '{"tiers":{"reasoning":"gemma4:26b","narrative":"gemma4:26b","fast":"gemma4:26b","dialog":"gemma4:26b","embedding":"snowflake-arctic-embed2"}}'

# 6. 管理画面を開く
open http://127.0.0.1:8001/
```

> 能力ティアの解決規則・step 上書き・DB 版履歴からのロールバックは [docs/model_tier_architecture.md](docs/model_tier_architecture.md)、詳細な運用・復旧手順は [docs/deployment.md](docs/deployment.md) を参照してください。

---

## ドキュメント・開発・ライセンス

| 目的 | 参照先 |
|---|---|
| 運用・アーキテクチャ文書一覧 | [docs/README.md](docs/README.md) |
| 開発手順・テスト・PR 規約 | [CONTRIBUTING.md](CONTRIBUTING.md) / [AGENTS.md](AGENTS.md) |
| 脆弱性報告・セキュリティ方針 | [SECURITY.md](SECURITY.md) |

- **サポート方針**: `main` ブランチのローリング更新で運用しています。個人プロジェクトのため Issue / PR 対応はベストエフォートです。
- **ライセンス**: **MIT**（[LICENSE](LICENSE)）。サードパーティのモデル・ライブラリは各ライセンスに従います（Gemma Terms of Use、snowflake-arctic-embed2 [Apache-2.0] 等）。
- **外部データソース帰属**: 脅威情報・脆弱性・辞書同期で参照する公開データ（MITRE ATT&CK、CISA KEV、FIRST EPSS、ransomware.live ほか各一次ソース）の権利および利用条件は各提供元に帰属します。
