# 事前登録: 事象ニュースの束ねを止める関門 3 案の再現 (2026-11-28、計算の前)

## 1. 発端

直近の事象の約 22% (112 件中 25 件) が別々の事案を 1 事象に束ねている
([群化の設計 §16](../eventnews_grouping_plan_v2.md)、[出力監査 11-28 §8](../output_audit_1128_delivery.md))。
少なくとも 9 件は**毎時の群化** (`runner.process_candidates` → `grouping.assign_article`) で被害組織名 (victim_org) の共有から始まり、
統合ジョブの関門 (FOCUS・HUB_SPLIT・CLOSURE_RECHECK) はこの経路を通らない。型 (a)「同じ被害組織の別の侵入・別の時期」は
どの関門も止めない。対の判定 v2 の影の記録 (`pair_judge_v2_shadow`) は束ねた組の多くを「別」と判定している
(置き換えとしては不合格 = [pair_judge_v2_apply.md](pair_judge_v2_apply.md) だが、「別」の信号を**拒否権 (veto)** に使う案は未測定)。

## 2. 対象 (窓 = 2026-11-14T03:00Z 〜 2026-11-28T03:00Z、読み取りのみ)

- **J_hourly**: `event_item_members` (事象の origin=live) のうち `joined_at` が窓内で `join_signal` が `seed`・`retro_merge` 以外の行 (毎時の群化の参加)。
  参加の時点の事象のメンバー = 同じ事象の行のうち `joined_at` がその行より前のもの。
- **J_merge**: `event_merge_decisions` のうち `decided_at` が窓内の行。量 (iii) は `undone_at IS NULL` の行だけ。
  吸収側のメンバー = `absorbed_id` の事象の行、統合先のメンバー = `target_id` の事象の行のうち `joined_at < decided_at`。
- **B25**: §16.1 の 25 事象 (id 先頭 7 桁で特定)。その事象の参加の行と、その事象 (と吸収された事象を再帰的に辿った木) を統合先とする統合の判断の全件 (窓の外も含む)。

## 3. 関門の候補 (いま固定)

### (a) 焦点の照合を毎時の参加にも当てる
- `match_focus(focus(参加の時点のメンバー、参加順), focus([候補]), org_alias=load_org_alias(repo))` が `conflict` なら参加を拒む。
  焦点・照合の関数は統合ジョブと同じ (`eventnews_focus_job.focus_of_members` / `identity.focus.match_focus`、`victim_trust=False`)。
- 統合の段は既に `EVENTNEWS_MERGE_FOCUS_GATE=on` なので、(a) が新たに止めうるのは J_hourly だけ。

### (b) 対の判定 v2 の拒否権
- 判定する組: J_hourly = 候補 × 参加の時点のメンバーのうち本文の cos が高い順に最大 3 件 / J_merge = その判断の `edges_json` の記事対。
- 確率: 本番の `config/models/pair_judge_v2.json` (`judge_v2.feature_vector`、特徴量は `pair_judge_v2_shadow._sides` と同じ作り方)。
  問いの確率は `event_pair_probe` の記録を使い、無い組は本番と同じ問い (`pair_probe.QUESTION_VERSION`・`Step.PAIR_JUDGE` の割当 = s26r) を
  使い捨てのコンテナで当てる (`scripts/gpu_eval_lock.sh` 経由、毎時 :00-:20 を避ける)。
- 拒む条件: **判定した組の p_new の最大 < τ** (どの組も v2 が「同じ」と言わない)。
- τ の選び方 (dev): 学習の 884 組 (`data/eval/pair_judge_v2/features.jsonl`、S1・V1 ほか) に学習スクリプトと同じ
  事象で分けた 5 分割 × 10 回の交差検証 (乱数種 20261127) で out-of-fold の確率を作り、格子 {0.05, 0.10, …, 0.40} のうち
  **same の組の誤拒否 ≤ 2.5%** を満たす最大の τ。
