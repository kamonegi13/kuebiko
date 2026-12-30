# 02b. 全 35 ステップ To-Be マトリクス・全体フロー 8 連接要領・詳細インターフェース仕様

> 本書は [02_requirements_and_architecture.md](02_requirements_and_architecture.md)（Rev 5: Opus Rev 4 全指摘 H-1〜H-12 / M-1〜M-13 反映済）の具体的設計図である。

---

## 1. 全 35 稼働ステップ × To-Be 5-Slot / 4 パターン 適用範囲マトリクス

凡例（パターン）: `P1`=Single-Shot / `P2`=Multi-Probe over Shared Data / `P3`=Bounded Selection → Substantive Generation / `P4`=Pre-Decomposed Clustering
凡例（移行期）: `W0a`=即効最適化 / `W0b`=非 SFT 先行 `PromptEnvelope` 移行 / `W1`=計測接続 / `W2`=固有フロー適正化 / `W3-5slot`=次期 SFT で 5-Slot 移行 / **`W3-verb`=`WF-3-00` で `layout="verbatim"` バイト一致移管（全 35 ステップ完全包含、H-1）**

| # | Step (`STEP_REGISTRY`) | ジョブ周期 | パターン | Slot 1 (静的 Policy) | Slot 2 (共有 `DataBlock`) | Slot 3 (可変 `DataBlock`) | Slot 4 (`KB → 設問/段階`) | 接地契約 | 移行期 & 方針 |
|---:|---|---|---|---|---|---|---|---|---|
| 1 | `triage` | 毎時 | P1 | DB `triage_rubric` / flat 基準 (1.7k) | — | 記事 1,500 字 | — | × | W1 計測 → **W3-5slot** |
| 2 | `triage_geo_rescue` | 毎時 | P1 | DB `triage_rubric` + PIR 基準 | — | 記事 1,500 字 | — | × | W1 計測 → **W3-verb**（非学習・DB 移行互換） |
| 3 | `geo_rescue_judge` | 毎時 | **P2** | 短い役割指示 | **同一記事 1,500 字** | — | 設問 QW/QC/QD | × | **W3-verb**（既に Slot 2→4 最適） |
| 4 | `thin_body_judge` | 毎時 | P1 | 役割指示 | — | `<600` 字本文 | 1 行質問 | × | **W3-verb** |
| 5 | `article_summary` | 毎時 | P1 | DB `summarizer_rubric` (14.8k→圧縮別腕) | — | 本文 `<=40k` + Grok link | —（KB 保留 H13） | × | W1 計測 → **W3-5slot** |
| 6 | `article_translate` *(本文+見出し)* | 毎時 | P4 | system 翻訳規則 | — | 5k 段落チャンク / 原題 | — | × | W1 計測 → **W3-verb**（非劣性検証必須 H-9） |
| 7 | `judgment_classify` | 毎時 | P1 | DB `judgment_rubric` 全 3.6k | — | L2 本文 (`<=8k`) + `{candidates}` | **KB** | **◎ `EvidenceText` (H-12)** | W0a → W2 L2 → **W3-5slot** |
| 8 | `severity_axes` | 毎時 | P1 | 7/9 軸定義 3.3k | — | L2 本文 (`<=12k`) | **KB** | **◎ `EvidenceText` (H-12)** | W0a → W2 L2 → **W3-5slot** |
| 9 | `victim_record` | 待機 | P1 | SHA-256 固定 4.5k 指示 | — | 本文 `<=12k` | — | × | **W3-verb** |
| 10 | `ioc_llm_verify` | 毎時 | P4 | DB `ioc_llm_verifier_rubric` | — | 40 件チャンク ±80 字窓 | — | × | W1 計測 → **W3-verb**（非劣性検証 H-9） |
| 11 | `event_kind` | 毎時 | P1 | system 分類規則 | — | タイトル + `summary[:400]` | — | × | W0a `max_tokens=64` → **W3-verb**（非劣性検証 H-9） |
| 12 | `pair_judge` | 毎時 | **P2** | `DEFINITION_V3` | **基準記事 A** | 候補記事 B | `_ASK_V3` | × | W1 計測 → **W3-verb**（v3 最適） |
| 13 | `org_identity_judge` | 毎時 | P1 | 305 字判定規則 | — | ±130 字名対窓 | 1 行質問 | × | **W3-verb** |
| 14 | `dedup_cluster_judge` | 毎時(無効) | P1 | system 規則 | — | 2 記事タイトル | — | × | W0a `max_tokens=256` → **W3-verb** |
| 15 | `event_news` | 毎時 | **P3** | 出力ルール・スキーマ | — | 安全カバレッジ選抜 8 件 **L2 (`[N]`)** + 識別子カタログ | **KB** | **◎ `sources` + `EvidenceText`** | W2 カバレッジ選抜 → **W3-5slot** |
| 16 | `discrepancy_check` | 毎時 | P3 | 判定ルール・スキーマ | — | 1,800 字維持＋最大 3 差異窓 **L2 (`[N]`)** + `diff_lines` | — | **◎ `sources` 正** | W2 窓抜粋 → **W3-5slot** |
| 17 | `pir_llm_judge` | 毎時/夜間 | **P2** | 判定ルール | **対象 SIR 定義** | 単一記事要約+本文 2k | **KB** | **◎ `EvidenceText` (H-12)** | W0a PIR グループ化 → **W3-5slot** |
| 18 | `pir_daily_focus` | 日次 | P1 | DB `pir_daily_focus_rubric` | 対象 SIR 定義 | 上位 3 件完全要約 | — | ○ 識別子整合 | W1 計測 → **W3-5slot** |
| 19 | `pir_focus_claim_judge` | 日次 | **P2** | NLI3 役割 | **同一記事ブロック（外側）** | — | 判定文 1 文（内側・無害化） | × | W0a ループ反転 → **W3-verb** |
| 20 | `pir_spotlight` | 日次(深夜) | **P2+P3** | 共通決まり・スキーマ | **事象集約＋選抜 18 件 有界 L1 (`[N]`, 16k)＋前期/台帳** | — | **KB → `stage` (`events`/`notes`/`outlook`)** | **◎ `sources` + `EvidenceText`** | W2 事象集約＋決定論的選抜＋有界 L1 → **W3-5slot** |
| 21 | `synthesis_detect` | 毎時/随時 | **P4** | —（`detect_claim_write` へ統合、M-10 分岐あり） | — | — | — | × | W2 2×2 評価（印修正不合格時は `SYNTHESIS_DETECT` 維持、M-10） |
| 22 | `detect_claim_write` | 毎時/随時 | **P4** | 書き方・スキーマ | PIR＋較正済クラスタ別 `active_titles` | クラスタ L1（残余は **`<ref: N>` L0**） | — | ×（割当 `<ref: N>`） | W2 較正絞込 → **W3-5slot** |
| 23 | `synthesis_analysis` | 毎時/随時 | P4 | DB `ground_incremental_rubric` | 情勢前回判定＋仮説 | 新着最大 8 件 **L2 (`[N]`, 4k)** | — | **◎ `sources` 正** | W1 計測 → W2 → **W3-5slot** |
| 24 | `ledger_ach_aux` | 毎時/随時 | P4 | DB `ground_ach`/`adversarial` | 仮説/情勢文脈 | 新着/過去 **L2 (`[N]`)** / 状況チャンク | — | **◎ `sources` 正** | W2 → **W3-5slot** |
| 25 | `synthesis_narrative` | 日次/週次 | P1 | 出力規則・禁止語 | — | 構造化台帳サマリ | **KB** | **◎ `EvidenceText`** | **W3-5slot**（既に静的先頭＋KB） |
| 26 | `digest_deep_dive_select` | 週次 | **P3** | DB `deep_dive_rubric`＋軸定義 | PIR/既出一覧 | 25 件チャンク **L1 (`[N]`, 600 字)** | — | ○ チャンク番号 | W2 プール 100 → **W3-verb**（非劣性検証 H-9） |
| 27 | `digest_deep_dive` | 週次 | **P3** | 出力制約・スキーマ | 期間ラベル | 選抜 40 件 **有界 L1 (`[N]`, 24k)** | — | **◎ `sources` 正** | W2 `hit_cap` 0 化→予算 24k → **W3-5slot** |
| 28 | `assign_evidence_judge` | 毎時 | **P2** | 静的判定規則 | **対象情勢＋アンカー** | 候補記事 1 件（40 件連続） | 1 行質問 | × | W1 計測 → **W3-verb** |
| 29 | `subject_harm_judge` | 毎時 | P1 | 239 字判定規則 | — | 4k 段落抜粋 (`text_budget`) | — | × | **W3-verb** |
| 30 | `claim_support_judge` | 毎時(shadow) | P1 | 定義 | — | 結論文＋抜粋 300 字 | — | × | **W3-verb** |
| 31 | `assistant_chat` | 対話 | **P3** | 接地規則・ツールカタログ | 会話履歴 | valid JSON ツール結果 (6k) | ユーザ質問 | ○ `SPEC_CHAT_ANSWER` | **W0b: 先行 5-Slot 完全移行** |
| 32 | `precise_search` | 対話 | **P3** | rerank 規則 | クエリ＋基準アンカー | 20 件チャンク L1（**1-based `[1]..[N]` 統一、M-5**） | — | ○ 1-based `[N]` | **W0b: 先行 5-Slot 完全移行** |
| 33 | `pir_compile` | 対話 | P1 | DNF 規則・スキーマ（100% 静的） | **全 200 アクター語彙（同期変動のため Slot 2、M-13）** | SIR タイトル＋説明文 | — | × | **W0b: 先行 5-Slot 完全移行** |
| 34 | `selector_proposal` | 対話 | P1 | task＋制約＋JSON スキーマ | — | URL＋hint＋HTML 12k | — | × | **W0b: 先行 5-Slot 完全移行** |
| 35 | `actor_sync` | 週次 | P1 | system 翻訳規則 | — | MITRE 英語解説 | — | × | W1 計測 → **W3-verb** |

