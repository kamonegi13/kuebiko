# shadow 旗の棚卸し 2026-11-28 (記録で今判定できるもの)

材料: `config/runtime_flags.yaml` (state shadow/judging 22 旗)・DB `shadow_events` (11-28 00:00 JST 以降の永続分)・
`run_logs` (パイプラインの子プロセスの出力、14 日分で率を出す)・`docs/replay_prereg/`・CLAUDE.md §7。
**注意**: `shadow_events` は 11-27 15:00 UTC から 18 時間分しか無い。さらに 11-28 08:37 JST のデプロイ直後 (この棚卸しの 12 分前) で、
11-28 の新しい旗 (GEO_RESCUE_*・RSS_LOOP_PRIORITY・SOURCE_BASIS_COUNTED) のイベントはまだ出ていない。
率は `run_logs` (子プロセスで走る段のイベントだけ。in-process のジョブ = 統合・翻訳・スケジューラのイベントは入らない) を併用した。

## 1. 表

| 旗 | イベント名 | shadow_events (18h) | run_logs 14 日 | 事前登録の線 | 今判定できるか | できる日 (率から) |
|---|---|---|---|---|---|---|
| ADVERSARY_TIER / ADVERSARY_IOC_GATE | adversary_tier_shadow / adversary_ioc_gate | 0 | 0 (180 日で 0) | なし | **測るものが無い**: 購読に敵対 host (mfa.gov.cn 等 12 host) が 0 件 = 発火できない | その host の購読を足した日から (足さないなら永久に 0) |
| AXES_RECOVERABILITY_FIX | axes_recoverability_inconsistent | 2 (id null) | 152 (13 日、約 14/日) | なし → 本日 `axes_recoverability_fix.md` で登録 | Opus が要る。**母集団は DB に id つきで既にある** (A 152・B 4) | 抽出と判定はいつでも可 |
| DEDUP_PAIR_PROBE | dedup_pair_probe | 6 | 9 (11-27 から) | 外す組の 85% 以上が別・外さない組の 85% 以上が同じ (Opus) | Opus が要る。件数は約 6/日 | 12-01 で約 18 件 (線の判定には少ない) → **12-04 (約 30 件) を推奨** |
| DEDUP_RULE_SHADOW | dedup_rule_shadow | 6 | 400 (9 日) | 40 組を裁定 (D3) | final 済み | — |
| DETECT_SCORE_RECORD | (表 detect_candidate_records、旗 0) | — | — | なし (記録のみ) | 旗が 0 で記録が無い。判定の材料が無い | 旗を 1 にした日から |
| EVENTNEWS_MERGE_CLOSURE_RECHECK | eventnews_merge_closure_recheck | 0 | n/a (in-process) | なし | 判定不能。統合は約 30 件/日 (救済つき約 13/日) で、4 件分のデータしか無い。30 日の当て直しでは 1 組 | 率が低く **12-04 までに 0 のままなら off** (下記 3-3) |
| EVENTNEWS_MERGE_HUB_RESCUE_BLOCK | eventnews_merge_hub_rescue_block | 0 | n/a | なし | 同上 (当て直し不可) | 同上 |
| EVENTNEWS_ORG_IDENTITY | (許可リスト外) | — | — | 適合率の再測定 | Opus が要る | 利用者判断待ち |
| GEO_RESCUE_DECISION_REUSE | geo_rescue_reuse_shadow | 0 (デプロイ直後) | — | 一致 9 割 (数だけの線) | 材料なし | 12-05 (7 日) |
| GEO_RESCUE_DEFER | geo_rescue_defer_shadow | 0 | — | 実測の秒数・枠 (線なし) | 材料なし | 12-05 |
| RSS_LOOP_PRIORITY | rss_loop_priority_shadow | 0 | — | PLAN.md step 9 の線 | 材料なし | 12-05 |
| GROK_SUMMARY_GROUNDING | grok_summary_ungrounded | 0 | 10 (6 日。33 日で 105) | 裏付けなし 34/40 以上 | **不合格済み (11-27: 4/40)** | 提案は 3-5 |
| INGEST_GEO_THEATRE_HINT | geo_theatre_hint | 0 | 73 (12 日、約 6/日) | なし | 線が無い。Opus が要る | 線を決めれば 7 日で約 40 件 |
| JOB_RECOVERY_TIMEOUT_RETRY | job_recovery_timeout_retry_shadow | — | 0 | なし | **許可リスト外 = 記録が残らない** | 許可リストへ追加した日から |
| PIPELINE_TIMEOUT_SLEEP_AWARE | pipeline_clock_jump / pipeline_timeout_with_clock_jump | — | 0 | なし | **許可リスト外 = 記録が残らない** | 同上 |
| JP_VICTIM_IMPORTANCE_FLOOR | jp_victim_importance_floor | 0 | 0 | v2 を 12-01〜10 の新標本で判定 | まだ (旗の記録なし) | 12-10 |
| LEDGER_CLAIM_LENGTH_GATE | ledger_claim_length_gate | 0 | 4 (11-21〜26) | 失わない 34/40 以上 | **不合格済み (18/40)** | 提案は 3-6 |
| PAIR_JUDGE_V2 | pair_judge_v2_shadow | 4 (60 組ずつ) | — | pair_judge_v2_apply.md | **11-28 に不合格 (旧だけ承認 0.389)** | — |
| PIR_FOCUS_CLAIM_GATE | daily_focus_claim_gate_shadow | 10 | 130 (10 日) | **線が未決** (P0-11-JUDGE が足す約束) | 線が無い。数は下の 3-4 | 線を決めれば即 |
| PREFETCH_RESOLVE_PUBLISHED | (旗 0、イベントなし) | — | — | 代用の公開日が残る件数を数える | イベントでは測れない (別の SQL が要る) | 即 (スクリプトを書けば) |
| SOURCE_BASIS_COUNTED | source_basis_counted_shadow | 0 (デプロイ直後) | — | 状況数・下がる向き | 材料なし | 12-12 (台帳の改訂は毎時で材料は早く溜まる。12-05 でも読める) |
| SYNTHESIS_CLAUSE_CHUNK | synthesis_clause_chunk_shadow / ..._foreign_items_dropped | 0 | 4 (日次 3・週次 1) | 盲検で読んでから 1 | 盲検が要る。外部 id の修正後の標本はまだ 0 | 次の日次 11-28 19:30 JST 頃・週次は 11-30 01:10 JST |
| TRANSLATE_INDIAN_UNITS_CHECK | translate_indian_units_check | — | 0 | なし | **許可リスト外 = 記録が残らない** | 許可リストへ追加した日から (lakh/crore の原文は稀) |
| TRANSLATE_RETAIN_LINES_V2 | translate_retain_lines_v2 | 2 (タグ行) | 0 | なし | 線が無い (率は約 2/日) | 線を決めれば 7 日で約 14 件 |
| TRIAGE_BLOCKED_MATERIAL | triage_material_blocked | 0 | 0 (8 日。パイプラインの run は毎時) | なし | **母集団が消えている** (下の 3-2) | 12-04 までに 0 → off |
| VICTIM_COUNTRY_FILL | victim_country_fill | 1 | 12 (7 日、約 1.7/日) | 59/62 | **不合格済み (33/62)** | 提案は 3-7 |

