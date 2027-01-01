# PIR (Priority Intelligence Requirements) System

> ⚠ **呼称の注記 (2026-09-15)**: 本システムの `pir_*` は doctrine の PIR (決定に紐づく問い)
> ではなく、実体は **収集主題 + 照合信号 + 重要度** (doctrine でいう SIR 相当) である。
> doctrine の PIR にあたるのは常設情報要求 (standing situation、答えと確度と軌跡を持つ)。
> 層の整理は [intelligence_requirements_layering.md](intelligence_requirements_layering.md)。
> 改名はしていない (config key / API path / UI へ波及するため。概念の分離と改名は別の決定)。

CTI doctrine の中心概念 PIR を tool の first-class entity として扱うシステム。
**DB (`config_store`, key=`pir`) を single source of truth** とし (`config/delivery/pir.yaml` は初回 seed 専用)、
synthesis / Spotlight / daily focus / KPI を駆動する (routing への直接注入は無し)。

## 設計原則

1. **PIR is canonical intent**: description (自然文) が user の意図、structured
   fields は LLM compile された中間表現。description 編集で再 compile 可能。
2. **役割分離 (PIR=関心の定義と評価 / routing=配信)**: 配信チャンネルの決定権は routing rules が専属で持つ (`target_channel` は 2026-06-13 に撤去済)。主経路の triage は平らな基準 (`triage_rubric`) を使い、PIR 注入は `force_pir` (geo rescue) のみ。記事の昇格・朝トリアージでは「日本向け CTI 軸」と「PIR / SIR 一致」を独立 2 レーン (OR 条件) として扱う。
3. **差分起動 Spotlight**: Spotlight 生成は直近 7 日窓で新規差分がある場合のみ再生成する (`SPOTLIGHT_DIFF_SKIP`)。
4. **Shadow mode**: 期間限定 / tag / weak・exclude signals は 2026-07-23 に撤去済。自動提案など未採用の高度機能のみ据え置き。

## アーキテクチャ

```
DB config_store (key=pir; config/delivery/pir.yaml は初回 seed 専用)
   │
   ├─ src/pir/loader.py        yaml/DB ↔ Pydantic (PirConfig, Pir)
   ├─ src/pir/models.py        schema (match + llm_judge + spotlight)
   ├─ src/pir/compiler.py      LLM 経由 description → structured fields
   ├─ src/pir/evaluator.py     article × PIR の match logic (preview / KPI 共有)
   ├─ src/pir/integration.py   triage (force_pir) / synthesis への注入 helper
   ├─ src/pir/article_facts.py 記事ファクトの抽出・正規化
   ├─ src/pir/signal_match.py  述語ツリーによる signal-first 照合
   ├─ src/pir/llm_judge.py     概念 PIR の LLM 主題判定層
   ├─ src/pir/persist.py       DB (config_store) 永続化・版管理
   │
   ├→ src/tools/article_triage.py: force_pir 時の PIR-driven prompt template
   ├→ src/synthesis/generator.py: prompt に pir_context 注入
   │
   ├─ src/ui/api/pir.py        CRUD + KPI + preview + compile API
   └─ frontend/src/pages/ConfigPage.tsx (SIR タブ) / 脅威状況ページ
```

## yaml schema (初回 seed / DB 保存形式)

```yaml
version: 1
mission: 日本の CTI 担当者として、日本標的の脅威を漏らさず検知する
priorities:
  - id: pir_china_apt                       # 一意 ID
    title: 中国系 APT 動向                  # 表示用
    description: |                          # canonical intent (LLM compile の元)
      中国系 APT (Volt Typhoon, ...) の動向を最優先で検知。
    enabled: true                           # on/off

    # signal-first 述語ツリー (match)
    match:
      any:
        - actors: [Volt Typhoon, APT41, ...]
        - countries: [CN]

    # 概念 PIR 用 LLM 主題判定 (任意)
    llm_judge:
      enabled: false
      criteria: ""

    # 重要度目安 (配信チャンネルは routing rules が専属決定)
    target_importance: high                 # high | medium | low | auto

    # Spotlight
    spotlight:
      enabled: false                        # true で自動 Spotlight 生成
      title: "🇨🇳 中国 APT 動向"
      window: daily                         # 毎日・直近 7 日窓

    # 自動メタデータ
    metadata:
      created_at: ...
      updated_at: ...
      migrated_from: article_triage.py:hardcoded:pir_china_apt
      approved_by_user: false               # false = UI 上で「承認待ち」banner
      rationale: ...                        # LLM compile の理由
```

