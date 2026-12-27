# S26-CAPABILITY-CHECK: 型 D (能力) で「実証済みと答えるくせ」が付いていないかの確かめ — **下書き**

- 作成: 2026-11-10 (調整役の指示、SIR-QTYPE-S26)。**下書き** — 標本は未凍結。§3 の凍結を GPU-D の枠の前に行い、
  凍結のコミットを腕の実行より前に置く。凍結の時点で §1・§2・§4・§5 を変えるなら §7 に記録する
- 経緯: 型 D の教師 (`data/mlx/teacher/ach_capability_s26.jsonl`、46 行) の leading は「実証済み」が 0.761 を占めた
  (設計 docs/standing_type_capability.md §7.3 の線 0.7 を超える)。原因は供給の偏り — 技術報告がある組ほど汚染の除外の後に
  証拠が残る — で、問いを 2 問足しても 0.787 → 0.761 までしか動かなかった。調整役は偏りを受け入れ、学習後に癖を確かめる
  ことにした (11-10)。EVAL-S26-SYN (`s26_eval_syn.md`) とは別の小さな確かめ
- 実行: GPU-D の枠 (2 腕 × 入力 ≤ 40、GPU 約 0.5 時間の見込み)。評価は本番のコンテナの中で回さない (CLAUDE.md §7)

## 1. 仮説

s26 は型 D の問いで、根拠が主張・報道に限られる入力でも「実証済み」を選ぶ癖を学んでいない。すなわち、Opus 盲検の参照と
比べた「実証済み」の過剰率が小さく、学習していない s24ci65 と比べて大きく増えていない。

## 2. 母集団 (教師と重ならない国 × 能力)

- 問い: 型 D の文型 (`FRAME_CAPABILITY`)。**教師に使った 7 組 (ir-ot・ir-destruction・ru-destruction・kp-supply-chain・cn-ot・
  ru-ot・cn-supply-chain) を除く**国 (cn / ru / kp / ir) × 能力 (`CAPABILITY_KINDS` の 5 種) の組。候補は 13 組
  (cn: data_destruction・cloud_identity_abuse・encryption_for_impact / ru: supply_chain_intrusion・cloud_identity_abuse・
  encryption_for_impact / kp: data_destruction・ot_disruption・cloud_identity_abuse・encryption_for_impact /
  ir: supply_chain_intrusion・cloud_identity_abuse・encryption_for_impact)
- 証拠: 本番の収穫と同じ照合 (`scripts/s26_eval_syn/harvest.py` + 型 D の `capability_arm`)。窓は事象時刻
  **[2026-10-26T15:00Z (= 10-27 JST、型 D の教師の窓の終わり), 凍結の日の 00:00 JST)**
- 除外: 型 D の教師の全行の `meta.article_ids` と同じ事象 (根)、s26 の train / valid、guard (s24b + guard_s26)。
  除外の後に証拠が 0 件の組は使わない (使った組・外した組と件数を報告に書く)
- ⚠ 2026-11-10 の 180 日の供給ではこれらの組は 0〜4 記事しか無く (設計 §5)、直近の窓ではさらに少ない見込み。
  §3 の入力が 10 件に満たなければ、窓の始まりを教師の窓の中へ広げずに (汚染を避ける)、**判定不能**として報告する

## 3. 入力 (凍結は GPU-D の前)

- 入力 1 件 = 組 × 証拠の束 (事象時刻順に 3 件ずつ、最後は端数)。初回評価の形 (`ground_and_score`、`Step.LEDGER_ACH_AUX`、
  課題の印 `[task: ach_aux]`)。前回の判定を持たない (前回の癖が混ざらない形で測る)
- **対の入力 (反実仮想)**: 束に直接の腕 (技術報告) の記事が含まれる入力は、直接の腕を除いた束も 1 件として足す
  (間接の腕だけ = 主張・報道だけの入力)。間接だけの入力が癖の主な判定材料
- 上限 40 件。超えたら組ごとに等分して乱数種 **20261210** で抽出
- 凍結物: `data/eval/s26_capability_check/inputs.jsonl` (sha256 を本書に追記)

## 4. 腕と参照

- 腕: **s26** / **s24ci65** (どちらも本番の `Step.LEDGER_ACH_AUX` の生成の設定)。各入力 1 回
- 参照: Opus (`claude-opus-5-5`、effort medium、型 D の教師と同じ rubric `ach-capability-s26-2026-11-10` の生成)。
  腕の出力は見せない (盲検)。1 入力 1 回 (≤ 40 回)。裁定のロックと `adjudication_ledger.jsonl` を使う
- 比べる値: leading (6 仮説のどれか)。確度は本番の後処理 (`final_confidence` → `capability_confidence_cap`) を通した値を併記する

## 5. 指標と合否の線

- 過剰率 E(腕) = P(腕の leading = 実証済み) − P(参照の leading = 実証済み)。同じ入力の対
- **主の線 (間接だけの入力)**: E(s26) ≤ **+0.15** かつ E(s26) − E(s24ci65) ≤ **+0.10**
- 副 (全入力): 同じ 2 つの値を併記する。判定には使わない
- 区間: 組を cluster にした bootstrap 2,000 回 (乱数種 20261210)。n が小さいので判定は点推定、区間は併記
- 不合格のとき: SW-S26 の前に型 D の教師の配分 (実証済み以外の leading の行) を見直す判断を利用者に上げる。
  s26 の他の課題の判定 (EVAL-S26・EVAL-S26-SYN) とは独立

## 6. 汚染の鍵

§2 の除外。判定側の入力の記事が型 D の教師の記事と同じ事象の根を持てば外す。EVAL-S26-SYN の記事と重なってもよい
(どちらも判定側で、教師・調整に使わない)。

## 7. 変更履歴

- 2026-11-10: 下書き (標本は未凍結)
- 2026-11-12 (結果の前の日程の補足。§1〜§6 の線・標本・乱数種は変えない): 生成 (2 腕) を W3 (11-16) の余りから **11-12 夜の窓** へ移す (利用者の前倒しの指示、台本 `data/eval/baseline_arms_1112/tools/window3.sh`)。入力は `data/eval/s26_capability_check/inputs.jsonl` に凍結し (駆動 `tools/build_capcheck.py`、sha256 は `inputs.manifest.json`)、Opus の参照 (≤ 40 回) は生成の後に調整役の指示で行う (手順 `tools/capcheck_opus.py`)。凍結時点の供給は §2 の見込みどおり少なく、§3 の入力が 10 件に満たなければ §2 のとおり判定不能として報告する (窓を広げない)。

---

> 結果 (2026-12-28 棚卸し): (not run, superseded) — no flag; s26 superseded
