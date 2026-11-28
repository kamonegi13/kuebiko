# 事前登録: 台帳の根拠の結び付き (開設の seed と割当) を Jev 型の問いで確かめる — 問い + しきい値 / 問い + 特徴 / 特徴だけ (2026-11-28、計算の前)

棚卸し [decision_point_probe_inventory.md](../decision_point_probe_inventory.md) の順位 2。
**この文書の main へのコミットが、確率の計算・学習・腕の判定より前**。作成時に見たもの: 下の材料のファイル名・件数・
`assigned_by` ごとの行数 (seed 505・anchor 184・token 47・nation 45・standing 20)・無関係の総数 (380/801)・
`docs/replay_prereg/ledger_seed_cluster_filter.md` の結果の要約。腕の確率・行ごとの判定は見ていない。

## 0. 何を決めるか

- 対象の判断: 記事 → 情勢の結び付き (`situation_evidence` の行が、その情勢の事案そのものの根拠か)。2 か所に同じ問いを当てる:
  - 開設の seed (`assigned_by='seed'`、検出の塊と拡張の全記事を根拠にする): 11-28 の監査で 48% (240/505) が別事案
  - 割当 (anchor / token / nation、`ASSIGN_ML=1` の学習器を通った行): 11-28 の再測定で neutral を含む全行の適合 51.7% (31/60)
- 消費者: 根拠の件数 (問いのカードの M)・確度の上限 (`source_basis`・H-P1)・ACH の入力・状況総括の根拠。誤りは別事案が
  情勢の根拠に混ざること (公開面の常設の問いの根拠の数・確度に出る)
- 問いの型: (情勢, 記事) の対の意味の比較 = 11-27 に効いた型 (対の判定)。この問い (`assign_probe.assign_probe_question`) は
  10-11 の Opus 盲検 662 組で AUC 0.956 (s23i)・0.970 (gemma4:26b) (F1、`src/assessment/assign_probe.py` の docstring)。
  s26r と Gemma 4 の書式では未測定
- 今の学習器 (`config/models/assign_model.json`、確率なし) は**それ自体が問いなしの特徴の学習器**。比べる腕の L0 はこれと別に、
  本書の特徴で作り直す (§2)
- 規則: **学習器 (問い + 特徴) は、問い + しきい値を §5 の幅で上回るときだけ採る**。問いなしの学習器は比較の腕で、採用の候補にしない

## 1. 材料 (いま固定)

- **主**: 11-28 の出力の監査の 108 情勢 (`data/eval/output_audit_1128/situations.json`) の根拠の行のうち、`assigned_by` が standing・
  standing_declarative 以外の 781 行。正解 = `sit_verdicts.jsonl` の `offtopic_evidence_ids` に入る行が「無関係」、それ以外が「関係あり」
  (Opus 5.5 high、1 回。11-28 の監査の判定をそのまま使い、付け直さない)
- **副** (報告だけ): `data/eval/ledger_assign_1128/` の 60 行 (`labels.json`) と 50 行 (`labels_polar.json`)。主で決めたしきい値・学習器をそのまま当てる
- 情勢の題・固有名詞の錨・記事の題と要約は DB から (読み取りのみ、監査の時点からの改訂で題が変わった情勢は監査の `claim` の第 1 文を題とし、件数を報告する)

## 2. 腕

| 腕 | 行を外す決まり |
|---|---|
| **R** 今 | 外さない (本番) |
| R2 名前の絞り込み (参考) | seed の行にだけ `LEDGER_SEED_CLUSTER_FILTER` の規則 (`seed_cluster_filter.filter_seed_ids`)、他は外さない |
| **Q** 問い + しきい値 | P(Yes) < t_Q の行を外す。問い = `assign_probe_question` (文面を変えない)、`Step.ASSIGN_EVIDENCE_JUDGE` |
| **QL** 問い + 特徴 | ロジスティック回帰: logit P(Yes)・情勢の題と記事の要約の埋込の cos (`summary_embeddings`、snowflake)・記事の固有名詞のうち claim に出る数 (`name_relevance.matched_names`)・`assigned_by` (one-hot)・まとめ記事か (`is_roundup_article`)・被害組織の数・記事の事象時刻と情勢の開設の日数差 |
| **L0** 特徴だけ (比較) | QL から logit P(Yes) を外したもの |

