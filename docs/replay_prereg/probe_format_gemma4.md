# 事前登録: logprob 判定の raw の組み方を Gemma 4 の区切りに直すと判定が良くなるか — 2026-11-28

## 1. 発端 (確かめた事実)

- `src/tools/decision_probe.py` の `_json_biased_prompt` は、SFT モデル (s26r 等) の判定を raw モードで
  **Gemma 3 の区切り** (`<start_of_turn>user\n…<end_of_turn>\n<start_of_turn>model\n{"answer": "`) で組んでいる。
- 本番のモデルは Gemma 4 (`ollama show kuebiko-sft:s26r`: architecture gemma4、テンプレート `{{ .Prompt }}`)。
  s26r で `<start_of_turn>` は普通の文字列 7 トークン、`<|turn>` は 1 トークン (特別なトークン)。
  raw モードは BOS を足さない (`hello` = 1 トークン、`<bos>hello` = 2 トークン = 文字列の `<bos>` は特別なトークンとして読まれる)。
  Ollama の chat 経路 (`/api/chat`、think=False) は `hello` を 10 トークン = `<bos>` + `<|turn>user\nhello<turn|>\n<|turn>model\n` (9) で組む。
- 学習 (`scripts/cloud_train/train_lora.py` の `encode`) は transformers の Gemma 4 テンプレートで
  `<bos><|turn>user\n…<turn|>\n<|turn>model\n` (末尾の空の思考欄を外す) を組み、`add_special_tokens=False` でトークン化する
  = **先頭の `<bos>` は特別なトークンとして学習の入力に入っている**。`data/mlx/s27_teacher/probe_roundtrip.py` で、
  学習の文字列 (先頭の `<bos>` を除く) + `{"answer": "` が Gemma 4 の区切りの raw と一致し、今の本番とは一致しないことを確認済み。
- よって学習と一致する組み方 = **`<bos><|turn>user\n{印}{問い}<turn|>\n<|turn>model\n{"answer": "`** (BOS あり)。

## 2. 腕 (いま固定)

| 腕 | raw の文字列 |
|---|---|
| current (今の本番) | `<start_of_turn>user\n{印+問い}<end_of_turn>\n<start_of_turn>model\n{"answer": "` |
| **fixed (主)** | `<bos><|turn>user\n{印+問い}<turn|>\n<|turn>model\n{"answer": "` (学習・Ollama の chat 経路と同じ) |
| fixed_nobos (変種、参考) | fixed から先頭の `<bos>` を除いたもの |

- 印 (`prefix_for(step, model)`)・問いの文面・選択肢・`num_predict=1`・`temperature=0`・`top_logprobs=20`・選択肢の読み方
  (`_extract_choice_probabilities`) は 3 腕とも同じ。違いは区切りと BOS だけ。
- 実装は branch `feat/probe-gemma4-format` (旗 `DECISION_PROBE_GEMMA4_FORMAT=0|1`、コードの既定 0)。測定ではその branch の
  `src` を使い捨てのコンテナへ載せ、腕ごとに区切りを切り替える (fixed_nobos は測定の道具の中で `<bos>` を外す)。
- モデル: 各 step の本番の割当 (`resolve_step_model`) — 4 つの判定と深刻さ C はいずれも S 枠 = `kuebiko-sft:s26r`
  (digest 31342bd702c5) の見込み。実行時に解決した名前と digest を記録し、s26r でなければ止める。N 枠 (n20rd) を使う判定は無い。

## 3. 判定と正解 (新しい Opus は使わない。いずれも既存の正解)