registry (`runtime_flags.yaml`) に**登録が無い旗**: EVENTNEWS_MERGE_CLOSURE_RECHECK・EVENTNEWS_MERGE_HUB_RESCUE_BLOCK・ADVERSARY_IOC_GATE・HOSTILE_PROMPT_FRAMING
(`_tri_flag` 等の間接の読み方で走査にかからない)。そのため decide_by も付かず期日の検知から漏れている。

## 2. 期日を過ぎた decide_by
**無い** (2026-11-28 時点)。最も早いのは DEDUP_PAIR_PROBE の 12-01、次に 12-04 (期日の記載が無い旗の暫定、計 17 旗)・12-05 (GEO_RESCUE_*・RSS_LOOP_PRIORITY)・12-12 (JP_VICTIM_IMPORTANCE_FLOOR・SOURCE_BASIS_COUNTED)。
GEO-LEARNED の 11-24 は 11-27 に判定済み。

## 3. 今の記録で判定した結果 (Opus なし・件数と率だけ)

### 3-1. 事象が記録されない旗 (構成の欠陥)
`SHADOW_EVENT_ALLOWLIST` (`src/ops/shadow_event_sink.py`) に次のイベントが無く、shadow を続けても判定の材料が溜まらない。
`translate_indian_units_check` (TRANSLATE_INDIAN_UNITS_CHECK)・`pipeline_clock_jump` と `pipeline_timeout_with_clock_jump` (PIPELINE_TIMEOUT_SLEEP_AWARE)・
`job_recovery_timeout_retry_shadow` (JOB_RECOVERY_TIMEOUT_RETRY)。いずれも 12-04 の期日までにログでも 0 件 (container のログはデプロイで消え、run_logs は in-process を持たない)。
**推奨**: 許可リストへ 4 イベントを足す (許可リストの追加は挙動を変えない)。足すまで 12-04 の判定は「判定不能」。

