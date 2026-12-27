# 期日超過の shadow・judging の旗の棚卸し (2026-12-12、設計書 structure_redesign_1212 §3.2・§7 の W0)

> 状態: 記録 (現行の仕様ではない) — 2026-12-28 棚卸し (superseded by flag_ledger_1218 and 12-25 retirements; 20 of its 38 flags no longer in registry（12-27 再計算）)

- 状態: 読み取りだけの棚卸し (担当が `config/runtime_flags.yaml`・docs・CLAUDE.md §7・grep を読んだ)。本番の `shadow_events` は読んでいない。
  「文書の記述」は文書に書かれている内容をそのまま写したもので、本番の値の再確認ではない。
- 母集団: 旗 264 本のうち **state が shadow または judging で decide_by ≤ 2026-12-12 のもの 38 本** (shadow 31・judging 7)。
- 12-12 に変えた旗の registry: `EVENTNEWS_ONE_PATH`・`GEO_RESCUE_DECISION_REUSE`・`TITLE_ZH_RETRY` は state=final・prod_expected=1 に更新済み (38 本に入らない)。
  `DEDUP_PAIR_PROBE` だけ shadow・decide_by 12-01 のまま (12-12 に利用者承認で 1 にする、反映後に更新)。
- 凡例: 材料 ○ = 結果や線が文書に記録あり / △ = 事前登録の線だけ・部分的 / × = 記録なし。

## 1. 旗ごとの状態と推奨 (decide_by の古い順)