| 族 | 判定 (本番の関数で組む) | 正解 | 主の指標 |
|---|---|---|---|
| pair | `pair_probe.definition_question` の 4 択 (P(同一)) と `current_question` (P(はい))、`Step.PAIR_JUDGE` | `data/eval/grouping_v2_v1/gold.jsonl` (199 組、sha256 13b8bf36…) + `data/eval/pair_v2_apply_1128/gold.jsonl` (104 組、aa290211…)。final=same が正、lineage/contains/different が負、boundary/unclear は除く | **AUC(P(同一))** (副: AUC(P(はい))) |
| geo | `geo_rescue_judge.judge_prompt` の QW / QC / QD (P(Yes))、`Step.GEO_RESCUE_JUDGE`。手掛かりの有無に関わらず 549 件すべてに 3 問 | `data/eval/geo_rescue_shadow_2026_11_15/gold.jsonl` (429、e9d90676…) + `data/eval/geo_learned_1124/gold.json` (120、68b5b548…)。rescue=true が正。入力は DB の `geo_rescue_shadow.title`・`input_text` (549 件すべて在る) | **AUC(max(QW, QC, QD))** (副: 問いごと、confident のみ) |
| org | `org_identity.same_event_question` / `same_org_question` (v2 の文面、旗 1 の本番と同じ)、`Step.ORG_IDENTITY_JUDGE`、logit (±15 で飽和) | `data/eval/org_identity_s26_eval/gold.jsonl` (100 組、1073592c…)。same が正、different が負、unclear は除く。入力 (名前・文) は `data/mlx/s26_teacher/org_identity_s26.py` の `_eval_pairs` → `name_info(T2)` → `contexts` で組み直す | **AUC(min(event_logit, org_logit))** (s26r のしきい値は 0/0 なので本番の余裕と同順。副: 各問い) |
| thin | `briefing._thin_body_probe_question` (P(Yes) = 中身あり)、`Step.THIN_BODY_JUDGE` | `data/eval/thin_fresh_1103/gold.jsonl` (150、6649fc6e…)。content が正、thin が負、boundary は除く。入力は DB の articles の最新行の title・body (`body_sha256` を照合し、違う行は除く) | **AUC(P(Yes))** |
| severity (参考) | `severity_c.QUESTIONS` の 9 問 (`build_question`)、`Step.SEVERITY_AXES` | `data/eval/sevc_v5/items.jsonl` (604、801cf6c7…) の gold_severity。S3 が正 | 9 問の logit を入力にしたロジスティック回帰の 5 分割交差検証 (層化・乱数種 20261128) の AUC。副: 問いごとの AUC |

- 入力が組み直せない項目は、結果を見る前に全腕から除き件数を報告する。
- 判定が読めない (`None`) 呼び出しの数を腕ごとに報告する。AUC では None を中立 (確率 0.5 / logit 0) として扱う (本番の特徴量と同じ扱い)。
- 正解の重み (層の抽出率) は使わず、重みなしの AUC を主にする (層の比較ではなく判定の識別力を比べるため)。

## 4. 線 (いま固定)

- Δ = AUC(fixed) − AUC(current) を本番の 4 つの判定 (pair・geo・org・thin の主の指標) で出す。
- **s27 の前に切り替えることを勧める** = Δ ≥ +0.02 が 4 つのうち **2 つ以上**、かつ 4 つのどれも Δ < −0.01 でない。
- それ以外は **s27 まで待つ** (s27 は学習と同じ組み方で教師を作るので、切替と再較正を s27 の切替に合わせる)。
- severity (shadow) と副の指標・fixed_nobos は判断に使わず報告する。
- 参考として、対の差 ΔAUC の 95% 区間 (対の bootstrap 2,000 回、乱数種 20261128) と、P(正の選択肢) の分布 (中央値・平均・
  0.5 以上の割合) の腕の間の差を出す。

## 5. 実行

- 本番のコンテナでは回さない。`docker compose run --rm --no-deps` の使い捨てのコンテナで、DB は読み取り専用
  (`PGOPTIONS=-c default_transaction_read_only=on`)、`LLM_USAGE_LOCAL=0`。Ollama は本番と共有するので、本番のジョブが実行中の間
  (`/api/v1/jobs` の last_run.status=running) と毎時 :00〜:19・:28〜:34 は止まって待つ。評価の GPU は全体で 1 本ずつ (`scripts/gpu_eval_lock.sh` の下で実行)。
- 同じ項目の腕は続けて当てる (温度 0 で決定的。順は項目ごとに固定)。
- 出力: `data/eval/probe_format_gemma4/` (確率のみ、本文は書かない)。

## 6. 変更履歴

(結果を見る前の変更はここに日時・項目・前後・理由を書く。結果を見た後の変更は探索的扱い。)

