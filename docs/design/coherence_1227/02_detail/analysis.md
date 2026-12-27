# 詳細設計: 分析の連鎖の整合 (AN)

> [全体の整合の立て直し](../README.md) の詳細設計 — 分析の層どうしの整合。概要は [01_overview.md](../01_overview.md)、進める順は [03_procedure.md](../03_procedure.md)、全項目の一覧は [index.md](index.md)、共有する名前と新しい旗・表・スクリプト・所見のキーは [appendix.md](appendix.md)。
> 状態: 設計の提案。基準は main `e04164b4`、確認日は 2026-12-27。行番号は目安で、関数名で探す。

## 要約
1. 対象は AN-01〜AN-21 の 21 件と、仕組み M9 の (a) 同一事象・(b) 重要度・(d) 語彙の集合。
2. M9(a) は「事象ニュースのアイテムが同一事象の記録」とし、古い判定は参照するか、役割を限って残す。
3. M9(b) は重要度を「上げるだけ」で統一する。下げる変更は入れない。
4. 2 巡目の調査の訂正が 4 件ある。AN-01: victim_org 層は 12-25 の変更で主たる被害組織どうしの一致に限られた。最初の変更は content_dedup 層にする。
5. AN-06: 配信時の値は `decision.signals_snapshot` に既にある。AN-10: 台帳の割当プールは取込時刻のままにする。
6. AN-19: `malware_type` は記事・事象の詳細の entity 一覧が読む。書き込み専用ではないので変更しない。
7. 新しい表は作らない (影の記録は `shadow_events`)。列は `articles` に 5 本、`event_items` に 1 本。
8. 本番に入れる順は「記録 → 読んで確かめる → 有効化」。配信と公開に効くものは旗の既定を off か shadow にする。
9. 利用者の判断は [04_decisions.md](../04_decisions.md) §1 で推奨どおりに決定済み: AN-05 (level 1 を high に上げ、公開面にも出す)、AN-01 (記録を読んで解除を有効にする)、AN-07 (critical_infra を含める)、AN-08 (言い換え)、AN-21 (過去の証拠に戻せる印を付ける)、AN-20 (線を満たしたら有効にする)。DB への書き込みと旗の変更の承認は、そのつど別に取る。
9a. 12-27 の全件確認で結論が変わった: AN-02 と AN-03 は規則を変えない。AN-21 (台帳の自動割当が関門を通らない) を追加した。これを最初に直す。
10. 旗はすべて M1 の `flag()` で読み、`config/runtime_flags.yaml` に登録する。監視は M3 の finding で出す。
11. 旗の登録の欄 (M1)。詳細は次の表。shadow の旗のイベント名は `src/ops/shadow_event_sink.py` の許可リストに同じコミットで足す (`dedup_victim_conflict`、`followup_event_candidate`、`synthesis_pool_capped`、`content_gate_hit`、`merge_veto_name_lift`、`ledger_refresh_gate_would_drop`)。`IMPORTANCE_TIER_CONSUMERS` (既定 '') と `SYNTHESIS_POOL_PER_EVENT` (既定 '0') は state off。`SUMMARY_IDENTIFIER_CHECK` は登録済みで値だけ変える。

| 旗 | code_default / prod_expected | values | state | decide_by | evidence_source | judge_cmd |
|---|---|---|---|---|---|---|
| `DEDUP_VICTIM_CONFLICT` | shadow | off\|shadow\|1 | shadow | 2027-01-15 | `shadow_event:dedup_victim_conflict` | `manual: 本書 AN-01` |
| `EVENTNEWS_VETO_JUDGED_NAMES` | shadow | off\|shadow\|1 | shadow | 2027-01-31 | `shadow_event:merge_veto_name_lift` | `manual: 本書 AN-20` |
| `LEDGER_REFRESH_GATE` | shadow | off\|shadow\|1 | shadow | 2027-01-15 | `shadow_event:ledger_refresh_gate_would_drop` | `manual: 本書 AN-21` |
| `FOLLOWUP_EVENT` | shadow | off\|shadow\|1 | shadow | 2027-01-31 | `shadow_event:followup_event_candidate` | `manual: 本書 AN-04` |
| `RECAP_IDENTIFIER_CHECK` `FOCUS_NUMBER_CHECK` `FOCUS_REPETITION_CHECK` `SPOTLIGHT_NUMBER_CHECK` `LEDGER_IDENTIFIER_CHECK` `SYNTHESIS_IDENTIFIER_CHECK` (AN-13) | shadow | 0\|shadow\|1 | shadow | 2027-01-31 | `shadow_event:content_gate_hit` | `uv run python scripts/read_content_gate_hits.py --check <name>` |

## M9 の仕様

### 目的
1 つの判断を 1 か所で決める。
(a) 2 つの記事が同じ出来事か。(b) 記事や事象がどれくらい重要か。(d) 重要インフラ分野と注視国の集合。

### 構成
| 部品 | 場所 | 役割 |
|---|---|---|
| 事象の根の解決 | `repo_merge_decisions.py:326 event_roots_by_article` (既存の呼び口。data の M9 が実体を `src/storage/event_roots.py::article_roots` に移し、この method は残る) | 記事 → 事象の根の id。新しい helper は作らない |
| 同一事象の関数群 | `src/eventnews/same_event.py` (新規) | 被害の食い違い・事象単位の件数・事象あたりの件数制限 |
| 監視 | `src/ui/services/sameness_monitor.py` (新規) | 週次の不一致の集計 → M3 finding |
| 重要度 | `src/cti/importance_tier.py` (新規) | 実効の重要度の 1 つの関数 |
| 語彙の集合 | `src/cti/vocab_sets.py` (新規) | CI 分野と注視国 |

### インターフェース
```python
# src/eventnews/same_event.py
def victims_conflict(new: Sequence[str], prior: Sequence[str]) -> bool:
    """両方に被害組織があり、org_keys が 1 つも重ならないとき True。
    片方の鍵が他方の鍵の部分文字列 (短い側が 4 文字以上) なら重なりとみなす。"""
def count_events(article_ids: Sequence[str], roots: Mapping[str, str]) -> int:
    """len({roots.get(a, a) for a in article_ids})"""
def cap_per_event(rows: Sequence[T], roots: Mapping[str, str], *, per_event: int,
                  article_id: Callable[[T], str], source: Callable[[T], str]) -> list[T]:
    """順序を保ち、1 事象から per_event 件まで残す。同じ事象の中では未出の source を先に採る。"""

# src/cti/importance_tier.py
Tier = Literal["high", "medium", "low"]
def effective_tier(triage: str, severity: str | None, relevant: bool) -> str:
    """triage と V2 の下限の大きい方。下げない。triage が '' で V2 も無ければ ''。"""
```
重要度の対応表 (level は `importance_v2.importance_level()`):
| level | 深刻さ・関連 | V2 の下限 | 画面の語 (`facets.tsx` の `LEVEL_LABELS`、変えない) |
|---|---|---|---|
| 1 | S3・あり | high | 重大◎ |
| 2 | S3・なし | medium | 重大 |
| 3 | S2・あり | medium | 注意◎ |
| 4 | S2・なし | low (上げない) | 注意 |
| 5 | S1・あり | low | 参考◎ |
| 6 | S1・なし | low | 参考 |
| なし | 深刻さなし | なし (triage のまま) | バッジを出さない |

深刻さは triage が high/medium の記事にだけ付く (30 日の確認: low の S2/S3 は 0 件)。そのため実際に変わるのは「level 1 の medium が high になる」だけ (30 日で記事 387〜394 件、約 13 件/日)。

### 監視 (M9a の手順 i)
`run_sameness_monitor(repo, now) -> list[Finding] | None` (jobs M3 の `Monitor.check` の形。`Monitor(name="sameness", …)` を `MONITORS` に登録する)。`run_weekly_fill_rate_audit` (`fill_rate_audit.py:855`) の後段で呼ぶ。key は jobs の予約表に載せた。
SQL は `SET statement_timeout='20s';` を流した接続で実行する。失敗したら `check` は None を返す。
共通の CTE:
```sql
WITH lm AS (SELECT DISTINCT ON (m.article_id) m.article_id, i.id AS item_id
  FROM event_item_members m JOIN event_items i ON i.id = m.item_id
  WHERE coalesce(i.merged_into,'') = '' ORDER BY m.article_id, m.joined_at DESC)
```
| key | 条件 (直近 7 日) | SQL の本体 | 重大度 |
|---|---|---|---|
| `sameness.split_suppression` | 抑止した記事と根が別アイテムの割合が 15% 超かつ 10 件以上 | `SELECT split_part(a.failure_reason,':',1), count(*) FILTER (WHERE x.item_id<>y.item_id), count(*) FROM articles a JOIN lm x ON x.article_id=a.article_id JOIN lm y ON y.article_id=a.duplicate_of WHERE a.created_at>now()-interval '7 days' GROUP BY 1` | warn |
| `sameness.double_push` | 同じアイテム・同じ ch に 48 時間内の配信が 2 通以上 | `SELECT posted_channel, count(*) FROM (SELECT l.item_id, a.posted_channel, count(DISTINCT a.discord_message_id) n, max(a.created_at)-min(a.created_at) span FROM articles a JOIN lm l USING(article_id) WHERE a.discord_message_id<>'' AND a.created_at>now()-interval '7 days' GROUP BY 1,2) t WHERE n>=2 AND span<=interval '48 hours' GROUP BY 1` | info |
| `sameness.multi_situation` | 2 本以上の active な情勢に入るアイテムの割合が 15% 超 | `SELECT count(*) FILTER (WHERE n>1), count(*) FROM (SELECT l.item_id, count(DISTINCT e.situation_id) n FROM situation_evidence e JOIN situations s USING(situation_id) JOIN lm l USING(article_id) WHERE s.kind='event' AND s.status='active' GROUP BY 1) t` | info |
| `sameness.ml_llm_disagree` | ML 参加のうち LLM が別とする割合が 40% 超 | `SELECT count(*) FILTER (WHERE llm_same=0), count(*) FROM event_pair_shadow WHERE ml_joined=1 AND observed_at::timestamptz>now()-interval '7 days'` | info |

