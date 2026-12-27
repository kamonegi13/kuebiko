# `s27det28c` 本番切替記録 & 弱点の全体像ベース対処計画（2026-12-25）

> 状態: 記録 (現行の仕様ではない) — 2026-12-28 棚卸し (matches registry (S=s27det28c) and flags; N later moved to n21b)

## 1. 全体像から見た弱点と対処方針（再学習を急がない優先順位）

個別の点数を `s26r` に合わせに行くのではなく、**パイプライン全体の責務分離・コスト・非対称リスク**を踏まえて対処を 3 層に分ける。

| 弱点 | 全体像での位置付け / 実害 | 即時（今回の切替・`$0`） | 中期（Phase 1・`$0`） | 長期（`s28` 以降） |
|---|---|---|---|---|
| **`dedup_judge`** (`followup` 52.9% 喪失) | 題名のみで `duplicate` を確定する構造バグが根本原因 | **`DEDUP_CLUSTER_SKIP=0`（`986a90fd`）** で入口判定を停止し下流本文ゲートへ一本化 | 48h 監視（本文後重複抑止の誤抑止・流入量） | `s28` で題名のみ dedup 課題自体を整理 |
| **中国語見出し未翻訳** (`4/6`) | 翻訳と抽出を S 枠 1 回に同居させていたのが原因 | **`TITLE_TRANSLATE_VIA_N=all`（`986a90fd`）＋ `201cd96a`**（引用符修正）で N 枠翻訳へ移管 | Track B `n21b` で `ctx` 引きずられ・体言止めを根治 | `s28` で `article_summary` スキーマから `title_ja` を外す |
| **`geo_rescue` 学習版 LR** (`wAUC 0.9533 → 0.9339`, `rec -5.4pt`) | `triage` が落とした地政学記事を救う安全網。**実測で単体 `qw` は改善 (`0.8919→0.8996`) し `s27@0.03` は `s26r@0.10` を回収・誤救済とも上回る (`0.787/0.093` vs `0.768/0.097`)**。LR の低下原因は `qc` (`-0.086`) / `qd` (`-0.053`) | **`GEO_JUDGE_THRESHOLD_BY_MODEL_GEMMA4["kuebiko-sft:s27det28c"]=0.03`** ＋ `geo_rescue_model_gemma4.json`（`probe_model` 修正済）を適用し 48h 監視 | 429 行 replay の `qc`/`qd` 失敗例を精査（`title` 偏重・要約欠落か、定義曖昧さか確認）し、まず質問文・入力側で改善余地を検証 | 質問文改善で埋まらなければ `s28` に層化 `qc`/`qd` logprob 教師を追加 |
| **`pair_judge_v3`** (`cost 103→106`, `FP 18→31`, `FN 67→44`) | `rec +6.8pt`（分裂減）と `prec -3.3pt`（過剰結合増）の交換。Track B **`n21b` の `discrepancy_check` 導入後は異論保持が効くため過分割より害が軽い**一方、別事案の誤結合は有害 | `pair_judge_v3.json`（`tau=0.6440`）を適用し、48h で過剰結合（異事案混在）を観察 | 誤結合が目立つ場合、`pair_v3_857_s27.jsonl` 上で `tau` を `0.70〜0.75` 側へ振るだけで `$0` 調整（`prec` 回復） | `n21b` の `discrepancy_check` 安定後に `pair` の評価軸を再登録 |
| **`judgment`** (`3:7:2`, 軽微差中心) | `event_date_basis`・`null` 規則の揺れ（`major 1:0` で `s27` 勝ち） | `judgment_rubric` v3 を DB へ保存し、48h 分布確認 | `technical`/`rationale` の `null` 規則は決定論の後処理ガード（`$0`）で正規化検討 | `s28` の教師で規則整合を再点検 |
| **`ach_aux`** (`3:6:0`, `major 2:1`) | 抜粋重複・100 字上限超過が主 | `ground_ach_rubric` / `ground_incremental_rubric` 更新＋監視 | `eventnews/list_dedup.py` と同型の決定論後処理（重複抜粋除去・字数検査）を追加検討（`$0`） | 必要時のみ `s28` で補強 |
| **`detect_claim`** (`3:5:2`, 日付種別 1 件) | 根拠忠実性は既に `DETECT_WRITER_GATES=1`（`claim_fidelity.py`）が防御。`skip_reason` は `9e9ad26a` で前段分離準備済 | 現行ガード維持＋新旗 `DETECT_NONCLAIM_GATE` は `0` のまま | Phase 1 で `article_scope(none)` 被覆率・漏れを実測し、必要時のみ `detect_claimability` を追加 | `s28` で `skip_reason` をスキーマから撤去 |
| **`nli3_a` ドメイン外 (`ledger`)** (`0.732→0.632`) | 本命 `s5`（`pir_daily_focus`）は **`0.9857→0.9974`** とほぼ完璧 | `PIR_FOCUS_CLAIM_FORM=nli3` は `s5` のみへ限定適用 | `ledger` 転用は別較正を必須化（流用禁止） | — |

---

## 2. 今回の切替内容（2026-12-25 承認済・案 A）

- `RESIDENT_SLOTS["S"]` = `kuebiko-sft:s27det28c`（N 枠は `kuebiko-sft:n20rd` 維持、`s26r` は `2027-02-28` まで戻し先例外保持）
- `src/cti/severity_axes.py` `PROMPT_BODY`: `det28c` 教師（9 欄・公開日行なし）と **バイト完全一致**（DB 列と `SeverityAxes` 任意欄は過去行・`s26r` 戻し先のため保持）
- `src/pipeline/geo_rescue_judge.py`: `GEO_JUDGE_THRESHOLD_BY_MODEL_GEMMA4["kuebiko-sft:s27det28c"] = 0.03`
- `config/models/probe_thresholds.json`: `kuebiko-sft:s27det28c@gemma4` の 4 判定較正値を追加
- `config/models/` ML 差替 6 本: `severity_s3_model.json`, `detect_model.json`, `pair_model.json`, `relation_model.json`, `pair_judge_v3.json`, `geo_rescue_model_gemma4.json`（`deep_dive_model.json` は S 出力未使用のため現行維持）
- `scripts/train_geo_rescue_model.py` / `scripts/train_pair_judge_v3.py`: `s26r` 固定記述を引数化（`--probe-model` / `--kinds-model`）
- DB `app_config_versions`: `summarizer_rubric` (`v8r8`), `judgment_rubric`, `ground_ach_rubric`, `ground_incremental_rubric` を新版保存（旧版保持）
- `.env`: `DEDUP_CLUSTER_SKIP=0`, `TITLE_TRANSLATE_VIA_N=all`, `SUMMARIZER_RUBRIC_V8R4=0`, `EVENT_KIND_SYSTEM_V2=1`, `PIR_FOCUS_CLAIM_FORM=nli3`, `IOC_CONTEXT_DEFANG=1`, `LLM_REPORT_DATE_TZ=jst`, `RECAP_EVENT_DATE_NULL=1`, `EVENT_DATE_SOURCE_RULE_ONLY=1`, `ORG_IDENTITY_CONTEXT_WINDOW=1`（新構造ゲート 4 旗は `0` のまま）
- 切替後の監視窓: **48 時間**（`alert` / `geo_rescue` / `article_summary` / `title_translate` / `eventnews` 混在整合、`probe_threshold_missing` 0 件）
