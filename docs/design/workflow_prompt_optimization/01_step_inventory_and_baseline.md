# 01. 全 35 LLM ステップ網羅棚卸し & 30 日本番ベースライン実測

> 計測基準日: 2026-12-30（直近 30 日 PG 実測: `llm_usage`・`generation_inputs`・`articles`・`event_items`・`pir_spotlight`・`status_synthesis`・`weekly_recaps`）
> 常駐モデル: `S = kuebiko-sft:s27det28c`（49 GB MLX, 65k ctx）、`N = kuebiko-sft:n21b_sft`（41 GB MLX, 65k ctx）、`dialog = gemma4:26b`、`OLLAMA_NUM_PARALLEL = 1`。
> 退役確認済（2 step）: `article_scope_judge`・`claim_direction_judge` は `bdffecb7` で廃止削除済（`src/eventnews/article_scope.py` の `SemanticGateScopeProvider` は `jp_ci_board`・`vuln_notability_query`・`detect_decompose`・`one_path_shadow` から現役参照されているため削除対象外）。
> 注記 (L-1, L-2, L-3): 見出し翻訳（`src/pipeline/title_translation.py`）は `Step.ARTICLE_TRANSLATE` を共用しているため表の `article_translate` に含まれる（30 日 12,681 calls の内訳＝本文翻訳＋見出し翻訳）。`dedup_cluster_judge` はコード既定 `DEDUP_CLUSTER_SKIP=0`（スキップ無効＝クラスタ判定抑止中）だが、30 日集計の 931 calls は `.env` 上書きまたは旧設定期間に実行された実績である。

---

## 1. 記事母集団の実測分布（直近 30 日・`articles.status = 'posted'` 9,906 件）

| 指標 | p50 | p90 | p95 | 最大 | 主要上限の超過件数（割合） |
|---|---:|---:|---:|---:|---|
| 本文 `body`（文字数） | 2,274 | 7,666 | 11,386 | 100,000 | `>8,000`: **925 件 (9.3%)** / `>12,000`: **444 件 (4.5%)** / `>20,000`: 174 件 (1.8%) / `>40,000`: **35 件 (0.35%)** |
| 要約 `summary`（文字数） | 509 | — | 1,280 | 7,361 | `>300`: **過半数** / `>600`: **4,056 件 (40.9%)** / `>1,500`: 232 件 (2.3%) |
| 事象 `event_items`（8,302 事象） | — | — | 要約計 1,768 字 | **184 記事**（要約計 133k / 本文計 728k） | `>=3 記事`: 433 / `>=6 記事`: 122 / `>=10 記事`: **43 事象** |
| `pir_spotlight`（469 件） | **34 件** | **248 件** | — | **413 件** | **`>30 件`: 260 件 (55.4%)** / `>60 件`: 200 件 (42.6%) / `>100 件`: 168 件 (35.8%) |

---

## 2. 30 日 GPU 時間・トークン消費・Prefill 内訳（`llm_usage` 実測）

> **総 GPU 時間（全ステップ合計）**: 約 **14,860 分/月（約 247.7 時間）**。
> うち上位 2 ステップ（`event_news` 3,332 分＋`article_translate` 2,542 分）だけで **全体の 39.5%**、decode（出力生成）が全体の約 80% 以上を占める。実測速度のある `STATIC_FIRST` 対象 6 ステップの prefill 合計は、入力総量÷実効速度の再計算値で **約 953 分/月（総 GPU の 6.4%）**、下表の `sum(prompt_eval_ms)` 生集計値で **約 981 分/月**、未計測対象を加えても **約 7.5%（~1,115 分/月）** である（H-1・Low 算術明記）。
> 基盤モデル確認済: `kuebiko-sft:s27det28c` の Ollama Modelfile は `RENDERER gemma4 / PARSER gemma4`（27 GB）であり、ローカル常駐の非 SFT `gemma4:26b`（17 GB）と同系統（量子化差あり）。`geo_rescue_model_gemma4.json` は `PROBE_FORMAT_GEMMA4`（`Step.GEO_RESCUE_JUDGE`）用であり、`ml_s_dependency.py` に登録済の再学習対象 9 モデルの 1 つであることを実コード確認済。