- 2026-11-28 09:10 (結果の前、0 件の時点): 待つ帯を :58〜:06 から **:00〜:19** に広げ、`scripts/gpu_eval_lock.sh` の下で実行する。理由: 評価の並走が本番の毎時の収集と GPU を取り合っていた (調整役の規則)。判定・指標・線は不変。
- 2026-11-28 12:45 (severity の途中、4 つの本番の判定の結果の後・severity の集計の前): **severity C を範囲から外す** (604 件中 503 件で打ち切り)。理由: 深刻さ C は 11-28 朝に本番で止めた (消費者なし) ため判断の価値が小さく、GPU を最も食い他の評価を待たせていたため (調整役の判断)。もともと線の外の参考。打ち切りまでの 503 件 (3 腕とも揃った行) は参考として載せる。

## 7. 結果 (2026-11-28) — **s27 の前に切り替えを勧める** (線を満たす)

モデル `kuebiko-sft:s26r` (digest 31342bd702c5、5 step とも割当を実行時に確認)。印: pair=`[task: pair]`・org=`[task: org_identity]`・
severity=`[task: axes]`・geo/thin=なし。出力 `data/eval/probe_format_gemma4/` (`out_*.jsonl`・`report.md`・`report.json`、確率のみ)。
入力を組み直せず除いた項目: pair 16 組 (要約が DB に無い記事を含む。採点 261 組)・thin 10 件 (本文の sha256 不一致。採点 128 件)。
読めなかった判定 (None): pair fixed 1・geo fixed 1 / fixed_nobos 1、他は 0。

| 判定 (主の指標) | n (正/負) | current | **fixed** | fixed_nobos | Δ fixed−current [95% bootstrap] |
|---|---|---|---|---|---|
| pair: P(同一) | 261 (97/164) | 0.896 | **0.934** | 0.923 | **+0.038** [+0.017, +0.063] |
| geo: max(QW,QC,QD) | 549 (215/334) | 0.810 | **0.870** | 0.862 | **+0.059** [+0.031, +0.089] |
| org: min(event, org) logit | 97 (22/75) | 0.895 | **0.935** | 0.928 | **+0.040** [−0.021, +0.115] |
| thin: P(Yes) | 128 (102/26) | 0.986 | **1.000** | 1.000 | +0.014 [+0.000, +0.034] (天井) |

- 線: +0.02 以上が 3/4 (pair・geo・org)、−0.01 を下回る判定なし → **切り替えを勧める**。thin は current が 0.986 で天井のため +0.02 に届き得ない。
- 副: pair の今の問い 0.912 → 0.943 / geo QW 0.815 → 0.890・QC 0.736 → 0.762・QD 0.624 → 0.772 / org event 0.927 → 0.942・org 0.887 → 0.930。
- BOS: 学習と同じ BOS ありが BOS なしを 4 判定すべてで上回るか同等 (pair +0.011・geo +0.008・org +0.007)。
- 分布: fixed は確率が 0/1 に寄る (geo QW の中央値 0.27 → 0.04、QD 0.15 → 0.004、org の中央値 0.06 → 0.0003)。今のしきい値は使えない
  (例: geo の 3 問を全件に当て 0.3 で切ると 回収 0.86 → 0.72・誤救済 0.48 → 0.18。thin を 0.4073 で切ると content の誤発火 0/102 のまま thin の回収 16 → 24/26。
  org の 0/0 で 回収 15 → 18/22・誤同一 2 → 3/75)。
- 参考 severity (503/604 で打ち切り): 9 問の LR 5 分割 AUC 0.862 → 0.888。問いごとは new_event −0.028 [−0.071, +0.016]・他は ±0 〜 +0.05。
- 注意: org は n=97 (正 22) で区間が 0 をまたぐ。正解は geo の 429 件が s26r のしきい値 0.3 を選んだ標本 (AUC は閾値に依らないが、current 側の運用点はこの標本に合わせてある)。

## 8. 切替の部品 (2026-11-28、調整役の判断で本番の判定だけ s27 の前に切り替える) — 探索的

§7 の結果を見た後の作業 (事前登録の外)。branch `feat/probe-gemma4-format` (未マージ・未デプロイ)。
旗 `DECISION_PROBE_GEMMA4_FORMAT=1` で、raw の組み方と**形式ごとの較正・学習の物**が同時に切り替わる (旗 0 は今と同一)。

