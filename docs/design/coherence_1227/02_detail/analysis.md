# 詳細設計: 分析の連鎖の整合 (AN)

> [全体の整合の立て直し](../README.md) の詳細設計 — 分析の層どうしの整合。概要は [01_overview.md](../01_overview.md)、進める順は [03_procedure.md](../03_procedure.md)、全項目の一覧は [index.md](index.md)、共有する名前と新しい旗・表・スクリプト・所見のキーは [appendix.md](appendix.md)。
> 状態: 設計の提案（未承認）。基準は main `e04164b4`、確認日は 2026-12-27。行番号は目安で、関数名で探す。

## 要約
1. 対象は AN-01〜AN-19 の 19 件と、仕組み M9 の (a) 同一事象・(b) 重要度・(d) 語彙の集合。
2. M9(a) は「事象ニュースのアイテムが同一事象の記録」とし、古い判定は参照するか、役割を限って残す。
3. M9(b) は重要度を「上げるだけ」で統一する。下げる変更は入れない。
4. 2 巡目の調査 の訂正が 4 件ある。AN-01: victim_org 層は 12-25 の変更で主たる被害組織どうしの一致に限られた。最初の変更は content_dedup 層にする。
5. AN-06: 配信時の値は `decision.signals_snapshot` に既にある。AN-10: 台帳の割当プールは取込時刻のままにする。
6. AN-19: `malware_type` は記事・事象の詳細の entity 一覧が読む。書き込み専用ではないので変更しない。
7. 新しい表は作らない (影の記録は `shadow_events`)。列は `articles` に 5 本、`event_items` に 1 本。
8. 本番に入れる順は「記録 → 読んで確かめる → 有効化」。配信と公開に効くものは旗の既定を off か shadow にする。
9. 利用者の判断: AN-05 (昇格の範囲と公開面)、AN-01 (抑止の解除)、AN-07 (critical_infra を含める)、AN-08 (表示の言い換えか宣言か)。
10. 旗はすべて M1 の `flag()` で読み、`config/runtime_flags.yaml` に登録する。監視は M3 の finding で出す。
11. 旗の登録の欄 (M1)。詳細は次の表。shadow の旗のイベント名は `src/ops/shadow_event_sink.py` の許可リストに同じコミットで足す (`dedup_victim_conflict`、`same_event_negative_block`、`same_event_negative`、`followup_event_candidate`、`synthesis_pool_capped`、`content_gate_hit`)。`IMPORTANCE_TIER_CONSUMERS` (既定 '') と `SYNTHESIS_POOL_PER_EVENT` (既定 '0') は state off。`SUMMARY_IDENTIFIER_CHECK` は登録済みで値だけ変える。

| 旗 | code_default / prod_expected | values | state | decide_by | evidence_source | judge_cmd |
|---|---|---|---|---|---|---|
| `DEDUP_VICTIM_CONFLICT` | shadow | off\|shadow\|1 | shadow | 2027-01-15 | `shadow_event:dedup_victim_conflict` | `manual: 本書 AN-01` |
| `SAME_EVENT_NEGATIVE` | shadow | off\|shadow\|1 | shadow | 2027-01-31 | `shadow_event:same_event_negative_block` | `manual: 本書 AN-02` |
| `FOLLOWUP_EVENT` | shadow | off\|shadow\|1 | shadow | 2027-01-31 | `shadow_event:followup_event_candidate` | `manual: 本書 AN-04` |
| `EVENTNEWS_HUB_ORG` (案 B のときだけ) | off | off\|shadow\|1 | off | なし | `none` | `none` |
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

深刻さは triage が high/medium の記事にだけ付く (30 日の確認: low の S2/S3 は 0 件)。そのため実際に変わるのは「level 1 の medium が high になる」だけ (30 日で記事 394 件、約 13 件/日)。

