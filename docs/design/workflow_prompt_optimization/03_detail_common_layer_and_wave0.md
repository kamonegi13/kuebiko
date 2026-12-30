# 03. 詳細設計 — 事前計測 (`WF-P`)・Wave 0a/0b・Wave 1（横断共通基盤層）

> 前提: [02_requirements_and_architecture.md](02_requirements_and_architecture.md)（Rev 2: Opus レビュー反映済）。

---

## 0. 着手前の安価な前提計測 (`WF-P01`, `WF-P03`) & 非 SFT `gemma4:26b` 設計検証束 (`WF-G`)

### 0.1 前提計測 (`WF-P01`・`WF-P03`、GPU 計 <10 分)
2027-01-01 以降（または毎時ジョブ間の空き枠で予定ジョブを 1 本もスキップしない時間帯）に、本番モデル自身（`s27det28c` / `n21b_sft`）で計測する（キャッシュ特性は量子化・実行系依存のため非 SFT で代替しない）：
1. **`WF-P01`（Ollama MLX KV キャッシュ保持方式の実測、M-1・H-11）**: `s27det28c` で連続（AAA BBB CCC）vs 交互（ABC ABC ABC）の `prompt_eval_ms` を実測。交互でキャッシュが消える場合は条件付き `WF-2-14`（バッチ順変更＋途中再開＋速報遅延上限）を計画へ組み込む。
2. **`WF-P03`（logprob A/A 揺れ基準、M-2）**: `pir_focus_claim_judge`・`geo_rescue_judge` 各 50 件でキャッシュ有無 A/A の揺れ上限を実測固定。
*(旧 `WF-P02` は現行配置と 5-Slot 配置で `suffix` の意味が異なるため廃止し、真の 5-Slot 上で比較する `WF-G2` へ統合、H-7。)*

### 0.2 非 SFT `gemma4:26b` 先行設計検証束（`WF-G`: `G0`〜`G4`、`WF-1-04` 後・`WF-2` 評価前）
現行 `s27`/`n21b` だけでは「設計不良」と「SFT 分布外劣化」を分離できない。そこでローカル常駐の非 SFT `gemma4:26b`（`s27` と同系統 Gemma 4）を用い、**同一モデル内差分のみ**で設計の妥当性と腕の絞り込みを行う（温度・thinking・`max_tokens`・JSON 制約を固定、G3/G4 実行前に各 5 件で速度実測し専用 GPU 枠を確保）：

| ID | 検証対象 | 標本・比較腕 | 判断用途（足切り・切り分け専用） |
|---|---|---|---|
| **G0** | 選抜アルゴリズムの情報被覆（GPU 0） | `pir_spotlight`・`event_news`・長文抽出 | 重要事象の決定論的被覆が悪化する案を GPU 0 で事前棄却 |
| **G1** | 5-Slot 配置の妥当性 | `severity_axes`・`judgment_classify` 各 60 件（旧配置 vs 5-Slot） | 大幅悪化時は Slot 4 に短い再指示を追加し `s28` 腕を見直す |
| **G2** | 5-Slot 上の KB 配置（H-7） | 上記 2 ステップ・5-Slot 上で **なし / 記事枠内 / 後置 (`KB→設問`)** ＋反例 40 件+ | 明らかに劣る配置を棄却し、`s28` 小規模試験の候補を絞る |
| **G3** | `pir_spotlight` 入力設計 | 24 窓：**現行 / 決定論的選抜+L1 / gemma LLM 選抜+L1 / Opus 選抜+L1（上限天井）** | **Opus 選抜でも決定論的選抜に勝てなければ `pir_spotlight_select` の教師作成を中止** |
| **G4** | `event_news` 安全カバレッジ選抜 | 30 事象（現行選抜 vs カバレッジ選抜） | 新事実被覆と捏造の方向を確認（Wave 2 の 3 値判定材料） |