| 順位 (GPU 時間) | Step | 30日呼出数 | 入力 tok (p50 / p95 / max) | 30日入力総量 | `hit_cap` | 総 GPU 分 | Prefill 推計 (分/月) | 実効 Prefill (tok/s, 14日) | KV Prefix Cache 診断 |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | `event_news` | 4,742 | 6,613 / 10,986 / 16,496 | 32.94M | **39** | **3,332.4** | 157 | 3,499 | 可変記事が先頭・規則が末尾 |
| 2 | `article_translate` *(本文+見出し)* | 12,681 | 869 / 1,459 / 9,190 | 10.75M | **72** | **2,541.7** | 54 | — | GOOD（system 先頭・段落チャンク 5k） |
| 3 | `article_summary` | 11,167 | **7,076 / 9,217 / 22,768** | **81.92M** | **131** | **2,338.7** | **467** | **2,940** | **最悪**：14.8k 字固定 rubric が可変本文の後ろ |
| 4 | `pair_judge` | 108,728 | 765 / 1,449 / 5,193 | **94.28M** | 18 | **1,474.4** | 328 | 6,039 | GOOD（v3 は `DEF + Article A` を B 候補間で共有） |
| 5 | `triage` | 15,893 | 1,389 / 1,952 / 4,498 | 22.63M | 1 | **1,347.7** | 84 | 4,971 | BROKEN：1,713 字固定 rubric が可変記事の後ろ |
| 6 | `triage_geo_rescue` | 8,455 | 1,466 / 2,580 / 3,424 | 15.78M | 0 | **702.9** | 79 | — | BROKEN：1,293+ 字固定 rubric が可変記事の後ろ |
| 7 | `synthesis_analysis` | 2,497 | 2,834 / 4,645 / 11,334 | 7.69M | 11 | **598.8** | 47 | — | BROKEN：最大 8×4k 本文の後ろに巨大 ACH 手順 |
| 8 | `judgment_classify` | 10,934 | 2,539 / 3,995 / 10,985 | 29.87M | 0 | **570.7** | 83 | **7,940** | MIXED：前半 2,651 字はヒット、`{candidates}` 以降の 931 字が外れる |
| 9 | `geo_rescue_judge` | 11,905 | 512 / 669 / 1,339 | 6.03M | 0 | **472.3** | 24 | — | INTRA-ART：同一記事 3 問 (QW/QC/QD) 間で記事共有 |
| 10 | `pir_spotlight` | 1,580 | **11,858 / 13,233 / 14,274** | 16.40M | 7 | **442.5** | **90** | **3,136** | **自爆**：18 行目の `stage` 名で 3 段階間の 12k tok キャッシュ全ミス |
| 11 | `severity_axes` | 5,485 | 2,565 / 4,528 / 10,222 | 15.42M | 0 | **236.4** | **100** | **2,424** | **BROKEN**：`# 記事` が 3,293 字 `# 欄` の前 → `judgment_classify` の **3.3 倍低速** |
| 12 | `ledger_ach_aux` | 1,058 | 2,790 / 11,031 / 18,400 | 3.90M | 8 | **225.3** | 23 | — | BROKEN：ソース本文が手順の前 |
| 13 | `org_identity_judge` | 53,256 | 278 / 365 / 453 | 15.50M | 0 | **175.4** | 100 | 2,927 | GOOD（静的指示 305 字先頭、極小入力） |
| 14 | `ioc_llm_verify` | 3,372 | 538 / 1,587 / 7,671 | 2.53M | 0 | **113.0** | 12 | — | MOSTLY GOOD（前半 581 字先頭、40 件チャンク） |
| 15 | `event_kind` | 11,276 | 400 / 500 / 618 | 4.35M | 0 | **47.0** | 19 | — | GOOD（system 先頭）、**`max_tokens` 未指定 (4096)** |
| 16 | `pir_daily_focus` | 409 | 1,532 / 2,429 / 5,763 | 0.64M | 9 | **44.6** | 4 | — | BROKEN：664〜726 字規則が 3 記事要約の後ろ |
| 17 | `pir_llm_judge` | 1,989 | 1,042 / 1,849 / 5,533 | 2.06M | 0 | **38.7** | 10 | — | **バッチ順ロス**：`zip_longest` 交互実行で SIR 前置キャッシュ毎件破棄 |
| 18 | `synthesis_detect` | 552 | **31,317 / 40,448 / 43,676** | 16.19M | 0 | **28.9** | **13** | **151,356** | 同一 run 内クラスタ間キャッシュは高ヒット（月 13 分＝約 765 秒実測）だが、**500 記事分の `active_titles` 丸投げ＋`[task: detect_claim]` 欠落バグ** |
| 19 | `synthesis_narrative` | 144 | 1,722 / 3,203 / 16,325 | 0.32M | 2 | **27.2** | 1 | — | GOOD（`render_patterns` / `overall_assessment` とも静的先頭） |
| 20 | `pir_focus_claim_judge` | 10,552 | 499 / 1,004 / 4,261 | 5.98M | 0 | **26.5** | 18 | — | **ループ順ロス**：外側 `sentence`×内側 `match` で同一記事キャッシュ毎文破棄 |
| 21 | `dedup_cluster_judge` | 931 | 200 / 246 / 295 | 0.19M | 0 | **24.1** | 2 | — | GOOD（コード既定無効）、**`max_tokens` 未指定 (4096)** |
| 22 | `digest_deep_dive` | 10 | 10,228 / 11,237 / 11,558 | 0.10M | **2** | **17.4** | <1 | — | BROKEN：40 記事入力が規則の前＋動的 300 字切り＋**20% `hit_cap`** |
| 23 | `assign_evidence_judge` | 3,219 | 544 / 672 / 836 | 1.70M | 0 | **10.4** | 7 | — | GOOD（`seed_probe` 同一情勢内で 40 件キャッシュ共有） |
| 24 | `digest_deep_dive_select` | 15 | **16,367 / 17,421 / 17,470** | 0.23M | 0 | **9.7** | 1 | — | GOOD（チャンク間で先頭 rubric 共有）、60 件足切り＋600 字切り |
| 25 | `thin_body_judge` | 1,008 | 222 / 442 / 567 | 0.26M | 0 | **8.7** | 2 | — | 軽微（末尾質問 85 字） |
| 26 | `claim_support_judge` | 147 | 302 / 476 / 549 | 0.05M | 0 | **1.6** | <1 | — | 軽微（末尾定義 113 字） |
| 27 | `subject_harm_judge` | 26 | 459 / 1,595 / 1,851 | 0.02M | 0 | **1.3** | <1 | — | GOOD（段落境界 `body_head(4000)`＋静的先頭） |
| 28 | `discrepancy_check` | 27 | 3,783 / 7,091 / 7,973 | 0.11M | 0 | **1.2** | <1 | — | **バグ**：`diff_lines` 抽出は 12k 字・プロンプト表示は `body[:1800]` |
| 29 | `actor_sync` | 4 | 332 / 484 / 503 | <0.01M | 0 | **0.2** | <1 | — | GOOD（週次、非切り詰め） |
| 30–35 | `detect_claim_write` / `victim_record` / `assistant_chat` / `precise_search` / `pir_compile` / `selector_proposal` | 低頻度/待機/対話 | — | — | — | — | — | — | `detect_claim_write` 配線漏れ、`assistant_chat` `block[:6000]` JSON 途中切断、`pir_compile` `[:60]` vs `[:200]` 不整合、`precise_search` 60 件一括 rerank 240 字切り |