### 監視 (M9a の手順 i)
`run_sameness_monitor(repo, now) -> list[Finding] | None` (jobs M3 の `Monitor.check` の形。`Monitor(name="sameness", …)` を `MONITORS` に登録する)。`run_weekly_fill_rate_audit` (`fill_rate_audit.py:855`) の後段で呼ぶ。key は jobs の予約表に載せた。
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
  - 2 巡目の調査 の「22%」は大半が変更前の行である。status は PARTIAL に訂正する。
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
| pair probe | そのまま。否定を統合の拒否へ (AN-02) | - | - | `same_event_negative` | AN-02 |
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
- 完了の条件: 過去 30 日の 47 件から 30 件を見出しで読み、別事象が 80% 以上なら `1` にする。読むのは 統合の担当、決めるのは利用者。過去データで足りるので shadow の期間は待たない。
- 利用者の判断: 有効化。推奨は「する」。しない場合は shadow のままにし、監視だけ残す。
- コミット: `feat(dedup): record content dedup hits whose victims conflict (shadow)` → `feat(dedup): release content dedup on victim conflict`

## AN-02 pair probe が解除した組を群化が同じアイテムにする
- 重大度・規模: MEDIUM・M　依存: AN-03 の測定
- 現状: 12-12〜12-27 に解除した 261 組のうち同じアイテムは 88 組 (34%)。20 組の読みでは probe が正しいのが約 12-13、群化が正しいのが 3。probe の結果はログ `dedup_pair_probe` (`dedup_pair_probe.py:83 should_release`) にしか残らない。
- 原因: probe の否定を群化が参照しない。
- 変更:
  1. `should_release` — 解除するとき `record_shadow_events` に event `same_event_negative`、payload `{article_id, prior_article_id, p_same}` を書く。
  2. 読みの手順: 同じアイテムになった否定の組を 40 組抜く (新しい順に 1 日 3 組まで)。2 つの見出しと出典だけを読み、「別 / 同じ / 不明」を付ける。読むのは 統合の担当。
  3. 「別」が 85% 以上なら次を実装する (旗 `SAME_EVENT_NEGATIVE=off|shadow|1`、既定 shadow)。
     - `src/eventnews/same_event.py::load_negatives(repo, days=14) -> frozenset[tuple[str,str]]` (順序なしの記事の組)。
     - `src/eventnews/runner.py:564 process_candidates` に引数 `negatives: frozenset[tuple[str,str]] = frozenset()` と `negatives_enforce: bool = False` を足す。`grouping.assign_article` の呼び出し直前に、`snapshot_list` から「`member_ids` に候補記事との否定の組があるアイテム」を除く (enforce のときだけ)。shadow は除かず、割当先がそのアイテムだったときに event `same_event_negative_block` を書く。毎時の呼び手 (`eventnews_hourly_job.py`) が `load_negatives` を渡す。
     - `src/ui/services/eventnews_merge_job.py:426` — `load_cannot_link` の結果に、否定の組を含むアイテム対を足す。
- データの移行: なし。
- テスト: `tests/unit/test_eventnews_runner.py::test_negative_pair_blocks_join`、`…::test_negative_shadow_does_not_block`。
- 確認: shadow 14 日で `same_event_negative_block` の件数を見て、20 件を読む。
- 戻し方: `SAME_EVENT_NEGATIVE=off`。
- 完了の条件: 40 組の判定が記録され、実装するかしないかが決まる。85% 未満なら実装せず閉じる。
- 利用者の判断: なし。
- コミット: `feat(dedup): persist pair-probe negatives` → `feat(eventnews): honour pair negatives on join and merge`

## AN-03 群化が共有の CVE や委託先で別の被害者を束ねる
- 重大度・規模: HIGH・L (測定は S)　依存: なし
- 現状: 48 時間内に 2 通配信した同じアイテムの組 20 件のうち 8 件が別の出来事。`blocked_by_different_victims` (`grouping.py:184`) は、片方に被害組織が無い場合と、委託先が両方に入る場合に働かない。どちらが主因かは未測定。
- 原因: 名前や CVE の共有だけで参加できる経路がある。
- 変更 (測定):
  1. `scripts/measure_overmerge.py` (新規・読み取りのみ)。母集団 2 つを出す。(a) 30 日に配信 2 通以上のアイテム 30 件。(b) メンバーの被害組織の集合が 2 種類以上あるアイテムから無作為 30 件。
     ```sql
     SET statement_timeout='20s';
     SELECT m.item_id, m.article_id, m.join_signal, m.joined_at,
       (SELECT string_agg(e.value,'|') FROM article_entities e
         WHERE e.article_id=m.article_id AND e.entity_type='victim_org') victims
     FROM event_item_members m WHERE m.item_id = ANY(:ids) ORDER BY 1,4;
     ```
     `join_signal='retro_merge'` のメンバーは `event_merge_decisions.edges_json` を併記する。
  2. 誤結合 1 件ごとに分類する: A「片方に被害組織が無く CVE で結合」、B「委託先などの共通の組織で被害が重なる」、C「その他」。
  3. 選ぶ規則: A が誤結合の 60% 以上なら案 A、B が 60% 以上なら案 B。どちらでもなければ変更しない。
