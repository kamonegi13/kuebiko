# 期日超過の旗の台帳 (2026-12-18)

> 状態 (2026-12-28 棚卸し): many retired/unified 12-25 (07f1ae72, d656aea8, 2038aee7, 25304d45); 16 named flags gone from registry（12-27 再計算）, 15 shadow + 2 judging remain, several past date

`config/runtime_flags.yaml` で state が shadow / judging、`decide_by` を過ぎた 34 個。
「採用 (1 にして分岐を削除) / 撤去 (コードごと削除) / 延長 (理由と新しい期日) / 判定待ち (Opus が要る)」のどれにするかの**提案**。
件数は `shadow_events` (12-18 時点、旗の永続化は 11-27〜) から。**旗の値・registry・コードはまだ変えていない**。

## A. 撤去を提案 (利用者の決定が書かれている、または母集団が消えた)

| 旗 | 根拠 | 撤去の影響 |
|---|---|---|
| ADVERSARY_TIER / ADVERSARY_IOC_GATE | 対象 (adversary_official の購読) が 0 件で 180 日発火しえない。registry の決定文が「購読を足さないなら撤去 (利用者判断)」 | 敵対国の政府・軍の公式発信を足す予定が無ければ撤去。足すなら期日を購読の日 + 14 日にする |
| TRIAGE_BLOCKED_MATERIAL | 線「11-13 以降 0 件なら撤去候補」。実際は 12-03〜12-11 に **3 件**だけ (日 0.3 件) → 線の「0 件」には届かないが、母集団がほぼ消えている | 撤去してよい (3 件の確認画面は題だけの判定に倒れて害が小さい)。要判断 |
| EVENTNEWS_MERGE_CLOSURE_RECHECK / EVENTNEWS_MERGE_HUB_RESCUE_BLOCK | 線「closure・hub の合計 5 組未満なら off」。実際は closure 15 件・hub rescue block **107 件** → **5 組以上なので線の下半分 (全件を Opus で裁定し、本当に別 ≥ 80% なら採用)** | 撤去ではなく、判定待ち (Opus、B) |

## B. 判定待ち (Opus の裁定が要る = 来週)

事前登録の線に従って裁定してから 1 か撤去かを決める。記録は十分ある。

| 旗 | 記録 | 裁定 |
|---|---|---|
| EVENTNEWS_MERGE_CLOSURE_RECHECK・HUB_RESCUE_BLOCK | closure 15・hub 107 | 全件を Opus で裁定 (本当に別 ≥ 80%) |
| DEDUP_ROOT_DELIVERED・DEDUP_VICTIM_PRIMARY | dedup_strict_shadow 5,543 | docs/replay_prereg/delivery_audit_fixes_1128.md §A |
| DEDUP_CVE_SET | 22 | KEV 告知型の同一性 9 割以上で採用 |
| DEDUP_VICTIM_ORG_V2 | 51 | 外れる組を週 10 組抜いて、別事案が 1 割未満で採用 |
| DEDUP_PUSH_ROOT_ONLY | 147 | 週 10 組の裁定 |
| EVENTNEWS_STALE_REGEN | 415 | 作り直した版を盲検で比べる |
| SYNTHESIS_OVERALL_ASSESSMENT | 43 窓 | 12 窓以上を現行のパターン版と盲検比較 (事前登録済み) |
| SYNTHESIS_CLAUSE_CHUNK | (ファイル記録) | shadow の束の節を盲検で読む |
| ARTICLE_SCOPE_GATE・CLAIM_DIRECTION_PROBE | semantic_gate_shadow 8,122 | 12-03 以降の Opus の正解で適合・回収を比べる |
| LEDGER_SEED_CLUSTER_FILTER・LEDGER_SEED_PROBE | 261・309 | 12-03 以降の記録から Opus で確かめる |
| JP_VICTIM_IMPORTANCE_FLOOR | 74 | v2 を 12-01〜10 の新標本で判定 |
| VULN_EXTRA_BASIS | 68 | changed=true の記事を読んで決める |
| HOSTILE_PROMPT_FRAMING | 685 | 要約の比較の盲検で決める (線は利用者判断) |
| SPOTLIGHT_TAIL_V2 | 313 | 埋め草が減るかを読む |

## C. 採用を提案 (本番の挙動が既に on で、確認済みのもの)

| 旗 | 根拠 |
|---|---|
| EVENTNEWS_ZH_TERMS (judging) | 本番 1。語形が日本語に現れない対応表で、誤置換の報告は無い。12-18 時点で問題の記録なし → 採用して分岐を削除 |

## D. 延長を提案 (他の判断と同時に決めるもの)

| 旗 | 理由 | 新しい期日 |
|---|---|---|
| EVENTNEWS_ORG_IDENTITY | **止めると本番が変わる** (統合の焦点の関門と detect の合流の関門が shadow の判定を読む)。結合を増やす変更は 10-22 に利用者判断で保留中 | s27 の切替後 |
| JOB_RECOVERY_TIMEOUT_RETRY・PIPELINE_TIMEOUT_SLEEP_AWARE | 条件の記載なし。`pipeline_clock_jump` は 12-14〜17 に 4 件で、時計の飛び (スリープ復帰) の観測として動いている | 条件を書いて 2027-01-15 |
| TRANSLATE_RETAIN_LINES_V2 | 条件の記載なし。記録 248 件。翻訳の「写しの正しい行」の免除。n20 の翻訳の評価と同時に | 2027-01-15 |
| EVENT_DATE_SOURCE_RULE_ONLY・RECAP_EVENT_DATE_NULL | s27 の教師と同時に決める (登録簿に明記) | s27 の切替日 |
| AXES_LOW_JP_BREACH | §E の GPU の再現が未実施 (評価のロック待ち) | GPU の窓の後 |
| GEO_RESCUE_DEFER・RSS_LOOP_PRIORITY | shadow の 766 件。適用は未実装で、本文保持の設計 (利用者判断 6) の後 | 設計の決定後 |
| SOURCE_BASIS_COUNTED | shadow 2,077 件。確度の上限が下がる向き (519 状況中 14 件)。判定の期日の再設定 | 12-26 |
| SYNTHESIS_HEADLINE_PATTERN・SYNTHESIS_OCCURRENCE_DISPLAY | SYNTHESIS_OVERALL_ASSESSMENT の判定の後に決める (見出しが総括に置き換わる) | OVERALL の判定の後 |

## E. 運用の決まり (再発防止)

- 判定の期日を過ぎた旗は「採用 / 撤去 / 延長 (理由・新しい期日)」のどれかに**必ず**する。保留のまま残さない。
- 「記録を読んで判定 (条件の記載なし)」の旗は、条件 (件数の線・裁定の割合) を決めて書いてから延長する。
- 新しい shadow の旗は、足すときに `decision` に採用の線と撤去の線を書く。

## F. 次の作業

1. A の判断 (利用者): ADVERSARY_* の撤去、TRIAGE_BLOCKED_MATERIAL の撤去。
2. C の EVENTNEWS_ZH_TERMS を採用 (コード・registry・compose の整理)。
3. D の条件・期日を registry に書く (コードの変更なし)。
4. B は来週の Opus で裁定。
5. off の撤去候補 17 個 (feature_consolidation_1218.md B-2) は、旗ごとに呼び手・テスト・スクリプトが絡む。1 旗ずつ別コミットで削除する (一括にしない)。
