# 事前登録: SIR 別の要点 v6.3 (短い答え) の切替の評価

- 作成: 2026-12-11 (標本の窓のデータを見る前。モデル D はまだ無い)
- 対象: v6.3 の教師 (`data/mlx/teacher/pir_focus_v63.jsonl`) で学習した次の S のモデル (以下 D) と v6.3 の文面を、本番 (v6.2・s26r) から切り替えるか
- 関連: 設計 [docs/design/pir_focus_short_answer_teacher.md](../design/pir_focus_short_answer_teacher.md) §4・§7、教師の試し書きと量産 [pir_focus_teacher_trial.md](pir_focus_teacher_trial.md) §10〜§14.1

## 1. 凍結したもの (2026-12-11)

| 物 | sha256 |
|---|---|
| 教師 (関門の後 248 行) `data/mlx/teacher/pir_focus_v63.jsonl` | `4467c74b8dc2f9e38533638109cae6f193b34cc59474ca6b08292c7fcef782e4` |
| 教師の組み立て `data/mlx/build_teacher_pir_focus_v63.py` | `9519b7d012afd826422617fa60e2e236898b9c569dcbbed7cd9bcfd9a86e5ce1` |
| v6.3 の文面 `config/prompts/pir_daily_focus_rubric_v6_3.yaml` | `254add698aece0bbb1c87183bf5f3df1a205e2e1ab884f332a80635151eaf2c2` |
| 判定の道具 (試し書き 2 回目と同じ物差し) `data/eval/focus_teacher_trial_1210/judge_a.py` | `fe96875bdc9bd6e62d176c521408d438b8aed622aff955ca2115734eb5514227` |

教師の関門: 量産で検査を通った 259 行のうち、学習データの関門 (`scripts/sft_quality_gate.py`) の 9 (同じ入力でラベルが違う、連日で同じ記事の組 9 組) と 10 (評価集合の見出しを含む 2 行) で 11 行を外した (関門は緩めず行を外す。最も古い key を残す)。残り 248 行で 12 項目すべて合格、24 SIR すべてに行がある。

v6.3 の描画は、本番の v6.2 の描画に教師の置き換え (`trial_r2.to_v63`) を当てたものとバイト一致する (`tests/unit/test_pir_focus_v63.py`、試し書きの実際の 80 件の prompt でも置き換えの一致を確認)。v6.3 は `model_registry` の `focus_v63` を立てたモデルにだけ使い、2026-12-11 時点で登録は無い (本番は全モデル v6.2 のまま)。

## 2. 標本

- 窓: 本番の pir_daily_focus の入力 (`generation_inputs`、step = pir_daily_focus) のうち、**日本時間 12-11 以降の朝ブリーフの単位** (key = `pir_id:日付`)。
- 外す単位: 教師の単位 (〜12-10) と見出しを 1 件でも共有する単位、評価集合の guard に当たる単位、同じ入力 (input_sha) の 2 件目以降。
- 取り方: 外した後の単位を key の日付順 → pir_id 順に並べ、**先頭から 80 単位**。乱数は使わない。80 に届いた日の翌朝以降に組み、判定の前に単位の一覧の sha256 を §5 に書く。
- A の出力: その単位で実際に配信した要点 (`daily_briefs.payload.pir[].summary`、再生成なし)。配信が無い単位 (空・失敗) は外さずに A の「空」として数える。

## 3. 腕と物差し

- **A** = 本番 (v6.2・s26r)。**D** = 新しい S のモデル + v6.3 (同じ入力を v6.3 で描き直して生成。本番と同じ `build_llm_for(Step.PIR_DAILY_FOCUS)` の経路・temperature・think=False、`scripts/gpu_eval_lock.sh` の下)。
- 判定: Opus 5.5・エフォート中、`judge_a.py` の物差し (sentences の主語・役割・留保・事実の誤り、answers_sir、restates_only、missing_articles、core_omissions、misses_key、unjust_negation)。判定の文脈は SIR と記事だけ。A と D は同じ判定役で別々に判定する。
- 参考の腕 (任意、費用を見て決める): s26r + v6.3 (文面だけ替えた場合)。12-10 の腕 C で一度測っているため既定では回さない。

## 4. 線 (本番 A と比べる。すべて満たせば切替を提案する)

| | 線 |
|---|---|
| 段 1 (機械) | 文数 1〜(1 + 記事数) ≥ 95%・全記事への言及 (G9) ≥ 95%・「該当しない」「動きなし」の文 0・最初の文 ≤ 140 字が 100%・空 ≤ A |
| (a) 答え | `answers_sir` D ≥ A |
| (b) 誤り | 事実の誤りのある要点 D ≤ A、かつ D が悪い向きの片側 McNemar p ≥ 0.05 |
| (c) 重い誤り | D ≤ A、かつ主体・客体の取り違え D ≤ 1 |
| (d) 欠け (事前に分かっている代償) | `core_omissions ≥ 1` の要点 D ≤ 60% (試し書き 2 回目の教師 48/80)。A より多いことは許容する |
| (e) 不当な否定 | `unjust_negation` D ≤ A |
| 他の課題 | 同じ S の学習で入る他の課題の既存の評価が、それぞれの切替の線を割らない |

(d) は利用者判断 (12-11「短い答えを採る」) で受け入れた代償。A より増えることは許容し、教師の水準より悪化しないことだけを見る。
線の一部に届かなくても本番より良ければ適用してよい (12-10 利用者) が、(b)(c) のどちらかが A より悪化するなら「良くなった」に数えず、報告して判断を仰ぐ。

## 5. 標本の凍結 (組んだ後に書く)

(未記入)

## 6. 結果

(未記入)

---

> 結果 (2026-12-28 棚卸し): model switched to s27det28c