- 変更 (案 A): `grouping.py:209 edge_is_allowed` — 共有の型が `{"cve"}` だけで、被害組織が片側にだけあるときは `cos >= CVE_ONE_SIDED_VICTIM_COS` (新しい定数 0.80) を要求する。
- 変更 (案 B): 辞書は作らず構造で判定する。`blocked_by_different_victims(cand, member, hub_orgs: frozenset[str] = frozenset())` にして、両側の集合から `hub_orgs` を引いてから比べる。`hub_orgs` は窓内で「一緒に現れる他の被害組織の集合が 3 種類以上」の組織。runner がメンバーから計算して渡す (`merge.py:220` も同じ引数を渡す)。
- データの移行: なし。過去のアイテムは分割しない。
- テスト: `tests/unit/test_eventnews_grouping.py::test_cve_only_one_sided_victim_needs_higher_cos` (A) または `…::test_hub_org_does_not_count_as_same_victim` (B)。
- 確認: 同じ 60 件を新しい規則で判定し直す (runner の replay 経路)。
- 戻し方: コミットの revert (旗 `EVENTNEWS_HUB_ORG=off|shadow|1`、既定 off を案 B に付ける)。
- 完了の条件: 誤結合が半分以下になり、正しい結合の喪失が 5% 以下。まとめ記事が関連として残るのは誤りに数えない。
- 利用者の判断: なし (測定の結果で決まる)。
- コミット: `test(eval): measure over-merge causes` → `fix(eventnews): …(A か B)`

## AN-04 同じ出来事が 2 回通知される
- 重大度・規模: MEDIUM・M　依存: AN-03 (アイテムの精度)、AN-01
- 現状: 48 時間内の重複通知は alert 22 件 (30 日)。読んだ 20 件のうち 12 件は本当に同じ出来事で、24 時間を超えた同じ被害者の続報が多い。続報の印は `followup_detection.annotate_followup` (`:38`) が dedup_key の一致か cos 0.88 で付ける。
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
- 確認: shadow 14 日で 30 件以上を集め、見出しを読む。
- 戻し方: `FOLLOWUP_EVENT=off`。
- 完了の条件: 30 件の 80% 以上が同じ出来事なら 1 にする。
- 利用者の判断: なし。抑止に進む場合は別の判断にする (推奨は進まない)。
- コミット: `feat(followup): shadow event-based follow-up detection` → `feat(followup): mark event follow-ups`

## AN-05 重要度の語彙が面ごとに違う
- 重大度・規模: HIGH・L　依存: M9, M1
- 現状: 移行は配信ルール (M3b)・脆弱性の注目度・facet で止まっている (`docs/importance_relevance_redesign.md` 付録 A)。30 日の事象で、level 1 (S3・関連あり) なのに high でないものが 244 件 (うち公開面に出ていないもの 156 件)。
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
| 安全網 | `jp_victim_floor.py:56`、`pipeline/filters.py:296,501`、`geo_rescue_v2.py`、`triage_shadow.py`、`triage_reuse.py` | 取込時の triage | **変えない** (この時点で V2 が無い) | - |
| 群化 | `eventnews/runner.py::_max_importance:148`、`state.py::decide_arrival:172`、`ci_posture.py:220` | triage | **変えない** (空文字の不具合は AN-11) | - |
| 表示 | `api/eventnews.py:677,842`、`articles_feed.py:319,470,600,769`、`pages.py`、`v1.py:239`、`stix/*`、`discord_publisher.py:534,655,725,861` | triage (level は別に返している) | **変えない**。画面は `LevelBadge` が level を出す | - |
| 書き手 | triage、`grok/jsonl_to_briefings.py:339`、`ransomware_ingest`、`briefing.py`、`persistence.py:149` | - | 変えない | - |
| 対象外 | 運用通知の重要度 (`source_health`、`prompt_governance`、`repo_ops_notices`)、SIR の `target_importance` (`pir/compiler.py`) | 別の概念 | 変えない | - |

  6. `tests/unit/test_importance_consumers.py::test_every_importance_reader_is_classified` — 上の grep の式で `src/` を走査し、`tests/fixtures/importance_consumers.yaml` に無い「ファイル::関数」があれば失敗する。