### 既存からの移行の順
1. `vocab_sets.py` と置換 (AN-16、AN-07)。
2. 監視 (M9a 手順 i)。
3. `importance_tier` と列 (AN-05 の 1)。
4. content_dedup の解除を shadow (AN-01)。
5. 配信時の値の保存 (AN-06)。
6. 件数を事象単位に (AN-09 の 1)。
7. 利用側の切替 (AN-05、AN-04、AN-09 の 2)。

### テスト
- `tests/unit/test_same_event.py::test_conflict_requires_both_sides`
- `tests/unit/test_same_event.py::test_containment_is_not_conflict`
- `tests/unit/test_same_event.py::test_cap_per_event_keeps_distinct_sources`
- `tests/unit/test_importance_tier.py::test_never_lowers_triage` (triage 3 値 × level 7 通り)
- `tests/unit/test_sameness_monitor.py::test_finding_emitted_over_threshold`

### 戻し方
旗を off に戻す。列と監視は残しても挙動に影響しない。

### この仕組みで構造的に解決する項目
AN-01、02、03 (監視)、04、05、06、07、09、11 (参照)、16、17。

### M9(c) への要求 (helper の実装は data ledger)
| 面の種類 | 時刻の錨 | 重複の扱い | analysis_only | 該当 |
|---|---|---|---|---|
| 新着の収穫 | 取込時刻 | 残す | 残す | 台帳の割当・standing の収穫 |
| 集計・傾向 | 事象時刻 | 事象ごとに 1 | 除く | `repo_synthesis`、`trend_aggregator`、地図の推移 |
| 分析の入力 | 取込時刻で新着 | 事象ごとに上限 3 | 残す | 総括・ACH の pool、SIR 照合、Spotlight |
| 配信する一覧 | 取込時刻 | 除く | 除く | ブリーフ、高脅威、PIR Daily Focus |

---

## AN-01 投稿直前の重複判定と群化が食い違う
- 重大度・規模: HIGH・M　依存: M9, M1
- 現状 (12-27 再確認):
  - 抑止 957 行 (30 日) を被害組織で分類した。両方に被害組織があり重ならないのは content_dedup 47 件で、45 件が別アイテム。victim_org 層は 17 件 (14 件が別)、すべて 12-25 より前。cve 層は 0 件。
  - 12-25 以降は `DedupStrictOptions.victim_primary=True` (`src/cti/dedup_strict.py:45`) が常時有効で、victim_org 層は主たる被害組織が一致する場合だけ抑止する。食い違いは構造上起きない。
  - 2 巡目の調査の「22%」は大半が変更前の行である。status は PARTIAL に訂正する。
- 原因: `check_content_duplicate` (`src/cti/identity_dedup.py:227`) は見出し署名の Jaccard と勧告 ID だけを見て、被害組織を見ない。定型のリーク掲載は別の被害者でも一致する。
- 変更:
  1. `src/eventnews/same_event.py` — `victims_conflict` を追加する (上の仕様)。鍵は `src/cti/dedup_v2.py:25 org_keys`。
  2. `src/cti/identity_dedup.py` — `check_content_duplicate` の `content_dup is None` 判定の直後に次を入れる。
     - `mode = flag("DEDUP_VICTIM_CONFLICT", "shadow")`。値は `off|shadow|1`。
     - `new = msg.metadata.get("victim_orgs") or []`。
     - `prior = dedup_repo.entities_for_articles([content_dup.article_id], entity_type="victim_org").get(content_dup.article_id, [])`。
     - `mode != "off"` かつ `victims_conflict(new, prior)` なら、`dedup_repo.record_shadow_events` に event `dedup_victim_conflict`、payload `{article_id, prior_article_id, layer:"content", applied: bool}` を書く。組織名は書かない。
     - `mode == "1"` のときは `return None` (後段の victim_org 層はそのまま走る)。
     - 参照と記録の例外は警告して、抑止のまま続ける。
  3. `config/runtime_flags.yaml` — `DEDUP_VICTIM_CONFLICT` (code_default shadow, prod_expected shadow, values off|shadow|1, state shadow, decide_by 2027-01-15, evidence_source `shadow_event:dedup_victim_conflict`, judge_cmd `manual: 本書 AN-01 完了の条件`, doc 本節)。
  4. 他の層 (dedup_key、cve、victim_org、埋込 0.92、cluster) は変えない。
- 参照先の表 (T1 の判定ごと):

| 判定 | 扱い | 参照するもの | 不一致のとき | 記録 | 有効化の条件 |
|---|---|---|---|---|---|
| URL/hash | そのまま | なし | - | - | - |
| 埋込 0.92 / cluster (`filters.py`) | そのまま (要約前で entity が無い) | なし | - | `dedup_semantic_skips` | 監視のみ |
| content_dedup | 被害の食い違いで解除 | 根の記事の `victim_org` | 解除して配信 | `dedup_victim_conflict` | 下の測定 |
| identity の dedup_key / cve | そのまま (「同じ脆弱性」の判定) | - | - | - | - |
| identity の victim_org | そのまま (12-25 で解決) | - | - | - | - |
| pair probe | そのまま (AN-02: 群化へは反映しない) | - | - | - | - |
| 続報の印 | 事象を参照 (AN-04) | 近い配信済み記事のアイテム | 印を付ける。抑止しない | `followup_event_candidate` | AN-04 |
| 台帳の割当 | そのまま。件数だけ事象単位 (AN-09) | `event_roots_by_article` | - | - | AN-09 |
| 総括の pool | 事象あたり 3 件 (AN-09) | 同上 | - | `synthesis_pool_capped` | AN-09 |
| ダイジェスト | 既に事象で束ねている | - | - | - | - |

- データの移行: なし。
- テスト:
  - `tests/unit/test_identity_dedup.py::test_content_dup_released_when_victims_conflict` — 旗 1 で None を返す。
  - `…::test_content_dup_kept_in_shadow_and_records_event`
  - `…::test_content_dup_kept_when_one_side_has_no_victim`
- 確認: `uv run pytest tests/unit/test_identity_dedup.py -q` が全件成功。配備後 `SELECT count(*) FROM shadow_events WHERE event='dedup_victim_conflict'` が増える。
- 戻し方: `DEDUP_VICTIM_CONFLICT=off`。
- 完了の条件: 過去 30 日の 47 件から 30 件を見出しで読み、別事象が 80% 以上なら `1` にする。読むのは実装の担当 (Antigravity)、利用者は固定の 10 件を読んで決める (verification.md 2.5)。過去データで足りるので shadow の期間は待たない。
- 利用者の判断: 有効化。推奨は「する」。しない場合は shadow のままにし、監視だけ残す。
- コミット: `feat(dedup): record content dedup hits whose victims conflict (shadow)` → `feat(dedup): release content dedup on victim conflict`

## AN-02 pair probe が解除した組を群化が同じアイテムにする
- 重大度・規模: LOW・対応なし　依存: なし
- 現状 (12-27 全件確認): 12-12〜12-27 に解除した 261 組のうち同じアイテムは 88 組。88 組をすべて見出しで読んだ。同じ話題 (続報を含む) が 74 (84%)、まとめ記事との組が約 4、明らかに別の出来事が約 10 (11%)。
- 判断: probe の否定を群化の拒否に使わない。以前の案の実装条件 (「別」が 85% 以上) を満たさない。否定を使うと同じ話題の結合を多く失う。
- 変更: なし。
- 注意: 「同じ話題」は群化の数え方 (緩い) で、重複配信の抑止の判断 (厳しい) とは別。probe の解除の正しさはこの読みでは決めない。
- データの移行・テスト・戻し方: なし。
- 利用者の判断: なし。

## AN-03 群化が共有の CVE や委託先で別の被害者を束ねる
- 重大度・規模: LOW・対応なし (測定は完了)　依存: なし
- 現状 (12-27 全件測定、直近 30 日に動きのある複数メンバーのアイテム 1,059 件、結合 3,027 件):
  - 機械的な手掛かり (被害組織が 2 群以上、CVE が重ならない、共通の委託先) に当たるのは 141 件。無作為 100 件を読み、誤結合は 19 件 (95% 区間 13〜28%)。当たらない 918 件は 100 件を読み 1 件 (0.2〜5.4%)。全体で約 36 件 (3.4%)。
  - 19 件の原因: 多数の CVE を並べる記事 (KEV の追加など) が別製品を橋渡し 10、別の被害者 5、同じ被害者の別件 2、続けて起きた別の出来事 2。
  - 「片方に被害組織が無く CVE だけで結合」は結合 30 件前後・アイテム 3 件だけ。
  - 単一経路 (one_path) の統合 100 件の読みは、ほぼすべて同じ出来事。
- 判断: 以前の案 A (片側の被害組織) と案 B (委託先を除いて比べる) は、どちらも原因の 60% に届かないので入れない。
- 検討して入れなかった案: 統合で CVE の和が 3 を超え、部分集合でない組を止める。過去 30 日の統合 1,341 件に当てると止まるのは 23 件で、読むと正しい阻止と誤った阻止がほぼ半々だった。関係の種類・辺の本数でも分けられない。
- 変更: なし。まとめ記事が関連として残るのは許容する (利用者方針)。
- 次に判断する条件: 統合の関門に使える新しい特徴 (記事ごとの「主題の CVE」の判定など) ができたとき。測定は本節の数え方を使う。

