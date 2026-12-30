# 全体 LLM ワークフロー・プロンプト適正化設計（`workflow_prompt_optimization`）

> 作成日: 2026-12-30（Rev 3: Claude Opus 独立設計レビュー R1 全件＋R2 条件付き承認項目 R-1〜R-5/M/L 全件反映済）
> 対象: kuebiko の全稼働 LLM ステップ（`STEP_REGISTRY` 全 35 ステップ＋退役済 2 ステップの棚卸し）
> 関連設計: [local_kb_world_knowledge](../local_kb_world_knowledge/README.md)（Stage 1 稼働中・Stage 2 次期 SFT 待機）、[coherence_1227](../coherence_1227/README.md)（〜12/31 観測継続中）

---

## 1. 背景と狙い

kuebiko の LLM ワークフローは機能追加の積み重ねにより、以下の 4 つの構造的歪みを抱えている（直近 30 日本番 PG 実測＋全 35 ステップのコード精査で確認済）：

1. **無言切り詰めと情報欠落・出力上限切断の散在**:
   - `pir_spotlight` は **55.4%（260/469 件）が 30 件上限を超過**（平均 90.2 件・最大 413 件を無言足切り）し、残った 30 件も `summary[:300]` で二重無言切断。
   - `event_news` は大型事象（9〜184 記事）で 9 件目以降を足切り＋`body[:cap]` 無言切断。
   - `discrepancy_check` は 2,600〜12,000 字から差異候補を抽出しながらプロンプト本文を `body[:1800]` で切る可視性不整合。
   - `assistant_chat` は JSON 文字列を `block[:6000]` で途中切断。
   - 出力側も `article_summary`（131 件/月）・`article_translate`（72 件）・`event_news`（39 件）・`digest_deep_dive`（2/10 件）で `hit_token_cap` が発生しているが、統一的な記録・処理規約がない。
2. **KV Prefix Cache 破壊レイアウトによる prefill 非効率**:
   - `article_summary` は本文 p50 2,274 字に対し **14,831 字（約 6,500 tok）の固定 rubric を可変本文の後ろに配置**しており、prefill だけで月 464 分（7.7 時間）を消費。
   - `severity_axes` も固定 3,293 字 rubric が `# 記事` の後ろにあり、同トークン数の `judgment_classify` より **prefill が 3.3 倍遅い**。
   - `pir_spotlight` は 3 段階（`events`→`notes`→`outlook`）で同一の候補群（~12,000 tok）を 3 連続読込するのに、先頭 18 行目に `stage` 名があるせいで段階間の KV キャッシュが全ミス。
   - `pir_focus_claim_judge` のループ順、`pir_llm_judge` の round-robin 順もキャッシュを毎回追い出している。
   - ※ 重要（H-1 / R-5 算術整理）: 月間総 GPU 時間（約 14,860 分）のうち、対象ステップ群の prefill 合計は約 **6.4〜7.5%（約 953〜1,115 分）**であり、残りの大半は decode と言語生成の呼出回数（特に `event_news` 3,332 分＋`article_translate` 2,542 分＝全体の 39.5%）である。したがって **prefill 最適化の現実的目標は「対象 `STATIC_FIRST` ステップ合計の prefill -40〜70%（総 GPU -2.6〜5.3%、約 380〜780 分/月削減）」** と明確に分離し、さらなる総 GPU 削減（decode・呼出回数削減）は別フェーズで扱う。
3. **配線バグ・過剰投入**:
   - `synthesis_detect`（`DETECT_DECOMPOSE`）は ① ML prefilter 前 500 記事分の和集合 `active_titles` を全クラスタへ丸投げし **p50 31,317 tok / max 43,676 tok** まで膨張（注意散漫の要因。ただし同一 run 内プレフィクス共有が効いているため prefill 自体は月実測 **765 秒＝約 12.8 分** と小さく、改善目的は速度ではなく **重複判定・クラスタ品質**）、② `Step.SYNTHESIS_DETECT`（未学習扱い）のまま呼び出しており **`s27det28c` に `[task: detect_claim]` が付いていない**。
4. **Stage 2 KB 事実カードの配置未確定**:
   - `KB-V07p`（先頭前置）と `KB-V07p2`（記事枠内）の実測に加え、先頭前置はタスク切替 `[task: ...]` と KV Prefix Cache を壊す構造的欠点がある。一方、**後置独立ブロック** は未実測のため、Wave 3 教師作成前に **安価な予備実験（`WF-P02`: 記事枠内 vs 後置独立ブロック）** を実施してから最終配置を確定する（H-10）。

---

## 2. 設計の基本原則：「2 層分離」

すべてのタスクを 1 つの「2 段階後読みフレームワーク」に押し込むと、タスク固有の安全制約（`event_news` の見出しのみ提示による CVE 捏造防止、`synthesis_detect` の兆候見落とし防止、未学習タスクの OOD 劣化、SFT/ML 依存固定）を壊す。一方、各タスクが個別に `[:300]` 等の切り詰め実装を続けるとチグハグが再発する。

よって本書は **2 層分離** で全体ワークフローを適正化する：

- **横断共通層（部品・規約）**: 全タスクで統一する **切断基本処理（`text_budget.py`）＋出力 `hit_cap` 規約**・**段階的記事ビュー整形（`article_views.py`: L0 / L1 / L2）**・**`[N]` 番号参照＆`IndexedSource.shown_text` 接地照合規約（`citation_contract.py`）**・**`STATIC_FIRST`＋KB 配置共通ヘルパ＆パリティ関門**。
- **タスク固有層（選択・制御フロー）**: 各タスクの本質（単一記事 / 同一事象統合 / 異種事象俯瞰 / 全件採点 / クラスタ検出 / 増分 ACH / 対話）に合わせた最適な手順（1 発 / 事象集約＋決定論的選抜＋有界 L1 / カバレッジ選抜 / チャンク採点 / 事前クラスタ分解）。

