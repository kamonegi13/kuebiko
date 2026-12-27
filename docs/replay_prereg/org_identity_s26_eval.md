# EVAL-S26 gold:org_identity_s26: s26 の組織名の別名の判定を測る正解集 (事前登録、下書き)

- 下書き: 2026-11-10 22 時台 JST。**この文書のコミットが、評価の組の選び出し・Fable の判定・s26 の教師
  ([task: org_identity]) の新しい組の選び出しと Opus の判定より前**。作成時点で評価の組・その判定は 1 件も無い
- 著者が見たもの: 層ごとの候補の件数だけ (§2 の表)。名前・記事の中身・影の判定の個々の値は見ていない。
  今日の Opus の判定 (D / D2 / D3、`verified.jsonl` 175 組) は件数 (same 150 / different 23 / unclear 2) と
  Fable との一致 0.971 だけを知っている
- 目的: s26 (fast / reasoning の次の学習モデル) に組織名の別名の判定 (`Step.ORG_IDENTITY_JUDGE`、
  `src/eventnews/org_identity.py` の 2 問の logprob の AND) を学ばせる。学ばせた s26 の判定を、**教師と組も記事も
  重ならない**正解集で測るための組を、教師を作る前に取り分けて固定する
- 測定は本番の DB に読むだけ (read-only セッション、ホストの .venv)。選び出しと Fable の判定は Ollama を使わない

## 1. 何を測るか (EVAL-S26 の線は本書で固定。測定の手順は §5)

s26 が本番の経路 (`decision_probe` の SFT の形 = raw の Gemma のターン + `{"answer": "` の前置、問いの頭に
`[task: org_identity]`) で 2 つの問い (`same_event_question` / `same_org_question`) に答える P(Yes) の logit。
判定 = 両方の logit ≥ 0 (= P(Yes) > 0.5、**s26 のしきい値は 0 / 0 に固定**。教師は硬いラベル (Yes / No) なので
gemma4:26b の 12 / −4 は使わない。評価の組で調整しない)。

正解 = Fable の判定 (`same` → 同一 / `different` → 別 / `unclear` は分母から外す)。

- **L1 (適合率)**: s26 が同一とした組の Fable の `same` ÷ (`same` + `different`) の点推定 ≥ 0.95、かつ s26 が同一と
  した判定できる組が 10 以上。Wilson の 95% 区間を併記
- **L2 (回収率)**: Fable の `same` のうち s26 が同一とした割合 ≥ 0.70
- **L3 (影より悪くない)**: 同じ組で gemma4:26b の本番の形 (12 / −4) と正誤を比べる (影の値が DB に在る層は
  `org_identity_pairs` の余裕、無い層は同じ入力で gemma4:26b を当てた値)。McNemar の正確検定 (片側、s26 が悪い向き)
  で b > c かつ p < 0.05 なら不合格
- **総合**: L1 ∧ L2 ∧ L3 で合格 (s26 の別名の判定を辞書の追加の候補に使う切替へ進める)
- **参考 (線に使わない)**: 辞書に足す運用の点 (両方の logit ≥ 5) での適合率と件数、層ごとの正誤、
  Opus との一致 (Opus はこの組を判定しない — 教師と付け手を分けるため。参考の Opus は付けない)
- **判定不能**: Fable が判定できた組が 80 未満、Fable の `same` が 15 未満、`unclear` の割合が 0.20 超、のどれか。
  判定不能のとき線を名乗らない。組や線を変えるなら新しい事前登録を書く

## 2. 母集団と層 (固定)

- **時刻**: T2 = **2026-11-10T21:00:00+09:00**。材料は `article_entities` の `entity_type='victim_org'` の
  `created_at < T2` の行と、`org_identity_pairs` の `judged_at < T2` の行 (form `and_event12_org-4_v2` を優先、
  無ければ `and_event12_org-4_v1`)。名前 = 照合キー (`org_match_key`) ごとに最も多い表記
- **使える照合キー**: 長さ 2 以上、伏字 (`*` / `＊` を含む値) を一度でも持つキーを除く
- **除外 (教師の材料)**: 今日の Opus の判定の組 (P(T0) の閉包 175 組、T0 = 2026-11-10T00:00:00+09:00) の照合キー
  を 1 つでも含む組と、その組で Opus に見せた記事 (名前ごとに最大 2 件) を 1 件でも見せる組
- **層** (上から順に、最初に当たった層に入れる):