## 運用 flow

### 新規 PIR 作成 (UI)

```
/app/config/sir/edit (旧 URL /app/pir/edit は転送)
  Step 1: description 入力 (Level 1、自然文)
  Step 2: [🤖 AI で構造化] click
  Step 3: LLM (dialog ティア。既定 gemma4:26b、本番は claudecode:haiku) で structured 生成
  Step 4: 6 カテゴリ別に提示 (検索語彙 / 攻撃主体 / 業界 / 国 / 情報源 / Spotlight)
  Step 5: user が review / chip 追加削除 / confidence dot で確信度確認
  Step 6: [👀 Preview] click で過去 7d match 件数 + サンプル表示
  Step 7: [Save] → DB (config_store) に版保存し、SIR 管理画面 (`/app/config/sir` 等) へ戻る
```

### 既存 hardcoded PIR の migration (歴史記録・現在は DB SSoT のため役目終了)

```bash
# preview (実行されない)
uv run python scripts/migrate_existing_pir.py

# 本実行 (当時の初期投入用。現在は DB SSoT のため新規運用では使わない)
uv run python scripts/migrate_existing_pir.py --apply
```

(歴史記録) 当時は 13 high + 4 medium = 17 PIR が draft として初期投入された。現在は DB (`config_store`, key=`pir`) が SSoT。

### Behavior preservation verification

```bash
uv run python scripts/verify_pir_migration.py            # quick (30 件)
uv run python scripts/verify_pir_migration.py --n 300    # 本格 (300 件)
```

検証基準:
- 全体 agreement rate: >= 90%
- high → low の flip: 0 件 (許容ゼロ)
- medium → low の flip: <= 2%
- JP feeds の medium+ 維持率: >= 95%
- 重要 actor の high 維持率: >= 95%

## 緊急 rollback

環境変数の切り替えはない (2026-12-25 に撤去)。原因ごとに戻す。
- PIR の編集が原因: `GET /api/v1/config-history/pir` で版を確かめ、
  `POST /api/v1/config-history/pir/revert` に `{"version": <戻し先>}` を送る。次の実行から反映。
- triage の指示文の編集が原因: 同じ手順を key `triage_rubric` で行う。
  層分けそのものを外すときは `.env` に `TRIAGE_COMPOSER=0` を書き kuebiko を再作成する。
- モデルが原因: AGENTS.md §2 の「LLM モデルの切替手順」の 5。

## Shadow features の観察結果 (2026-07-23 クローズ)

観察期間 (~2ヶ月) の結論: **F1/F2/F3 は利用 0 件で撤去** (2026-07-23)。弱補強は
条件ツリーの keyword AND 枝、除外は not 節が同じ意図をより正確に表現する
([pir_authoring_unification_design.md](pir_authoring_unification_design.md))。
過去データの残存キーは `loader.strip_legacy_pir_keys` が読み捨てる。

| F# | 機能 | 結論 |
|---|---|---|
| F1 | valid_from / valid_until | 撤去 (設定 0 件) |
| F2 | tags | 撤去 (設定 0 件、21 PIR 規模で grouping 需要なし) |
| F3 | weak / exclude signals | 撤去 (設定 0 件、条件ツリーで表現) |
| F4 | coverage time series | KPI (7d/30d + Coverage widget) として実装済 |
| F5 | 自動 PIR 提案 (stub) | 据え置き (発見支援の査定 2026-06-14 に整合) |
| F6 | PIR 重複検知 (未実装) | 据え置き (実害未観測) |

## 関連

- AGENTS.md §13 "PIR-driven architecture"
- [pir_signal_first_matching_design.md](pir_signal_first_matching_design.md) —
  照合の signal-first 再設計 (2026-07-22〜23。keyword OR → 意味プロパティ述語ツリー)
- [pir_concept_llm_judge_design.md](pir_concept_llm_judge_design.md) —
  概念 PIR の LLM 主題判定層 (2026-07-23。PIR とは何か / 3 層モデル / 検証記録)
- memory/cti_pir.md (deprecated、本システムに移行済)
- memory/jp_collection_gap_root_cause.md (この設計の前提となった問題)