**2×2 診断規則（`gemma4:26b` × `s27/n21b`、H-8）**:
- **2×2 診断の適用対象**: `G1`/`G2`（5-Slot・KB 配置: `severity_axes`/`judgment_classify`）、`G3`（`pir_spotlight`）、`G4`（`event_news`）。
- **2×2 診断の対象外**: `synthesis_detect`・`discrepancy_check`・`SINGLE_ARTICLE_PRIORITY_BODY` は gemma 生成比較腕を持たず、`G0`（決定論的被覆）および本番モデル上の `WF-V01`/`WF-V03`/`WF-V05` で直接判定する。
- 双方改善 → `WF-V` 本評価へ / `gemma` 改善・`s27/n21b` 悪化 → **SFT 分布外劣化の疑いにつき削除せず Wave 3 へ持越し** / 双方悪化 → 設計不良として修正または棄却。
- **禁止事項**: `WF-G` を `WF-V01`〜`V08` の合格代替・本番旗有効化・プローブ閾値/ML 判定・prefill 削減率予測・反例耐性 90% 証明には絶対に使わない。

---

## 1. Wave 0a: ゼロリスク即効最適化（実装は今すぐ可・配備は 2027-01-01 以降が安全、Low 反映）

### W0a-01: `pir_focus_claim_judge` のループ順反転（0 バイト変更）
- **対象 (`src/digest/pir_daily_focus.py:180,197`)**: 外側 `for match in matches:` × 内側 `for sentence in sentences:` へ反転し、既存の `max` 集約および既達文スキップ（`if not passed[s_idx]:`）を維持する。
- **不変性**: 各 `(match, sentence)` のプロンプト文字列・呼出集合は 100% 一致。

### W0a-02: `pir_llm_judge` のローテーション付 PIR グループ化（0 バイト変更・M-3 反映）
- **対象 (`src/pir/llm_judge.py:252`)**: 既存の `zip_longest` による公平件数配分 (`capped = work[:max_judgments]`) は維持し、**LLM 投入直前に `capped` を `pir_id` ごとにグループ化**する。
- **途中終了時の公平性（M-3 修正）**: 時間切れ・中断で後ろの PIR が毎回取り残されないよう、グループ実行開始位置を **`offset = (now_jst.timetuple().tm_yday + now_jst.hour) % len(groups)`**（24 の約数のグループ数でも同時刻に毎日固定されない式）でローテーションする。

### W0a-03: 3 ステップへの明示的 `max_tokens` 設定（暴走防止・L-6 反映）
- `src/eventnews/event_kind.py:155`: **`max_tokens=64`**（30 日実測 max `7 tok`）
- `src/pipeline/dedup_judge.py:58`: **`max_tokens=256`**（実測 max `111 tok`）
- `src/cti/judgment_classifier.py:397`: **`max_tokens=1024`**（実測 max `371 tok`）
- **必須テスト (L-6)**: 上限到達で JSON が途中で切れた際、壊れた JSON を黙って既定値（例: `"unknown"` や空配列）へ握りつぶさず、失敗としてログ記録・安全フォールバックすることを単体テスト固定。

### W0a-04: バイト不変の死コード・無駄クエリ掃除（L-7 反映）
- `src/ui/services/severity_axes_job.py:159`: `PROMPT_BODY` で未使用の `fetch_published()` DB クエリを削除（関数シグネチャの `published` は後方互換の optional 維持）。
- `src/eventnews/article_scope.py:83-113`: 退役済 `article_scope_judge` の死んだ `importlib` shim を、全リポジトリ `git grep` で動的 import・テスト参照 0 件を確認したうえで削除。

*(除外・移設した旧 Wave 0 項目: `title_translation` 後置は根拠薄弱＆途中失敗リスクのため除外［H-3］、`discrepancy_check` は SFT 学習済みのため旗つき Wave 2 へ移設［H-4］、`editorial_stance` 47 字削除は SFT パリティ保護のため Wave 3 へ移設［H-5］。)*

---

## 2. Wave 0b: To-Be `PromptEnvelope` 先行完全移行（非 SFT `dialog` 4 step・旗つき・2027-01-01 以降有効化）

非 SFT の `dialog` ティア（`gemma4:26b`）は SFT パリティ制約がないため、Wave 1 で新設する **`PromptEnvelope` + `AssembledPrompt` の最初の完全移行パイロット** として位置づける（旧インライン f-string を `assemble_prompt()` へ置換）：