---

## 3. 段階展開（Wave 0a / 0b / 1 / 2 / 3 — 厳格な依存順）

| Wave | 名称 | 時期・SFT/ML 制約 | 主な内容 |
|---|---|---|---|
| **事前計測** (`WF-P`) | 安価な前提実測 3 件（GPU 計 <15 分） | 毎時ジョブ間の空き枠（ジョブ非スキップ）または 2027-01-01 以降 | `WF-P01`: Ollama MLX の複数 step 交互呼出 vs 連続呼出キャッシュ保持方式実測（M-1）、`WF-P02`: KB 記事枠内 vs 後置独立ブロック小規模比較（H-10）、`WF-P03`: logprob A/A 揺れ基準実測（M-2） |
| **Wave 0a** | 100% バイト不変の即効修正 | **今すぐ着手可**（2026-12-31 以前可・SFT/ML 影響 0） | `pir_focus_claim_judge` ループ順反転、`pir_llm_judge` ローテーション付 PIR グループ化、`max_tokens` 明示（3 step＋破損 JSON テスト）、未使用 `fetch_published` 削除、退役 `article_scope` shim 掃除 |
| **Wave 0b** | 出力が変わる非 SFT (`dialog`) 修正 | **旗つき・2027-01-01 以降有効化** | `assistant_chat` valid JSON クリップ、`pir_compile` 200 件一致＋`STATIC_FIRST`、`selector_proposal` `STATIC_FIRST`、`precise_search` 基準記事つき分割 rerank |
| **Wave 1** | 横断共通基盤層（4 モジュール＋計測接続） | **今すぐ着手可**（100% 既定挙動不変・計測記録のみ） | `text_budget.py`（切断基本処理・別表 `prompt_budget_log`・`hit_cap` 計測記録のみ・M3 監視）、`article_views.py`（L0 割当 ID / L1・L2 引用 `[N]` 分離整形）、`citation_contract.py`（無害化後 `shown_text` 正・終端記号無害化）、`fact_card.py`/`sft_parity.py` 共有ヘルパ＋`check_prompt_parity.py --check-layout` |
| **Wave 2** | タスク固有ワークフロー適正化（先行可能分） | **全項目旗つき・2027-01-01 以降・個別事前登録評価** | ① `discrepancy_check` 1,800 字維持＋最大 3 差異窓（上限 3,600 字）＋`shown_excerpt` 照合（H-4）、② `synthesis_detect` 再現率較正済クラスタ別 `active_titles`＋`DETECT_CLAIM_WRITE` 2×2 評価（H-2）、③ `pir_spotlight` **事象集約＋決定論的多様性選抜＋有界 L1（総予算 16k 字）**（H-6/H-7）、④ 大型 `event_news` 類似度下限・前回優先つきカバレッジ選抜（M-4）、⑤ `digest_deep_dive` 出力 `hit_cap` 厳格規約（旗つき）→予算拡張、⑥ `synthesis_analysis` `cut_at_sentence`・`adversarial` チャンク安全弁＋単一記事長文優先段落抽出 |
| **Wave 3** | 次期 SFT（`s28` → 7 プローブ再較正 → 9 ML 再学習 → `n22`）連動抜本改革 | **Wave 2 確定後に順次実行**（H-9 厳守） | **単一 SSoT 対応表（04 §2.1）** に基づき、`s28` 学習（`STATIC_FIRST`＋`WF-P02` 確定 KB 配置＋別腕で rubric 圧縮検証）→ 7 プローブ閾値再較正 → `s28` 特徴量再生成（~75 GPU 時間計上）＆9 ML モデル再学習 → `s28` 要約から `n22` 教師生成・学習（`spotlight` 3 段階キャッシュ解放含む）→ S+N 結合評価 → 一括版切替 → 7 日監視 → 旧モデル削除 |

---

## 4. 文書一覧

1. [01_step_inventory_and_baseline.md](01_step_inventory_and_baseline.md) — 全 35 稼働 LLM ステップ（＋退役 2）の完全棚卸しと 30 日本番ベースライン実測
2. [02_requirements_and_architecture.md](02_requirements_and_architecture.md) — 要件定義・2 層分離アーキテクチャ・KV Prefix Cache / SFT / ML / インジェクション耐性の不変条件
3. [02b_scope_matrix_and_system_interfaces.md](02b_scope_matrix_and_system_interfaces.md) — **全 35 ステップ適用範囲マトリクス・全体フローとの 8 連接要領・共通層 4 モジュールの詳細インターフェース仕様**
4. [03_detail_common_layer_and_wave0.md](03_detail_common_layer_and_wave0.md) — 事前計測 `WF-P`・Wave 0a/0b・Wave 1（横断共通基盤 4 モジュール＋出力 `hit_cap` 規約）の詳細設計
5. [04_detail_task_workflows_and_sft.md](04_detail_task_workflows_and_sft.md) — Wave 2（タスク固有ワークフロー適正化 6 系統）と Wave 3（単一 SSoT 表・厳格 6 段階 SFT/ML 依存順）の詳細設計
6. [05_verification_and_worklist.md](05_verification_and_worklist.md) — 事前登録検証計画（`WF-P01`〜`P03`, `WF-V00`〜`WF-V08`、統計検出力・ホールドアウト分離・バイアス対策）と 1 行 = 1 コミットの完全作業一覧（`WF-P`, `WF-0a`, `WF-0b`, `WF-1`, `WF-2`, `WF-3`）