- test (held-out、学習に使っていない): `data/eval/pair_v2_apply_1128` (104 組) と `data/eval/dedup_v2_check` (73 組) の正解で same の組の、
  記録済みの本番の p_new < τ の割合 (= 誤拒否率)。組単位 (K=1) の近似。

### (c) 同じ被害組織の時期の差
- 対象: 結合の根拠が被害組織名を含む結合 (J_hourly = `join_signal` に `victim_org:` を含む / J_merge = 両側の記事が結合信号の victim_org を共有)。
  両側が CVE・actor の結合信号を 1 つも共有しないときだけ判定する。
- 各記事の日付 = `articles.event_date` (`event_date_precision='day'` のもの)。差 = 両側の日付の組の **最小の差** (日)。どちらかに日付が無ければ止めない。
- 拒む条件: 差 > N 日。N の格子 {14, 21, 30, 45}。
- N の選び方 (dev): S1 の正解 (600 組) で same かつ被害組織名を共有し CVE・actor を共有しない組で、誤拒否 ≤ 2.5% を満たす**最小の** N。
  test: V1 (199)・pair_v2_apply (104)・dedup_v2_check (73) の同じ条件の same の組の誤拒否率。

## 4. 測るもの

- **(i) B25 の阻止**: 計算の前に、25 事象の構成記事を題 (必要なら要約) で読み、事案ごとに分けた写し
  (`data/eval/bundle_gates_1128/partition.jsonl`、sha256 を §6 に記録してから関門を計算) を作る。
  参加の行は「参加の時点のメンバーの事案と候補の事案が違う」なら誤り、統合の判断は「吸収側と統合先の事案が重ならない」なら誤り。
  **阻止 = その事象の誤った結合を全部止める** (厳)。参考に「1 つ以上止める」(緩) と、正しい結合を止めた数も出す。
  ⚠ 事案分けは作業者 (Claude、このセッション) の題の読みで、独立な正解ではない。Opus は使わない (上限のため)。
- **(ii) 誤拒否**: §3 の test の誤拒否率。(a) は S1・V1・apply・dedup の same の全組に組単位 (メンバー 1 件) で当てる。
- **(iii) 量**: 窓内の J_hourly・J_merge のうち拒む件数 / 日。
- 再現は連鎖を追わない (拒んだ記事がその後どこに入るかは計算しない)。結合信号の頻出ガードは今の窓で数える (当時と少しずれる)。

## 5. 線 (いま固定)

- 関門ごとに: **(i) 阻止 (厳) ≥ 15/25 (60%)** かつ **(ii) test の誤拒否 ≤ 5%**。
- 単独で届かなければ、(ii) を満たす関門の和 (どれかが拒めば拒む) を同じ線で判定する (和の誤拒否は組ごとの和で数える)。
- 満たした関門 (または和) を `feat/eventnews-bundle-gates` に旗つき (コード既定 0・compose 既定 shadow) で実装する。
  満たさなければ、届かない理由 (どの型が残るか) を書き、(ii) を満たす関門は shadow の記録だけを実装する候補として報告する。
- (iii) に線は置かない (12-01〜05 の判断の材料として報告)。

## 6. 凍結と結果

- **事案分けの凍結 (2026-11-28、関門の計算の前)**: `data/eval/bundle_gates_1128/partition.jsonl` (199 記事、
  sha256 `2d38a50ad7e30dada2098a3cc71ee125a27dcd30a7f77ff16f00c50357ae6f20`)。欄 `incident` = 監査の見方 (同じ提供者の侵害でも
  利用企業ごとの公表は別の事案)、`incident_alt` = 提供者の侵害を 1 事案とする見方 (定義が決まっていない型。
  [pair_judge_v2_apply.md](pair_judge_v2_apply.md) の unclear 7 と同じ)。阻止は `incident` で判定し、`incident_alt` は参考。
  Drupal のインストーラの 2 CVE は 1 事案 (pair_judge_v2_apply の Opus 正解に合わせた)。一括の KEV 追加・複数被害者の掲載・
  複数ベンダーの勧告は、それぞれ独立の事案 (包含 = 別の事象)。

(結果は計算の後に追記する)