## AN-04 同じ出来事が 2 回通知される
- 重大度・規模: MEDIUM・M　依存: AN-01 (`victims_conflict`)。AN-03 は測定だけで、待つ変更は無い
- 現状: 48 時間内の重複通知は alert で 72 組・50 アイテム (30 日)（12-27 再計算）。全通知チャンネルで 48 時間内に同じアイテムの記事が 2 通出た組は 199 組。無作為 100 組を読むと同じ出来事が 74 (95% 区間 65〜82%)、誤結合 18、まとめ記事 8。同じ出来事の再通知は 30 日で約 147 件。24 時間を超えた同じ被害者の続報が多い。続報の印は `followup_detection.annotate_followup` (`:38`) が dedup_key の一致か cos 0.88 で付ける。
- 原因: 配信前に事象を参照しない。新しい記事は配信時点でどのアイテムにも入っていない。
- 変更:
  1. `src/storage/repo_dedup.py` — 追加する。
     `def delivered_neighbors(self, vector, *, model: str, channel: str, window_hours: int, threshold: float, top_k: int = 5) -> list[tuple[str, float]]`。
     `find_similar_embeddings` (`:320`) の結果の url を `SELECT article_id FROM articles WHERE url IN (…) AND posted_channel=? AND discord_message_id<>''` で記事 id にする。
  2. `src/cti/followup_detection.py` — `_detect_event(message, repo, embedding, embedding_model)` を追加し、`annotate_followup` の 3 番目の検出にする (前 2 つが None のとき)。
     - 定数 `EVENT_FOLLOWUP_WINDOW_HOURS=48`、`EVENT_FOLLOWUP_COS=0.70` (`grouping.COS_THRESHOLD` を import)。
     - 近い順に、`event_roots_by_article` でアイテムがあり、`victims_conflict` が False の最初の記事を採る。
     - 旗 `FOLLOWUP_EVENT=off|shadow|1` (既定 shadow)。shadow は event `followup_event_candidate` `{article_id, prior_article_id, item_id, cos}` を書いて None を返す。
     - 1 のときは `{"via":"event", "prior_count":1, "prior_at_iso":…, "prior_title":…}` を返す。
  3. `annotate_followup` の呼び出し (`orchestrator.py:1496`) は `channel` を渡すように引数を足す。
  4. 通知は止めない。印を付けるだけにする。
- データの移行: なし。
- テスト: `tests/unit/test_followup_detection.py::test_event_followup_shadow_records_only`、`…::test_event_followup_skips_conflicting_victims`。
- 再生の結果 (12-27、直近 14 日の配信 700 件): この条件で印が付くのは 113 件 (うち現在別のアイテム 25 件)。cos 0.70〜0.88 の無作為 80 件を見出しで読むと同じ出来事が約 84% (74〜90%)。しきい値 0.70 は変えない。
- 確認: shadow 14 日で 30 件以上を集め、見出しを読む。
- 戻し方: `FOLLOWUP_EVENT=off`。
- 完了の条件: 30 件の 80% 以上が同じ出来事なら 1 にする。
- 利用者の判断: なし。抑止に進む場合は別の判断にする (推奨は進まない)。
- コミット: `feat(followup): shadow event-based follow-up detection` → `feat(followup): mark event follow-ups`

## AN-05 重要度の語彙が面ごとに違う
- 重大度・規模: HIGH・L　依存: M9, M1
- 現状: 移行は配信ルール (M3b)・脆弱性の注目度・facet で止まっている (`docs/importance_relevance_redesign.md` 付録 A)。30 日の事象で、level 1 (S3・関連あり) なのに high でないものが 247 件 (うち公開面に出ていないもの 156 件（12-27 再計算）)。
- 原因: 利用側を順に移す手順 (M3) の追跡が無い。
- 変更:
  1. `src/cti/importance_tier.py` — `effective_tier` を追加する (上の仕様)。
  2. DDL (`src/storage/pg_schema.py` の ALTER の並びと `repo_base.py:377` の SQLite の追加ループ):
     ```sql
     ALTER TABLE articles ADD COLUMN IF NOT EXISTS importance_tier TEXT;
     ALTER TABLE event_items ADD COLUMN IF NOT EXISTS best_level INTEGER;
     ```
  3. `src/ui/services/importance_v2_job.py:32 record_importance_v2` — 保存の後に、対象記事の `importance_tier` を更新し、その記事を含むアイテムの `best_level` を `importance_level_sql.min_level_subquery_for_event` で更新する。repo の `update_importance_tiers(article_ids)` を `repo_importance_v2.py` に作る。`kev_rederive_job.py` と軸の付け直し (`repo_severity_axes.py:90`) の後も同じ job を通るので追加しない。
  4. 利用側は `COALESCE(importance_tier, importance)` を読む。旗 `IMPORTANCE_TIER_CONSUMERS` (カンマ区切り、既定は空) に名前があるときだけ切り替える。名前は `digest,focus,solo,public,search,map`。
  5. 利用側の全件 (grep の結果を関数単位で分類):

| 分類 | ファイル::関数 | 今読む値 | 読むべき値 | 順 |
|---|---|---|---|---|
| 足切り | `digest/high_threat_digest.py::collect_high_threats:94` | triage high | 実効 (`digest`) | 1 |
| 足切り | `digest/db_filter.py::_fetch_watch_articles_in_range:70`・`_deterministic_composite:241`・`fetch_for_deep_dive_candidates:267` | triage | 実効 (`digest`) | 1 |
| 足切り・順 | `digest/pir_daily_focus.py::_sort_matches:342`・`_filter_meaningful_matches:365`・`collect_pir_focus_sections:604`・`format_compact_digest:531`・`_format_match_line:484` | triage | 実効 (`focus`)。`pir/evaluator.py::_to_pir_match:555` が実効を `PirMatch.importance` に入れる | 2 |
| 足切り | `eventnews/runner.py::_should_generate:167`、`ui/services/eventnews_hourly_job.py::_is_pending_candidate:305`・`_should_generate_solo:312` | item の triage high | high または `best_level=1` (`solo`) | 3 |
| 公開 | `ui/api/public_news.py::_is_public:76` と `repo_eventnews.list_event_items:377` | item の triage + 条件 | 今の条件 または (`best_level<=1` かつ `current_version>0`)。引数 `promote_level: int \| None` (`public`) | 4 |
| 検索 | `ui/api/articles_feed.py::_build_facets:147`、`repo_articles.py::list_articles:1526`、`search/retriever.py::_facet_ok:67` | triage | 実効 (`search`) | 5 |
| 地図 | `ui/services/geo_cyber_map.py::_importance_clause:104` (呼び手 8 関数は変えない)、`ui/services/overview.py::_japan_targeted_count:285`・`_actionable_count:304` | triage | 実効 (`map`) | 5 |
| 集計 | `ui/services/subscription_analytics.py:225`、`threat_operations.py:794`、`repo_knowledge.py:705`、`output_drift_watch.py:89` | triage | **変えない** (triage の質と媒体の評価を見る) | - |
| 分析の母集団 | `synthesis/generator.py::_build_high_importance_cross_axis:139`、`synthesis/grounded/pipeline.py:38`、`assessment/stateful.py:141`、`ui/services/severity_axes_job.py:32`、`cti/importance_v2_inline.py:38`、`fill_rate_audit.py:168` | triage high/medium | **変えない**。実効は high/medium を増やさない範囲で、level 1-3 の triage low は 0 件 | - |
| ML の列 | `synthesis/grounded/detect_features.py:155`、`detect_ml.py:147`、`assessment/ledger.py:375`、`deep_dive_selector.py:131`、`llm_digest.py:138` | triage | **変えない** (再学習なしで列の意味を変えない) | - |
| 配信 | `cti/router.py:241,317`、`routing_rules.py:239`、`publish.py:32` | triage と V2 | **変えない** (M3b で V2 を使用済み) | - |
| 安全網 | `jp_victim_floor.py:56`、`pipeline/filters.py:296,501`、`geo_rescue_v2.py`、`triage_reuse.py` (`triage_shadow.py` は DA-05 が先に消す) | 取込時の triage | **変えない** (この時点で V2 が無い) | - |
| 群化 | `eventnews/runner.py::_max_importance:148`、`state.py::decide_arrival:172`、`ci_posture.py:220` | triage | **変えない** (空文字の不具合は AN-11) | - |
| 保持 | `storage/repo_dedup.py:688` (本文の削除で、根の記事が high の行を残す) | triage | **実効** (`digest` の名前で切り替える。level 1 の medium の本文が先に消えないようにする) | 1 |
| 順 | `storage/repo_articles.py:857` (本文の取り直しの順) | triage | 変えない | - |
| 表示 (受け渡し) | `ui/api/pages.py:491` の絞り込み、`ui/services/jp_ci_board.py`・`situation.py`・`intel_graph.py`・`retrospect.py`・`deep_dives.py`・`threat_operations.py`・`overview.py:304`、`cti/routing_signals.py` の feed 一覧 | triage | 変えない (表示と検索の引数) | - |
| 表示 | `api/eventnews.py:677,842`、`articles_feed.py:319,470,600,769`、`pages.py`、`v1.py:239`、`stix/*`、`discord_publisher.py:534,655,725,861` | triage (level は別に返している) | **変えない**。画面は `LevelBadge` が level を出す | - |
| 書き手 | triage、`grok/jsonl_to_briefings.py:339`、`ransomware_ingest`、`briefing.py`、`persistence.py:149` | - | 変えない | - |
| 対象外 | 運用通知の重要度 (`source_health`、`prompt_governance`、`repo_ops_notices`)、SIR の `target_importance` (`pir/compiler.py`) | 別の概念 | 変えない | - |

  6. `tests/unit/test_importance_consumers.py::test_every_importance_reader_is_classified` — `src/**/*.py` を `ast` で走査し、docstring とコメントを除いた本文に単語 `importance` (正規表現 `\bimportance\b`。SQL の文字列を含む) がある関数を「ファイル::関数」で集める。`tests/fixtures/importance_consumers.yaml` (新規。`"ファイル::関数": 上の表の分類`) に無いものがあれば失敗する。