---

## 3. 全 35 ステップの 6 類型分類（最適化方針の全体地図）

| 類型 | 所属ステップ（計 35） | 共通課題 | 最適化アプローチ |
|---|---|---|---|
| **A. 単一記事・構造化抽出/分類**（高頻度 S 枠＋翻訳 N 枠） | `triage`, `triage_geo_rescue`, `article_summary`, `judgment_classify`, `severity_axes`, `victim_record`, `ioc_llm_verify`, `event_kind`, `pir_llm_judge`, `article_translate` (10) | 可変本文が固定 rubric より前（KV キャッシュ破壊）、`max_tokens` 未指定、8k〜12k 超の無言切断、`article_summary` / `article_translate` の出力 `hit_cap` | Wave 0a: `max_tokens`・PIR バッチ順<br>Wave 1: L2 抽出・省略記録・出力 `hit_cap` 計測<br>Wave 3 (次期 SFT): **`STATIC_FIRST` 化＋KB 配置（`WF-G2`＋`s28` 小規模試験確定形）＋別腕での rubric 圧縮検証** |
| **B. 軽量 Logprob プローブ / ペア比較**（超多回数 S 枠、※`assign_evidence_judge` のみ `gemma4:26b` 固定） | `pair_judge`, `org_identity_judge`, `geo_rescue_judge`, `thin_body_judge`, `pir_focus_claim_judge`, `subject_harm_judge`, `assign_evidence_judge` *(gemma4 固定)*, `claim_support_judge`, `dedup_cluster_judge` (9) | ループ順によるキャッシュ破棄、`pair_probe_v3` の要約無制限、一部 `max_tokens` 未指定、重み変更時の閾値再較正必須 | Wave 0a: ループ順反転・`max_tokens`<br>Wave 1: L0/L1 統一<br>Wave 3: **`config/models/probe_thresholds.json` の S 枠 5 プローブ（6 設問）閾値再較正を必須化** |
| **C. 同一事象・複数記事統合**（N 枠最大消費） | `event_news`, `discrepancy_check` (2) | 8 件上限で大型事象（最大 184 記事）が欠落、`body[:cap]` 無言切断、`discrepancy_check` の 1,800 字可視性バグ、可変先頭 | Wave 2: `discrepancy_check` 1,800 字維持＋差異窓追加（旗つき）、9 件超事象の**類似度下限＋前回優先つきカバレッジ選抜**（L0 のみ記事は `[N]` 非混入厳守）<br>Wave 3: `STATIC_FIRST`＋KB |
| **D. 異種事象・横断まとめ / 選定**（N 枠＋S 枠） | `pir_spotlight`, `digest_deep_dive_select`, `digest_deep_dive`, `pir_daily_focus` (4) | `pir_spotlight` の 55.4% 超過 30 件足切り＋300 字切り＋3 段階間 KV キャッシュ破壊、`deep_dive` 60 件足切り＋300〜600 字切り＋**20% `hit_cap`** | Wave 2: **`pir_spotlight` 事象集約＋決定論的多様性選抜＋有界 L1（総予算 16k 字）**（LLM 選抜は `s28` 学習後の Wave 3 で比較）、`deep_dive` 出力 `hit_cap` 解消後の予算拡張<br>Wave 3: `stage` 行後置による 3 段階間 KV キャッシュ解放 |
| **E. 情勢台帳・クラスタ検出・増分 ACH**（S/N 枠） | `synthesis_detect`, `detect_claim_write`, `synthesis_analysis`, `ledger_ach_aux`, `synthesis_narrative` (5) | `synthesis_detect` 31k tok 注意散漫＋`[task: detect_claim]` 配線漏れ、`truncate_body` 切断無表示、`ground_and_score` の `implication[:400]` ハードカット | Wave 2: **再現率較正済のクラスタ別 `active_titles` 絞り込み＋`Step.DETECT_CLAIM_WRITE` 2×2 評価**（目的＝重複判定・品質改善）、切断明示・文境界統一<br>Wave 3: `synthesis_analysis`/`ledger_ach_aux` の `STATIC_FIRST` 化 |
| **F. 対話・管理系**（`dialog` 非 SFT） | `assistant_chat`, `precise_search`, `pir_compile`, `selector_proposal`, `actor_sync` (5) | `assistant_chat` JSON 途中切断、`pir_compile` `[:60]` vs `[:200]` 不整合、`precise_search` 60 件 240 字切り＆出力枠圧迫 | **Wave 0b（旗つき・2027-01-01 以降有効化）**：valid JSON クリップ・静的先頭化・全 200 アクター提示・基準記事つき分割 rerank |