*注*: 全 35 ステップのうち 18 ステップが `W0b`/`W3-5slot`、統合対象 #21 を除く残り **16 ステップすべてが `WF-3-00` で `W3-verb` (`layout="verbatim"`) へ移行**されるため、旧管理層退役（`WF-3-10`）で壊れるステップは **0 件**（H-1 解消）。

---

## 2. 全体フローとの 8 連接要領（Opus H-3〜H-5・H-10・H-12 反映）

| # | 連接先サブシステム | To-Be における連接要領と不変条件 |
|---|---|---|
| **J-1** | **上流取込 & 事象時刻の錨** (`body_limits.py`, `event_time.py`) | `ArticleViewInput.anchor_ts` は必ず `event_time.py` (`EVENT_TS_EXPR`) 由来（`created_at` 禁止）。保存上限 100k / 要約上限 40k は `body_limits.py` を唯一の正とする。 |
| **J-2** | **DB `config_store`・UI プロンプト編集画面・週次統治ジョブ & 旧資産退役** (`WF-3-00b`, `WF-3-10`, H-5) | ・**`EnvelopeSpec` 登録簿 (`src/prompts/envelope.py`)** が全 35 ステップの構造を所有し、DB `config_store` は Slot 1 の編集可能ポリシー文（`schema_version=2`）のみを管理。<br>・**`WF-3-00b` 必須要件 (H-5)**: ① 本番は `WF-3-08b` まで旧配置で動くため **DB 上で `schema_version=1`（現行）と `2`（To-Be）を併存**させ、`release_manifest` の指定版で読み分ける（現行 DB 編集版を seed で上書きしない）、② 単体 UI の形式跨ぎ `revert` は API 側で拒否（**例外: `release_manifest` による v1 リリース一括復旧のみ許可**）、③ UI 保存時に Slot 1 への動的変数（`{candidates}` 等）混入を機械拒否、④ `trained_policy_sha` 不一致を UI・M3 所見で警告、⑤ `weekly-prompt-governance` ジョブの新形式対応。<br>・**退役 (`WF-3-10`)**: `WF-3-00`（全 35 ステップ移行）＋`WF-3-09`（7 日監視）合格後、旧 `summarizer_composer.py`・`block_composer.py`・10 本 `legacy .j2`・3 本 `_build_prompt_legacy`・生 `.j2` 7 本・14 本 `*_COMPOSER` 旗・正規表現逆パーサを 10 項目削除。 |
| **J-3** | **来歴 ContextVar & `call_id` 1:1 結合** (`provenance.py`, `llm_usage`, `generation_inputs`, `prompt_budget_log`, H-4) | ・`assemble_prompt()` は純関数（DB 書込なし）。LLM クライアント層が一意の `call_id`（UUID）を発行し、`TaskPrefixClient` のタスク印付与**直後**に実送信文字列から `prompt_sha` を算出。<br>・`llm_usage`・`generation_inputs`・`prompt_budget_log` の 3 表に `call_id` 列を追加し（NULL 許容で過去行互換）、**再試行・再実行でも 1:1 結合**可能にする。`asyncio.to_thread` 実行時の ContextVar 伝播（`copy_context()`）を単体テストで固定する。 |
| **J-4** | **DB デュアルバックエンド・自動 Purge・周期別 M3 監視** (`pg_schema.py`, `schema_sql.py`, `data_registry.yaml`, `registry_purge.py`, `ops/findings.py`) | ・`prompt_budget_log` は PG/SQLite 両 DDL に追加（`SMALLINT`/`INTEGER`、BOOL 禁止）。`data_registry.yaml` の `retention: {purge: registry, days: 30, column: ts}` で `daily-maintenance` が自動 purge。<br>・`Monitor(name="prompt_budget_health")` の「記録 0 件検知」は **各ステップのジョブ周期（毎時=6h / 日次=36h / 週次=10日）** に合わせて閾値を設定し、週次ステップの誤報を防ぐ（Low 反映）。 |
| **J-5** | **ローカル KB & 下流ゲート群** (`src/kb/`, `content_gates/`, `semantic_gates/`, `v8_gate`, `staged.py`, `revision_grounding`, `point_grounding`, H-12) | ・番号付き引用ステップは `AssembledPrompt.sources`、**番号なし KB ステップ（`judgment_classify`, `severity_axes`, `pir_llm_judge`, `synthesis_narrative`）は `AssembledPrompt.evidence_texts`** を接地母体とする（KB カード文面はどちらにも絶対に含めない）。<br>・`event_news` 生成物を次工程へ再入力する際は、元記事の `evidence_texts` まで遡って照合する。 |
| **J-6** | **公開面・アクセス制御・機密隔離** (`export_public_site.py`, `export_mirror.py`, `read_only_policy.py`) | ・`prompt_budget_log` は Tier2 ローカル専用（`PUBLIC_GET_ALLOWLIST` 非追加・Tier0 公開面非出力・記事本文/URL/PII 非保存）。`local:` 漏えい 0 件を維持。 |
| **J-7** | **APScheduler ジョブ帯 & タイムアウト枠** (`job_registry.py`, `job_recovery.py`, `PIPELINE_TIMEOUT_SECONDS`) | ・`WF-P` / `WF-G` は朝夕（06:30/19:30）・深夜（00:10〜03:30）を避け、`prod_pause.sh` の枠内で実施。Wave 2 の `pir_spotlight`（GPU 0 選抜＋18 件 L1）・`weekly-recap`（+78 秒/週）は既存 timeout 枠内。`WF-P01` でキャッシュ保持不可の場合の条件付き `WF-2-14`（バッチ順変更）には途中再開・速報遅延上限を設ける（H-11）。 |
| **J-8** | **`build_envelope()` 共有 & `release_manifest` 原子ロールバック** (H-3, H-10) | ・ステップ別 `build_envelope(step, inputs, as_of, release_id) -> PromptEnvelope` を本番と `scripts/training/` で共有し、`generation_inputs` 再生で最終送信バイト（タスク印・system・chat template 込み）一致を golden test 固定。<br>・**`release_manifest`**（`config_store` key=`release_manifest`）にモデル・DB Policy 版・旗・9 ML モデル版・7 プローブ閾値版・KB 旗を束ね、実行中ジョブは開始時の版を保持。生成特徴量（`article_severity_axes`・`article_kinds` 等）に `model_version` 列を記録して混在を防止。退役後の戻し先は「旧コンテナイメージ＋DB Policy 版＋旧モデル 1 世代」と定義する。 |