- データの移行 (列ができた後。利用者の承認が要る): 退避は不要 (新しい列。戻しは旗を外すか、列を NULL にする)。
  ```sql
  SET statement_timeout='120s'; SET lock_timeout='3s';
  UPDATE articles a SET importance_tier = CASE
     WHEN a.importance='high' OR (v.severity='S3' AND v.relevant=1) THEN 'high'
     WHEN a.importance='medium' OR v.severity='S3' OR (v.severity='S2' AND v.relevant=1) THEN 'medium'
     ELSE a.importance END
  FROM article_importance_v2 v
  WHERE v.article_id=a.article_id AND a.created_at > now()-interval '90 days';
  UPDATE event_items i SET best_level = s.lvl FROM (
     SELECT m.item_id, min(CASE v.severity WHEN 'S3' THEN 1 WHEN 'S2' THEN 3 WHEN 'S1' THEN 5 END
                           + CASE WHEN v.relevant=1 THEN 0 ELSE 1 END) lvl
     FROM event_item_members m JOIN article_importance_v2 v USING(article_id) GROUP BY 1) s
  WHERE s.item_id=i.id;
  -- 確認: 下がった行が 0
  SELECT count(*) FROM articles WHERE (importance='high' AND importance_tier<>'high')
     OR (importance='medium' AND importance_tier='low');
  ```
- 切替の影の比較: 各名前を有効にする前に、直近 14 日で「旧の集合」と「新の集合」の差を `scripts/importance_tier_diff.py --consumer <name>` で出す (追加される id と見出し)。追加を 50 件まで読む。削除が 1 件でもあれば不具合とする。
- テスト: `tests/unit/test_importance_tier.py`、`tests/unit/test_public_importance_gate.py::test_level1_item_with_news_is_public`、`…::test_level1_item_without_news_stays_hidden`。
- 確認: 上の確認 SQL が 0。`uv run pytest tests/unit -q` が成功。
- 戻し方: 旗から名前を外す。
- 完了の条件: `digest,focus,solo,search,map` が有効で、差を読んだ記録がある。`public` は利用者の承認後。
- 利用者の判断: (1) level 1 を high に上げる。推奨は上げる。(2) 公開面にも出す。推奨は出す (約 5 件/日の増加)。出さない場合は `public` を入れない。
- コミット: `feat(importance): store effective tier and event best level` → `feat(digest): use effective tier` → 利用側ごとに 1 コミット → `test(importance): classify every consumer`

## AN-06 配信時の重要度が保存されない
- 重大度・規模: MEDIUM・M　依存: なし
- 現状: 配信の判定は `decide_channel` (`briefing.py:1502`) の中の V2 を使う。値は `decision.signals_snapshot` (`router.py:350`) にある `severity`・`severity_basis`・`jp`・`relevant`。`articles` には残らず、`routing_v2_shadow` (保持 180 日、`maintenance.py:88`) にだけある。V2.alert の 418 件中 38 件が後の計算と違う。
- 原因: 試行期間の記録の置き場を本番の記録にしていない。
- 変更:
  1. DDL:
     ```sql
     ALTER TABLE articles ADD COLUMN IF NOT EXISTS routing_severity TEXT;
     ALTER TABLE articles ADD COLUMN IF NOT EXISTS routing_severity_basis TEXT;
     ALTER TABLE articles ADD COLUMN IF NOT EXISTS routing_jp TEXT;
     ALTER TABLE articles ADD COLUMN IF NOT EXISTS routing_relevant INTEGER;
     ```
     `repo_base.py:377` の追加ループにも 4 列を足す。
  2. `briefing.py` (`decide_channel` の直後の `new_metadata`、`:1485-1492`) — `"routing_snapshot": {k: decision.signals_snapshot.get(k) for k in ("severity","severity_basis","jp","relevant")}` を足す。
  3. `persistence.py:236-239` — `routing_rule_id` と同じ形で取り出し、`ArticleRecord` に渡す。
  4. `storage/records.py:193`、`repo_articles.py:91,140`、`row_mappers.py:201` に 4 列を足す。
  5. `ui/api/articles_feed.py::get_article_detail` (`:521`、`routing_reason` は `:609`) — `"routing_snapshot": {"severity":…, "relevant":…, "jp":…, "level": importance_level(…)}` (値が無ければ null)。公開面の書き出し (M6 の許可リスト) には入れない (手順 6 で型を足すので、surfaces の契約テストの `OMITTED` と `mirror_drop.json` に理由つきで載せる)。
  6. `frontend/src/api/article.ts` に型を足す。`pages/article/ArticleReadView.tsx:254` の配信理由の行に、`routing_snapshot.level` が現在の `level` と違うときだけ「配信時: <levelLabel>」を出す。
- データの移行 (列ができた後。利用者の承認が要る。新しい列なので退避は不要。戻しは 4 列を NULL にする):
  ```sql
  SET statement_timeout='120s'; SET lock_timeout='3s';
  UPDATE articles a SET routing_severity=s.severity, routing_severity_basis=s.severity_basis,
         routing_jp=s.jp, routing_relevant=s.relevant
  FROM (SELECT DISTINCT ON (article_id) * FROM routing_v2_shadow ORDER BY article_id, id DESC) s
  WHERE s.article_id=a.article_id AND a.routing_severity IS NULL;
  SELECT count(*), count(*) FILTER (WHERE routing_severity<>'') FROM articles WHERE routing_severity IS NOT NULL;
  -- 12-27 時点の元データは 21,035 記事 (深刻さが空でないもの 10,091)。同程度になれば完了
  ```
- テスト: `tests/unit/test_persistence_routing_snapshot.py::test_snapshot_saved_with_article`、`frontend/src/pages/article/ArticleReadView.test.tsx` (新規) の「違うときだけ出る」。
- 確認: 配備後の新しい alert の行で 4 列が非 NULL。
- 戻し方: コミットの revert。列は残してよい。
- 完了の条件: alert の新規行の 100% に値がある。
- 利用者の判断: なし。
- コミット: `feat(routing): persist routing-time importance values` → `feat(ui): show routing-time level when it differs`

## AN-07 重要インフラ (critical_infra) が常設の問いの証拠から漏れる
- 重大度・規模: HIGH・M　依存: AN-16
- 現状: `_CANONICAL_TO_NISC` (`nisc_sectors.py:41`) に `critical_infra` が無い。これを (1) `standing.py:256 is_ci_sector` と (2) `question_frame.py:309-314` の条件の生成が使う。保存済みの問い 6 件 (standing_questions v6) の分野の一覧にも無い。`transportation` は canonical でないので一致しない。30 日で 185 記事。90 日では `critical_infra` が 1,016 記事 (配信 757)、`transportation` は全期間で 0 行。6 件の問いはどれも 8 分野で、canonical でないのは `transportation` だけ (全件確認)。
- 原因: NISC への写像の表を「CI の分野の集合」として流用した。
- 変更:
  1. `src/cti/vocab_sets.py`:
     ```python
     CI_VICTIM_SECTORS: tuple[str, ...] = ("critical_infra", "defense", "energy", "financial",
         "government", "healthcare", "national_security", "telecom")
     ```
  2. `standing.py:256` → `is_ci_sector = sector in CI_VICTIM_SECTORS`。`:29` の import を削除する。
  3. `question_frame.py:309-314` → `"value": sorted(CI_VICTIM_SECTORS)`。docstring の語彙の注も直す。
  4. `_CANONICAL_TO_NISC` は変えない (`vuln_actor_links.py:232` の NISC への写像が使う)。
  5. `scripts/update_standing_ci_sectors.py` (新規、`--apply` なしは差分の表示のみ): `get_config("standing_questions")` の各問いの `evidence_condition` を再帰で辿り、`property=="victim_sector" and op=="in"` の葉の `value` を上の 8 値 (この順) にして `save_config(…, note="CI 分野に critical_infra を追加、transportation を削除")`。`frame_id` と `slots` は変えないので situation_id は同じ。
     新しい版の条件の例 (`<情勢 id>`。id は非公開の台帳 `data/eval/coherence_1227/ledgers/`): 3 つの腕のうち分野の腕が `{"all":[{"property":"actor_nation","op":"in","value":["cn"]},{"property":"victim_sector","op":"in","value":["critical_infra","defense","energy","financial","government","healthcare","national_security","telecom"]}]}`。他の 2 腕 (被害国 JP、意図) は変えない。他の 5 件も分野の葉だけが同じ 8 値になる。
  6. 30 日の収穫: `standing.py` の `_record_matches` と `harvest_standing_evidence` に `cap: int = _HARVEST_CAP_PER_SITUATION` を足し、`_fetch_candidates` に `limit: int | None = None` と `sector: str | None = None` を足す。`scripts/backfill_standing_ci.py` は `sector="critical_infra"`、`lookback_hours=720`、`cap=200` で呼ぶ。`--apply` なしは件数だけ出す。
- データの移行 (設定の版の保存と証拠の追加は、利用者の承認の後。`psql` は `SET statement_timeout='20s';` を先に流す): 退避 `SELECT value_json FROM app_config_versions WHERE config_key='standing_questions' ORDER BY version DESC LIMIT 1;` をファイルに保存 → 5 → 6。確認 `SELECT situation_id, count(*) FROM situation_evidence WHERE added_at::timestamptz>now()-interval '1 hour' GROUP BY 1;`。
- 注意: 趨勢型の問いの集約の母集団も同じ生成関数から作るので広がる。反映の前後で集約の割合を記録する。
- テスト: `tests/unit/test_vocab_sets.py::test_ci_sectors_are_canonical` (victim_sectors.yaml と照合)、`tests/unit/test_question_frame.py::test_all_ci_scope_includes_critical_infra`、`tests/unit/test_standing_proximity.py` の隣に `test_standing.py::test_critical_infra_victim_matches_r2`。
- 確認: `python scripts/update_standing_ci_sectors.py` の差分が 6 件で分野の葉だけ。
- 戻し方: コードは revert。設定は退避した値を `save_config` し直す。追加した証拠は `assigned_by` と `added_at` で特定して削除する。
- 完了の条件: 6 件の条件に `critical_infra` があり、`transportation` が無い。収穫した証拠から 30 件を読んで明らかな無関係が 2 割以下。
- 利用者の判断: 含めるか。推奨は含める。含めない場合は `transportation` の削除だけ行う。
- コミット: `fix(standing): count critical_infra victims as CI` → `chore(standing): script to update stored CI sector lists`

