# 事前登録: 意味の関門 v1 (記事の範囲・台帳 claim の向き) の測定 (2026-11-28)

対象のブランチ: `feat/semantic-gates`。設計 [docs/dictionary_replacement_design.md](../dictionary_replacement_design.md) §6.6・§8。
**この文書のコミットが、問いの確率の計算より前**。問いの文面は `src/semantic_gates/article_scope.py` /
`claim_direction.py` の版 (`question_version` = テストが固定する値) で凍結する。結果を見た後に文面・特徴・しきい値を変えたら、
この測定は採用の根拠にしない (12-03 以降の新しい標本で測り直す)。

## 0. 共通

- モデル: 本番の fast ティア `kuebiko-sft:s26r`、probe の形式は **Gemma 4** (`DECISION_PROBE_GEMMA4_FORMAT=1`、本番と同じ。
  新しい 2 step は Gemma 4 の対象に入れてある)。課題の印なし (未学習の問い)。経路は本番の `decision_probe.probe_choice` を
  そのまま呼ぶ (`semantic_gates.runner.decide`、`model=` を明示)
- GPU: `scripts/gpu_eval_lock.sh` で 1 プロセス、毎時 :00〜:20 と 19:00〜20:30 は始めない・ループの中でも時刻を見て止まる。
  使い捨てコンテナ (`docker compose run --rm --no-deps`、worktree の src を ro)、`PGOPTIONS=-c default_transaction_read_only=on`、
  `LLM_USAGE_LOCAL=0`、`SHADOW_EVENT_SINK=0`。記録の表は書かない (測定は jsonl に出す)
- 区間: Wilson 95%。McNemar は正例 (または全件) の対で exact
- 確率が読めない件 (`None`) は fail_open の規則どおり辞書の判定で数える (件数を別に出す)

## 1. 記事の範囲 (ARTICLE_SCOPE_GATE)

### 1.1 正解 (既存、Opus、追加の呼び出しなし)

- U2 (2026-10-18): `data/eval/U2/gold.json` 150 + `gold2.json` 50 = 200 件 (roundup 50 / single 137 / borderline 13)。
  層は article_type・題の語・無作為 (抽出率が層で違うので**標本内**の率)
- roundup_acc_1128: `data/eval/roundup_acc_1128/labels.json` 100 件 (2 回独立、37 件が 2 回とも roundup・63 件が 2 回とも違う、
  割れ 0)。層は今の判定 (`is_roundup_article`) の陽性 40 / 陰性 60
- 正 = roundup (= 範囲の「複数」)、負 = single。borderline と割れは外す。主の集計は 2 つを合わせた 287 件、副に集合ごと
- ⚠ 正解の single は「単一」と「なし」を区別していない → 2 値 (複数か否か) でだけ測る

### 1.2 入力

- 題 = DB の `articles.title` (article_id の最新の行)、要約 = 同じ行の `summary` (字数で切らない)。DB に無い行は標本の値
- 比べる辞書の入力: original_title・url・本文の冒頭 1,500 字・`article_kinds.kind`・category (いずれも今の DB の値)

### 1.3 腕

| 腕 | 中身 |
|---|---|
| R 今の判定 (主の比較先) | `RegexScope.multi` = `is_roundup_article` (題の語・kind=roundup・category=recap) ∨ 日報 ∨ 掲載の形 ∨ recap の題 |
| R′ 辞書だけ | 題の語 (原題も) ∨ 日報 ∨ 掲載の形 ∨ recap の題 (LLM の kind・category を除く) |
| L0 問いなしの学習器 | RF (300 本・class_weight=balanced・seed 1128)。特徴 = R′ の 5 旗・kind の one-hot (6 種 + 無し)・category=recap・要約の字数・要約の文の数 (「。」)・要約の列挙の記号 (①〜⑩・1️⃣〜・「・」・改行の行頭の数字) の数・要約の CVE の数・題の字数 |
| Q 問いだけ | P(複数) の argmax (しきい値なし = 未較正の本番の記録と同じ規則)。副: 学習側の分割で F1 最大のしきい値 |
| QL 問い + 特徴 | L0 の特徴 + P(単一)・P(複数)・P(なし) で同じ RF |