### W0b-01: `assistant_chat` の valid JSON 境界クリップ（旗 `CHAT_TOOL_JSON_CLIP=1`）
- **対象 (`src/assistant/orchestrator.py:31`)**: `block[:6000]` の文字列ぶつ切りを `_clip_tool_result_json(obj, max_chars=6000)` へ置換。配列（`articles` / `situations` / `items`）を末尾要素から落として `{"_truncated": true, "_omitted_items": N}` を付与し、**100% valid JSON** のまま収める。

### W0b-02: `pir_compile`・`selector_proposal` の整合修正＆`STATIC_FIRST` 化（旗 `DIALOG_STATIC_FIRST=1`）
- `src/pir/compiler.py:269`: `known_actors[:60]` → 後段検証（`:414`）と同じ全件（最大 200 件）へ一致させ、`## SIR title / description` を静的語彙・規則ブロックの後ろへ移動。
- `src/ui/api/_source_html_preview.py:143`: `## task / ## 制約 / JSON schema` を静的先頭、`listing_url / hint / HTML` を末尾へ移動。

### W0b-03: `precise_search` の基準記事つき分割 rerank（旗 `SEARCH_RERANK_CHUNKED=1`、M-13 反映）
- **対象 (`src/search/reranker.py:20`)**: 60 件一括採点（`_RERANK_MAX_TOKENS=2000` 圧迫）を改善する際、単純な 3 バッチ独立採点ではバッチ間スコアが比較不能になる（M-13）。
- **方式**: 20 件×3 チャンクで各チャンク上位 8 件（計 24 件）を抽出したのち、**上位 24 件のみを 1 回だけ最終 rerank**（または各チャンクに上位 2 件の基準アンカー記事を含めて相対補正）する 2 段階採点を採用し、順位品質（nDCG）と p95 対話遅延の双方を計測して採否判定する。

---

## 3. Wave 1: To-Be 横断共通基盤層（5 モジュール＋既存計測接続・既定挙動不変）

### 3.1 `src/tools/text_budget.py` 拡張 — 切断基本処理・別表記録・出力 `hit_cap` 規約（M-6・M-7・M-12）

**責務境界 (M-7)**: すべての「切る・詰める・抜粋する」基本処理は `text_budget.py` に集約し、旧関数の移行先と削除時期を固定する：

| 既存関数 | 移行先 (`text_budget.py`) | 削除予定 |
|---|---|---|
| `trim_to_boundary` / `cut_at_sentence` | そのまま維持・拡張 | 継続 |
| `subject_harm.body_head` | `text_budget.cut_at_paragraph(text, max_chars)` | Wave 2 完了時 |
| `synthesis.grounded.passes.truncate_body` | `text_budget.cut_at_sentence_with_report(...)` | Wave 2 完了時 |
| 新規：差異箇所窓抜粋 | `text_budget.excerpt_head_plus_windows(text, head_chars, needles, ...)` | — |
| 新規：優先段落抽出 | `text_budget.extract_priority_paragraphs(text, max_chars, ...)` | — |

- **専用記録テーブル `prompt_budget_log` (M-6・H-4・Low 反映)**:
  - `generation_inputs.input_json` は一切変更せず、独立テーブル `prompt_budget_log`（`id, ts, call_id, step, prompt_sha, prompt_ref, total_items, included_items, omitted_items, original_chars, emitted_chars, truncated_items, hit_output_cap, salvage_used`、保持 30 日、`config/data_registry.yaml` 登録）へ **`call_id` 1:1 結合**で記録する（`InputBudget` 組立時確定＋`CallOutcome` 呼出後確定、クライアント層書込）。
  - `Monitor(name="prompt_budget_health", ...)` の記録 0 件検知はステップのジョブ周期（毎時=6h / 日次=36h / 週次=10日）に合わせる。

**出力切断 (`hit_token_cap`) の記録と Wave 2 分離規約 (M-12・R-1)**:
- **Wave 1 では計測記録のみを行い、既存ステップの破棄・再試行挙動は一切変えない（既定挙動 100% 不変、R-1）**。全ステップの `watch_truncation()` 結果（`hit_output_cap` / `salvage_used`）を `prompt_budget_log` へ記録し実態を可視化する。
- `salvage=False` の厳格破棄や `salvage=True` の再試行上限統一など挙動を変えるルールは、Wave 2 の旗 `OUTPUT_CAP_STRICT_RETRY`（既定 `0`）として分離し、`digest_deep_dive`（現状 2/10 件 `hit_cap`）の解消を `DEEP_DIVE_BUDGET_V2` の前提ステップとして個別実装する。

