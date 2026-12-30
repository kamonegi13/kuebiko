# 03. 詳細設計 — 事前計測 (`WF-P`)・Wave 0a/0b・Wave 1（横断共通基盤層）

> 前提: [02_requirements_and_architecture.md](02_requirements_and_architecture.md)（Rev 2: Opus レビュー反映済）。

---

## 0. 着手前の安価な事前計測 (`WF-P01` 〜 `WF-P03`、GPU 計 <15 分)

Wave 0b〜Wave 3 の設計前提を実測で固めるため、実装に先立って以下の 3 計測を使い捨て読取専用コンテナで実行する（`scripts/prod_pause.sh --max-minutes 15` は **毎時ジョブ間の空き枠で予定ジョブを 1 本もスキップせずに実施**し、`coherence_1227` 観測窓への影響を 0 にする。空き枠確保が難しい場合は 2027-01-01 以降に実施、H-5）：

1. **`WF-P01`（Ollama MLX KV キャッシュ保持方式の実測、M-1）**:
   - `kuebiko-sft:s27det28c` に対し、同一 3 ステップ（`article_summary` / `judgment_classify` / `severity_axes`）を **① ステップ連続（AAA BBB CCC）** vs **② 記事単位交互（ABC ABC ABC）** で 10 記事実行し、`prompt_eval_ms` を比較。
   - もし交互実行でキャッシュが破棄される（単一系列保持）なら、Wave 3 の `STATIC_FIRST` 化と併せて「1 収集バッチ内でステップ単位連続実行する」オーケストレーション変更を要件化する。
2. **`WF-P02`（後置 KB 独立ブロックの予備実測 `KB-V07p3`、H-10）**:
   - 既存パイロット標本（`severity_axes` 55 件・`pir_llm_judge` 55 件）で **後置独立ブロック（プロンプト末尾）** を実測（約 3 分）し、先頭前置（`V07p`）・記事枠内（`V07p2`）と 3 方式で反例耐性（末尾による過影響がないか）・幻覚・品質を直接比較して Wave 3 の配置既定を確定する。
3. **`WF-P03`（logprob A/A 揺れ基準の実測、M-2）**:
   - `pir_focus_claim_judge`・`geo_rescue_judge` で同一入力のキャッシュあり/なし A/A 実行を 50 件行い、浮動小数点差による判定反転幅の上限を実測固定する（`WF-V00` の合格線に使用）。

---

## 1. Wave 0a: 100% バイト不変の即効修正（今すぐ着手可・SFT/ML 影響 0）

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

**専用記録テーブル `prompt_budget_log` (M-6)**:
- `generation_inputs.input_json` は再生・教師生成のハッシュ対象になり得るため一切変更せず、独立テーブル `prompt_budget_log`（`id, ts, step, total_items, included_items, omitted_items, original_chars, emitted_chars, truncated_items, hit_output_cap, salvage_used`、保持 30 日、`config/data_registry.yaml` 登録）へ記録する。
- **Wave 1 完了時点で既存主要 10 ステップの計測（読取り専用記録）を先行接続**し、監視 `Monitor(name="prompt_budget_health", ...)` は ① 切り詰め率・`hit_output_cap` 急増、② **直近 24h の記録件数 0（計測漏れ）** の双方を検知する。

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

### 3.3 `src/tools/citation_contract.py` — 無害化後 `IndexedSource.shown_text` 正の接地契約（H-8・M-8・R-2・M-14）