## AN-08 問いの SIR 欄が定義でなく証拠のタグから来る
- 重大度・規模: MEDIUM・S　依存: なし
- 現状: `ledger.py:174 _pir_ids_for_articles` が情勢の `pir_ids` を証拠記事のタグの頻度で作る。`SirDefinitionsView.tsx:104,139` は「参照している問い N 件」と表示する。
- 全件確認 (12-27): active な常設の問い 10 件はすべて証拠から作った SIR の一覧を持つ。保存済みの問いの定義に SIR の欄は無い。
- 原因: 観測値を依存関係として表示している。
- 変更 (推奨: 言い換え):
  1. `frontend/src/pages/config/SirDefinitionsView.tsx:105` — 「証拠が重なる問い {n} 件」にする。`:139` の確認文も「この SIR に該当する記事を証拠にしている問いが {n} 件ある」にする。
  2. `cti/definition_usage.py::sir_usage` の docstring を「参照」でなく「証拠の重なり」に直す。
- データの移行: なし。
- テスト: `frontend/src/pages/config/SirDefinitionsView.test.tsx` (新規) に文言の確認を 1 件書く。
- 確認: `cd frontend && npx tsc --noEmit && npx vitest run`。
- 戻し方: revert。
- 完了の条件: 画面に「参照している問い」が無い。
- 利用者の判断: 言い換え (推奨) か、問いの定義に `sir_ids` を持たせて宣言にするか。後者は起草画面・保存形式・移行が要り M になる。
- コミット: `fix(ui): describe SIR-question link as evidence overlap`

## AN-09 台帳・事象・総括が同じ記事を別々に数える
- 重大度・規模: MEDIUM・S/M/L (3 作業)　依存: M9 の `event_roots` (data)。AN-03 は測定だけで、待つ変更は無い
- 現状: active な情勢の証拠 10,636 件中 9,410 件がアイテムに属する。アイテムの 12% が 2 本以上の情勢に入る。総括の pool (`synthesis/generator.py:105-175`) は 4,630 行で約 2,698 事象。
- 全件の数え直し (30 日に証拠が動いた事象の情勢 858 件): 記事 13,639、別々の事象 10,504 (1.30 倍)、出版社の枠 6,796。2 倍以上の情勢は 167 件。情勢どうしの重複は、記事の重なりが大きい 96 組を読んで約 6 組 (3〜13%) で、全情勢の 1% 未満。情勢の統合は扱わない。
- 原因: 台帳は事象の層より前に作られ、事象を参照しない。

### AN-09a 件数の表示を事象単位にする (S)
- 変更:
  1. `synthesis/grounded/estimate.py:171` 付近の `Estimate` に `event_by_article: Mapping[str, str] = field(default_factory=dict)` を足し、組み立て (`stateful.py:1184` を含む `build_estimate_stateful`) で `repo.event_roots_by_article(証拠の id)` を入れる。
  2. `render.py:76 _source_caveat` — 「接地証拠 N 件」を「接地証拠 N 件 (M 事象)」にする。M は `count_events`。確度の計算は変えない。
  3. `ui/api/situations.py:76` — `event_count` を足す。画面は `evidence_count` の横に出す。 情勢の台帳は公開面へ書き出していない (SF-06) ので、M6 の許可木には足さない。型の契約テストが欄を挙げたときだけ `OMITTED` に書く。
- テスト: `tests/unit/test_synthesis_render.py::test_source_caveat_reports_event_count`。
- 戻し方: revert。
- コミット: `feat(synthesis): report distinct events next to evidence count`

### AN-09b 総括の pool を事象あたり 3 件にする (M)
- 変更: `_build_high_importance_cross_axis` — `SYNTHESIS_POOL_PER_EVENT` (int、既定 0 = 無効、有効値 3) が正なら、SQL の LIMIT を 2 倍にして取り、`cap_per_event(..., per_event=3)` の後に `limit` 件へ切る。落とした件数を event `synthesis_pool_capped` `{input, kept}` に書く。呼び手 (`ledger.py:455`、`stateful.py:887,1184`、`grounded/pipeline.py:83`、`generator.py:632`) は変えない。重複記事は捨てない (10-02 の方針: 続報の新事実を分析に残す)。
- 測定: 同じ週の総括を有効と無効で 2 回作り (使い捨てコンテナ。本番のコンテナの中では回さない。GPU を使うので利用者の承認と停止の窓が要る)、主要判定の数・確度・引用した媒体数を並べて読む。事象の欠落が無ければ 3 にする。
- テスト: `tests/unit/test_synthesis_pool.py::test_pool_caps_articles_per_event`。
- 戻し方: 旗を 0。
- コミット: `feat(synthesis): cap pool articles per event (flag)`

### AN-09c 情勢とアイテムの対応表 (L、今は作らない)
- 09a と 09b は読み取り時の結合で足りる。画面で情勢から事象へ辿る要求が出たときに作る。
- 設計: `situation_items(situation_id TEXT, item_id TEXT, article_count INTEGER, updated_at TEXT, PRIMARY KEY(situation_id,item_id))`。毎日の保守で全件を作り直す (統合で id が変わるため、証拠の行に列を足さない)。M10 の登録に writer/reader を書く。
- 利用者の判断: なし。

## AN-10 面ごとに時刻の錨と重複の扱いが違う
- 重大度・規模: MEDIUM・M　依存: M9(c) (data)
- 現状: 事象時刻を使うのは `repo_synthesis` だけ。公開と取込の差が 1 日超は 9,307 件中 249 件。
- 原因: 共通の母集団の関数が無い。
- 変更: M9 の「M9(c) への要求」の表に合わせる。2 巡目の調査の訂正: 台帳の割当と standing の収穫は取込時刻のままにする。事象時刻にすると遅れて届いた記事が割り当てられない。変える対象は集計の面 (`digest/trend_aggregator.py:108`) で、data の `population()` を使う。コードの変更は data の M9 の束 B が行う (束 3-4)。本項で別の変更はしない。上の表の「事象ごとに 1」は、今回は重複記事 (`duplicate_of`) を除いて 1 記事 1 行にするところまでで、事象単位への 1 行化は入れない。
- データの移行: なし。
- テスト: `tests/unit/test_event_time_anchor.py` に `trend_aggregator` の関数を追加する。
- 確認: `uv run pytest tests/unit/test_event_time_anchor.py -q`。
- 戻し方: revert。
- 確認した他の reader (12-27): `digest/brief_alert_digest.py:52-89` は dedup_key と事象で束ねる。深掘りの新規性は事象の根を見る (`digest/runner.py:81`)。事象で束ねないのは `trend_aggregator` (記事を数える、`:99-115`)。
- 完了の条件: 表の 4 分類のどれかに全 reader が入る。
- 利用者の判断: なし。
- コミット: data の M9 の束 B のコミットに含む (テストの追加も同じコミット)。

## AN-11 重要度が空の事象
- 重大度・規模: LOW・S　依存: DA-08 (data が仕様を持つ)
- 事実: `_max_importance` (`runner.py:147`) は未知と low を同順位にし、統合と取消 (`eventnews_merge_job.py:531`、`eventnews_merge_undo.py:69`) が `""` から始めるため low だけの事象が `""` のまま残る (311 件)。修正と backfill は DA-08 に書く。
- 残りの確認 (12-27): 空のアイテム 330 件のうち統合先でない 119 件は、メンバーがすべて low で、作成は 09-03 以前だけ。同じ順位の不具合で説明でき、別の経路は無い。

## AN-12 材料不足の SIR の Spotlight が古いまま最新に見える
- 重大度・規模: MEDIUM・S　依存: なし
- 現状: `_KEY_EVENTS_MIN=5` (`spotlight/generator.py:40`) 未満は生成しない (14 日で 51 回)。全 24 SIR のうち Spotlight が有効なのは 20 (地政学の 4 件は無効)。最新の生成が古いのは `apt_leak` 09-03 (7 日の該当 0)、`emergency_alerts` 11-10 (2)、`integrated_cyber_ops` 12-18 (0)、`russia_apt` 12-19 (0)、`apt_attribution` 12-22 (1)。他の 15 件は 12-26 前後。`PirDetailPage.tsx:200-215` は生成日時だけを出す。
- 原因: 飛ばした事実が API に無い。
- 変更:
  1. `ui/api/spotlight.py:59 SpotlightSummary` に `is_stale: bool = False` と `matches_in_window: int | None = None` を足す。
  2. 定数 `SPOTLIGHT_STALE_HOURS = 48`。`get_spotlight` (`:136`) で `generated_at` が 48 時間より古ければ `is_stale=True` にし、そのときだけ `evaluate_pir_matches(pir, lookback_hours=168, limit=5000)` の件数を入れる。一覧 API は `is_stale` だけ入れる。
  3. `frontend/src/api/spotlight.ts` に型を足し、`PirDetailPage.tsx` の見出しの上に「材料不足のため更新していません (直近 7 日の該当 N 件、必要 5 件)」を出す。
  4. M6 の許可リストに 2 つのキーを足す。
- データの移行: なし。
- テスト: `tests/unit/test_spotlight_models.py::test_summary_marks_stale`、画面の test 1 件。
- 確認: `curl -s http://127.0.0.1:8001/api/v1/spotlight/pir_apt_leak?period_type=rolling7` が `is_stale: true`。
- 戻し方: revert。
- 完了の条件: 古い 5 件の画面に理由が出る。
- 利用者の判断: なし。
- コミット: `feat(spotlight): show why a spotlight is stale`