### 3.2 `src/tools/article_views.py` — 段階的記事ビュー整形（L0 / L1 / L2、H-7・M-5・M-7・R-2）

切断は `text_budget.py` に委譲し、`article_views.py` は **整形専用** とする：
- **`L0` (`render_l0`)**: **割当・俯瞰専用識別子 `<ref: N>`**（引用用 `[N]` は絶対に出力しない、R-2）・日時・重要度/tier・見出し・構造化タグ（最大 8 件）・1 行要点（`<= 120` 字、全体 `<= 180` 字統一）。
- **`L1` (`render_l1`)**: 引用用 `[N]` ヘッダ＋無害化済要約。**総予算（例: 16,000 字）と 1 件あたり上限（例: 1,200 字）を必ず引数で明示**し、無制限展開による 65k ctx 溢れ（H-7: 最大要約 7,361 字×20 件＝147k 字）を構造的に防止する。
- **`L2` (`render_l2`)**: 引用用 `[N]` ヘッダ＋`text_budget` 経由の無害化済段落境界本文（または優先段落抽出）。
- **`extract_priority_paragraphs` の安全設計 (M-5)**: 単純な数値・組織密度抽出では後半の関連記事・会社概要・別事件を誤抽出するため、① 定型フッタ・関連記事ブロックの事前除去、② 見出し＋先頭 2 段落の固有名詞/キーワードと共起する段落のみ加点対象とする関連性条件を必須とする。
- **静的ゲート**: 新規コード（`src/eventnews/`, `src/spotlight/`, `src/digest/`, `src/synthesis/` 等）での生スライス `summary[:N]` / `body[:N]` を検知する AST ゲート（既存箇所は allowlist＋移行期日つき）を `tests/unit/gates/` へ追加。

### 3.3 `src/tools/citation_contract.py` — `DataBlock` 自動導出＆無害化契約（H-2・H-8・H-12・M-14）

- 詳細シグネチャは [02b §3.2](02b_scope_matrix_and_system_interfaces.md) を正とする。
- Slot 2・Slot 3 のすべての外部データと前段 LLM 出力を `DataBlock(is_untrusted=True)` で渡し、`sanitize_untrusted_text()` が行頭 `[N]`/`##`/`---`/`<ref: N>`、`END_DATA_MARKER`（`<!-- END_DATA -->` 統一）、`[task:`、チャット制御トークンを無害化する。
- 引用ステップ向け `IndexedSource`（1-based `[1]..[K]`）および **全 6 KB 対象ステップ向け番号なし `EvidenceText`（H-12）** を `DataBlock` から自動導出する。
- 整形時に空要約・薄い記事を事前除外して番号を振り直す（M-4）。`resolve_citation_index` は完全一致を最優先し、前方一致は最小長 `min_prefix_chars`（16 字、既定）かつ一意一致のみ許可する（M-11）。

### 3.4 本番・教師同一の KB 配置ヘルパ & `STATIC_FIRST` パリティ関門（H-7・H-10）

- `src/kb/fact_card.py::attach_fact_card(prompt, card, *, placement=...)` が本番・教師の唯一の配置実装。**To-Be（`PromptEnvelope`）では `prefix` を型レベルで禁止し、Slot 4 は必ず `KB → ephemeral_query` 順**とする（H-7）。
- 本番既定配置は Wave 3 切替まで現行互換を維持し、`WF-G2`＋`s28` 小規模試験の結果で `"suffix"` vs `"inline"` を確定する（`inline` 採用時は `sources`/`evidence_texts` から KB 文面を除外）。

### 3.5 `src/prompts/envelope.py` — 単一 5-Slot `PromptEnvelope` + `verbatim` + `EnvelopeSpec`（H-1〜H-4）

- 詳細シグネチャは [02b §3.4](02b_scope_matrix_and_system_interfaces.md) を正とする。`assemble_prompt()` は DB 書き込みをしない純関数、`layout="verbatim"` で維持 16 ステップをバイト一致包含（H-1）、各ステップの `build_envelope(step, inputs, as_of, release_id)` を本番と `scripts/training/` で共有する（H-3）。