| 旗 | 状態 | 期日 | 材料 | 推奨 |
|---|---|---|---|---|
| DEDUP_PAIR_PROBE | shadow | 12-01 | ○ dedup_suppression_1212 (外す側 98.2%・残す側 66.1%) | **1 へ** (利用者承認 12-12)。残る 20 組の lineage/contains は v3 で分ける |
| ADVERSARY_IOC_GATE | shadow | 12-04 | △ 対象の購読 0 件で発火しえない | 購読を足さないなら**撤去** (利用者判断) |
| ADVERSARY_TIER | shadow | 12-04 | △ 同上 | 同上 (セットで判断) |
| EVENTNEWS_MERGE_CLOSURE_RECHECK | shadow | 12-04 | △ 線 (合計 5 組未満なら off)。11-28 は 0 件 | `shadow_events` の件数を数える。5 組未満なら撤去、以上なら全件を Opus 裁定。1 経路の下で当て直して差 0 でも撤去 |
| EVENTNEWS_MERGE_HUB_RESCUE_BLOCK | shadow | 12-04 | △ 14 日で 11 件 | 同上 |
| EVENTNEWS_ORG_IDENTITY | shadow | 12-04 | △ shadow の判定が焦点の関門と detect の合流の関門の入力 | **止めない**。撤去は 1 経路統合の後に当て直して差 0 を確かめてから |
| HOSTILE_PROMPT_FRAMING | shadow | 12-04 | × 線なし (記録 404 件) | 線を先に決める。枠あり・なしで要約し Opus 盲検で重い誤りが増えないか (Opus 要) |
| JOB_RECOVERY_TIMEOUT_RETRY | shadow | 12-04 | × 11-28 は許可リスト未登録で記録が溜まらなかった | 発生数を数え、0〜数件なら撤去 (LLM 不要)。先に `SHADOW_EVENT_ALLOWLIST` への登録を確かめる |
| PIPELINE_TIMEOUT_SLEEP_AWARE | shadow | 12-04 | × 同上 | 同上 |
| PAIR_JUDGE_V2 | shadow | 12-04 | ○ pair_judge_v2_apply §5 (11-28): 不合格、=1 は実装しない | **撤去** (設計書: L2 を v3 に統一したら即退役)。state は off へ |
| PREFETCH_RESOLVE_PUBLISHED | judging | 12-04 | × 件数の記録なし | `published_at_source='placeholder'` の件数を数え、材料が無ければ off |
| SYNTHESIS_CLAUSE_CHUNK | shadow | 12-04 | △ 標本の計画だけ | 束の節を Opus 盲検で比べる (線は synthesis_length_gate.md) |
| TRANSLATE_RETAIN_LINES_V2 | shadow | 12-04 | × 線なし (ログ 152 件/14 日) | 線を先に決める。12-10 の規則修正との再判定も要る (Opus は不要か最小) |
| TRIAGE_BLOCKED_MATERIAL | shadow | 12-04 | ○ 線 = 0 件なら撤去。直近 7 日で 2 件 (overdue_flags_1210 D) | **撤去** (線の厳密解釈は 1 件でも Opus 再判定。利用者判断) |
| AXES_LOW_JP_BREACH | shadow | 12-05 | ○ delivery_audit_fixes §E: 新たな alert の妥当 0.70 < 線 0.80 | shadow 継続。委託先の件数の型を直してから再測定 (期日を延ばす) |
| DEDUP_CVE_SET | shadow | 12-05 | × 記録 10 件/14 日 | 全件を Opus 裁定 (約 10 件)。または重複抑止を L2 に寄せて退役 |
| DEDUP_ROOT_DELIVERED | shadow | 12-05 | ○ delivery_audit_fixes 12-09: 定義次第で 0.96 / 0.37。「旗は変えない」 | **方針判断待ち** (保存のみの channel を配信済みに数えるか)。まとめて退役 |
| DEDUP_VICTIM_PRIMARY | shadow | 12-05 | ○ 同上 | 同上 (被害組織の記録が入れば主題の行で置き換わる) |
| DEDUP_VICTIM_ORG_V2 | shadow | 12-05 | × 記録 23 件/14 日 | DEDUP_CVE_SET と同じ |
| EVENTNEWS_STALE_REGEN | shadow | 12-05 | × 記録 241 件/14 日 | 作り直しの効果 (版の遅れ 19% が縮むか) を Opus 盲検で測る |
| EVENTNEWS_ZH_TERMS | judging | 12-05 | × 本番は 1 | 置換ログ (`eventnews_zh_terms`) を読み誤置換 0 なら final (Opus 不要) |
| GEO_RESCUE_DEFER | judging | 12-05 | △ 見積り 63 秒・5.3 件/run、記録 438 件。実装は方針待ち | 方針待ち。実装しないなら撤去 |
| RSS_LOOP_PRIORITY | judging | 12-05 | △ 記録 439 件。適用は未実装 | 同上 |
| SYNTHESIS_OVERALL_ASSESSMENT | shadow | 12-10 | △ 事前登録の §7 結果が空 | 12 窓以上を Opus 盲検比較 (約 24 回以上)。合格なら 1 にし SYNTHESIS_HEADLINE_PATTERN を撤去 |
| ARTICLE_SCOPE_GATE | shadow | 12-12 | ○ semantic_gates_v2 §4・article_scope_v2 §9: 適合 0.36〜0.80 で規則を下回る | shadow 継続か撤去。範囲の関門は群化に使わない |
| CLAIM_DIRECTION_PROBE | shadow | 12-12 | △ 線だけ (回収が語表以上かつ適合 0.85) | 判定を実行する (Opus・標本約 160) |
| DEDUP_PUSH_ROOT_ONLY | shadow | 12-12 | △ 前提が「保存のみを未配信と数える」方針判断 | 方針判断待ち (DEDUP_ROOT_DELIVERED と同じ判断) |
| EVENT_DATE_SOURCE_RULE_ONLY | shadow | 12-12 | △ 30 日再現で 76 行 (0.84%) | 1 にする計画だが **s27 の教師と同時**。単独で変えない |
| JP_VICTIM_IMPORTANCE_FLOOR | judging | 12-12 | △ 1 回目不合格 (p=0.48)、2 回目は事前登録だけ | 2 回目の判定を実行 (標本上限 80、Opus 約 160 回) |
| LEDGER_SEED_CLUSTER_FILTER | shadow | 12-12 | ○ 線 1 合格・線 2 不合格 (無関係 35.2% > 23.8%) | 台帳の錨を subject に限る当て直しで別事案 ≤ 50% なら撤去。それまで shadow |
| LEDGER_SEED_PROBE | shadow | 12-12 | ○ K1〜K3 不合格 | shadow 継続か撤去 (E2 は別旗で本番 1)。subject の錨で代わるなら撤去 |
| RECAP_EVENT_DATE_NULL | shadow | 12-12 | △ s27 の教師と同時 | EVENT_DATE_SOURCE_RULE_ONLY と同時に 1 |
| SOURCE_BASIS_COUNTED | judging | 12-12 | △ 519 状況のうち確度が変わるのは 14 件 (2.7%) | 下がる 14 件を目視して決める (Opus 不要) |
| SPOTLIGHT_TAIL_V2 | shadow | 12-12 | × 結果なし | ログを数え、使い捨てコンテナで 1 の版を数本描いて読む |
| SYNTHESIS_HEADLINE_PATTERN | shadow | 12-12 | ○ OVERALL が合格したら撤去と明記 | OVERALL の判定に連動して撤去 |
| SYNTHESIS_OCCURRENCE_DISPLAY | shadow | 12-12 | × 結果なし | 使い捨てコンテナで 1 の総括を 1 本描いて目視 (表示だけ、Opus 不要) |
| SYNTHESIS_REST_CLOSING_COUNT | shadow | 12-12 | × shadow の 18 窓のうち 9 窓に収束の行 (計 21 行) | 表示だけで害が小さい。**1 にしてよい見込み** (利用者に諮る) |
| VULN_EXTRA_BASIS | shadow | 12-12 | ○ overdue_flags_1210 D: 配布物の汚染 21 件のうち明らかなのは約 13 件 | **shadow 継続**。軸の `distribution_compromise` を直してから再測定 |