1. **`IndexedSource` (frozen dataclass)**: `index: int`（1-based）、`article_id: str`、`view_level: Literal["L1", "L2"]`、`shown_text: str`（**無害化後かつ KB 補足文を含まない**、実際にプロンプトへ入れた実本文/実要約文字列）。
2. **無害化 (`sanitize_article_text_for_prompt`, M-14)**: 記事テキスト内の行頭 `^\[(\d+)\]`、`^#{1,6}\s`、`^---$`、および任意の `<!-- END_CANDIDATES -->`・`\[task:` を全角/安全文字列へエスケープし、外部テキストによる区切り・終端・タスク印の偽装を防ぐ。`IndexedSource.shown_text` は必ずこの無害化後の文字列を格納する。
3. **明示的終端記号**: 候補記事ブロック末尾に固定終端記号 `<!-- END_CANDIDATES -->` を置き、後置 KB カードや `stage` 行が最終記事の範囲へ取り込まれる事故を防ぐ（H-8）。
4. **厳格な引用プール検査 (`assert_substantive_citation_pool`, R-2・M-8)**: `view_level in ("L1", "L2")` かつタイトル・KB 補足を除いた `shown_text` が **20 字以上** の記事のみ引用用 `[N]` を許可する（要約が空の L1 や L0 1 行要約を確実に弾く）。L0 記事は `<ref: N>` の割当用途のみに限定する。
5. **厳格な参照解決 (`resolve_citation_index`)**: `index` / `[N]` 優先。`article_id` 前方一致は **最小長 16 字かつ一意一致のみ許可**し、複数一致（曖昧）なら即破棄＋ログ記録する（M-8）。
6. **必須単体テスト (H-8・M-14)**: ①「KB カードにのみ記載された CVE・組織名が、記事根拠検証で **必ず不通過（ungrounded）** になること」、②「`<!-- END_CANDIDATES -->`・`---`・`[task: ...]` を含む攻撃文混入記事が無害化されること」を固定する。

### 3.4 本番・教師同一の KB 配置ヘルパ & `STATIC_FIRST` パリティ関門（H-10）

1. **単一配置関数 (`src/kb/fact_card.py::attach_fact_card(prompt, card, *, placement=...)`)**:
   - 本番推論側と `src/kb/sft_parity.py::inject_fact_card_for_teacher` の **双方が必ず同じ `attach_fact_card()` を呼ぶ**（バイト一致を単体テストで固定）。
   - **本番推論側の既定配置は Wave 3 の切替まで現行設定のまま固定**し、`WF-P02` で確定した新配置は Wave 3 教師・モデル切替時にのみ有効化する（H-10）。万一 `"inline"` を採用する場合、`IndexedSource.shown_text` へ KB 補足文を含めないことをテスト固定する。
   - 既存 `sft_manifest.json` で `kb_fact_card_placement` キーが欠落している場合は後方互換として `"prefix"` と解釈する（H-10）。
2. **`scripts/check_prompt_parity.py --check-layout`**:
   - Wave 3 教師データで各ステップの静的指示が可変記事より前にあるか・`[task: ...]` ロールが `task_prefix.py` と一致するかを自動検査。
   - 現行 `s27` / `n21b` 向けには意図しないレイアウト変更をブロックする保護テスト `tests/unit/test_prompt_layout_guard.py` を追加。

### 3.5 `src/prompts/envelope.py` — 単一 5-Slot `PromptEnvelope` + `AssembledPrompt`（To-Be 中核）

- 5 方式に分裂している既存プロンプト管理を将来的に一本化するための中核モジュール（詳細インターフェースは [02b §3.2](02b_scope_matrix_and_system_interfaces.md)）。
- **Slot 0（タスク印）→ Slot 1（静的ポリシー）→ Slot 2（共有文脈）→ Slot 3（無害化済データ＋`END_DATA_MARKER`＋再指示）→ Slot 4（段階/設問/KB）** を単一の `assemble_prompt(envelope) -> AssembledPrompt` で組み立てる。
- `sources` 非空時は `assert_substantive_citation_pool()` を fail-closed で強制し、`prompt_sha` / `prompt_ref` / `budget` を確定して返す。
- Wave 1 では新設と網羅単体テストのみ（既存 S/N ステップは不変）。Wave 0b（`dialog` 4 step）で先行実戦移行し、Wave 3（`s28`/`n22`）で全 S/N ステップへ全面移行する。
