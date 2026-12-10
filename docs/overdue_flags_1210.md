# 期日超過の旗の棚卸し (2026-12-10)

`config/runtime_flags.yaml` の decide_by を過ぎた旗 25 本を、本番の値・影の記録の件数 (`shadow_events`、直近 14 日)・次の作業で分類する。
本番の値は `docker exec kuebiko env` で確認し、registry の `prod_expected` と食い違うのは `LEDGER_SEED_E2` だけ (12-10 に本番で 1、registry を更新済み)。
**判定そのものはここでは行わない** (旗の判定は、事前登録の線で、別標本の正解づくりの後)。

## A. 影の記録があり、判定の標本を抜けばすぐ判定できる (記録の件数が十分)

| 旗 | 本番 | 記録 (14 日) | 次の作業 |
|---|---|---|---|
| DEDUP_PAIR_PROBE | shadow | dedup_pair_probe 452 | 外すと判定した抑止を Opus で確かめる (配信の定義が確定してから) |
| PAIR_JUDGE_V2 | shadow | pair_judge_v2_shadow 248 | 新だけが承認した組を Opus で確かめる (適合 0.99・回収 0.48 の再現) |
| DEDUP_ROOT_DELIVERED / DEDUP_VICTIM_PRIMARY | shadow | dedup_strict_shadow 2,899 | 12-09 に判定済み (旗は変えない)。方針判断 (保存のみの根) の後に再判定 |
| EVENTNEWS_STALE_REGEN | shadow | eventnews_stale_regen_shadow 241 | 作り直しの効果 (版の遅れ 19% が縮むか) を測る |
| GEO_RESCUE_DECISION_REUSE | shadow | geo_rescue_reuse_shadow 59 | 一致率 9 割の線で判定 (LLM 不要) |
| GEO_RESCUE_DEFER / RSS_LOOP_PRIORITY | shadow | 438 / 439 | 見積りの実測 (救済 63 秒・5.3 件/run) との比較。実装は方針待ち |
| HOSTILE_PROMPT_FRAMING | shadow | hostile_prompt_framing 404 | 枠の有無で要約が変わるかの比較 |
| TRANSLATE_RETAIN_LINES_V2 | shadow | translate_retain_lines_v2 152 | 12-10 の保持行の規則の修正とあわせて再判定 |

## B. 記録が少ない・無い (記録を足すか、旗を撤去するか)

| 旗 | 本番 | 記録 (14 日) | 次の作業 |
|---|---|---|---|
| DEDUP_VICTIM_ORG_V2 | shadow | 23 | 標本が少ない。1 日 1.6 件。判定の標本を溜めるか、裁定を全件に |
| DEDUP_CVE_SET | shadow | 10 | 同上 |
| EVENTNEWS_MERGE_HUB_RESCUE_BLOCK | shadow | 11 | 同上 |
| TRIAGE_BLOCKED_MATERIAL | shadow | 2 | 当たりが極端に少ない。撤去の候補 |
| EVENTNEWS_MERGE_CLOSURE_RECHECK / EVENTNEWS_ORG_IDENTITY / ADVERSARY_TIER / ADVERSARY_IOC_GATE / SYNTHESIS_CLAUSE_CHUNK / AXES_LOW_JP_BREACH / TITLE_ZH_RETRY | shadow | 許可リストに無い or 0 | 影の記録が永続化されていない可能性。ログ (docker logs) を探すか、`SHADOW_EVENT_ALLOWLIST` に足す |
| JOB_RECOVERY_TIMEOUT_RETRY / PIPELINE_TIMEOUT_SLEEP_AWARE | shadow | 運用の旗 | 実際の timeout 事象の発生数で判断 |

## C. 本番で on のまま判定が残るもの

| 旗 | 本番 | 次の作業 |
|---|---|---|
| EVENTNEWS_ZH_TERMS | 1 | 置換の誤りを確かめる (語の対応表が小さいので当て直しは安い) |
| PREFETCH_RESOLVE_PUBLISHED | 0 | 判定の材料が無いなら state を off に倒して整理 |

## 結論
- 25 本のうち、**判定に進める旗は A の 8 グループ**。B の 7 は、記録を足すか撤去する判断が先。
- 期日の管理自体を直す: 日次ハートビートが期日超過を知らせているが、毎日 ⚠️ で効いていない (12-09 監査 C)。**旗ごとに「誰が・何を材料に・いつ判定するか」を 1 行で持つ**運用に変える。