---

## 3. 共通基盤 5 モジュールの詳細インターフェース仕様（Rev 5 確定版）

### 3.1 モジュール依存グラフ（循環 import ゼロ保証）

```text
src/tools/sentences.py (既存・葉)
        │
        ▼
src/tools/text_budget.py           ← 切断基本処理・InputBudget / CallOutcome・prompt_budget_log 記録
        │
        ├──► src/tools/citation_contract.py  ← 無害化・DataBlock・IndexedSource・EvidenceText・参照解決
        │            │
        │            ▼
        └──► src/tools/article_views.py      ← L0 (<ref: N>) / 有界 L1 ([N]) / L2 ([N]) の DataBlock 生成
                     │
                     ▼
src/prompts/envelope.py            ← EnvelopeSpec・5-Slot PromptEnvelope (verbatim 含む)・AssembledPrompt
        ▲                            (純関数 assemble_prompt() — DB 書き込みなし)
        │
src/kb/fact_card.py::attach_fact_card()  ← KB 配置の単一実装 (To-Be で prefix 禁止、local: 0)
```

### 3.2 `src/tools/citation_contract.py`（`DataBlock`・`EvidenceText`・無害化、H-2・H-12）

```python
END_DATA_MARKER = "<!-- END_DATA -->"
MIN_SUBSTANTIVE_CHARS = 20

@dataclass(frozen=True)
class DataBlock:
    """Slot 2 / Slot 3 へ投入する外部データ・前段 LLM 出力の単一単位 (H-2)。"""
    label: str                                      # セクション見出し (例: "## 候補記事")
    raw_text: str                                   # 元のテキスト (sanitize 前)
    is_untrusted: bool = True                       # 外部記事・前段 LLM 出力は True (必ず無害化)
    citation_index: int | None = None               # 引用用 [N] のみ 1-based 整数、割当 L0/単一は None
    article_id: str = ""
    view_level: Literal["L0", "L1", "L2", "RAW"] = "RAW"

@dataclass(frozen=True)
class IndexedSource:
    index: int                                      # 1-based [1]..[K] (precise_search も統一、M-5)
    article_id: str
    view_level: Literal["L1", "L2"]
    shown_text: str                                 # DataBlock から自動導出・sanitize 後・KB 非含有

@dataclass(frozen=True)
class EvidenceText:
    """番号なし KB 対象ステップ (judgment/severity_axes/pir_llm_judge/synthesis) 用の接地母体 (H-12)。"""
    article_id: str
    shown_text: str                                 # sanitize 後・KB 非含有の元記事テキスト

def sanitize_untrusted_text(text: str) -> str:
    """行頭 [N] / ## / --- / <ref: N>、および END_DATA_MARKER / [task: / チャット制御トークン
    (<start_of_turn>, <end_of_turn>, <|...|>) を安全文字列へ無害化する (H-2・M-14)。"""
    ...

def resolve_citation_index(
    raw_ref: int | str,
    sources: Sequence[IndexedSource],
    *,
    min_prefix_chars: int = 16,                     # 完全一致を最優先し、前方一致のみ >= min_prefix_chars かつ一意 (M-11)
) -> IndexedSource | None: ...
```