### 3-2. TRIAGE_BLOCKED_MATERIAL — 母集団が消えている
旗は 11-20 から shadow (子プロセスの triage で毎時走る)。`run_logs` の `triage_material_blocked` は 8 日で 0 件。
経路は生きている (`filters.py` が毎回 `material_for_triage` を通る)。発端の「確認画面の文を材料に落選」は
`triage_rejections` で 11-13 以降、理由に画面・ボット検証の語がある行が 2 行だけ (うち 1 行は転載の定型文で別の型) で、約 5 件/日の「ロボット」等の語は誤検索。
**事前登録の線 (本日固定)**: 12-04 までに `triage_material_blocked` が 0 のまま → state を off にし、コード (旗・`triage_material.py`) を撤去候補にする。
1 件でも出たら 12-04 に題だけの triage の再判定 (Opus) に進む。

### 3-3. CLOSURE_RECHECK / HUB_RESCUE_BLOCK — 発火が稀
経路は生きている (`eventnews_merge_job._log_closure_gates`、統合は約 30 件/日・救済つき約 13/日)。shadow では closure の veto を表に書かない
(`vetoed.extend(v for v in closure_vetoes if v.enforced)`) のでログだけが手がかり。18 時間の統合 4 件で 0。11-27 の当て直しは 30 日で closure 1 組・rescue 不可。
**事前登録の線 (本日固定)**: 12-04 (7 日・約 200 統合) までのイベントが closure・hub の合計 5 組未満 → off (期待の効果が週に 1 件以下で、
旗・コード・テストの維持費が見合わない)。5 組以上なら出た組を全件 Opus で裁定 (本当に別 ≥ 80%)。

### 3-4. PIR_FOCUS_CLAIM_GATE — 記述だけ (線は未決)
10 日 130 セクション・1,540 文のうち、閾値 0.731 未満の文は 13 (**0.8%**)、1 文以上落ちるセクションは 11 (**8.5%**)。on でも落ちる文は 1 日あたり約 1.3 文。
本当に裏付けが無いかは文を読まないと分からず (Opus)、線も決まっていない。**推奨の線**: 落ちる 13 文のうち本当に裏付けが無いもの ≥ 70% なら 1 (影響が小さいので判定を急がない)。

### 3-5. GROK_SUMMARY_GROUNDING — 修正案か撤去か
直近の発火 10 件の理由は数字の年 (2022・2024 が 7 件)・製品名 (Microsoft **365**)・版 (**3.0**)・日付の表記違い (**11/18**・**12/2** が本文では「11月18日」等)。
11-27 の判定 (4/40) の型 (版番号・換算・参照先) と一致する。直すなら決定論の関門で:
(a) 年 (1990〜2035) は本文・参照先に同じ年の語が無くても、CVE-YYYY・日付表記の一部なら裏付けとみなす、(b) `M/D`・`M月D日`・`D Month` を正規化して比べる、
(c) 製品名の数字 (365・3.0 等の `名 + 版`) は題・本文の語と一致すれば除く、(d) 参照先 (`linked_context`) を照合範囲に入れる (11-24 の記録は入れないと 62% 誤発火)。
**ただし価値が小さい**: 本当の誤りは 40 件中 4 (10%)、発火は Grok の約 15%。直しても真の発火は約 1.5% の投稿で、on にすると発火の 15% の要約を機械変換版に落とす。
**推奨**: 12-04 に **off へ (撤去)**。直すなら (a)〜(d) の後、新しい標本 (14 日以降の発火 40 件) で「裏付けなし ≥ 85%」を再測定し、届かなければ off。

### 3-6. LEDGER_CLAIM_LENGTH_GATE — 撤去が妥当
関門は改訂を捨てて前回を保つ → 前回を保っても失わないのは 18/40 (= 55% で新事実を失う)。間にある直しの案 (1 文だけ残す・切る) は新事実を失う点で同じ。
発火は 11-21〜26 で 4 件 (週 4 件前後) と少なく、目的 (SIR 節 6,000 字の超過) は **すでに SYNTHESIS_LENGTH_GATE=1 (本番 on) と SLOT_CLAIM_DISPLAY_FIRST_SENTENCE (on) が解決**している。
**推奨**: 12-04 に **off へ (撤去)**。claim を改訂側で短く書かせたいなら、prompt 側 (400 字以内で新事実を優先) の別案を新しい旗で。