## AN-13 生成物ごとの関門がそろっていない
- 誘発の除去との関係: 誘発の除去 (M14) が元を直す。本節の登録簿は backstop の一覧として残す。元の直しの台帳は `config/inducements.yaml` (別のファイル)。
- 重大度・規模: MEDIUM・M (登録簿) + 各 S　依存: content M13 の土台 (新しい検査器の枠は content が持つ)。事象ニュース・要約・Spotlight・台帳の content の検査器は M13 の移行の順 4 でこの登録簿に書き込む
- 現状: 関門は失敗が起きた生成物の中に作られた。登録簿は無い。2 巡目の調査の訂正: Grok の要約は `_summarize_and_build` (`grok_convert.py:26`) を通るので記事の要約と同じ関門を通る。
- 登録簿 (記号: 済 = 既存の関門、要 = 不足、- = 対象外):

| Step | 識別子の捏造 | 数値・日付 | 裏付けのない主張 | 主語 | 反復 | 丸写し | 言語・形式 |
|---|---|---|---|---|---|---|---|
| ARTICLE_SUMMARY | 要 (G1) | 済 `recap_event_date` | 済 title_grounding・denied clamp | 済 country gates (subject_harm は shadow) | 済 `summary_runaway` | - (内部表示) | 済 tail cut・meta guard |
| ARTICLE_TRANSLATE | 済 `translation_fidelity` | 済 (記録) | - 原文に拘束 | - | 済 echo | - 翻訳 | 済 `script_leak` |
| EVENT_NEWS | 済 `identifier_gate` | 済 quantities | 済 `v8_gate`・`discrepancy_check` | 済 v8 (entity gate は本番 `shadow` で効かない) | 済 list_dedup | 済 verbatim | 済 draft_fixes |
| DIGEST_DEEP_DIVE | 要 (G2) | 済 `point_grounding` | 済 `point_grounding` | - | 済 `summary_repetition` | - (content M13 が対象外と定める) | - |
| PIR_DAILY_FOCUS | 済 `identifier_check:467` | 要 (G3) | 要: claim gate は shadow (G4) | - | 要 (G5) | - | - |
| PIR_SPOTLIGHT | 済 `generator.py:540-581` | 要 (G6) | tail gate は shadow | - | 済 `repetition_guard` | - | - |
| DETECT_CLAIM_WRITE・台帳 | 要 (G7) | 済 `revision_grounding` | 済 `claim_guard`・`claim_grounding` | 済 subject gate | - | - | 済 claim_internal_text |
| SYNTHESIS_NARRATIVE/ANALYSIS | 要 (G8) | 済 `allowed_numbers` | 済 `gate_note`・`gate_patterns` | 済 subjects_missing | 済 `text_guard` | - | 済 banned wording |
| ASSISTANT_CHAT | 要 (content M13 `chat_answer`) | 要 (content M13 `chat_answer`) | - (content M13 が対象外と定める) | - | - | - | - |

- 不足の埋め方。記録・旗の読み方・有効化の線は content M13 に従う (`CheckSpec` を `src/content_gates/register.py` の `CHECKS` に宣言し、event は `content_gate_hit`。線は M13 の「有効化の線」)。content が定義する検査器はそちらが正で、ここには書かない。下の G2・G3・G5〜G8 は本節が仕様を持つ。関数は `src/content_gates/generation_checks.py` に置き、`CheckHit` の並びを返す。記録の間の `action` は `observe` (記録だけ)。有効にした後の動きは次のとおり (統合時の決定)。G2・G3・G6・G8 は当たった文を落とす (その結果、欄が空になるときは欄ごと落とす)。G5 は反復の始まりで切る (`cut_repetition_tail` と同じ動き)。G7 は当たった結論文を前回の版の文に戻し、戻したことを記録する。どの検査も、有効化の前に M13 の線 (当たりを読んで、落として困る文が無い) を通す。
  - G1: 既存の `record_summary_identifier_shadow` を `SUMMARY_IDENTIFIER_CHECK=shadow` にする (旗の変更のみ。event は既存のまま。content CT-06 (c) と同じ作業)。
  - G2: `recap_identifier` (旗 `RECAP_IDENTIFIER_CHECK`、step DIGEST_DEEP_DIVE、fabricated_id)。`llm_digest.py:386` の後で `find_unsupported_identifiers(point.text, 元記事の連結)`。
  - G3: `focus_number` (`FOCUS_NUMBER_CHECK`、PIR_DAILY_FOCUS、wrong_number)。`pir_daily_focus.py:467` の隣で `translation_fidelity.find_suspicious_numbers(prompt, text)`。
  - G4: 既存の `PIR_FOCUS_CLAIM_GATE` の shadow 150 件を読んで判定する (event と旗は既存のまま。期日は flags が管理)。
  - G5: `focus_repetition` (`FOCUS_REPETITION_CHECK`、PIR_DAILY_FOCUS、repetition)。`summary_repetition.find_repetition(text)`。
  - G6: `spotlight_number` (`SPOTLIGHT_NUMBER_CHECK`、PIR_SPOTLIGHT、wrong_number)。`generator.py:564` の隣で `find_suspicious_numbers(prompt, generated_text)`。(content CT-11 は 5 巡目で取り下げたので、待つ項目は無い。)
  - G7: `ledger_identifier` (`LEDGER_IDENTIFIER_CHECK`、DETECT_CLAIM_WRITE、fabricated_id)。`stateful.py:1882` の `guard_claim` の前で `find_unsupported_identifiers(claim, 証拠の見出しと要約)`。
  - G8: `synthesis_identifier` (`SYNTHESIS_IDENTIFIER_CHECK`、SYNTHESIS_NARRATIVE、fabricated_id)。`overall_gates.gate_one` で `find_unsupported_identifiers(raw, "\n".join(source_corpus(inp)))`。
  - 「要 (M13)」の欄 (ASSISTANT_CHAT、DIGEST の丸写し) は content M13 が仕様を持つ。
- 変更 (登録簿): `src/tools/gate_register.py` に `GATES: Mapping[Step, Mapping[FailureMode, str | NotApplicable | Missing]]` を置く。`str` は `"module:function"`。
- データの移行: なし。
- テスト: `tests/unit/test_gate_register.py::test_every_generating_step_is_registered`、`…::test_registered_gate_is_importable`。
- 確認: 上の 2 件が成功。
- 戻し方: 各旗を off。
- 完了の条件: 表の「要」が、済になるか、理由つきの対象外になる。
- 利用者の判断: なし。
- コミット: `test(gates): register gates per generation step` → G ごとに 1 コミット

行列の「済」のセルの場所 (12-27 にコードを開いて確認):
- 記事の要約: `pipeline/summary_identifier_check.py:74` (呼び `briefing.py:264`)、`cti/recap_event_date.py:25` (`:333`)、`denied_body_grounding.py:112` (`:362`)、`subject_harm_routing.py:193` (`:546`)、`title_translation.py:213` (`:1298`)、被害国 (`:1053`)、関与国 (`:1118`)、繰り返しの切り落とし `text_sanitizer.py:149` (`:1326`)、暴走 (`:919,:933`)、メタ文の除去 (`:961`)。
- 翻訳: `translation_fidelity.py:360,434` (`body_translator.py:588`。数値は記録だけ)、文字化け (`:610`)、言語の取り違え (`:255,:568`)、文字の混入 (`:596`)。
- 事象ニュース: `identifier_gate.verify_draft` (`eventnews/runner.py:419,447`、欠落 `:453`)、数量 (`:260,307`)、`v8_gate.py:112` (`anchored_generator.py:192`)、`discrepancy_gate.py:69` (`runner.py:465`、`anchored_generator.py:274`)、entity 関門 (`anchored_generator.py:71,294`、本番は shadow)、一覧の重複 (`:205,260`)、逐語 (`runner.py:252,287`)、`draft_fixes.py:59` (`generator.py:237`)。
- 深掘り: `digest/llm_digest.py:386` (根拠)、`:357-378` (繰り返し)。PIR Daily Focus: `digest/pir_daily_focus.py:467`、claim の関門 `:77,:97` (shadow)。
- Spotlight: `spotlight/generator.py:555-581` (識別子)、`:344` (繰り返し)、`spotlight/staged.py:304` と `generator.py:509,525` (末尾の関門、shadow)。
- 台帳: `assessment/stateful.py:1758` (改版)、`:1882` (`claim_guard.py:366`)、`:1875` (`claim_guard.py:98`)、`detect_decompose.py:321` (`claim_grounding.py:170`)、`stateful.py:399,1876` (内部の文の除去)。
- 総括: `synthesis/grounded/overall_gates.py:168,185,344,392`、`pattern_gates.py:101,157,280` (`pattern_render.py:162`)、`render.py:667`。
- 対話 (`src/assistant/`): 検査なし。

## AN-14 旗が登録簿と違う・効かない
- 重大度・規模: MEDIUM・S　依存: FL-05/06/07 (flags が持つ)
- 事実: `EVENTNEWS_STALE_REGEN=1` (FL-06)、`SUBJECT_HARM_GATE=shadow` (意図的、FL の表)、`EVENTNEWS_ENTITY_GATE` は v9-slim で読まれない (FL-07)。仕様は flags の文書に書く。

## AN-15 PIR と SIR の呼び方が混ざる
- 重大度・規模: LOW・S　依存: SF-17 (surfaces が持つ)
- SF-17 の対象に次を足す: `ui/api/config_history.py:34`、`ui/api/product_routing.py:30`、`ui/services/file_catalog.py`、`ui/api/pir.py` と `spotlight.py` のエラー文、`fill_rate_audit.py:958-978` (週次監査の文言)、`frontend/src/pages/QuestionsPage.tsx:311`。