**旗 1 が効く判定は `probe_format.GEMMA4_FORMAT_STEPS` の 4 つだけ** (geo_rescue_judge・thin_body_judge・org_identity_judge・
pir_focus_claim_judge = 較正・学習し直した本番の判定)。群化の対の問い (`pair_judge`: pair_judge_v2 の shadow・`dedup_pair_probe`) は、
判定待ち (DEDUP_PAIR_PROBE の 12-04、pair-v2 の群化への和集合の事前登録) の記録が旧い目盛りで集まっているため、
**旗 1 でも s27 の切替まで Gemma 3 の区切りのまま** (11-28 調整役の判断)。severity_axes (停止中)・assign_evidence_judge (無効) も同じ。
しきい値の表・学習版・org のキャッシュの版は step ごとの形式で引く (assign は旗 1 でも従来の s26r の項)。

| 物 | 旗 0 (今) | 旗 1 | 根拠 |
|---|---|---|---|
| しきい値の表のキー | `kuebiko-sft:s26r` | `kuebiko-sft:s26r@gemma4` (無ければ判定を使わない) | `probe_format.format_key` |
| thin (本番) | 0.4073 | **0.5622** | `calibrate_probes.py run → fit` (較正集 216 件): AUC 0.977 → 0.995・分割外 回収 0.783 → 0.950 (誤発火 3.2% で同じ)。正解 thin_fresh_1103 (較正に使っていない) で 誤発火 0/102 → 0/102・thin の回収 16/26 → 25/26 |
| pir_focus_claim (shadow) | 0.7311 | 0.9466 | 同 (280 件): AUC 0.936 → 0.996・分割外 回収 0.707 → 0.967 |
| org_identity (shadow) | 0 / 0 | 0 / 0 (s26r の事前登録の決まりと同じ) | margin AUC 0.939 → 0.941。fit の値は 7.25 / 6.75 (参考) |
| assign (無効) | 0.924 | 項なし (使わない) | `ASSIGN_PROBE_FEATURE=0` |
| 地政学の問いのしきい値 (v2) | 0.3 | **0.1** | 正解 429 行・pir の段あり・「現行 (0.3) の重み付き誤救済 14.4% 以下で回収最大」: 回収 0.746 → 0.767・誤救済 14.4% → 12.6% (同じ標本で選んだ値) |
| 地政学の学習版 (本番 `GEO_RESCUE_LEARNED=1`) | `geo_rescue_model.json` (閾値 0.425) | **`geo_rescue_model_gemma4.json`** (閾値 0.35) | 同じ 429 行・同じ CV (5 分割 × 5 回): 回収 0.853 → **0.907**・誤救済 15.4% → 15.8%。学習に使っていない 120 行 (GEO-LEARNED の標本): 推定の回収 0.956 → 0.989・誤救済 26.3% → 23.2%・食い違い 60 行の正答 43 → 44 |
| org の判定のキャッシュ | `and_event12_org-4_v2` | `and_event12_org-4_v2@gemma4` | 目盛りの違う logit を混ぜない |

- 学習版の特徴: 本番の推論は手掛かりのある行で 3 問すべてを使うが、11-17 の学習は QD を問わなかった行で 0 のままだった。
  新しいモデルは本番と同じ並び (`--mask production`) で学習した (元の並びの版は回収 0.900・誤救済 16.2%)。
- 照合: 学習版の JSON に `probe_format` を持たせ、本番の形式と違えば読まない (警告 `geo_rescue_model_format_mismatch`、
  学習版は v2 の判定に戻る)。しきい値の表は形式のキーで引く (無ければ `probe_threshold_missing` に `probe_format`)。
- s27 まで残す物 (旗 1 でも形式を変えない): `pair_judge_v2.json` (shadow)・`dedup_pair_probe` の 0.5 (shadow)・
  `severity_s3_model.json` (停止中)・`assign_model_probe.json` (無効)。これらの問いは旗 1 でも Gemma 3 の区切りで当てるので、
  記録の確率の目盛りは混ざらない (旗 1 で prompt が変わらないことをテストで固定)。
- 材料: `data/eval/probe_format_gemma4/` (`gpu_job.sh`・`geo_threshold.py`・`geo_holdout.py`・`geo_g*_*.json`)、
  `data/eval/probe_calib/runs/kuebiko-sft_s26r@gemma4.jsonl`・`kuebiko-sft_s26r@gemma4.report.json`。