### 3-7. VICTIM_COUNTRY_FILL — 修正案
11-27 の不合格の原因は 2 組織 (Binance→US 22 行・1Password→US 7 行) に集中。約 1.7 件/日で、直す価値はある。
案: org_history は「国つきの記録の比率 ≥ 80% (国なしを含む全記録に対して)」かつ「国どうしの食い違いが 0」を足す。jp_legal_form・jp_notice_title (11/11) は
先に別旗で on にできる。いずれも **新しい標本で Opus** (今の標本の 62 件は調整に使えない)。

### 3-8. AXES_RECOVERABILITY_FIX
設計は `axes_recoverability_fix.md`。**追加の発見**: `recoverability` 列に本番の消費者が無い (write-only、CLAUDE.md §7 の規約違反)。
shadow を読む前に消費者の有無を決める (無ければ旗ごと撤去が簡単)。

### 3-9. SYNTHESIS_CLAUSE_CHUNK
shadow は日次 (判定 16 件 > 15 で 2 束) 3 回と週次 1 回。週次 (11-23) の `unknown_ids` は 92 件中 59 (別の束の id を含む問題、本日の fix で解消)。日次は 0〜1。
次の標本: **日次 = 11-28 19:30 JST ごろ** (判定が 16 件以上なら)・**週次 = 11-30 (月) 01:10 JST** (`weekly-status-synthesis`)。後者が外部 id の修正後の最初の週次。
推奨: 週次の標本 1 回 + 日次の標本 3 回 (12-01 まで) を盲検で読み、線は `docs/synthesis_length_gate.md` に従う。

## 4. 推奨 (.env・compose・registry は触っていない)
1. `SHADOW_EVENT_ALLOWLIST` に 4 イベントを足す (3-1)。registry に CLOSURE_RECHECK・HUB_RESCUE_BLOCK・ADVERSARY_IOC_GATE・HOSTILE_PROMPT_FRAMING を登録して decide_by を付ける。
2. 12-04: TRIAGE_BLOCKED_MATERIAL (0 件なら off)・GROK_SUMMARY_GROUNDING (off)・LEDGER_CLAIM_LENGTH_GATE (off)・CLOSURE_RECHECK/HUB_RESCUE_BLOCK (5 組未満なら off)。
3. ADVERSARY_TIER/IOC_GATE: 敵対 host の購読を足すまで測れない。購読を足さないなら decide_by を「購読したとき」に変えて shadow のまま放置する (state の期日 12-04 を空振りさせない)。
4. DEDUP_PAIR_PROBE の判定は 12-01 でなく 12-04 に (件数が約 6/日で 12-01 は約 18 件、85% の線に対して区間が広すぎる)。
5. AXES は `axes_recoverability_fix.md` の通り DB の母集団から抽出して Opus へ (待たなくてよい)。先に消費者の有無を決める。
6. PIR_FOCUS_CLAIM_GATE・INGEST_GEO_THEATRE_HINT・TRANSLATE_RETAIN_LINES_V2 は「線が無い」ため期日が来ても判定できない。線を決めてから (3-4 の提案を叩き台に)。

## 5. 実施 (11-28、ブランチ chore/shadow-cleanup-1128)
- 撤去: GROK_SUMMARY_GROUNDING (3-5)・LEDGER_CLAIM_LENGTH_GATE (3-6)・TRANSLATE_INDIAN_UNITS_CHECK (3-1 の許可リスト追加の代わりに撤去。線も適用の形も無く、
  DB の body / body_ja から後で再現できる)・ALERT_DEDUP_SHADOW (11-06 から停止・消費者なし)・DEDUP_RULE_SHADOW の I-2 / I-3。
- 停止 (compose の既定 0、コードは残す): TRIAGE_SHADOW_PER_RUN・SEVERITY_C_SHADOW・GEO_RESCUE_SHADOW_PER_RUN (判定の段のみ)・AXES_RECOVERABILITY_FIX。
- 許可リストに 3 イベント (3-1 の残り)、registry に未登録 4 旗を登録 (decide_by 12-04、3-3 の線を decision に)。
- TRIAGE_BLOCKED_MATERIAL・CLOSURE_RECHECK・HUB_RESCUE_BLOCK は本書で固定した 12-04 の線のとおり待つ (shadow は LLM を使わない)。
- 詳細と GPU 時間の見積りは CLAUDE.md §7 の (11-28) shadow の整理の行。

---

> 結果 (2026-12-28 棚卸し): FL-08 で全期日超過旗を処置済 (`GEO_RESCUE_DEFER` 削除、`EVENTNEWS_MERGE_CLOSURE_RECHECK`→2027-01-15、`HOSTILE_PROMPT_FRAMING`/`JP_VICTIM_IMPORTANCE_FLOOR`→2027-01-31)。
