# 事前登録: 配信面の監査 11-28 の直し 6 件の再現と判定 — 2026-11-28

発端: [docs/output_audit_1128_delivery.md](../output_audit_1128_delivery.md) の P1・P2・P7〜P11。
実装はブランチ `fix/output-audit-delivery-1128`。各変更は旗 (コードの既定 0・compose の既定 shadow)。
**この文書は測定の前に単独でコミットする** (線・標本・判定の手順を先に固定する)。
被害組織の実名は書かない (記事 id で書く)。DB は読み取りのみ。

## A. 配信直前の重複判定 (監査 P1・P2) — 旗 `DEDUP_VICTIM_PRIMARY` / `DEDUP_ROOT_DELIVERED`

### A.1 変更

- `DEDUP_VICTIM_PRIMARY=1` (P1): victim_org 層の一致を「新しい記事の主たる被害組織 (被害組織の列の先頭) =
  根の主たる被害組織 (保存順の先頭)」に限る。どちらかの被害組織が 3 つ以上 (一覧・掲載・まとめ) なら照合しない。
  根の種別 (`article_kinds`) が roundup / stats なら抑止しない。完全一致 (lower/trim) は従来どおり。
- `DEDUP_ROOT_DELIVERED=1` (P2): 4 層すべてで、一致先 (根の候補) を**実際に配信された記事**
  (`posted_channel IS NOT NULL`) に限る。同じ run の中の鍵も、抑止された記事が登録したものは根にしない。

### A.2 再現 (LLM なし、標本を凍結してから裁定する)

- 母集団: 2026-11-07 00:00〜11-28 00:00 UTC (21 日) に作られた `articles.duplicate_of IS NOT NULL` の行
  (article_id ごとに最小の id の 1 行)。
- 再現: ブランチのゲート (`src/cti/identity_dedup.check_pre_post_dedup`) を、DB から作った読み取り専用の
  repo (時刻 T = 抑止された記事の `created_at` より前に作られた `status='posted' ∧ analysis_only IS NULL` の行・
  被害組織は保存順・種別は `article_kinds`) に当てる。新しい記事の材料 (題・要約・category・dedup_key・
  被害組織の列・URL) は DB の保存値。
  - 腕: old (旗 0)・P1 のみ・P2 のみ・両方。
  - 同じ run の中の一致 (`in this run`): old と P1 のみは記録どおり抑止。P2 を含む腕は、記録の根が配信されて
    いれば抑止、配信されていなければ DB の層だけで判定し直す。
  - まとめ記事の免除: 保存済みの種別で、どちらかが roundup なら抑止しない (全腕。本番の `involves_roundup` の近似)。
  - `DEDUP_PAIR_PROBE` (shadow) は再現しない。
- **再現の忠実さ**: old の腕が抑止を再現した割合を出す。Opus の標本は old が抑止を再現した行だけから取る。
- 外れる (lifted) = old は抑止・両方の腕は抑止しない。残る (kept) = 両方の腕でも抑止。
- 既知のずれ: 本番では同じ run で配信した記事は DB にまだ無い (run の最後に書く)。再現では T より前に
  作られた行はすべて DB にあるとみなす。新しい記事の被害組織は保存値 (ベンダーの除外後) で、msg の値と違いうる。
- 凍結: `data/eval/dedup_strict_1128/` に `replay.jsonl` (全行の腕ごとの結果) と `sample.jsonl`、
  sha256 を結果の節に書く。標本: lifted から最大 60・kept から最大 50 (seed 20261128、層化なしの無作為)。

### A.3 正解 (Opus 5.5・effort high・1 回、ホストの bridge = `scripts.s26_imp.opus`)

入力: 記事 A (抑止された記事) と記事 B (lifted は記録の根 `duplicate_of`、kept は両方の腕が見つけた配信済みの根) の
題・feed・公開日・本文 4,000 字まで、B が配信されたか (`posted_channel` の有無)。出力:

- `verdict`: same / lineage / contains / different / boundary (`docs/event_identity_definition.md` §1 + 読み方 v2)
- `should_deliver`: 読者に A を配信すべきだったか。**配信すべき = A が B と別の事象 (same 以外)、または B が読者に
  配信されていない、または A が B に無い重要な新事実 (被害の規模・確認・帰属・新しい被害組織) を述べる**。
  同じ事象で新事実が無く、B が配信済みなら配信すべきでない。
- `reason` (150 字以内)

boundary は分母から外す。呼び出しの上限: A は 110 回。

### A.4 判定の線 (測定の前に固定)

- **lifted**: `should_deliver=true` の割合 ≥ 0.80 **かつ** Wilson 下限 (95%) ≥ 0.65
- **kept**: `should_deliver=false` (抑止は正しい) の割合 ≥ 0.85
- 両方を満たせば両旗を `1` にすることを推奨。満たさなければ shadow のまま。腕ごと (P1 だけ・P2 だけで外れる組) の内訳も出す (線は両方の腕の合算に当てる)。
- 標本が 10 組未満なら判定不能。