## 2. 集計 (38 本)

- **判定できる (材料あり)**: 14 本。1 へ: DEDUP_PAIR_PROBE (承認済み)・SYNTHESIS_REST_CLOSING_COUNT (見込み)。撤去へ: PAIR_JUDGE_V2・TRIAGE_BLOCKED_MATERIAL。
  shadow 継続: AXES_LOW_JP_BREACH・ARTICLE_SCOPE_GATE・VULN_EXTRA_BASIS。方針待ち: DEDUP_ROOT_DELIVERED・DEDUP_VICTIM_PRIMARY。s27 と同時: EVENT_DATE_SOURCE_RULE_ONLY・RECAP_EVENT_DATE_NULL。
  安価に判定: EVENTNEWS_ZH_TERMS・SOURCE_BASIS_COUNTED。条件付き継続: EVENTNEWS_ORG_IDENTITY。
- **材料なし**: 20 本。Opus 不要で安価に判定: JOB_RECOVERY_TIMEOUT_RETRY・PIPELINE_TIMEOUT_SLEEP_AWARE・PREFETCH_RESOLVE_PUBLISHED・TRANSLATE_RETAIN_LINES_V2・SYNTHESIS_OCCURRENCE_DISPLAY・SPOTLIGHT_TAIL_V2・
  EVENTNEWS_MERGE_CLOSURE_RECHECK・EVENTNEWS_MERGE_HUB_RESCUE_BLOCK (後 2 本は件数を数えるだけ)。Opus が必要: HOSTILE_PROMPT_FRAMING・SYNTHESIS_CLAUSE_CHUNK・EVENTNEWS_STALE_REGEN・
  SYNTHESIS_OVERALL_ASSESSMENT・CLAIM_DIRECTION_PROBE・JP_VICTIM_IMPORTANCE_FLOOR・DEDUP_CVE_SET・DEDUP_VICTIM_ORG_V2。方針待ち: GEO_RESCUE_DEFER・RSS_LOOP_PRIORITY・DEDUP_PUSH_ROOT_ONLY。
  利用者判断 (購読を足すか): ADVERSARY_TIER・ADVERSARY_IOC_GATE。
- **設計書 §3.2 の撤去候補に当たる**: 15 本 (PAIR_JUDGE_V2・DEDUP_PAIR_PROBE・dedup 系 5 本・MERGE_CLOSURE_RECHECK・HUB_RESCUE_BLOCK・ORG_IDENTITY・LEDGER_SEED_* 2 本ほか)。
  設計書にない追加の候補: TRIAGE_BLOCKED_MATERIAL・SYNTHESIS_HEADLINE_PATTERN。state=off の候補 (HUB_GATE・REAL_KIND・ALERT_DEDUP_EVENT・SLOT_CHAIN_GROUPING) も §3.2 にある。

## 3. 撤去の注意 (コードの参照、grep で確かめた)

- dedup 系 5 旗 (VICTIM_PRIMARY・VICTIM_ORG_V2・CVE_SET・ROOT_DELIVERED・PUSH_ROOT_ONLY) は `src/cti/dedup_strict.py`・`dedup_v2.py`・`identity_dedup.py` が互いに絡み、相互作用のテストもある。
  **まとめて退役する前提で、個別には消せない。**
- PAIR_JUDGE_V2 は `pair_judge_v2_shadow.py`・`maintenance.py`・`eventnews_merge_job.py`・`fill_rate_audit.py`・`judge_v2.py` ほかが参照 (テストなし)。
- TRIAGE_BLOCKED_MATERIAL は `triage_material.py`・`filters.py`・`subscription_analytics.py` と `test_triage_blocked_material.py`。
- ALERT_DEDUP_EVENT は消費者がない (CLAUDE.md §7 の記述)。撤去は「差 0 を確かめてから同じコミットで消す」(設計書 §3.2)。

## 4. 気づいた点

- docs/overdue_flags_1210.md の「判定そのものは行わない」とは別に、**PAIR_JUDGE_V2 (11-28 不合格)・DEDUP_ROOT_DELIVERED (12-09) は結果が記録されているのに registry の state・decide_by が更新されていない**。
- 11-28 に記録が溜まらなかった旗 (job_recovery_timeout_retry_shadow など) は `SHADOW_EVENT_ALLOWLIST` への追加が推奨されていた (shadow_flags_review_1128 §4-1)。JOB_RECOVERY_TIMEOUT_RETRY・PIPELINE_TIMEOUT_SLEEP_AWARE の判定の前に、登録済みかを確かめる。