## AN-16 注視国の集合が複数の場所にある
- 重大度・規模: LOW・S　依存: なし
- 現状: 同じ 4 か国の定義が Python の 10 ファイルにある (frontend にも 3 ファイル)。集合の値は一致し、並び順は 2 通り。
- 原因: 共通の定義が無い。
- 変更:
  1. `src/cti/vocab_sets.py`:
     ```python
     ADVERSARY_NATION_ORDER: tuple[str, ...] = ("cn", "ru", "kp", "ir")   # ML の列の順。変えない
     ADVERSARY_NATIONS: frozenset[str] = frozenset(ADVERSARY_NATION_ORDER)
     WATCHED_NATIONS: frozenset[str] = frozenset(n.upper() for n in ADVERSARY_NATION_ORDER)
     ```
  2. 置換: `cti/importance_v2.py:71` と `cti/ingest_relevance.py:37` → `WATCHED_NATIONS` を import (同じ名前で再 export)。`ui/services/situation.py:55`、`cti/actor_roles.py:20`、`cti/threat_actor_doctrine.py:24` → `ADVERSARY_NATIONS`。`ui/services/overview.py:64` → `ADVERSARY_NATION_ORDER`。`assistant/tools.py:51 _NATIONS` と `ui/services/synthesis_by_nation.py:31 FOCUS_ORDER` は並びが cn, kp, ru, ir (表示順) なので定数は残し、`assert frozenset(…) == ADVERSARY_NATIONS` を追加する。frontend は対象外。`synthesis/grounded/detect_features.py:55` → `(*(n.upper() for n in ADVERSARY_NATION_ORDER), "JP")`、`:61` → `ADVERSARY_NATION_ORDER`。
  3. 対象外: `tools/hostile_hosts.py:40,43` (取得先の遮断で別の概念)、`assistant/tools.py:32` (LLM への引数の説明文)。
- データの移行: なし。
- テスト: `tests/unit/test_vocab_sets.py::test_ml_column_order_is_fixed`、`…::test_no_other_adversary_nation_literal` (`src/` を `ast` で走査し (コメントと docstring を除く)、4 値だけを含む tuple/set/list の literal が `vocab_sets.py`・`hostile_hosts.py`・`assistant/tools.py`・`synthesis_by_nation.py` 以外に無いこと)。
- 確認: `uv run pytest tests/unit/test_vocab_sets.py tests/unit/test_detect_features*.py -q`。
- 戻し方: revert。
- 完了の条件: テストが成功。
- 利用者の判断: なし。
- コミット: `refactor(cti): single definition of adversary nations and CI sectors`

## AN-17 ML の群化と LLM の影の判定の不一致
- 重大度・規模: LOW・対応なし (測定は完了)　依存: なし
- 現状 (12-27): 別々の組で数えると、ML が参加で LLM が別が 2,243 組 (うち同じアイテム 1,985)、ML が不参加で LLM が同じが 209 組 (同じアイテム 77)。
- 読みの結果: 前者の無作為 100 組は、同じ出来事 64、同じ話題の別の面 9、まとめ記事 18、別の出来事 9。緩い数え方で ML が正しいのは約 91% (84〜95%)。後者の 100 組で ML の取りこぼしは約 14 組 (30 日で約 29 組)。1 つの大きな出来事の組が前者の約 70 を占めるので、実効の標本は小さい。
- 判断: 「34% の不一致」は誤りの率ではない。群化は変えない。再学習しない。
- 監視: M9 の `sameness.ml_llm_disagree` のしきい値は、この基準 (34%) を平常値とする。
- 変更・データ・テスト・戻し方: なし。
- 引き継ぎ (FL-14 から。持ち主はこの節): 直近 2 週の事象の構成記事で要約の埋込があるのは 43〜47% で、無い記事は群化の特徴 `cos_summary` が本文の値で代わる (`eventnews/pair_features.py`)。補充の関数は FL-14 で消す (元から動いていない)。補充を戻すのは群化の入力の変更なので、埋込の有無で `cos_summary` の判定の正しさに差があるかを保存済みの対で先に比べ、差があれば別の項目にする。
- 利用者の判断: なし。

## AN-18 送れなかった運用通知が再送されない
- 重大度・規模: LOW・S　依存: JB-16 (jobs が持つ)
- 事実: `ops_notify.py:74-120` は `sent=False` で保存する。画面の一覧 (`ui/api/pages.py:171`) と重複抑止 (`maintenance.py:215`) は読むが、再送する処理は無い。30 日で未送信は 94 件中 4 件。仕様は JB-16 に書く。

## AN-19 entity_type `malware_type` の読み手
- 重大度・規模: LOW・対応なし
- 2 巡目の調査の訂正: 記事詳細と事象詳細の entity 一覧が表示する (`fill_rate_audit.py:329` の注、10-29 の調査)。書き込み専用ではないので変更しない。

## AN-20 事象の統合の拒否 (被害組織の食い違い) が半分近く誤る
- 重大度・規模: MEDIUM・S　依存: なし
- 束: コードと影の記録は束 3-5。実験と有効化は束 4-12。
- 現状: 統合の拒否の記録 (`event_merge_vetoes`、10-25〜12-27、組の一意の数) は、`conflict` で止めたもの 241 組 (被害組織 194・CVE 47)、`lineage` (関係の候補) 84、`hub_split` で止めたもの 80 (`kind` 57・`drifted_hub` 19・`rescued` 4)、人が戻した組 10 前後。読んだのは `conflict` だけで、ほかの出所の正しさは分からない。
- 読み (conflict の無作為 100 組): 誤り (同じ出来事を止めた) 44%、正しい 46%、判断不能 10%。内訳は被害組織 81 組が 誤り 41・正しい 33・不能 7、CVE 19 組が 誤り 3・正しい 13・不能 3。直すのは被害組織の拒否だけ。
- 誤りと正しい拒否を分ける特徴 (被害組織の 81 組):
  - 両側の被害組織の名前 (全メンバー) に、現在の版の組織同一性の判定で「同じ」とされた別表記の組があり、完全に同じ名前は無い: 誤り 20・正しい 0・不能 1。
  - 完全に同じ名前が両側にある: 誤り 5・正しい 15。解除に使わない (委託先などの共有)。
  - 片側の言語だけが違う (日本語と欧文): 誤り 6・正しい 0 (数が少ない)。要約の埋込の類似度は分けられない (雛形の近い別の被害で 0.94 になる)。
- 原因: 照合 (`eventnews/identity/focus.py` の `match_focus`) は焦点の名前 (錨と過半の名前) だけを別名の表と比べる。メンバー全体にある名前の組が「同じ」と判定済みでも、焦点に入らなければ使われない。
- 案の比較 (今の 100 組での値。区間は 95%):

| 案 | 中身 | 解除のうち正しい率 | 誤った拒否のうち解ける率 | 実行せずに分からないこと | 採否 |
|---|---|---|---|---|---|
| R1 | 判定済みの「同じ」の名前の組がメンバーにあれば解除 (完全一致が無いとき) | 探索 20/21 = 95% (77〜99)。使っていない拒否で確かめた 29/29 = 100% (88〜100) | 20/41 = 49% (34〜64) | 今後の分布。29 件は 1 つの事件の組に偏る | **採用** |
| R2 | R1 + 未判定の名前の組を、今の組織同一性の判定器 (常駐) で判定 | 未計測 | 未判定の誤り 9 組が上限 (+22 ポイント) | 判定の当たり方 | 実験で判断 |
| R3 | 2 つ目の信号: 常駐モデルの「同じ出来事か」の問い (`pair_probe` の定義の問い) が高いときも解除 | 未計測 | 未計測 | すべて | 実験で判断 |
| R4 | 特徴の分類器 (回帰、交差検証) | しきい値 0.7 で 27/29 = 93% (78〜98)、74 組で学習 | 27/41 = 66% | 新しい事象への一般化 | 不採用 (学習の行が少なく、R1 を大きく超えない) |
| R5 | 現在の別名で照合をやり直すだけ | 約 57% | 約 70% | - | 不採用 |
| R6 | 拒否をやめる | 誤り 44 対 正しい 46 | - | - | 不採用 (過剰統合が増える) |

- 見込み: 被害組織の拒否 194 組のうち R1 で解けるのは 50 組 (うち 11 は今すでに同じアイテム)。14 日で約 44 組（12-27 再計算）。
- 変更:
  1. `ui/services/eventnews_focus_job.py::build_link_veto` — 引数 `same_names: frozenset[frozenset[str]] = frozenset()` と `name_mode: str = "off"` を足す。判定が `conflict` で `conflicts == ("victim_org",)` のとき、両側のメンバー全員の `("victim_org", key)` を集める (`MemberArticle.entities` の値は `grouping.py:60` で照合キー)。`not (ka & kb)` かつ `any(frozenset((x, y)) in same_names for x in ka for y in kb)` なら「解除の候補」。`shadow` は拒否したまま `record_shadow_events` に event `merge_veto_name_lift` `{item_a, item_b}` を書く。`1` は `None` を返す。名前は記録しない。
  2. `ui/services/eventnews_merge_job.py:444` の隣で `same_names = frozenset(frozenset(p) for p in repo.list_org_identity_same_pairs(form=current_form_version()))` を作り、`:465` の呼びに渡す。`ui/services/one_path_live.py:208` も同じ。失敗は空集合 (拒否は今のまま)。推移閉包は使わない。
  3. `config/runtime_flags.yaml` — `EVENTNEWS_VETO_JUDGED_NAMES` (code_default shadow, prod_expected shadow, values off|shadow|1, state shadow, decide_by 2027-01-31, evidence_source `shadow_event:merge_veto_name_lift`, judge_cmd `manual: 本書 AN-20`)。`src/ops/shadow_event_sink.py` の許可リストに同じコミットで足す。