## B. 朝のブリーフ (監査 P7・P9) — 旗 `BRIEF_ALERT_BLOCK` / `BRIEF_SKIP_EVENING_LISTED`

- `BRIEF_ALERT_BLOCK=1`: 朝夕の要点版に「alert で配信した主な事案」の節 (alert・vuln・日本関連の注視の件数を常に 1 行 +
  alert の事象を記事数の多い順に上位 3) を足す。
- `BRIEF_SKIP_EVENING_LISTED=1`: 朝の高脅威から、直前の夕ブリーフ (保存済みの payload) の高脅威に載せた記事・事象を外し、
  外した件数を 1 行で示す。
- 再現 (LLM なし): 直近 21 日の朝のブリーフ (`daily_briefs`) を保存済みの payload と DB から組み直す。
- 線: (1) 監査の朝 3 本 (11-26・11-27・11-28 の朝) すべてで、alert 節の上位 3 に当日窓で alert 記事が最も多い事象が入る。
  (2) 組み直した朝 21 本で、前夜の夕に載った項目の再掲が 0。夕に載っていない項目は 1 件も消えない。
  (3) 要点版が 3,300 字の予算に収まる (収まらない回は既存の畳み込みで畳まれる — 畳まれた節の名前を数える)。
  3 つとも満たせば両旗 `1` を推奨。

## C. PIR Daily Focus (監査 P8) — 旗 `BRIEF_FOCUS_STRICT`

- `1`: 1 行要点から「本 SIR / この SIR / 本 PIR / 本領域 に該当しない・当たらない・対象外」の文を落とす。要点の文が
  すべて該当しない文なら要点を出さず、その領域を 🔴 にしない (= 一致は偽陽性とみなす)。
  🔴 の条件 = **24h の窓の importance=high の一致が 3 件以上** (従来は 1 件以上) かつ要点が該当しない文だけでない。
  既存の文単位の裏付けの関門 (`PIR_FOCUS_CLAIM_GATE`) は変えない (要点の生成側で併用できる)。
- 再現 (LLM なし): 直近 21 日の朝のブリーフの保存済み payload。payload の一致は上位 3 件だけなので、再現の high の数は
  上位 3 件の中の数 (本番は全件を数える = 再現は下限)。
- 線: (1) 表示される要点で該当しない文 = 0。(2) 🔴 の領域の割合が平均 50% 以下。(3) 監査の朝 3 本の否定文 8 行がすべて消える。

## D. 件数の抽出 (監査 P10) — 旗 `VICTIM_COUNT_SCOPED`

- `1`: (a) 規模の語 (会員数・利用者数・登録者数・顧客数・総数・累計) の直後の数を数えない。(b) 運営元・提供元・
  全体・合算・利用企業・配信先リスト等の第三者の範囲の文の数は、他の文 (または見出し) に件数があるときは数えない。
- 回帰の組: 監査の 3 件 (57663・57945・58195) を型で写した合成の文 (実名なし) + 既存のテスト。
- 再現: 直近 21 日の breach / incident の記事 (title + summary + body) で old / new の件数を比べ、変わった記事を列挙する。
- 正解: 変わった記事から最大 40 件 (seed 20261128) を Opus 5.5・high・1 回で判定 (「この記事の主たる被害組織自身の漏えい・
  被害の件数はいくつか (書かれていなければ 0)」)。呼び出しの上限 40 (A と合わせて 150)。
- 線: 新しい件数が正解と同じ規模の帯 (lt_1k / 1k_100k / 100k_1m / ge_1m / 0) の割合 ≥ 0.85 かつ old の一致率より高い。監査の 3 件がすべて直る。

## E. low の国内の漏えいに深刻度の軸 (監査 P11) — 旗 `AXES_LOW_JP_BREACH`

- `1`: routing 時点の軸の対象に `importance=low ∧ victim_country=JP ∧ category ∈ {breach, incident}` を足す
  (inline と毎時の段の両方)。shadow = 対象になった件数をログに出すだけ (LLM は呼ばない)。
- 費用の見積もり: `llm_usage` の step=severity_axes の 1 回の時間 × 1 日の対象件数 (21 日の平均)。
- 再現 (GPU、使い捨てのコンテナ + `scripts/gpu_eval_lock.sh`、毎時 :00-:20 は使わない): 21 日の対象記事に本番と同じ経路
  (`classify_axes`、`Step.SEVERITY_AXES` の割当) で軸を取り、`importance_v2.derive` で深刻さを出す。
- 線: (1) 増える呼び出しが 1 日 10 分以下の GPU 時間。(2) 新たに S3 になる記事が 1 日平均 1.0 件以下。
  (3) 新たな S3 のうち、本文の件数が 10 万件以上か重要な業務の停止を伴うもの (実装者が全件を読む) が 80% 以上。
  3 つとも満たせば `1` を推奨。

## 結果

(測定の後に追記する)