- しきい値と学習器は情勢ごとに分けた 5 分割の交差検証 (種 20261203、情勢 id でまとめる) で、学習の側で「関係ありを外す割合 ≤ 0.05」を満たす
  中で無関係の残りが最小になる値を選び、外の側で測る (out-of-fold をまとめて指標にする)。Q は argmax (t = 0.5) の値も副に出す
- 書式は Gemma 3 (主、今の本番の step の形 — §8 の 11-28 22:45 の変更)。Gemma 4 は副の表として出す

## 3. 実行

- モデル = 本番の `Step.ASSIGN_EVIDENCE_JUDGE` の解決 (11-28 時点 s26r)。`scripts/gpu_eval_lock.sh` の下で 1 本、使い捨てコンテナ、DB は読み取りのみ、
  `LLM_USAGE_LOCAL=0`・`SHADOW_EVENT_SINK=0`、毎時 :00〜:20 と 19:00〜20:30 は止まる
- 量: (781 + 110) 行 × 2 書式 ≈ 1,800 回 (約 0.2 秒 = 約 6 分)、情勢の題の埋込 約 110 回。Opus 0 回

## 4. 指標 (主、out-of-fold)

- OR = 残した行のうち無関係の割合、LOSS = 関係ありの行のうち外した割合。区間は Wilson
- 層ごと (seed / anchor / token / nation) の OR・LOSS も出す

## 5. 線 (いま固定)

1. **Q を shadow に進める**: OR_Q の Wilson 上限 ≤ 0.25 かつ LOSS_Q ≤ 0.05 (点)。今の OR (R) は 0.47 前後で、半分以下を求める
   (`ledger_seed_cluster_filter.md` の線 2 と同じ考え方)
2. **QL を Q の代わりに採る** (学習器の採用、幅を固定): OR_QL ≤ OR_Q − 0.03 かつ LOSS_QL ≤ LOSS_Q + 0.01。
   **満たさなければ Q (問い + しきい値) のまま**
3. **問いの上積みの確認**: L0 の OR が QL の OR + 0.02 以内 (LOSS も 0.01 以内) なら「問いの上積みなし」と報告し、QL は採らない。
   L0 は採用の候補にしない
4. seed の層と割当の層で結果が割れたら (片方だけ 1 を満たす)、満たした層にだけ進める。結果を見て線・腕・材料を動かさない

## 6. 合格した後

- 外さずに記録する shadow (行ごとの P(Yes) と腕の判定を `semantic_gate_decisions` の 1 関門として、設計 [dictionary_replacement_design.md](../dictionary_replacement_design.md) §3 の登録簿)。
  12-03 以降に shadow の新しい記録から層化 200 行 × 2 回 ≈ Opus 400 回で確かめてから旗を 1 に (棚卸し §4 の (B))
- s27 の切替の負担: しきい値 1 行 (主の 781 行 ≈ 3 分の GPU)、QL を採った場合は LR の学び直し (同じ材料で数秒)

## 7. 限界

- 正解は 1 回の Opus の判定 (2 回目の独立の判定は無い)。監査は情勢ごとに読んだので、同じ情勢の行の判定は独立でない (交差検証を情勢でまとめる理由)
- 監査の 108 情勢は監査の抽出の母集団 (直近の改訂) に偏る
- 問いは情勢の題と錨だけを見て claim を見ない (本番の文面)。claim を渡す版は別の登録にする (ここで文面を変えない)

## 8. 変更履歴

(結果を見る前の変更はここに日時・項目・理由を書く。結果を見た後の変更は探索的扱い)

- 2026-11-28 22:45 JST (確率の計算の前): **主の書式を Gemma 3 に、Gemma 4 を副に入れ替える**。調整役の実行の指示
  「本番のモデル、`GEMMA4_FORMAT_STEPS` に入る step だけ Gemma 4 の書式」による。`assign_evidence_judge` は一覧に入っておらず、本番は旗 1 でも
  Gemma 3 の区切りで当てる。両方の書式で同じ表を出すことは変えない。線・腕・材料は変えない