- 実験カード (verification.md の形式。事前登録 `docs/replay_prereg/veto_judged_names.md`):
  - **仮説**: R1 の解除は 90% 以上が同じ出来事で、過剰統合の率 (今 約 3.4%) は上がらない。
  - **腕**: A (今の拒否)、R1、R2、R3。R1 は決定論。R2・R3 は同じ組に対して実行する。
  - **標本**: ① 事前登録の後に shadow で記録した解除の候補を全部 (14 日で約 44 組（12-27 再計算）、40 組になるまで最長 28 日)。② 解除の候補でない被害組織の拒否を md5 順に 100 組 (R2・R3 の対象)。今回読んだ 100 組は使わない。
  - **件数の根拠**: 40 組で誤り 1 なら下限 87%、2 なら 83%。100 組で誤り 40% のうち半分を拾う腕は区間 ±14 ポイントで測れる。
  - **主指標**: 解除した組のうち同じ出来事の率。R2・R3 は、R1 に足したときに増える正しい解除の数と、その正しい率。
  - **守り**: 有効にした後の 14 日の統合から md5 順に 100 件を読み、過剰統合が 6 件以下 (今の 3.4% の区間の上側)。正しい拒否を解いた数が解除の 10% 未満。
  - **読み**: 腕の名を伏せ、見出しと要約で「同じ / 別 / 不明」。読み手 2 は 30% と全ての「別」。一致 κ が 0.6 未満なら基準を直してやり直す。割れた行だけ verification.md 2.5 の上限と条件で裁定する。
  - **線**: 合格 = 正しい率 90% 以上かつ下限 80% 以上。不合格 = 85% 未満、または守りの違反。決められない = その間 (件数を 1 回だけ 2 倍)。R2・R3 は足した分が同じ線を満たすときだけ採る。
  - **費用**: R1 は GPU 0。R2 は未判定の名前の組 (組 1 つに 2 回の問い) で 5 分以内、R3 は 100 組で 5 分以内。読み 3 時間。
- データの移行: なし。過去の拒否はやり直さない。以後の統合の計画で対象になる組に効く。
- テスト: `tests/unit/test_eventnews_merge_focus_gate.py::test_judged_same_member_names_lift_victim_veto`、`::test_exact_shared_name_does_not_lift`、`::test_cve_conflict_is_never_lifted`、`::test_shadow_keeps_veto_and_records`。
- 確認: `uv run pytest tests/unit/test_eventnews_merge_focus_gate.py -q`。配備後 `SELECT count(*) FROM shadow_events WHERE event='merge_veto_name_lift'` が 1 日約 3 件（12-27 再計算）で増える。
- 戻し方: `EVENTNEWS_VETO_JUDGED_NAMES=off`。有効の間に統合した組は、統合の戻し (`eventnews_merge_undo`) で戻せる。
- 完了の条件: 実験の線を満たして `1` にし、守りを満たすこと。満たさなければ `off` にして、この節に結果を書いて閉じる。
- 利用者の判断: 線を満たしたら有効にするか。推奨は有効にする。
- コミット: `feat(eventnews): shadow veto lift when member victim names are judged same` → `feat(eventnews): lift victim veto on judged-same member names`

## AN-21 台帳の自動割当が関門を通らずに証拠になる
- 重大度・規模: HIGH・S　依存: なし
- 順: 分析の段で最初に入れる。台帳を読み比べる IS-03・IS-10・IN-10 の標本は、この有効化の後の更新から取る (証拠の母集団が変わる)。
- 現状 (12-27): 関門 (`assessment/stateful.py:519 _apply_assign_gate`) は本番の総括の run (`:1247`) にだけある。毎時の収集の後の割当 `refresh_ledger_assignments` (`:866-921`、呼び手 `synthesis/auto_trigger.py:125`) は、規則 (anchor / nation / token) の一致をそのまま `record_assignment` する。14 日で関門なしの割当は 736 件 (111 run)、関門が見たのは 40 件 (落としたのは 33 件)。後の run は割当済みの記事を未読として評価に回すので (`:1262-1270`)、関門に戻らない。
- 影響の実測: 30 日に動いた事象の情勢の証拠 (母集団 13,639) の無作為 100 件は、別の出来事・別の話題が 51% (41〜61%)。14 日の規則の割当 (弱い印なし 782 件) の無作為 80 件は 41% (31〜52%) が別件。そのうち nation と token は約 8 割が別件、anchor は約 3 割。関門が弱いと印を付けた行は 28 件中 24 件が本当に別件。
- 原因: 関門を追加したとき、軽い割当の経路を変えなかった。
- 変更:
  1. `assessment/stateful.py:866` — `refresh_ledger_assignments` を `async def` にする。ループでは `record_assignment` せず、`new_by_sid: dict[str, list[str]]`、`assigned_by_aid: dict[str, str]`、`art_keys_by_id: dict[str, ArticleKeys]`、`sit_by_id` に集める。
  2. ループの後に `_apply_assign_gate(new_by_sid=…, assigned_by_aid=…, unassigned=[], pool_by_id={記事 id: 記事}, situation_titles={r.situation_id: r.title}, repo=repo, art_keys=art_keys_by_id, sit_keys={k.row.situation_id: k for k in sit_keys}, store=store)` を呼ぶ。
  3. 残った組だけを `record_assignment` し、`_reactivate_if_dormant` と `touch_situation` をその組の情勢に行う。落ちた記事は割当済みにしないので、次の総括の run で未割当として扱う。
  4. 呼び手 `synthesis/auto_trigger.py:128` を `await` にする。
  5. 埋込が作れないときは `_apply_assign_gate` の既定どおり割当を残す。
  6. 影の段: 旗 `LEDGER_REFRESH_GATE` (code_default shadow、prod_expected shadow、values off|shadow|1、state shadow、decide_by 2027-01-15、evidence_source `shadow_event:ledger_refresh_gate_would_drop`、judge_cmd `manual: 本書 AN-21`。`config/runtime_flags.yaml` と `shadow_event_sink.py` の許可リストに登録)。`shadow` は関門を呼んで結果を使わず、全件を今どおり `record_assignment` し、落ちるはずの組を event `ledger_refresh_gate_would_drop` `{situation_id, article_id}` に書く。`1` のときだけ 3 のとおり落とす。
  7. 有効化の前の測定: 影を 3 日 (約 150 件) 流し、落ちるはずの組と残る組を md5 順に 40 件ずつ、事象の情勢の題名と記事の見出しで読む。合格 = 落ちる組の 75% 以上が別件、かつ残る組の別件の率が全体より 10 ポイント以上低い。不合格なら有効にせず、nation と token の規則を外す案を同じ記録で測る。
- データの移行: コードだけでは過去の行は変わらない。過去の分は利用者の承認の後 (`psql` には `SET statement_timeout='20s';` を先に流す) に `docker exec -w /app kuebiko python scripts/mark_weak_evidence.py` (件数だけ) → `--apply`。戻し方は出力の時刻で `UPDATE situation_evidence SET weak_at=NULL WHERE weak_at=…`。印の最後は 11-18 なので、その後の行は未採点。
- テスト: `tests/unit/test_stateful_ledger.py:798, :1051` を `await` にする。`::test_refresh_assignments_drop_gated_rule_match` (旗が 1 なら関門が落とす組は証拠にならない)、`::test_refresh_shadow_records_but_keeps`、`::test_refresh_keeps_assignment_when_embedding_fails`。
- 確認: `uv run pytest tests/unit/test_stateful_ledger.py -q`。配備後、`assign_gate` のログが毎時出て、`situation_evidence` の anchor/nation/token の追加が減る。
- 戻し方: `LEDGER_REFRESH_GATE=off`。
- 完了の条件: 有効化の後 7 日の規則の割当から 80 件を同じ読み方で判定し、別件が 41% から 20% 以下になる。届かなければ nation と token の規則を事象の情勢から外す案を判断する (関門なしでの別件は約 8 割)。
- 利用者の判断: 過去の行に印を付けるか。推奨は付ける (行は消さず戻せる)。
- コミット: `feat(ledger): shadow the assignment gate on the refresh path` → `fix(ledger): apply the assignment gate on the refresh path`

## 作業の順
| 順 | 作業 | 理由 | 配備 | DB 書込 | 旗・設定 (承認) |
|---|---|---|---|---|---|
| 0 | AN-21 割当の関門 (影 → 読み → 有効) | 証拠の質に直接効く。小さく独立 | 要 | (承認後) 弱い印 | `LEDGER_REFRESH_GATE` |
| 0 | AN-20 拒否の解除 (影 → 実験 → 有効) | 独立。GPU 無しで記録が始まる | 要 | - | `EVENTNEWS_VETO_JUDGED_NAMES` |
| 1 | AN-16 語彙の集合 | 後の作業が import する | 要 | - | - |
| 2 | AN-07 (コード → 設定 → 収穫) | 欠落が出ている | 要 | 要 | 設定の版を保存 |
| 3 | M9 の監視 | 以後の変更の効果を測る (jobs の M3 手順 1〜2 の後) | 要 | - | - |
| 4 | AN-06 | 独立。早いほど記録がたまる | 要 | DDL と backfill | - |
| 5 | AN-12、AN-08 | 画面だけで小さい | 要 | - | - |
| 6 | AN-01 (shadow → 読む → 有効) | 再生の根拠がある | 要 | - | `DEDUP_VICTIM_CONFLICT` |
| 8 | AN-05 (列 → digest → focus → solo → search/map → public) | 列が先 | 要 | DDL と backfill | `IMPORTANCE_TIER_CONSUMERS` |
| 10 | AN-04、AN-09a、AN-09b | アイテムの精度の後 | 要 | - | `FOLLOWUP_EVENT`、`SYNTHESIS_POOL_PER_EVENT` |
| 11 | AN-13 (登録簿 → G1-G8)、AN-10 | 他と独立。G は content M13 の土台 (content の作業の順 5) の後。AN-10 は M9(c) と調整 | 要 | - | G ごとの旗 |

番号 7 と 9 は欠番 (AN-02・AN-03・AN-17 は測定が終わり、変更が無い)。ホストの変更は無い。参照のみ: AN-11 (DA-08)、AN-14 (FL-05/06/07)、AN-15 (SF-17)、AN-18 (JB-16)。