### 3.3 `src/tools/text_budget.py`（`InputBudget` と `CallOutcome` の分離、H-4）

```python
@dataclass(frozen=True)
class InputBudget:
    """組立時 (LLM 呼出前) に純関数で確定する入力予算統計。"""
    step: str
    total_items: int
    included_items: int
    omitted_items: int
    original_chars: int
    emitted_chars: int
    truncated_items: int

@dataclass(frozen=True)
class CallOutcome:
    """LLM 呼出後にクライアント層で確定する実行結果 (H-4)。"""
    call_id: str                                    # UUID: llm_usage / generation_inputs / prompt_budget_log 1:1 結合鍵
    prompt_sha: str                                 # タスク印付与後の実送信直前に算出
    prompt_ref: str
    hit_output_cap: bool = False
    salvage_used: bool = False

def record_prompt_budget(
    budget: InputBudget, outcome: CallOutcome, *, con: Any | None = None, enabled: bool = True,
) -> None:
    """クライアント層から呼ぶ。DB 障害時は Fail-Open (WARNING のみ)。教師生成時は enabled=False (H-4)。"""
    ...
```

### 3.4 `src/prompts/envelope.py`（`EnvelopeSpec`・`PromptEnvelope`・`AssembledPrompt`、H-1〜H-4・H-7）

