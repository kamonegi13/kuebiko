# 事前登録: 過去のデータで当て直した shadow の旗の判定 (2026-11-27)

shadow のログはデプロイのたびに消えるため、DB に残った入力で本番と同じ関数を当て直した (`data/eval/shadow_replay_1127/`、
読み取りのみ)。発火した項目を Opus 5.5 (エフォート中) で盲検に判定し、次の線で on / off を決める。**線は判定の前に固定**。

| 旗 | 標本 (発火) | 問い (Opus) | on の線 |
|---|---|---|---|
| SUMMARY_META_GUARD | 14 日 4,341 記事中 27 (全件) | この文は記事の事実ではなく、重要度の判定についての文 (メタ文) か | メタ文が 27 中 25 以上 (≥ 92%) |
| DEDUP_PERIODIC_EXEMPT | 30 日の hard の重複 202 中 29 (全件) | 2 つの見出しは定期の発表の**別の号** (中身が別) か | 別の号が 29 中 26 以上 (≥ 90%) |
| SUBJECT_KIND_GATE | 14 日 699 中 12 (全件) | 名前の主題は、この記事全体が 1 つの事案として扱う行為者か (まとめ・統計・一括勧告の 1 項目ではないか) | 「記事全体の主題ではない」が 12 中 9 以上 (≥ 75%) |
| GROK_SUMMARY_GROUNDING | 14 日 816 中 124 から 40 (層化) | 要約に書かれた当の数字・日付は、投稿の本文 (+ 参照先) に裏付けがあるか | 「裏付けが無い」が 40 中 34 以上 (≥ 85%) |
| LEDGER_CLAIM_LENGTH_GATE | 30 日 3,699 対中 155 から 40 (層化) | 前回の判定文を保ったとき、改訂の判定文にしかない重要な新事実を失うか | 「失わない」が 40 中 34 以上 (≥ 85%) |

満たさない旗は shadow のまま (または off)。判定の結果は同じ文書の末尾に追記する。

## 結果 (2026-11-27、Opus 5.5・中、盲検)

| 旗 | 結果 | 線 | 判定 |
|---|---|---|---|
| SUMMARY_META_GUARD | メタ文 27/27 | ≥ 25 | **合格 → 1** |
| DEDUP_PERIODIC_EXEMPT | 別の号 29/29 | ≥ 26 | **合格 → 1** |
| SUBJECT_KIND_GATE | 記事全体の主題でない 10/12 | ≥ 9 | **合格 → 1** |
| GROK_SUMMARY_GROUNDING | 裏付けが無い 4/40 (36 は誤検出) | ≥ 34 | **不合格** → shadow のまま。誤検出の型 (版番号・換算・参照先) を直すまで on にしない |
| LEDGER_CLAIM_LENGTH_GATE | 前回を保っても失わない 18/40 | ≥ 34 | **不合格** → shadow のまま。保つと 55% で新事実を失う。長さの対処は表示側 (SLOT_CLAIM_DISPLAY_FIRST_SENTENCE) で足りる |

当て直しで判定の材料が無かったもの: ADVERSARY_TIER / IOC_GATE (180 日で該当 0、測るものが無い)・CLOSURE_RECHECK (30 日で 1 組)・
HUB_RESCUE_BLOCK (当て直し不可) → shadow のイベントを DB に残す仕組み (SHADOW_EVENT_SINK) で記録を続ける。
TRIAGE_BLOCKED_MATERIAL・TRANSLATE_RETAIN_LINES_V2 は入力が保存されておらず当て直し不可 → 同じく記録を続ける。

## 追加の事前登録 (11-27 23:5x、判定の前): VICTIM_COUNTRY_FILL

- 標本: 直近 30 日で補完できる行の全件 62 (`retro_victim_country_fill._plan`、org_history 51・jp_legal_form 9・jp_notice_title 2)
- 問い (Opus 5.5・中、盲検: 規則名は渡さない): 記事の被害組織の国は X か (yes / no、記事から決められなければ no)
- on の線: **正しい国が 62 中 59 以上 (≥ 95%)** かつ **規則ごとに 90% 以上**。満たせば 1 と遡及の適用 (`--apply`、退避表つき) を行う

### VICTIM_COUNTRY_FILL の結果 1 回目 (問いの枠の誤り)
- 正しい国 22/62 (jp_legal_form 9/9・jp_notice_title 2/2・org_history 11/51) → 線に届かず
- ただし org_history の「誤り」の多くは、問いを「記事から決められなければ no」にしたため、記事に本拠地の記述が無い組織
  (一般に米国企業として知られるもの) まで no になった = **問いの枠の誤り** (org_history は過去の記録から国を補う設計で、
  記事の記述の有無ではなく国の正しさを問うべきだった)。本物の誤りの型は Binance → US (単一の本拠国を持たない取引所)
- 2 回目 (同日、結果を見た後の問いの直し = 線は不変): org_history の 51 だけを「本社・被害を受けた拠点の国として正しいか
  (一般の知識で判断してよい。単一の本拠国を持たない多国籍の組織は no)」で判定し直す

### VICTIM_COUNTRY_FILL の結果 2 回目 → **不合格** (shadow のまま)
- org_history 22/51 (問いを直しても届かない)。合計 33/62 (53%)、線 95%
- 誤りは 2 組織だけ: **Binance → US 22 行** (単一の本拠国を持たない取引所) と **1Password → US 7 行** (本社はカナダ)
- 原因: 「過去に同じ組織が同じ国で 2 回以上記録」の条件が弱い。Binance は国つきの記録 4 (US 3・KR 1) に対し国なし 118、
  1Password は US 2・国なし 9。少数の誤った過去の記録が 29 行に広がる
- 直しの案 (別の事前登録で新しい標本): 国つきの記録の比率 (国なしを含む全記録の一定割合以上) と、国どうしの食い違いが無いことを条件に足す。
  jp_legal_form・jp_notice_title (11/11) だけを先に on にする案も、新しい標本で確かめてから

## 追記 (2026-11-28): shadow の記録の棚卸し (Opus なしの件数・率の判定)
詳細は [shadow_flags_review_1128.md](shadow_flags_review_1128.md)。要点 (旗の値は変えていない・推奨のみ):
- ADVERSARY_TIER / IOC_GATE: 購読に敵対 host が 0 件で発火できない (構造的に 0)。測るものが無い
- TRIAGE_BLOCKED_MATERIAL: 8 日 0 件、母集団が消えている → **線 (本日固定): 12-04 まで 0 件なら off**
- CLOSURE_RECHECK / HUB_RESCUE_BLOCK: 18 時間で 0 件。**線 (本日固定): 12-04 までの合計が 5 組未満なら off**
- TRANSLATE_INDIAN_UNITS_CHECK・PIPELINE_TIMEOUT_SLEEP_AWARE・JOB_RECOVERY_TIMEOUT_RETRY: イベントが許可リスト外で記録されない (構成の欠陥)
- PIR_FOCUS_CLAIM_GATE: 文の 0.8% (13/1,540)・セクションの 8.5% が閾値未満 (記述のみ、線は未決)
- GROK_SUMMARY_GROUNDING・LEDGER_CLAIM_LENGTH_GATE: 12-04 に off を推奨 (理由は同文書 3-5・3-6)
- AXES_RECOVERABILITY_FIX: [axes_recoverability_fix.md](axes_recoverability_fix.md) を事前登録