- データの移行: 退避は不要 (新しい列)。
  ```sql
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
  2. `briefing.py` (`decide_channel` の直後の `new_metadata`、約 `:1485`) — `"routing_snapshot": {k: decision.signals_snapshot.get(k) for k in ("severity","severity_basis","jp","relevant")}` を足す。
  3. `persistence.py:236-239` — `routing_rule_id` と同じ形で取り出し、`ArticleRecord` に渡す。
  4. `storage/records.py:193`、`repo_articles.py:91,140`、`row_mappers.py:201` に 4 列を足す。
  5. `ui/api/articles_feed.py::get_article_detail` (約 `:600`) — `"routing_snapshot": {"severity":…, "relevant":…, "jp":…, "level": importance_level(…)}` (値が無ければ null)。公開面の書き出し (M6 の許可リスト) には入れない (手順 6 で型を足すので、surfaces の契約テストの `OMITTED` と `mirror_drop.json` に理由つきで載せる)。
  6. `frontend/src/api/article.ts` に型を足す。`pages/article/ArticleReadView.tsx:254` の配信理由の行に、`routing_snapshot.level` が現在の `level` と違うときだけ「配信時: <levelLabel>」を出す。
- データの移行:
  ```sql
  UPDATE articles a SET routing_severity=s.severity, routing_severity_basis=s.severity_basis,
         routing_jp=s.jp, routing_relevant=s.relevant
  FROM (SELECT DISTINCT ON (article_id) * FROM routing_v2_shadow ORDER BY article_id, id DESC) s
  WHERE s.article_id=a.article_id AND a.routing_severity IS NULL;
  SELECT count(*), count(*) FILTER (WHERE routing_severity<>'') FROM articles WHERE routing_severity IS NOT NULL;
  -- 12-27 時点の元データは 21,035 記事 (深刻さが空でないもの 10,091)。同程度になれば完了
  ```
- テスト: `tests/unit/test_persistence_routing_snapshot.py::test_snapshot_saved_with_article`、`ArticleReadView.test.tsx` の「違うときだけ出る」。
- 確認: 配備後の新しい alert の行で 4 列が非 NULL。
- 戻し方: コミットの revert。列は残してよい。
- 完了の条件: alert の新規行の 100% に値がある。
- 利用者の判断: なし。
- コミット: `feat(routing): persist routing-time importance values` → `feat(ui): show routing-time level when it differs`

## AN-07 重要インフラ (critical_infra) が常設の問いの証拠から漏れる
- 重大度・規模: HIGH・M　依存: AN-16
- 現状: `_CANONICAL_TO_NISC` (`nisc_sectors.py:41`) に `critical_infra` が無い。これを (1) `standing.py:256 is_ci_sector` と (2) `question_frame.py:309-314` の条件の生成が使う。保存済みの問い 6 件 (standing_questions v6) の分野の一覧にも無い。`transportation` は canonical でないので一致しない。30 日で 185 記事。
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
- データの移行: 退避 `SELECT value_json FROM app_config_versions WHERE config_key='standing_questions' ORDER BY version DESC LIMIT 1;` をファイルに保存 → 5 → 6。確認 `SELECT situation_id, count(*) FROM situation_evidence WHERE added_at::timestamptz>now()-interval '1 hour' GROUP BY 1;`。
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
- 原因: 観測値を依存関係として表示している。
- 変更 (推奨: 言い換え):
  1. `frontend/src/pages/config/SirDefinitionsView.tsx:105` — 「証拠が重なる問い {n} 件」にする。`:139` の確認文も「この SIR に該当する記事を証拠にしている問いが {n} 件ある」にする。
  2. `cti/definition_usage.py::sir_usage` の docstring を「参照」でなく「証拠の重なり」に直す。
- データの移行: なし。
- テスト: `SirDefinitionsView.test.tsx` に文言の確認を 1 件足す。
- 確認: `cd frontend && npx tsc --noEmit && npx vitest run`。
- 戻し方: revert。
- 完了の条件: 画面に「参照している問い」が無い。
- 利用者の判断: 言い換え (推奨) か、問いの定義に `sir_ids` を持たせて宣言にするか。後者は起草画面・保存形式・移行が要り M になる。
- コミット: `fix(ui): describe SIR-question link as evidence overlap`

## AN-09 台帳・事象・総括が同じ記事を別々に数える
- 重大度・規模: MEDIUM・S/M/L (3 作業)　依存: AN-03
- 現状: active な情勢の証拠 10,636 件中 9,410 件がアイテムに属する。アイテムの 12% が 2 本以上の情勢に入る。総括の pool (`synthesis/generator.py:105-175`) は 4,630 行で約 2,698 事象。
- 原因: 台帳は事象の層より前に作られ、事象を参照しない。

### AN-09a 件数の表示を事象単位にする (S)
- 変更:
  1. `synthesis/grounded/estimate.py:125` 付近の `Estimate` に `event_by_article: Mapping[str, str] = field(default_factory=dict)` を足し、組み立て (`stateful.py:1184` を含む `build_estimate_stateful`) で `repo.event_roots_by_article(証拠の id)` を入れる。
  2. `render.py:76 _source_caveat` — 「接地証拠 N 件」を「接地証拠 N 件 (M 事象)」にする。M は `count_events`。確度の計算は変えない。
  3. `ui/api/situations.py:76` — `event_count` を足す。画面は `evidence_count` の横に出す。 型に欄を足すので M6 の許可木にも足す。
- テスト: `tests/unit/test_synthesis_render.py::test_source_caveat_reports_event_count`。
- 戻し方: revert。
- コミット: `feat(synthesis): report distinct events next to evidence count`

### AN-09b 総括の pool を事象あたり 3 件にする (M)
- 変更: `_build_high_importance_cross_axis` — `SYNTHESIS_POOL_PER_EVENT` (int、既定 0 = 無効、有効値 3) が正なら、SQL の LIMIT を 2 倍にして取り、`cap_per_event(..., per_event=3)` の後に `limit` 件へ切る。落とした件数を event `synthesis_pool_capped` `{input, kept}` に書く。呼び手 (`ledger.py:455`、`stateful.py:887,1184`、`grounded/pipeline.py:83`、`generator.py:632`) は変えない。重複記事は捨てない (10-02 の方針: 続報の新事実を分析に残す)。
- 測定: 同じ週の総括を有効と無効で 2 回作り (本番の外)、主要判定の数・確度・引用した媒体数を並べて読む。事象の欠落が無ければ 3 にする。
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
- 変更: M9 の「M9(c) への要求」の表に合わせる。2 巡目の調査 の訂正: 台帳の割当と standing の収穫は取込時刻のままにする。事象時刻にすると遅れて届いた記事が割り当てられない。変える対象は集計の面 (`digest/trend_aggregator.py:108`) で、data の `population()` を使う。
- データの移行: なし。
- テスト: `tests/unit/test_event_time_anchor.py` に `trend_aggregator` の関数を追加する。
- 確認: `uv run pytest tests/unit/test_event_time_anchor.py -q`。
- 戻し方: revert。
- 完了の条件: 表の 4 分類のどれかに全 reader が入る。
- 利用者の判断: なし。
- コミット: `fix(digest): anchor trend counts on event time`

## AN-11 重要度が空の事象
- 重大度・規模: LOW・S　依存: DA-08 (data が仕様を持つ)
- 事実: `_max_importance` (`runner.py:147`) は未知と low を同順位にし、統合と取消 (`eventnews_merge_job.py:531`、`eventnews_merge_undo.py:69`) が `""` から始めるため low だけの事象が `""` のまま残る (311 件)。修正と backfill は DA-08 に書く。

## AN-12 材料不足の SIR の Spotlight が古いまま最新に見える
- 重大度・規模: MEDIUM・S　依存: なし
- 現状: `_KEY_EVENTS_MIN=5` (`spotlight/generator.py:40`) 未満は生成しない (14 日で 51 回)。`apt_leak` は 09-03、`emergency_alerts` は 11-10 が最新。`PirDetailPage.tsx:200-215` は生成日時だけを出す。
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
- 完了の条件: 古い 4 件の画面に理由が出る。
- 利用者の判断: なし。
- コミット: `feat(spotlight): show why a spotlight is stale`

## AN-13 生成物ごとの関門がそろっていない
- 誘発の除去との関係: 誘発の除去 (M14) が元を直す。本節の登録簿は backstop の一覧として残す。元の直しの台帳は `config/inducements.yaml` (別のファイル)。
- 重大度・規模: MEDIUM・M (登録簿) + 各 S　依存: content M13 の土台 (新しい検査器の枠は content が持つ)。事象ニュース・要約・Spotlight・台帳の content の検査器は M13 の移行の順 4 でこの登録簿に書き込む
- 現状: 関門は失敗が起きた生成物の中に作られた。登録簿は無い。2 巡目の調査 の訂正: Grok の要約は `_summarize_and_build` (`grok_convert.py:26`) を通るので記事の要約と同じ関門を通る。
- 登録簿 (記号: 済 = 既存の関門、要 = 不足、- = 対象外):

| Step | 識別子の捏造 | 数値・日付 | 裏付けのない主張 | 主語 | 反復 | 丸写し | 言語・形式 |
|---|---|---|---|---|---|---|---|
| ARTICLE_SUMMARY | 要 (G1) | 済 `recap_event_date` | 済 title_grounding・denied clamp | 済 country gates (subject_harm は shadow) | 済 `summary_runaway` | - (内部表示) | 済 tail cut・meta guard |
| ARTICLE_TRANSLATE | 済 `translation_fidelity` | 済 (記録) | - 原文に拘束 | - | 済 echo | - 翻訳 | 済 `script_leak` |
| EVENT_NEWS | 済 `identifier_gate` | 済 quantities | 済 `v8_gate`・`discrepancy_check` | 済 v8・entity gate | 済 list_dedup | 済 verbatim | 済 draft_fixes |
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
  - G6: `spotlight_number` (`SPOTLIGHT_NUMBER_CHECK`、PIR_SPOTLIGHT、wrong_number)。`generator.py:564` の隣で `find_suspicious_numbers(prompt, generated_text)`。content CT-11 の `spotlight_citation` と同じ呼び出し位置の近くに置く。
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

## AN-14 旗が登録簿と違う・効かない
- 重大度・規模: MEDIUM・S　依存: FL-05/06/07 (flags が持つ)
- 事実: `EVENTNEWS_STALE_REGEN=1` (FL-06)、`SUBJECT_HARM_GATE=shadow` (意図的、FL の表)、`EVENTNEWS_ENTITY_GATE` は v9-slim で読まれない (FL-07)。仕様は flags の文書に書く。

## AN-15 PIR と SIR の呼び方が混ざる
- 重大度・規模: LOW・S　依存: SF-17 (surfaces が持つ)
- SF-17 の対象に次を足す: `ui/api/config_history.py:34`、`ui/api/product_routing.py:30`、`ui/services/file_catalog.py`、`ui/api/pir.py` と `spotlight.py` のエラー文、`fill_rate_audit.py:966`、`frontend/src/pages/QuestionsPage.tsx:311`。

## AN-16 注視国の集合が複数の場所にある
- 重大度・規模: LOW・S　依存: なし
- 現状: 同じ 4 か国の定義が 7 ファイルにある。値は一致している。
- 原因: 共通の定義が無い。
- 変更:
  1. `src/cti/vocab_sets.py`:
     ```python
     ADVERSARY_NATION_ORDER: tuple[str, ...] = ("cn", "ru", "kp", "ir")   # ML の列の順。変えない
     ADVERSARY_NATIONS: frozenset[str] = frozenset(ADVERSARY_NATION_ORDER)
     WATCHED_NATIONS: frozenset[str] = frozenset(n.upper() for n in ADVERSARY_NATION_ORDER)
     ```
  2. 置換: `cti/importance_v2.py:71` と `cti/ingest_relevance.py:37` → `WATCHED_NATIONS` を import (同じ名前で再 export)。`ui/services/situation.py:55`、`cti/actor_roles.py:20`、`cti/threat_actor_doctrine.py:24` → `ADVERSARY_NATIONS`。`ui/services/overview.py:64` → `ADVERSARY_NATION_ORDER`。`synthesis/grounded/detect_features.py:55` → `(*(n.upper() for n in ADVERSARY_NATION_ORDER), "JP")`、`:61` → `ADVERSARY_NATION_ORDER`。
  3. 対象外: `tools/hostile_hosts.py:40,43` (取得先の遮断で別の概念)、`assistant/tools.py:32` (LLM への引数の説明文)。
- データの移行: なし。
- テスト: `tests/unit/test_vocab_sets.py::test_ml_column_order_is_fixed`、`…::test_no_other_adversary_nation_literal` (`src/` を走査し、4 値を全部含む集合の literal が `vocab_sets.py` と `hostile_hosts.py` 以外に無いこと)。
- 確認: `uv run pytest tests/unit/test_vocab_sets.py tests/unit/test_detect_features*.py -q`。
- 戻し方: revert。
- 完了の条件: テストが成功。
- 利用者の判断: なし。
- コミット: `refactor(cti): single definition of adversary nations and CI sectors`

## AN-17 ML の群化と LLM の影の判定の不一致
- 重大度・規模: MEDIUM・S (測定)　依存: AN-03
- 現状: ML 参加 6,664 組のうち LLM が別とするのは 2,248 組 (34%)。組は読んでいない。
- 原因: 未確定。
- 変更: `event_pair_shadow` から (ml_joined=1, llm_same=0) を 40 組、(ml_joined=0, llm_same=1) を 20 組、新しい順に 1 日 3 組まで抜き、見出しと出典で判定する。ML の誤りが 40 組の 3 割以上なら、AN-03 の案と同じ 60 件の replay にこの組を足して評価する。再学習はしない。
- データの移行: なし。テスト: なし (測定)。
- 確認: 判定の表が残る。
- 戻し方: 不要。
- 完了の条件: 不一致の内訳が記録される。
- 利用者の判断: なし。
- コミット: なし (記録は評価の文書に 1 件 `docs: record ML/LLM grouping disagreement reading`)

## AN-18 送れなかった運用通知が再送されない
- 重大度・規模: LOW・S　依存: JB-16 (jobs が持つ)
- 事実: `ops_notify.py:74-120` は `sent=False` で保存するだけで読み手が無い。仕様は JB-16 に書く。

## AN-19 entity_type `malware_type` の読み手
- 重大度・規模: LOW・対応なし
- 2 巡目の調査 の訂正: 記事詳細と事象詳細の entity 一覧が表示する (`fill_rate_audit.py:329` の注、10-29 の調査)。書き込み専用ではないので変更しない。

## 作業の順
| 順 | 作業 | 理由 | 配備 | DB 書込 | 旗・設定 (承認) |
|---|---|---|---|---|---|
| 1 | AN-16 語彙の集合 | 後の作業が import する | 要 | - | - |
| 2 | AN-07 (コード → 設定 → 収穫) | 欠落が出ている | 要 | 要 | 設定の版を保存 |
| 3 | M9 の監視 | 以後の変更の効果を測る (jobs の M3 手順 1〜2 の後) | 要 | - | - |
| 4 | AN-06 | 独立。早いほど記録がたまる | 要 | DDL と backfill | - |
| 5 | AN-12、AN-08 | 画面だけで小さい | 要 | - | - |
| 6 | AN-01 (shadow → 読む → 有効) | 再生の根拠がある | 要 | - | `DEDUP_VICTIM_CONFLICT` |
| 7 | AN-02 の記録、AN-03 と AN-17 の測定 | アイテムの精度が 8-10 の前提 | 記録のみ要 | - | - |
| 8 | AN-05 (列 → digest → focus → solo → search/map → public) | 列が先 | 要 | DDL と backfill | `IMPORTANCE_TIER_CONSUMERS` |
| 9 | AN-03 の修正、AN-02 の適用 | 7 の結果で決まる | 要 | - | 旗 |
| 10 | AN-04、AN-09a、AN-09b | アイテムの精度の後 | 要 | - | `FOLLOWUP_EVENT`、`SYNTHESIS_POOL_PER_EVENT` |
| 11 | AN-13 (登録簿 → G1-G8)、AN-10 | 他と独立。G は content M13 の土台 (content の作業の順 5) の後。AN-10 は M9(c) と調整 | 要 | - | G ごとの旗 |

ホストの変更は無い。参照のみ: AN-11 (DA-08)、AN-14 (FL-05/06/07)、AN-15 (SF-17)、AN-18 (JB-16)。