```python
EnvelopeLayout = Literal["five_slot", "verbatim"]

@dataclass(frozen=True)
class EnvelopeSpec:
    """全 35 ステップの登録簿エントリ (J-2 の単一構造所有者、H-3)。"""
    step: str
    pattern: Literal["P1", "P2", "P3", "P4"]
    layout: EnvelopeLayout                          # 移行完了ステップは "five_slot"、維持 16 ステップは "verbatim"
    policy_config_key: str | None = None            # DB config_store key (Slot 1 編集面がある場合)
    expects_citations: bool = False
    requires_evidence_texts: bool = False           # KB 対象 6 ステップは True (H-12)
    schedule_cadence: Literal["hourly", "daily", "weekly", "ondemand"] = "hourly"

@dataclass(frozen=True)
class PromptEnvelope:
    step: str
    layout: EnvelopeLayout
    policy_text: str                                # Slot 1 (verbatim 時はそのままの静的先頭)
    policy_ref: str                                 # 例: "envelope:v1|summarizer_rubric:v9"
    system_text: str | None = None
    shared_blocks: tuple[DataBlock, ...] = ()       # Slot 2 (共有外部データも必ず DataBlock 経由、H-2)
    variable_blocks: tuple[DataBlock, ...] = ()     # Slot 3 (可変外部データ)
    kb_fact_card: str = ""                          # Slot 4a: 必ず ephemeral_query より前 (H-7)
    kb_placement: Literal["suffix", "inline"] = "suffix"  # To-Be では "prefix" を型で禁止 (H-7)
    kb_snapshot_id: str | None = None
    ephemeral_query: str = ""                       # Slot 4b: 設問・stage 指示 (末尾固定、H-7)
    ephemeral_untrusted: bool = False               # 前段 LLM 出力を含む場合 True (無害化対象、H-2)
    verbatim_segments: tuple[str, ...] = ()         # layout=="verbatim" 専用: 任意順の文字列列を無加工連結 (記事先行の triage_geo_rescue 等でバイト一致保証)
    input_budget: InputBudget | None = None

@dataclass(frozen=True)
class AssembledPrompt:
    """純関数 assemble_prompt() の戻り値 (副作用ゼロ、H-4)。"""
    step: str
    system: str | None
    user: str
    sources: tuple[IndexedSource, ...]              # shared_blocks + variable_blocks から自動導出 (H-2)
    evidence_texts: tuple[EvidenceText, ...]        # 全 KB 対象ステップ必須の元記事根拠 (H-12)
    input_budget: InputBudget
    prompt_ref: str
    kb_snapshot_id: str | None = None

def assemble_prompt(envelope: PromptEnvelope) -> AssembledPrompt:
    """純関数:
    - layout=="verbatim": verbatim_segments を無加工連結 (空なら policy_text) し、無害化・終端を追加せず既存バイト完全一致を返す (H-1)。
    - layout=="five_slot": Slot 2/3 の全 is_untrusted DataBlock を無害化し、sources と evidence_texts を
      自動導出、外部データを含む最終 Slot 直後に END_DATA_MARKER + 再指示を挿入、Slot 4 は必ず
      KB -> ephemeral_query の順で連結する (H-2, H-7, H-12)。"""
    ...
```

