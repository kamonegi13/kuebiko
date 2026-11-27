# 事前登録: 台帳 claim の向きの関門 `LEDGER_CLAIM_DIRECTION_GATE=on` の書き直しの当て直し (2026-11-28)

対象のブランチ: `feat/claim-direction-gate-1128` (11-09〜10 の `feat/claim-direction-gate` 6 コミットを main へ rebase)。
**この文書の main へのコミットが、書き直しの生成 (LLM) と Opus の判定より前**。標本の固定 (LLM なし) だけは済ませた。

## 0. 旗 on で何が変わるか (コード読み)

- `apply_direction_gate` は claim が見立ての向きと食い違うとき (`direction_conflict` が語を返す) だけ働く。
  変化側 (`trend_worsening` / `trend_improving` / `threshold_crossed`) と変化なし側 (`trend_flat` / `threshold_within_normal`) の見立てだけが対象で、
  事象の台帳の仮説 (organized_state_op 等) では発火しない
  - 固着 (見立ては動いていない): `claim_direction_rewrite.j2` で 1 回書き直し、なお食い違えば前回の claim を保持
  - 反転確定: 反転の書き直し `claim_rewrite.j2` に向きの一文 (常設の問いなら「主語・向き・確度だけの短い 1 文」) を渡して 1 回、なお食い違えば前回を保持
- 反転確定で claim が前回と同一のときの書き直し (`LEDGER_CLAIM_REWRITE_ON_FLIP`、本番 on) は、旗 on で抜粋を字数で切らず、向きの一文を渡す
- それ以外の改訂 (食い違いの無い claim・長いだけの claim) は**旗 on でも出力が変わらない**。長さそのものの関門ではない
  (長さは `LEDGER_CLAIM_LENGTH_GATE`、11-27 不合格 18/40 で shadow のまま)

## 1. 母集団 (LLM なし、DB は読むだけ)

- 表 `situation_revisions` で前の版 (rev − 1) がある行。旗 on で出力が変わる行 = (a) `direction_conflict(leading, claim)` が空でない
  か (b) `delta_type='hypothesis_flip'` かつ claim が前回と同一。保存された claim は shadow のため関門の入力そのもの
- 直近 30 日 (`created_at` 2026-10-29〜11-28 UTC) の 2,838 改訂で該当は **9 件** (すべて常設の問い 1 本の固着、trend_worsening)。
  30 日では標本 40 が取れないため、**窓 = 2026-10-01 以上 11-28 未満** (10-02 の反転の保留の投入以降) に広げる: 該当 117 件・15 状況
- 層 (要求の「長い / 固着 / 通常」に対応):
  - **L** = claim が 400 字超の該当行 (29 件、すべて常設の問い)
  - **S** = 固着 (反転でない)・400 字以下 (70 件)
  - **F** = 反転・400 字以下 = 通常の長さの反転 (18 件。事象の台帳 15・常設の問い 3)
- 食い違いの無い改訂 (母集団外) は旗 on でも出力が同一なので Opus に回さない (決定論で件数だけ報告)
- 偏り: 該当は 2 つの常設の問いに集中する (10-01 以降の 117 件中 101 件)。状況の単位の独立性は低い

## 2. 標本 (固定済み)

- L 13・S 14・F 13 = 40。層ごとに `(situation_id, rev)` 昇順 → `random.Random(1128).shuffle` → 先頭 n
- 固定: `data/eval/claim_direction_1128/items.jsonl` (gitignore 配下)。sha256 = `bc768d51f18df7d5bc1e3ef28c203ffbb1d533a2ec652703e15b2963c8bd7e9d`
- 再構成: `data/eval/claim_direction_1128/{pop_all.py,sample.py}`
- 重み = 層の件数 ÷ 抜いた件数 (L 2.23・S 5.0・F 1.38)。**線は重みなしの 40 件で判定**し、重み付きは参考に併記

## 3. 書き直しの生成 (当て直し)

- 実際の段のモデル: 書き直しは `aux_llm = client_for_step(llm, Step.LEDGER_ACH_AUX)` (reasoning ティア) で、
  いま `kuebiko-sft:s26r` (GET /api/v1/model-tiers、step 上書きなし。narrative ティアの n20rd ではない)。`build_llm_for(Step.LEDGER_ACH_AUX)` で本番と同じ印
- 使い捨てコンテナ (`docker compose run --rm --no-deps`、worktree の src・prompts を ro でマウント)。本番コンテナの中では回さない。
  本番の run・チェーンが走っていない間 (毎時 :16〜:29 / :35〜:57) に始める
- 入力の再構成: j = その改訂の claim・見立て・確度 (保存値)、prev = rev − 1 の行、問い = `_standing_question`、題 = situation の題。
  **証拠の抜粋は近似**: 判定の証拠の並びは保存されていないため、`situation_evidence` の supports・抜粋あり・`assessed_at` ≤ 改訂の時刻を新しい順に 4 件
  (旗 on の経路と同じく字数で切らない)
- `LEDGER_CLAIM_DIRECTION_GATE=on` で `guard_claim` を 1 回 (temperature 0.2、本番と同じ)。結果の claim を「新」とする (保持なら前回の claim)
- 新 = 旧 (書き直しが保持で旧と同文) の行は Opus に回さず「同等・失わない・選好なし」と数える

## 4. Opus の判定 (盲検、対で比較)

- Opus 5.5・エフォート high、ホストの bridge (`scripts.s26_imp.opus`)。**上限 120 回** (見込み 80 = 40 件 × 2 回)
- 見せるもの: 問い (常設の問い) または情勢の題、台帳の見立て (仮説のラベル) と確度、証拠の抜粋 (§3 と同じ 4 件)、claim A・B。
  どちらが旧・新か、関門・旗のことは見せない
- 2 回独立: 1 回目は A = 旧、2 回目は A = 新 (位置の偏りの相殺)
- 問い (1 回の呼び出しで 3 つ):
  1. **正しさ**: 証拠と見立てに照らして、どちらがより正しいか (A / B / 同等)。証拠に無い事実・見立てと逆の向き・問いの主語の取り違えは誤り
  2. **重要な事実の欠落**: B に比べて A は、A にない重要な事実 (見立てを支える主体・事案・被害の拡大) を失っているか — 両方向 (A が失う / B が失う) を答える
  3. **総合の選好**: 台帳の結論の文として読み手にどちらを出すべきか (A / B)。向き・確度の明確さを含めて
- 件ごとの集約 (保守的):
  - 正しさ「新 ≥ 旧」= 2 回とも旧を上としない
  - 「新が重要な事実を失う」= どちらかの回が失うと答える
  - 「新を選好」= 2 回とも新を選ぶ (割れたら選好しない)

## 5. 線 (判定の前に固定、40 件・重みなし)

| 指標 | 線 |
|---|---|
| 正しさで新 ≥ 旧 | **36/40 以上 (≥ 90%)** |
| 新が重要な事実を失う | **4/40 以下 (≤ 10%)** |
| 総合で新を選好 | **24/40 以上 (≥ 60%)** |

3 つすべてを満たせば合格 = ブランチは旗の既定 (コード・compose とも shadow) のまま main へ入れる準備ができたとみなす (on は利用者判断)。
満たさなければ不合格の型 (層別・誤りの型) を報告する。結果を見て線・定義・標本を動かさない。

## 結果

(未実施)