| 層 | 定義 | 候補の数 (除外後) | 評価 | 教師 (新しい組) |
|---|---|---|---|---|
| SAME | 影 (gemma4:26b の AND) が同一とした組 (余裕 ≥ 0) | 24 | 5 | 15 |
| XS | 日英の対訳の候補: 一方のキーが仮名・漢字を含み他方が ASCII だけ。影が判定した組、または同じ記事・同じ事象 (`event_item_members`) に被害者として並ぶ組 | 973 | 25 | 50 |
| NEAR | 影が別とした組のうち余裕が −15 以上 (境界の近く) | 100 | 25 | 45 |
| FAR | 影が別とした組のうち余裕が −15 未満 | 8,691 | 10 | 20 |
| SIM | 影が判定していない、照合キーは別だが似た名前 (文字 2-gram の Jaccard + 包含 1、`_name_similarity` ≥ 0.5): 同業の別会社・親子・製品名と運営会社 | 10,421 | 20 | 45 |
| COVIC | 影が判定していない、同じ記事または同じ事象に被害者として並ぶ組 (被害者の照合キーが 2〜8 の記事・事象だけ): 同じ事案の別の被害者 | 8,062 | 15 | 25 |
| 計 | | | **100** | **200** |

- 比率の理由: 本番の候補 (影が判定する組) は同一が約 1.2% (145 / 12,039) で、別名を学ぶ材料は影の同一の側に
  偏っている (今日の Opus の 175 組は全部が影の閉包)。新しい組は負例と難しい例 (境界の近く・似た名前・同じ事案の
  別の被害者) と日英の対訳に厚く取る。FAR は影が強く別とした組で易しいので少なく取る

## 3. 抜き方 (固定)

- 層ごとに組 (x < y、照合キー) を辞書順に並べ、`random.Random(20261116)` 1 つで層の順 (SAME → XS → NEAR → FAR →
  SIM → COVIC) に `shuffle` し、先頭から「両方の名前に見せる記事がある ∧ 見せる記事が除外の記事と重ならない」組を
  件数まで取る
- 組の id = `sha256(x + "\x1f" + y)` の先頭 16 桁。出力 (`data/eval/org_identity_s26_eval/sample.jsonl`) は id と層だけ
- **見せる記事** = 名前ごとに最大 2 件 (その名前を victim_org に持つ記事を `published_at` の古い順 → article_id の順、
  `created_at < T2` の entity 行に限る)。`exclusion_keys.json` = 評価の組が見せる記事の id・見出し・原題 (8 字以上)・URL と組の id
- **教師との分離**: s26 の教師の新しい組 (`random.Random(20261117)`、同じ層・§2 の件数) は、評価の組と同じ組・評価の組の
  照合キーを含む組・評価の組が見せる記事を見せる組を除いた母集団から取る。`data/mlx/s26_teacher/guard_s26.json` に
  `exclusion_keys.json` の記事 id・見出し・URL を足す (他の課題の教師の行からも評価の記事を外す)

## 4. Fable の判定 (盲検)

- 付け手: claude-fable-5-2 (bridge 127.0.0.1:8010、effort high)。rubric・問い・入力は ORG-D-JUDGE と同じ
  (`scripts/replay/org_alias_d_judge.py` の `RUBRIC` / `QUESTION` / `_name_index`、版 `org-alias-d-v1`)。
  時刻だけ T2
- 見せないもの: 層・影の判定・s26 の判定・本書・他の組。順は `random.Random(20261216)` で並べ替える
- 1 組 1 回 (失敗のときだけ 1 回まで試し直す)、再採点なし。上限: Fable の呼び出し 110 回
- 裁定のロック `data/eval/adjudication.lock` を取ってから呼び、`data/eval/adjudication_ledger.jsonl` に
  `opus_calls_charged: 0`・`other_calls_charged` で記録する
- 判定集 `gold:org_identity_s26` = `data/eval/org_identity_s26_eval/gold.jsonl` (組の id・層・判定・確信度)。
  path と sha256 を manifest に書く。**この正解集を s26 の教師・しきい値・問いの文面の調整に使わない**

## 5. EVAL-S26 の測定の手順 (s26 の学習の後)

1. 評価の組の入力を §2 の時刻で作り直し、manifest の sha256 と組の id の一致を確かめる
2. 問いの入力 = (名前1, 名前1 の最初に見せる記事の `context_sentence`, 名前2, 同じ) を `same_event_question` /
   `same_org_question` に入れ、頭に `[task: org_identity]` を付け、`decision_probe` の SFT の形で s26 に当てる
3. gemma4:26b は同じ入力で本番の形 (印なし、chat の経路) で当てる (L3)。影の値が DB に在る組は DB の値を併記
4. §1 の線を判定する。s26 の測定はアイドルの時間帯に使い捨てのコンテナで行う (CLAUDE.md §7)

## 6. 変更履歴

- 2026-11-10 下書き (評価の組・Fable の判定・教師の新しい組とも未実行)

---

> 結果 (2026-12-28 棚卸し): (not run, superseded) — EVENTNEWS_ORG_IDENTITY shadow 2027-01-31