---

## 4. 棚卸しで発見した 7 件の潜在バグ・不整合と配属先

| # | 箇所 | 実態 | 配属 Wave |
|---|---|---|---|
| 1 | `detect_step.py:72` | `run_decompose` が `Step.SYNTHESIS_DETECT`（未学習＝印なし）を渡しており、`s27` で学習済の `Step.DETECT_CLAIM_WRITE`（`[task: detect_claim]`）が使われていない | **Wave 2 (`WF-2-02` 2×2 評価)** |
| 2 | `stateful.py:1464` + `detect_decompose.py:562` | `active_titles` が ML prefilter 前 500 記事分の和集合のまま全クラスタへ投入され 31k〜43k tok に肥大（`score_merge_pairs` の `sit_vecs`/`art_vecs` を再利用可能とコード確認済） | **Wave 2 (`WF-2-02`)** |
| 3 | `discrepancy_check.py:48-49,176` | 機械抽出 `diff_lines` と後段検証は 2,600〜12,000 字を読むが、プロンプトは `body[:1800]` で無言切断し差異箇所が見えない（SFT 学習済み step のため旗つき Wave 2 へ） | **Wave 2 (`WF-2-01`)** |
| 4 | `assistant/orchestrator.py:31` | `_TOOL_RESULT_CLIP = 6000` が JSON 文字列を `block[:6000]` で途中切断し壊れた JSON を渡す | **Wave 0b (`WF-0b-01`)** |
| 5 | `event_kind.py:155` / `dedup_judge.py:58` / `judgment_classifier.py:397` | `max_tokens` 未指定で `4096` 継承（繰り返し暴走で 50〜80 秒 GPU 専有リスク） | **Wave 0a (`WF-0a-03`)** |
| 6 | `pir/compiler.py:269` vs `:414` | プロンプト提示は `known_actors[:60]` なのに後段検証は `[:200]` | **Wave 0b (`WF-0b-02a`)** |
| 7 | `severity_axes_job.py:159` + `stateful.py:2673` | `PROMPT_BODY` から削除済の `published` のために毎回 DB クエリ `fetch_published` を実行しフォーマット先で捨てている（ヘルパ自体は `test_severity_axes.py`/`s_switch_retrain.py` 互換のため残す） | **Wave 0a (`WF-0a-04`)** |

---

## 5. `ml_s_dependency.py` の全 9 ML 依存モデル（L-8 正式名一覧）

Wave 3 で S 枠（`s28`）を再学習する場合、以下の 9 モデルすべてについて特徴量再生成・ドリフト検査・再学習を連動させる：
1. `detect_model.json`
2. `deep_dive_model.json`
3. `severity_s3_model.json`
4. `pair_model.json`
5. `relation_model.json`
6. `geo_rescue_model.json`
7. `geo_rescue_model_gemma4.json`
8. `pair_judge_v2.json`
9. `pair_judge_v3.json`
