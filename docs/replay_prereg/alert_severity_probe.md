# 事前登録: alert の深刻さ (S3) を Jev 型の問いで決める — 問い + しきい値 / 問い + 特徴 / 特徴だけ (2026-11-28、計算の前)

棚卸し [decision_point_probe_inventory.md](../decision_point_probe_inventory.md) の順位 1。
**この文書の main へのコミットが、確率の計算・学習・腕の判定より前**。作成時に見たもの: 下の材料のファイル名・件数・
既存の報告の集計値 (`data/eval/at5_alert_gold/report.json` の R・O、`data/eval/sevcmp/eval_*.txt` の表、
`docs/replay_prereg/probe_format_gemma4.md` §7 の severity の AUC)。腕の確率・試験の集合の記事ごとの値は見ていない。

## 0. 何を決めるか

- 対象の判断: 配信の `V2.alert` 規則 (`src/cti/routing_v2.M3B_RULES`、本番で 14 日 166 件 = 約 12 件/日) の **S3 の部分**。
  今は `importance_v2.derive_severity` (軸の LLM 生成 + 決定論の規則) が S3 を決める
- 動機: AT-5 (`gold:alert_fresh_1105`、10-13〜11-04 の配信済み記事) の推定で **alert の回収 R = 0.29 (0.22〜0.40)・
  対象外 O = 0.13** (境界を除く、`report.json`)。目標は見逃し ≤ 5% (docs/accuracy_targets.md §4.5)。
  問いの側の材料: 深刻さ C の 9 問 (`src/cti/severity_c.QUESTIONS`) は開発の集合で AUC 0.94〜0.99 (sevcmp、s23i/s24b/gemma4:26b)、
  Gemma 4 の書式で 9 問の LR が 0.862 → 0.888 (probe_format_gemma4 §7、503/604 件)
- 規則: **学習器 (問い + 特徴) は、問い + しきい値を §5 の幅で上回るときだけ採る**。問いなしの学習器は比較の腕で、採用の候補にしない

## 1. 材料 (いま固定)

- **開発 (しきい値・学習器の学習だけに使う)**: `data/eval/sevc_v5/items.jsonl` (604 件、正解 = `gold_severity` の S3、基準 v5)。
  9 問の確率は `data/eval/probe_format_gemma4/out_sev.jsonl` の `fixed` (Gemma 4 の書式・BOS あり) が 503 件ある。欠けの 101 件は
  同じ関数で当てる (§3)。まとめ記事 (`severity_s3_model.json` の `excluded` と同じ規則) は除く
- **試験 (判定だけに使う)**: `data/eval/at5_alert_gold/gold.jsonl` (213 件、正解 `label` = alert / no_alert / boundary、層と重み つき)。
  boundary (61 件) は分母から外す (主)。開発の 604 件と同じ `article_id` があれば試験から外し、件数を報告する
  (AT-5 の作成時に severity_gold_v4/v5 との重なりは除外済み)
- 注意: 開発の目的変数は S3、試験の正解は「alert にすべきか」。腕は S3 だけを置き換え、規則の他の条件は同じにする (§2) ので、
  試験で測るのは**配信の判断としての**効果

## 2. 腕 (どの腕も S3 以外の入力は同じ)

alert = `M3B_RULES` を、`severity` だけ腕の値に置き換えて当てたときに `V2.alert` になるか。他の属性 (relevant・jp・victim_sector・
article_type・severity_basis) は DB の `importance_v2` の記録と `articles` の値を使う (腕で変えない)。

| 腕 | S3 の決め方 |
|---|---|
| **R** 今 (再生) | 今のコードで s26r の軸を本文から付け直し (`classify_axes`、本番と同じ入力)、`derive_severity` が S3 |
| R0 今 (記録) | 記録の `posted_channel = alert` (参考。11-05 時点のコードとモデル) |
| **Q** 問い + しきい値 | `severe` の問い 1 つの P(はい) ≥ t_Q。t_Q は開発で S3 の回収 0.90 になる最大の値 (`severity_s3_model.json` の `target_recall` と同じ目標) |
| **QL** 問い + 特徴 | 9 問の logit + `severity_c.feature_vector` の数値の特徴 (KEV・CVSS・損失・CVE 数・種別・記事の型) の RF (`scripts/train_severity_s3_model.py` と同じ型・同じ種)。しきい値は開発の out-of-fold で回収 0.90 |
| **L0** 特徴だけ (比較) | QL から 9 問の列を外し、s26r の軸 (one-hot) と規則の S3 (0/1) を足した RF。しきい値の決め方は QL と同じ |