### 3.5 `prompt_budget_log` DDL（`call_id` 1:1 結合対応、H-4）
```sql
CREATE TABLE IF NOT EXISTS prompt_budget_log (
    id              BIGSERIAL PRIMARY KEY,  -- SQLite: INTEGER PRIMARY KEY AUTOINCREMENT
    ts              TEXT NOT NULL,          -- ISO-8601 UTC (registry_purge.py retention.column)
    call_id         TEXT NOT NULL,          -- UUID: llm_usage.call_id / generation_inputs.call_id と 1:1 結合
    step            TEXT NOT NULL,
    prompt_sha      TEXT NOT NULL DEFAULT '',
    prompt_ref      TEXT NOT NULL DEFAULT '',
    total_items     INTEGER NOT NULL,
    included_items  INTEGER NOT NULL,
    omitted_items   INTEGER NOT NULL,
    original_chars  INTEGER NOT NULL,
    emitted_chars   INTEGER NOT NULL,
    truncated_items INTEGER NOT NULL,
    hit_output_cap  SMALLINT NOT NULL DEFAULT 0,
    salvage_used    SMALLINT NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_prompt_budget_log_ts_step ON prompt_budget_log (ts, step);
CREATE INDEX IF NOT EXISTS idx_prompt_budget_log_call_id ON prompt_budget_log (call_id);
```
*(あわせて `llm_usage` と `generation_inputs` へ `call_id TEXT` 列を NULL 許容で追加移行する。)*

### 3.6 エラー・異常時のフェイルモード（M-4 反映）
- **薄い/空要約記事の扱い (M-4)**: `render_l1_citation_pool` / `render_l2_citation_pool` の整形時に事前除外して `[1]..[K]` を振り直し、`InputBudget.omitted_items` へ計上する（1 件の薄い記事で事象全体の生成を落とさない）。`assert_substantive_citation_pool()` の `ValueError` は呼び出し側バグ検知専用とする。
- **`_clip_tool_result_json` の単一巨大要素 (Low 反映)**: 配列を 0 件まで落としても単一要素が `6,000` 字を超える場合は、その要素の最長文字列フィールドを `cut_at_sentence(..., remaining_budget)` で縮めて valid JSON を保証する。
- **`record_prompt_budget` 障害**: Fail-Open（`WARNING` のみ、本番パイプライン不停止）。
- **`local:` 混入**: Fail-Closed（`render_fact_card` で強制除外＋テスト固定）。