L0・QL・Q の副は 5 分割 × 5 回の層化交差検証 (seed 1128)、判定のしきい値は 0.5 固定 (RF)。分割外の予測で数える。

### 1.4 線 (腕 X が R に対して合格)

次のどちらかを満たす:
- (a) 適合 X ≥ 適合 R (点推定) かつ 回収 X の Wilson 下限 ≥ 回収 R (点推定)
- (b) 回収 X ≥ 回収 R (点推定) かつ 適合 X の Wilson 下限 ≥ 適合 R (点推定)

主の判定は Q (問いだけ・argmax) と QL。L0 が合格して Q・QL が L0 を上回らない (適合と回収のどちらも点推定で上回らない) なら、
「問いの上積みなし」と記録する (問いを主にしない)。参考に R′ に対する同じ線も出す。

### 1.5 母集団の食い違い (正解なし、記録のため)

- 直近 3 日 (UTC で 2026-11-25 00:00〜11-28 00:00) の要約のある記事 (article_id ごと最新の行) に Q を当て、R と Q の 2×2 を出す
- 12-03 以降の Opus の正解: 食い違いの 2 セル (R だけ・Q だけ) から各 40 件 (少なければ全件) + 一致の 2 セルから各 20 件、
  2 回独立 (割れは unclear で外す)、問い = 「この記事は互いに独立した複数の事案を並べるか / 1 件の事案か / 特定の事案なしか」。
  上限 260 回。線は §1.4 と同じ (層の重みで母集団の率に直す)

## 2. 台帳 claim の向き (CLAIM_DIRECTION_PROBE)

### 2.1 今回 (正解なし)

- 母集団: `situation_revisions` の 2026-10-01 以上 11-29 未満、見立てが趨勢・閾値 (`DIRECTIONAL_HYPOTHESES`) の 555 改訂。
  全件に Q (問いの argmax) を当て、語表 (`direction_conflict`) との 2×2 を見立てごとに出す
- 既存の Opus の判定 (`data/eval/claim_direction_1128/labels.json`、語表が発火した 40 件の旧 claim と書き直しの比較) は
  検出の正解ではないので線に使わない (旧 claim の正しさが「劣る」と判定された件数を参考に出すだけ)

### 2.2 12-03 以降の Opus の正解と線 (登録だけ)

- 層: 語表 ∧ 問い / 語表だけ / 問いだけ / どちらも無し、各 40 件 (少なければ全件)。状況ごとに 1 層 10 件まで (常設の問い 2 本への集中を抑える)
- Opus 5.5 high・2 回独立 (位置を入れ替え)、見せるもの = 見立てのラベルと説明・確度・claim。問い = 「claim の向きは見立てと
  (一致 / 逆・否定 / 向きを述べない)」。割れは unclear で外す。上限 330 回
- 腕: 語表 / 問いなしの学習器 (claim の字数・見立ての one-hot・claim と見立ての説明の埋込 cos → LR、5 分割) / 問いだけ (argmax) /
  問い + 特徴 (LR)
- 線: 問い (または問い + 特徴) の回収 (層の重みつき) ≥ 語表の回収 **かつ** 適合 ≥ 0.85 (Wilson 下限 ≥ 0.75)。
  問いなしの学習器を上回らなければ問いを主にしない

## 3. 出すもの

- `data/eval/semantic_gates_v1/` (gitignore 配下): 入力の sha・確率の jsonl・表の md。結果の文書は `docs/semantic_gates_v1_result.md`

---

> 結果 (2026-12-28 棚卸し): FL-08 (8-1) で `ARTICLE_SCOPE_GATE` / `CLAIM_DIRECTION_PROBE` を削除済。