- 問いの書式は Gemma 3 (主、今の本番の step の形 — §8 の 11-28 22:45 の変更)。Gemma 4 の書式 (s27 の切替の後の形) は副として同じ表を出すが判定に使わない
- 非サイバー・派生 (`scope_skip_reason` が理由を返す記事) は Q・QL・L0 とも S3 にしない (今の規則と同じ扱い)

## 3. 実行

- モデル = 本番の `Step.SEVERITY_AXES` の解決 (11-28 時点 s26r、課題の印は本番の `prefix_for` のまま)。`scripts/gpu_eval_lock.sh` の下で 1 本、
  使い捨てコンテナ、DB は読み取りのみ (`PGOPTIONS=-c default_transaction_read_only=on`)、`LLM_USAGE_LOCAL=0`・`SHADOW_EVENT_SINK=0`、
  毎時 :00〜:20 と 19:00〜20:30 は止まる
- 量: 試験 213 件 × 9 問 + 開発の欠け 101 件 × 9 問 ≈ 2,800 回 (約 0.12〜0.35 秒 = 6〜16 分)、軸の付け直し 213 + 604 件 (生成 約 2.3 秒 = 約 31 分)。
  Opus 0 回

## 4. 指標 (試験、boundary を除く)

- R (回収) = 正解 alert のうち腕が alert にした割合、P (適合) = 腕が alert にした記事のうち正解 alert の割合
- 点推定は AT-5 の層の重み (`manifest.json` の `weights`) で重み付け。区間は重み付けしない件数の Wilson (AT-5 の `O_wilson_unweighted` と同じ扱い)
- 副: 1 日あたりの alert の推定件数 (重み付け)、層ごとの内訳、boundary を alert とみなした場合の R・P

## 5. 線 (いま固定)

1. **Q を shadow に進める**: (a) R_Q ≥ R_R + 0.10 かつ P_Q の Wilson 下限 ≥ 0.80、または (b) P_Q ≥ P_R + 0.10 かつ R_Q ≥ R_R
2. **QL を Q の代わりに採る** (学習器の採用、幅を固定): (a) R_QL − R_Q ≥ 0.05 かつ P_QL ≥ P_Q − 0.02、または
   (b) P_QL − P_Q ≥ 0.05 かつ R_QL ≥ R_Q − 0.02。**どちらも満たさなければ Q (問い + しきい値) のまま**。QL が 1 を満たし Q が満たさない
   場合も、QL の採用は 2 の幅で Q と比べて決める
3. **問いの上積みの確認**: L0 が QL に R・P の両方で 0.02 以内なら「問いの上積みなし」と報告し、QL は採らない
   (Q の採否は 1 のとおり。L0 は採用の候補にしない)
4. どの腕も 1 を満たさなければ、S3 の規則は今のまま。結果を見て線・腕・材料を動かさない

## 6. 合格した後

- 本番の判定にはしない。`SEVERITY_C_SHADOW` の記録 (11-28 から停止) を採った腕で再開し、12-03 以降に**新しい標本**で Opus を当てて確かめる
  (配信の直前の記事から alert / no_alert を層化 300 件 × 2 回 ≈ Opus 600 回。棚卸し §4 の (B) に計上)
- s27 の切替の負担: Q はしきい値 1 行 (開発 604 件 × 1 問 ≈ 2 分の GPU)、QL は RF の学び直し (604 × 9 問 ≈ 20 分)

## 7. 限界

- 試験の正解は 11-05 (s26r の切替・`VICTIM_COUNT_SCOPED` の前) の基準と記事。R は今のコードで付け直すので、記録の R0 とずれる
- 試験の正例は約 70 件、Wilson の幅は ±0.1 前後。2 の幅 (0.05) は区間より小さく、点推定の差で決める (誤差の範囲の差で学習器を採らないため幅を置く)
- 開発の集合は深刻さ C の 11 月の学習に使った集合。しきい値と学習器はここで決め、試験は触らない

## 8. 変更履歴

(結果を見る前の変更はここに日時・項目・理由を書く。結果を見た後の変更は探索的扱い)

- 2026-11-28 22:45 JST (確率の計算の前): **主の書式を Gemma 3 に、Gemma 4 を副に入れ替える**。調整役の実行の指示
  「本番のモデル、`GEMMA4_FORMAT_STEPS` に入る step だけ Gemma 4 の書式」による。`severity_axes` は一覧に入っておらず、本番は旗 1 でも
  Gemma 3 の区切りで当てる。両方の書式で同じ表を出すことは変えない。線・腕・材料は変えない
