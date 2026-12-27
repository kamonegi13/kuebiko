# surfaces 詳細設計 (基準: main e04164b4)

> [全体の整合の立て直し](../README.md) の詳細設計 — 画面と公開面。概要は [01_overview.md](../01_overview.md)、進める順は [03_procedure.md](../03_procedure.md)、全項目の一覧は [index.md](index.md)、共有する名前と新しい旗・表・スクリプト・所見のキーは [appendix.md](appendix.md)。
> 状態: 設計の提案。基準は main `e04164b4`、確認日は 2026-12-27。行番号は目安で、関数名で探す。

## 要約 (10 行)
1. 対象は SF-01〜SF-34 の 34 項目。全項目に節がある。
2. 仕組みは M6 (許可リストの投影と遠隔 write の分類) と M7 (静的版の能力と「エラーは空でない」) を全部指定した。
3. 最初に入れるのは SF-01/02 の 1 コミット (本番の公開面に出ている項目を落とす)。デプロイ (配信) が要る。並べて SF-29 (運用版の channel 絞り込みが無効) と SF-34 (写しが分析専用の行を公開) を入れる。
4. SF-03 は「遠隔編集を撤去する」で決定し (2026-12-27)、全部指定した。
5. M6 の許可リストは付録の JSON をそのままファイルにする。空配列だった欄は型と本番の応答で確定して付録に足した。実装時の再確認の手順も書いた。
6. 利用者の判断は決定済み (2026-12-27、[04_decisions.md](../04_decisions.md) §1)。配備・配信・削除・`.env` の変更の承認は実行のときに別に取る。
7. 2 巡目の調査の訂正: `components/charts` は使われている (削除しない)。`db_stats.articles` は公開版のウィジェットが読む (残す)。
8. 本番への配信・古い配信の削除・`.env` の行の削除は利用者の操作。SF-19 は変更なし (2 巡目の調査の指摘が誤り)。`PIR ブリーフ` の文言は正しいので変えない (2 巡目の調査の訂正)。
9. 参照行番号は e04164b4 のもの (175 か所を行の中身と照合済み)。
10. 全ての変更は `uv run pytest tests/unit`、`cd frontend && npx tsc --noEmit && npx vitest run` を通す。

---

## M6 の仕様 (許可リストの投影と遠隔 write の分類)

### 目的
公開面に出る項目を「書いたものだけ」にする。新しい欄は自動で落ちて、記録が残る。遠隔 write はすべての write 経路が分類されていることをテストで保証する。

### 構成
| ファイル | 中身 |
|---|---|
| `src/export/__init__.py` | 空 |
| `src/export/projection.py` | 投影関数と報告 |
| `src/export/mirror_allow.json` | アドバンスドの family ごとの許可木 (付録 A) |
| `src/export/public_allow.json` | 標準面の family ごとの許可木 (付録 A の `public:*`) |
| `src/export/families.json` | family 名 → 正規表現 (書き出し元 endpoint またはファイル) |
| `src/ui/write_policy.py` | write 経路の分類表 (下記) |

`config/` には置かない。UI の「設定ファイル」タブから編集できてしまうからである。

### インターフェース
許可木の形。キーは項目名である。値は `true` (スカラ、スカラの配列、空の dict/list を通す)、dict (子の許可木。配列は透過し、各要素に同じ木を当てる)、`"**"` (部分木を丸ごと通す。禁止項目の関門は別に当たる)。キー `"*"` はデータがキーになる dict の全キーに当たる。

```python
# src/export/projection.py
AllowTree = Mapping[str, "bool | str | AllowTree"]

@dataclass(frozen=True)
class Projected:
    payload: Any                 # 新しい構造 (入力は変えない)
    dropped: Mapping[str, int]   # "family:path.to.key" -> 件数

def project(payload: Any, tree: AllowTree, *, family: str) -> Projected: ...
def load_allowlist(name: Literal["mirror", "public"]) -> Mapping[str, AllowTree]: ...
def family_of(endpoint: str) -> str:  # families.json を上から照合。無ければ UnknownFamilyError
```
規則。
- dict のキーが木にも `"*"` にも無ければ落とし、`dropped["family:path"]` を 1 増やす。
- 値が `true` の場所に dict が来たら、その中の全キーを未知として落とす。空 dict はそのまま通る。
- 値が dict の場所にスカラや `null` が来たら、そのまま通す。
- 配列は要素ごとに同じ木を当てる。
- `family_of` が失敗したら書き出しを止める (`SystemExit`)。新しい endpoint は family を足さないと出ない。

`scripts/export_mirror.py` の変更。
- `_gate(payload, where)` (l.~447) を `_gate(payload, where, family)` にする。先頭で `projected = project(payload, ALLOW[family], family=family)` を呼び、`_DROPPED` (module の `collections.Counter`) に足してから、現行の関門 (`_strip_forbidden` 以降) を当てる。現行の禁止項目の関門は残す (二重にする)。
- `_write(path, payload)` を `_write(path, payload, family)` にする。
- 呼び出し元は次の全部である: REFERENCE_ENDPOINTS のループ (l.~702)、runtime-flags、channels、SCREEN_ENDPOINTS のループ、actor の 3 本、nation の 2 本、geo/country、pir の 2 本、spotlight、daily-briefs、articles.json、article detail、eventnews detail、eventnews.json、meta.json。family は endpoint 文字列から `family_of(ep)` で引く。ファイル名の family は `articles.json`・`eventnews.json`・`meta.json`・`shard:article-detail`・`shard:eventnews-detail` である。
- **束の family**: 許可木の `shard:*-detail` は束全体の形 (`kind, shard, count, items.item…`) である。`_gate` は 1 件ずつ当てるので、投影は `ALLOW["shard:article-detail"]["items"]["item"]` を使う。`_write_shards` は投影しない。

`scripts/export_public_site.py`: `_write(path, payload)` を `_write(path, payload, family)` にする。`jsonable_encoder` の後に `project` を当てる。呼び出しは `index.json`=`public:index.json`、`news/{id}.json`=`public:news/{id}`、`search.json`=`public:search.json`、`map.json`=`public:map.json`、`meta.json`=`public:meta.json`。`_INDEX_FIELDS` と `_assert_index_fields_present` は残す (欠落の検査で、役割が違う)。

`families.json` の内容 (正規表現、上から照合)。`/api/v1/intel-graph/threats/actor/{id}` のような `{id}` の family は `^/api/v1/intel-graph/threats/actor/[^?]+` で引く。順序は具体的なものを先に置く: `…/daily-briefs/\d+` → `…/daily-briefs`、`/api/v1/pir/dashboard/overview`、`/api/v1/pir/options`、`/api/v1/pir/[^/?]+/kpi`、`/api/v1/pir/[^/?]+`、`/api/v1/pir`、`/api/v1/actors/observed-summary`、`/api/v1/actors/[^/?]+/history`、`/api/v1/actors/[^/?]+/situations`、`/api/v1/actors`、`/api/v1/spotlight/[^/?]+`、`/api/v1/spotlight`、`/api/v1/geo/country/[^/?]+`、`/api/v1/intel-graph/synthesis/by-nation`、`…/synthesis`、`…/situation/nations`、`…/situation`。残りは `^<family>(\?|$)`。

### 未知キーの扱い
落とす。件数を数える。書き出しの最後に 1 行ずつ出す: `export_unknown_key family=… path=… count=…` (stderr)。`data/export_report_<mirror|public>.json` に `{"generated_at", "dropped": {...}}` を書く (配信しない場所)。M3 の finding `surfaces.export_unknown_key` を出す。severity は `warn`、条件は `dropped` が空でないこと、detail は `family:path` の先頭 10 件と件数だけ (値は入れない)。書き出しはホストで動くので、finding はホストから直接 DB に書かない。report ファイルを full instance の monitor (`src/ops/monitors/surfaces.py`、新規。jobs M3 の `Monitor`) が日次ハートビートで読んで finding を出す (`data/` はコンテナにマウント済み)。空になれば `resolved_at` を入れる。

意図して落とすキー (下の表) は `intentional` として数えない。`src/export/mirror_drop.json` に `{"family": ["path", …]}` で持ち、`dropped` から除く。

| family | path | 理由 |
|---|---|---|
| shard:article-detail | items.item.note | private (個人の作業メモ) |
| shard:article-detail | items.item.article.discord_message_id / discord_channel_id | operational (投稿先の id) |
| shard:article-detail | items.item.article.routing_rule_id / routing_rule_label / routing_reason | operational。画面は読まない (grep 済み) |
| shard:article-detail | items.item.article.extraction_failure_reason / body_source | operational。画面は読まない |
| /api/v1/dashboard/summary | db_stats の `articles` 以外、summary.total_runs / extract_failure_rate / stump_body_rate | operational。HoldingsWidget は公開版で `articles` だけ読む (holdings.tsx `HOLDING_ITEMS`)。他は画面が読まない |
| /api/v1/feed-options | feeds.count | operational (収集量) |
| /api/v1/pir | pending_draft_count | operational (承認待ちの状態) |
| /api/v1/pir/{id} | metadata.migrated_from / rationale | unused (内部の著述メモ)。PirDetailPage l.140 は無ければ出さない |
| shard:eventnews-detail | items.item.news.dropped_lines | operational (生成の診断) |

`metadata.approved_by_user` は残す。落とすと PirDetailPage が全 SIR に「未承認」を出す。`channels` の `builtin_ids` 等は空のスタブで、そのまま残す。事象詳細の `items.item.note` は AI 生成の定型の注意書きなので残す。

### 型との契約テスト
`frontend/src/api/staticContract.test.ts`。TypeScript の compiler API (`typescript` は devDependency) で、family ごとの型を読む。対応表はテスト内の定数 `FAMILY_TYPES: Record<family, [file, typeName]>` である。
- types.ts: SnapshotResponse, ThreatsResponse, SynthesisResponse, SynthesisByNationResponse, SituationResponse, NationsResponse, PMESIIResponse, ActorDetail, DailyBriefMetasResponse, DailyBriefDetailResponse, BriefContextResponse
- pages.ts: ActorsResponse, ActorsObservedSummaryResponse, ActorHistoryResponse, ActorSituationsResponse
- geo.ts: CyberMapResponse, SubCountryPointsResponse, TrendResponse, CountryArticlesResponse
- pir.ts: PirListResponse, Pir, KpiResponse, DashboardOverviewResponse, PirOption
- spotlight.ts: SpotlightListResponse, SpotlightSummary / jpci.ts: QuestionsResponse, JpCiBoardResponse, OperatorsResponse
- overview.ts: OverviewData / runs.ts: DashboardSummary / channels.ts: ChannelsResponse / articles.ts: ArticleFeedResponse / article.ts: ArticleDetailResponse / eventnews.ts: EventNewsDetail, EventNewsListItem / publicNews.ts: PublicNewsDetail, PublicMapResponse / search.ts: ActorOption, FeedOption

判定: 型の各プロパティ (再帰。`Record<string, T>` は `"*"`、union は和) が許可木にあること。無い場合は、テスト内の `OMITTED: Record<family, string[]>` に理由コメント付きで載っていること。`OMITTED` の初期値は上の表の path である。逆向き (木にあって型に無い) は失敗にしない。
後の項目が型に欄を足すときは、同じコミットで許可木に足すか、`OMITTED` と `mirror_drop.json` に理由付きで足す。

### 初回の確定手順 (空だった欄)
付録 A は 2026-12-27 の書き出し結果から作り、空だった欄は frontend の型 40 family と本番の応答で足して確定した (付録の冒頭を参照)。実装時に欄が増えている可能性があるので、次を順に行う。
1. 付録 A を `mirror_allow.json` / `public_allow.json` にする。
2. 契約テストを走らせる。型にある欄が足りなければ許可木に足す (判断は不要: 型にあれば足す。上の「落とす表」の欄は足さない)。
3. `uv run python scripts/export_mirror.py --out /tmp/mirror_probe` を本番の full instance に対して走らせる (読み取りだけ)。report の `dropped` を見る。型にあるキーは足す。型に無いキーは落としたままにし、`mirror_drop.json` に理由付きで足す。
4. `dropped` が空になったら終わり。

### 直ちに入れる 1 コミット (M6 より前)
`scripts/export_mirror.py` に関数を足し、article のループ (l.~905) の 1 行を置き換える。
```python
#: 匿名の写しに出さない記事詳細の欄 (個人メモと投稿先の id)
_ARTICLE_PRIVATE_FIELDS = ("discord_message_id", "discord_channel_id")


def _public_article_detail(detail: dict[str, Any]) -> dict[str, Any]:
    article = {k: v for k, v in (detail.get("article") or {}).items() if k not in _ARTICLE_PRIVATE_FIELDS}
    return {**{k: v for k, v in detail.items() if k != "note"}, "article": article}
```
`article_details[aid] = _gate(detail, f"articles/{aid}")` → `article_details[aid] = _gate(_public_article_detail(detail), f"articles/{aid}")`。
`_FORBIDDEN_BODY_KEYS` に `note` は足さない (事象詳細の注意書きと公開ニュースの `note` が止まる)。画面は `note` が無くても動く (`ArticleDetailResponse.note` は任意。型が必須なら `note?:` にする)。
テスト: `tests/unit/test_mirror_anonymous_export.py::test_article_detail_drops_note_and_discord_ids`。
確認: 配信後に `python3 -c` で `data/mirror_dist/data/shards/articles/*.json` を走査し、3 キーの出現が 0 件。

### 配信済みの削除 (利用者の操作)
新しい配信を 1 回出した後に行う (現行の本番配信は削除できない)。`<PAGES_PROJECT>` などは `.env` の値を自分で入れる。
```bash
cd <repo>
set -a; . ./.env; set +a
W="npx --yes wrangler@<deploy_site.sh の WRANGLER_VERSION>"
$W pages deployment list --project-name <PAGES_PROJECT>
# 出力の Id を、最新 (本番) の 1 件を除いて 1 件ずつ
$W pages deployment delete <DEPLOYMENT_ID> --project-name <PAGES_PROJECT> --force
```
固定している wrangler 4.147.0 には `pages deployment delete` がある (パッケージの中身で確認、2026-12-27。`--force` は有効な別名を持つ配信も消す)。版を下げていて無い場合は REST API を使う:
`curl -X DELETE -H "Authorization: Bearer $CLOUDFLARE_API_TOKEN" "https://api.cloudflare.com/client/v4/accounts/$CLOUDFLARE_ACCOUNT_ID/pages/projects/<PAGES_PROJECT>/deployments/<DEPLOYMENT_ID>?force=true"`。
旧ドメイン用の別 project (`<MIRROR_PROJECT>`) にも過去の写しの配信が残る可能性がある。同じ手順で list し、リダイレクトの配信 1 件以外を消す。
確認: list の結果が現行の 1 件だけ。

### 遠隔 write の分類
`src/ui/write_policy.py`。
```python
class WriteClass(StrEnum): LOCAL_ONLY="local_only"; REMOTE_ALLOWED="remote_allowed"; CREDENTIAL="credential"
WRITE_ROUTES: Mapping[tuple[str, str], WriteClass]   # (method, route.path)
def classify(method: str, path: str) -> WriteClass   # template は segment 照合。`{x}`=1 segment、`{x:path}`=残り全部。未登録は LOCAL_ONLY
```
テスト `tests/unit/test_write_policy.py::test_every_write_route_is_classified`: `create_app()` の `app.routes` から `methods & {"POST","PUT","PATCH","DELETE"}` の `(method, path)` を全部取り、`WRITE_ROUTES` のキー集合と一致すること (足りない・余る の両方で失敗)。`::test_remote_allowed_is_exactly_three`: 3 本の集合が固定であること。
middleware (`build_read_only_middleware`) を `classify` に切り替えるのは SF-03 のコミットである (それまでは分類表とテストだけ。先に切り替えると遠隔 write の挙動が変わる)。切り替えた後は `classify` を読む。`is_read_only_allowed_post` / `is_job_trigger_path` は残し、テストで `classify` と一致させる。

分類表 (81 本。SF-04/SF-20 で削除する経路は、削除と同じコミットで表からも消す)。

**remote_allowed** (3)
- article_ops.py: `POST /api/v1/articles/{article_id:path}/translate`
- assistant.py: `POST /api/v1/assistant/chat`
- jobs.py: `POST /api/v1/jobs/{job_id}/run`

**credential** (10)
- channels.py: `POST /api/v1/channels/{channel_id}/webhook`
- grok_mail.py: `POST /api/v1/grok-mail`
- grok_session.py: `POST /api/v1/grok/session/verify`
- model_tiers.py: `POST /api/v1/model-tiers/anthropic-key`, `POST /api/v1/model-tiers/claudecode-token`, `POST /api/v1/model-tiers/endpoint-key`, `POST /api/v1/model-tiers/ollama-url`
- pages.py: `POST /api/v1/config/env`, `POST /api/v1/mobile-tunnel/named-config`, `POST /api/v1/mobile-tunnel/named-config/clear`

**local_only** (68。jobs M3 の `POST /api/v1/health-findings/ack`・`/resolve` は束 1-5 で先に入るので、分類表を作るコミット (束 2-6) で local_only に含める。表の本数はその分増える。jobs JB-13 は `taxonomy-review` の経路を消す)
- channels.py: `POST /api/v1/channels`
- config_history.py: `POST /api/v1/config-history/{key}/revert`
- dashboard_layout.py: `PUT /api/v1/dashboard/layout`
- grok_tasks.py: `PUT /api/v1/grok/tasks`
- jobs.py: `POST /api/v1/jobs/{job_id}/schedule`, `POST /api/v1/jobs/{job_id}/toggle`
- jp_ci_operators.py: `POST /api/v1/jp-ci-operators`
- match_lists.py: `POST /api/v1/match-lists`
- model_tiers.py: `POST /api/v1/model-tiers`, `POST /api/v1/model-tiers/claudecode-update`, `POST /api/v1/model-tiers/endpoints`
- news_views.py: `PUT /api/v1/news-views`
- notes.py: `PUT /api/v1/event-notes/{item_id}`, `DELETE /api/v1/notes/{article_id:path}`, `PUT /api/v1/notes/{article_id:path}`
- pages.py: `POST /api/v1/actors/sync/proposals/{proposal_id}/approve`, `POST /api/v1/actors/sync/proposals/{proposal_id}/reject`, `POST /api/v1/actors/{actor_id}`, `POST /api/v1/config/source-quality`, `POST /api/v1/config/system`, `POST /api/v1/config/yaml`, `POST /api/v1/editorial-quality/review`, `POST /api/v1/history/purge`, `POST /api/v1/history/{run_id}/delete`, `POST /api/v1/host-watchdog/disable`, `POST /api/v1/host-watchdog/enable`, `POST /api/v1/mobile-tunnel/disable`, `POST /api/v1/mobile-tunnel/enable`, `POST /api/v1/prompts/save`, `POST /api/v1/schedule/{job_id}/cron`, `POST /api/v1/schedule/{job_id}/pause`, `POST /api/v1/schedule/{job_id}/resume`, `POST /api/v1/schedule/{job_id}/scrapers/{scraper_name}/toggle`, `POST /api/v1/schedule/{job_id}/trigger`, `POST /api/v1/schedule/{job_id}/update_dedup`, `POST /api/v1/schedule/{job_id}/update_schedule`, `POST /api/v1/schedule/{job_id}/update_source`, `POST /api/v1/schedule/{job_id}/update_think`, `POST /api/v1/schedule/{job_id}/update_triage`, `POST /api/v1/subscriptions/reliability`, `POST /api/v1/taxonomy-review/{proposal_id}/{action}`
- pir.py: `POST /api/v1/pir/compile`, `POST /api/v1/pir/preview`, `POST /api/v1/pir/save`, `DELETE /api/v1/pir/{pir_id}`, `POST /api/v1/pir/{pir_id}/approve`, `POST /api/v1/pir/{pir_id}/toggle`
- product_routing.py: `POST /api/v1/product-routing`
- prompt_blocks.py: `PUT /api/v1/prompts/{prompt_id}/blocks`, `POST /api/v1/prompts/{prompt_id}/blocks/preview`
- prompt_rubric.py: `PUT /api/v1/prompts/summarizer/rubric`, `POST /api/v1/prompts/summarizer/rubric/preview`, `POST /api/v1/prompts/summarizer/rubric/test`
- routing_rules.py: `POST /api/v1/routing-rules`, `POST /api/v1/routing-rules/preview`
- runs.py: `POST /api/v1/runs/start`
- sources.py: `POST /api/v1/sources/bulk`, `POST /api/v1/sources/delete`, `POST /api/v1/sources/discover`, `POST /api/v1/sources/live_preview`, `POST /api/v1/sources/preview_html_listing`, `POST /api/v1/sources/preview_html_listing_explicit`, `POST /api/v1/sources/preview_url`, `POST /api/v1/sources/register`, `POST /api/v1/sources/set_display_name`, `POST /api/v1/sources/set_folder`, `POST /api/v1/sources/update`
- spotlight.py: `POST /api/v1/spotlight/{pir_id}/regenerate`

websocket `/ws/v1/events` は write ではない。SF-22 で扱う。

### 移行の順
1. `fix: drop private note and Discord ids from mirror article shards` (上の 1 コミット、束 0-2)
2. `feat(export): allow-list projection for mirror export` (`src/export/*`、`export_mirror.py`、テスト。束 2-4)
3. `feat(export): allow-list projection for public site export` (束 2-4)
4. `test(frontend): static export contract test` (束 2-4)
5. `feat(ui): write route classification table` (`write_policy.py`、テスト。挙動は変えない。束 2-6 の最初、SF-04 の前)
6. SF-03 の撤去 (下の SF-03 節、束 2-6)

### テスト (M6)
- `tests/unit/test_export_projection.py::test_unknown_key_is_dropped_and_counted` — 未知キーは出ず、数えられる。
- `::test_wildcard_and_subtree_keys` — `"*"` と `"**"` の動き。
- `::test_projection_does_not_mutate_input`。
- `::test_family_of_unknown_endpoint_raises`。
- `::test_scalar_leaf_rejects_nested_dict` — `true` の場所の dict は中身が落ちる。
- `tests/unit/test_mirror_anonymous_export.py::test_article_detail_drops_note_and_discord_ids`。
- `tests/unit/test_public_site_export.py::test_new_public_field_is_dropped`。
- `tests/unit/test_write_policy.py` (上記)。

### 戻し方
コミットの revert。投影を一時的に止める旗は作らない (漏えい側に倒れる旗になるため)。

### この仕組みで構造的に解決する項目
SF-01, SF-02, SF-11, SF-12、今後の欄の追加による漏れ、SF-28 の分類の抜け。

---

## M7 の仕様 (静的版の能力と「エラーは空でない」)

### 目的
静的版で使えない操作を出さない。取得に失敗した画面が「0 件」に見えないようにする。

### 構成
- `scripts/export_mirror.py` `_RUNTIME_FLAGS_STUB` (l.260): `{"static": True, "read_only": True, "authenticated": False, "auth_available": False, "remote_write": False, "public_site_origin": ""}`。SF-03 実施後は `remote_write` を削る。
- `frontend/src/hooks/useRuntimeFlags.ts`: `RuntimeFlags` に `static?: boolean`。`seedFlags` は `import.meta.env.VITE_MIRROR === "1"` のとき上のスタブを返す (初回描画から静的版になる)。`shouldHideFullOnly` は `flags.read_only && !flags.authenticated && !flags.static`。静的版で `OpsLoginLanding` を出さない。
- `frontend/src/hooks/useCapability.ts` (新規)。
```ts
export type UiMode = "full" | "viewer" | "anonymous" | "static";
export interface Capability { mode: UiMode; canWrite: boolean; canRunJobs: boolean; canUseServer: boolean; canSeeOpsPages: boolean }
export function capabilityOf(flags: RuntimeFlags): Capability;
export function useCapability(): Capability; // capabilityOf(useRuntimeFlags())
```
| mode | 条件 | canWrite | canRunJobs | canUseServer | canSeeOpsPages |
|---|---|---|---|---|---|
| static | flags.static | false | false | false | false |
| full | !read_only | true | true | true | true |
| viewer | read_only && authenticated | false | true | true | true |
| anonymous | それ以外 | false | false | false | false |

`canUseServer` はサーバの応答が要る機能 (STIX の取得、翻訳、分析チャット、メモ) に使う。

### `read_only` の置き換え (全箇所。grep 済み)
| 場所 | 現在 | 置き換え |
|---|---|---|
| App.tsx:203,217,235 | shouldHideFullOnly | `useRuntimeFlags` のまま (述語を上の通り直す)。コメントの `READ_ONLY_GET_DENYLIST` は `PUBLIC_GET_ALLOWLIST` にする |
| TabGroupStrip.tsx:12-13, CommandPalette.tsx:30-31, Sidebar.tsx:18-19 | shouldHideFullOnly | 変更なし |
| tabs/ThreatsTab.tsx:25,41 (readOnly prop) | read_only | `!cap.canWrite`。`cap.canSeeOpsPages` が false なら ActorSync の行と「アクター辞書を開く」を出さない |
| tabs/operations/TaxonomyView.tsx:99,137 | read_only | `!cap.canWrite` |
| tabs/operations/EditorialView.tsx:120,138 | read_only | `!cap.canWrite` |
| news/useNewsViews.ts:64,68 | `MIRROR \|\| flags.read_only` | `!cap.canWrite` |
| pages/PirDetailPage.tsx:25,98,222 | read_only | l.98 と 106 は `cap.canWrite`。l.222 の Spotlight 再生成も `cap.canWrite` |
| pages/SubscriptionsPage.tsx:45,191,214,217,344,391,412,461,471 | read_only | `!cap.canWrite` (GrokHubCard の readOnly prop も) |
| pages/ConfigPage.tsx:105,118 | read_only | `!cap.canWrite` |
| pages/PirListPage.tsx:22,38,65 | read_only | `!cap.canWrite` |
| pages/FlowPage.tsx:90-91 | readOnly | `!cap.canWrite` |
| pages/JobsConsolePage.tsx:143-147 | `!read_only \|\| authenticated` | `cap.canRunJobs`。l.209,211,276,291,293 の編集系は `cap.canWrite` |
| pages/HistoryPage.tsx:22,111,150 | read_only | `!cap.canWrite` |
| pages/MapPage.tsx:176,211 | read_only | `!cap.canWrite` |
| pages/ActorsPage.tsx:29,125,133,234 | read_only | `!cap.canWrite` |
| tabs/SynthesisTab.tsx:545,581 | canEditOperationalConfig | SF-09 で削除 |
| config/ConfigHistoryView.tsx:9, MatchListsView.tsx:9, AccessAuditCard.tsx:9 | コメント | 「閲覧専用では保存できない」に直す |

`VITE_MIRROR` の分岐 (データの取り方、ウィジェットの構成) は残す。操作の出し分けだけを `useCapability` にする: `pages/article/ArticleReadView.tsx` の翻訳・メモ編集、`pages/eventnews/EventNewsDetail.tsx` のメモ編集と STIX、`pages/ArticleDetailPage.tsx`。

`read_only` を見ずに書き込む部品にも `cap.canWrite` を足す。ボタンとフォームの保存を出さない (入力欄は `disabled`): PirEditPage、actors/ActorDetail (編集フォーム)、actors/ActorSyncPanel、channels/ChannelWebhookField、channels/ProductRoutingCard、config/BlockPromptEditor、config/JpCiOperatorsView、config/SirDefinitionsView、config/SummarizerRubricEditor、config/MatchListsView、config/ConfigHistoryView (戻す)、eventnews/EventNoteEditor、jobs/JobDetailPanel、subscriptions/FeedDetailView、subscriptions/SourceEditForm、AddSourceWizardV2、BriefDeliveryPanel、GrokMailCard、GrokSessionCard、GrokTasksCard、HostWatchdogCard、MobileTunnelCard、DashboardPage (配置の保存)。

テスト `frontend/src/hooks/useCapability.test.ts`: 4 mode の表を固定する。`frontend/src/hooks/capabilityUsage.test.ts`: `src/**/*.tsx` に `\.read_only` が `useRuntimeFlags.ts`・`useCapability.ts`・`OpsLoginLanding.tsx` 以外で現れないこと。

### 共通の問い合わせ状態部品 `frontend/src/components/QueryState.tsx`
```tsx
interface QueryStateProps<T> {
  query: Pick<UseQueryResult<T>, "data" | "error" | "isPending" | "refetch">;
  what: string;                       // 例 "情勢の一覧"
  isEmpty?: (data: T) => boolean;
  emptyText: string;                  // 本当に 0 件のときの文
  children: (data: T) => React.ReactNode;
}
export function QueryState<T>(p: QueryStateProps<T>): JSX.Element;
export function QueryError({ what, error, onRetry }: { what: string; error: unknown; onRetry?: () => void }): JSX.Element; // QueryState を使えない箇所用
```
分岐の順: `data` があれば表示 (再取得の失敗は上に `QueryError` を足す) → `error` → `isPending` → 空。
文言 (UI 文言規約: 実装語を出さない)。
- 読み込み中: `読み込み中…`
- 失敗 (運用画面): `{what}を取得できませんでした。件数が 0 という意味ではありません。` + ボタン `再読み込み`
- この版に無い (静的版で失敗): `この版では{what}を表示できません。` (ボタンなし)
- 0 件: `emptyText`

静的版の判定は `useCapability().mode === "static"`。ただし `QueryState` は束 0-12 で先に入り、その時点では `useCapability` が無い。0-12 では `import.meta.env.VITE_MIRROR === "1"` で判定し、束 2-5 で `useCapability` に置き換える。`pages/dashboard/shared.tsx` の `WidgetError` は `QueryError` を使う形にする。`api/queryClient.ts` は `VITE_MIRROR === "1"` のとき `retry: false` にする (書き出しに無いものは何度引いても無い)。

### 失敗が空に見える場所 (全部直す)
表の「what」は `QueryState`/`QueryError` に渡す語である。`isLoading` だけを見て `data?.x ?? []` を出している箇所が対象である。
| ファイル:行 | what |
|---|---|
| components/tabs/LedgerView.tsx:44 / 165 | 情勢の一覧 / 情勢の詳細 |
| pages/NewsPage.tsx:238 (browse)、279 (pivot。error 表示はあるが arts が 0 件表示になる経路を `QueryState` に置換) | 記事の一覧 / 逆引きの結果 |
| pages/NewsPage.tsx:263,269 | 検索の結果 |
| pages/brief/WeeklyRetrospectView.tsx:33 | 週次の振り返り |
| pages/DailyBriefPage.tsx:253,262,270 | ブリーフの一覧 / ブリーフ / 補足 |
| pages/PirListPage.tsx:23 | SIR の一覧 |
| pages/PirDetailPage.tsx:29,33,41 | SIR / 実績の指標 / Spotlight |
| pages/PirEditPage.tsx:65,73 | SIR の定義 |
| pages/HistoryPage.tsx:31 | 取込の履歴 |
| pages/SubscriptionsPage.tsx:47 | 購読ソース |
| pages/ThreatSituationPage.tsx:105,109,113,117 | 問いの一覧 / Spotlight / 国別の総括 / 国の一覧 / 脅威マップ |
| pages/threatSituation/NationSituationInline.tsx:28 | 国家情勢 |
| pages/ThreatsPage.tsx:72 | アクターの概況 |
| pages/ActorsPage.tsx:30,31,33 | アクター辞書 / 観測の概況 / 承認待ち |
| pages/actors/ActorDetail.tsx:98,102,106,305,364 | アクターの詳細 / 観測の推移 / 関連情勢 / 記事 / 使われ方 |
| pages/actors/ActorSyncPanel.tsx:13、config/ActorDictionaryView.tsx:26,27 | 承認待ち / アクター辞書 |
| components/tabs/ThreatsTab.tsx:26,68,134,408 | 脅威アクター |
| components/tabs/SynthesisTab.tsx:57,185 | 状況総括 |
| pages/MapPage.tsx:177,335,363,973,997 | 脅威マップ / 推移 / 地点 / 国の記事 |
| components/geo/CountryNewsPanel.tsx:120 | 国の記事 |
| components/news/facets.tsx:295,313,330,344 | 絞り込みの選択肢 (選択肢の欄に `取得できませんでした` を 1 項目出す) |
| components/analysis/ArticleSituations.tsx:12 | 関連する情勢 |
| pages/channels/ProductRoutingCard.tsx:12、pages/eventnews/EventNewsDetail.tsx:286 (つながる事象)、pages/eventnews/EventNoteEditor.tsx:14、App.tsx:282 | 配信の振り分け / つながる事象 / メモ / 画面全体 |
| components/CommandPalette.tsx:39,45 | 検索候補 (候補欄に 1 行) |
| pages/dashboard/widgets/holdings.tsx:31,32、overview.tsx:35 | 蓄積件数 / 概況 |
| pages/FlowPage.tsx:104,105,107 | 情報フロー |
| pages/ConfigPage.tsx:190,277,286,356,360,388,693、config/ConnectionsPanel.tsx:32,33,38,40、ConfigHistoryView.tsx:29,35、MatchListsView.tsx:13、ViewSettings.tsx:24、SummarizerRubricEditor.tsx:75 | 設定 |
| pages/AssistantPage.tsx:76、RunDetailPage.tsx:11、DashboardPage.tsx:120 | 各画面名 |
| components/{AccessAuditCard:139, BriefDeliveryPanel:18, FolderSelect:21, GrokHubCard:32,37,42, GrokMailCard:18,19, GrokSessionCard:25, HostWatchdogCard:29,151, MobileTunnelCard:23, channel:42,52} | 各カードの見出し語 |
| components/operations の EditorialView:25, TaxonomyView:24, TuningLabelsCard:40 | 運用レビュー |
| public/PublicNewsSite.tsx:327,382,388,511 | 公開ニュース (l.664 の既存の失敗文と同じ文を使う) |

実行での確認 (2026-12-27、運用画面で `/api/v1/*` の GET を全部 500 にして 27 画面を開いた。runtime-flags と vocabularies は通した): 失敗を空や未生成と表示するのは `/app/news` (「該当記事がありません」)、`/app/daily-brief` (「まだ日次ブリーフがありません」)、`?view=sir` と `/app/pir/{id}` (「まだ SIR がありません」)、`?view=basis` (「まだ状況総括が生成されていない」)、`/app/intel/threats` (0 件)、`/app/intel/operations`、`/app/subscriptions` (0/0 件)、`/app` (「読み込み中」のまま)、`/app/runs/{id}`、`/app/assistant`、`/app/config/sir/edit/{id}` (空の編集フォーム)。画面が落ちるものは 0。

行番号は e04164b4 の `useQuery` の位置である。各箇所は「`QueryState` で包む」か「`if (q.error && !q.data) return <QueryError …/>` を `isLoading` の直後に足す」のどちらかにする。どちらでもよい (出力の文は同じ)。
テスト: `frontend/src/components/QueryState.test.tsx::失敗は 0 件と表示しない` ほか 4 状態。`frontend/src/api/errorNotEmpty.test.ts`: `src/**/*.tsx` のうち `useQuery(` を含むファイルは `QueryState`・`QueryError`・`isError`・`.error`・`WidgetError` のいずれかを含むこと。例外は定数 `ALLOW` に理由付きで書く (補助の候補取得など)。

### 移行の順
- 束 0-12: `feat(ui): query state component` (部品、テスト、`queryClient.ts` の `retry: false`。使うのは SF-32 の画面だけ)。
- 束 2-5: `feat(ui): capability hook` (`useCapability`、`shouldHideFullOnly` の直し) → `fix(mirror): static runtime stub` (hook の後。先に入れると `read_only:true` で運用者向けの着地画面になる) → SF-06、SF-07 と `fix(ui): show failures on ledger/news/retrospect/brief` (公開版に見える面を先に) → 残りの画面 → SF-10、SF-14、SF-15。
- SF-06・SF-07 は static の判定を使うので、hook と stub より後にする。

### 戻し方
コミットの revert と再ビルド・再配信。

### この仕組みで構造的に解決する項目
SF-06, SF-07 の「0 件」表示, SF-10, SF-14, SF-15、今後の export 漏れが黙って空になること。

---
## SF-01 匿名の写しの記事詳細に個人メモの欄 `note` が入る
- 重大度・規模: HIGH・S　依存: なし (M6 より先)
- 現状: `articles_feed.py` の記事詳細 (l.~584-675) が `"note": note_to_dict(...)` を返す。書き出しの束 7,520 件に欄があり、値は全部 null (2026-12-27)。メモを 1 件書けば匿名公開に出る。
- 原因: 関門は禁止名 `notes` を見るが、欄の名前は `note`。
- 変更:
  1. M6「直ちに入れる 1 コミット」の `_public_article_detail` を `scripts/export_mirror.py` に足し、article ループで使う。
  2. 後続の M6 投影でも `items.item.note` は許可木に無い。
- データの移行: なし。配信済みは M6「配信済みの削除」。
- テスト: `tests/unit/test_mirror_anonymous_export.py::test_article_detail_drops_note_and_discord_ids` — note に値があっても出ない。
- 確認: `bash scripts/deploy_mirror.sh` (配信。利用者の承認の後) の後、`data/mirror_dist` の記事の束に `"note"` が 0 件。事象の束の `note` (定型文) は残る。
- 戻し方: コミットの revert と再配信。
- 完了の条件: 配信後の束に記事の `note` が無い。
- 利用者の判断: なし (削除の実行は SF-02 と同じ手順で利用者)。
- コミット: `fix: drop private note and Discord ids from mirror article shards`

## SF-02 匿名の写しに Discord の投稿先 id が入る
- 重大度・規模: HIGH・S　依存: SF-01 と同じコミット
- 現状: 記事の束の 1,193 件に `article.discord_message_id` / `article.discord_channel_id` (2026-12-27)。
- 原因: 禁止は `discord_url` だけ。id の欄は素通りする。
- 変更: `_ARTICLE_PRIVATE_FIELDS` に 2 キー (SF-01 の関数)。
- データの移行: なし。配信済みの削除は M6 の手順。
- テスト: SF-01 と同じテスト。
- 確認: 束の中の 2 キーが 0 件。
- 戻し方: revert と再配信。
- 完了の条件: 現行の配信に無く、古い配信が消えている。
- 利用者の判断: 決定 (2026-12-27): 古い配信を削除する。削除の実行は利用者の操作 (M6「配信済みの削除」)。
- コミット: SF-01 と同じ。

## SF-03 遠隔編集が半分だけある (画面は閲覧専用、サーバは書き込み可)
- 重大度・規模: HIGH・M　依存: M6 (write_policy)
- 関連: 残る翻訳と分析チャットは readonly の中で実行され、挙動の旗が本番と違う。FL-15 (flags が持つ) を先か同時に入れる。
- 現状: 本番の readonly は `remote_write=true`, `auth_available=true`。画面は `read_only` で編集を隠す。`canEditOperationalConfig` を使うのは到達できない `SynthesisTab.tsx:581` だけ。監査の記録の tier1_write は通算 4 件 (ソースの live_preview 3、ジョブ実行 1)。設定の書き込みは 0 件。拒否 1 件 (notes の PUT)。
- 原因: 2026-08-29 にサーバ側だけ開け、画面の出し分けを作らなかった。
- 変更 (A: 撤去する。2026-12-27 に決定):
  1. `src/ui/read_only_policy.py`: `REMOTE_WRITE_ALLOWLIST`、`is_remote_writable`、`CREDENTIAL_WRITE_PATHS`、`is_credential_write`、`_remote_write_enabled` と `if method in WRITE_METHODS:` の中の遠隔分岐 (l.~440-474) を消す。分岐は `return _forbidden("read-only instance: write operations are blocked", request)` だけにする。認証済みの write は拒否の記録を残す: `_record_audit(request, event="rejected", subject_hash=identity.subject_hash, detail=f"write_blocked:{method} {path}")`。`_proxy_write` は `_proxy_job_run` が使うので残す。module の docstring (l.12-13) を直す。
  2. `src/ui/api/pages.py:210-231`: runtime-flags の応答から `remote_write` を消す。
  3. `docker-compose.yml:352-356`、`.env.example:212`、`config/runtime_flags.yaml:927` の `READ_ONLY_ALLOW_REMOTE_WRITE` の行を消す。
  4. `scripts/export_mirror.py:264` のスタブから `remote_write` を消す。
  5. `frontend/src/hooks/useRuntimeFlags.ts`: `remote_write` と `canEditOperationalConfig` を消す。`useRuntimeFlags.test.ts`・`OpsLoginLanding.test.tsx`・`useNewsViews.test.ts`・`useNewsViews.ts` の参照を消す (`forceLocal` は `!capabilityOf(flags).canWrite`)。`components/tabs/SynthesisTab.tsx:581` の `canEditOperationalConfig` も同じコミットで `useCapability().canWrite` にする (本体の削除は後の SF-09。先に消さないと `tsc` が失敗する)。
  5b. `scripts/export_mirror.py` の投影 (M6) の許可木 `/api/v1/runtime-flags` から `remote_write` を消す。
  6. `src/ui/api/news_views.py:10`、`src/ui/api/model_tiers.py:14` のコメントを直す。
  7. テスト: `tests/unit/test_remote_write_policy.py` を削除し、`test_write_policy.py` に置き換える。`test_read_only_middleware.py` の l.381, 556-669 の遠隔 write の試験は「認証済みでも 403」に書き換える。`test_news_views_api.py:114-118`、`test_mirror_anonymous_export.py:193` を直す。
  8. 文書: `AGENTS.md` §2 の「緊急の戻しは遠隔からも使える」(l.185)（12-27 再計算） と §12 の「遠隔 write」の項 (l.698-719) を「遠隔から書けるのはジョブの即時実行・分析チャット・翻訳の 3 つ」に置き換える。`docs/local_overlay.md:91`、`docs/settings_consolidation_plan.md:103,165,169`、`docs/design/feature_consolidation_1218.md:67` は記録なので「2026-12-xx に撤去」を 1 行足す。
- データの移行: なし。本番の `.env` の行は利用者が消す。
- テスト: `test_read_only_middleware.py::test_authenticated_config_write_is_rejected`、`::test_job_run_still_proxied`。
- 確認: `uv run pytest tests/unit`。デプロイ (利用者の承認の後) の後、認証済みで設定の POST が 403、ジョブ実行は 200。
- 戻し方: コミットの revert と `.env` の行の復帰。
- 完了の条件: `grep -rn "remote_write\|REMOTE_WRITE" src frontend/src config docker-compose.yml` が 0 件。
- 利用者の判断: 決定 (2026-12-27): A (撤去)。
- コミット: `refactor(ui): remove remote editing from the readonly instance` / `docs: update remote write policy`

## SF-04 画面の無い `/api/v1/schedule/*` の write 10 本と `/api/v1/runs/start` が残り、遠隔から設定ファイルを書ける
- 重大度・規模: HIGH・M　依存: なし (SF-03 より先でもよい)
- 現状: `pages.py` l.1588-1900。`update_*` と scraper の toggle は `src/ui/services/pipelines_editor.py` で `config/pipelines.yaml` を書く。画面からの呼び出しは無い。計画の正は DB の job_schedules。
- 原因: ジョブ画面の置き換えで旧 API と client を消さなかった。
- 変更 (削除):
  1. `src/ui/api/pages.py`: l.1588 の節 (`_WATCHER_MODULE_MAP`, `_read_watcher_state`, `_collect_cluster_members`, `schedule_get`, `schedule_pause/resume/trigger/update_cron/update_full/update_source/update_dedup/update_think/update_triage/toggle_scraper`, `_reload_scheduler_for_pipeline`) と l.43 の import。使われなくなる import は `ruff check` で消す。
  2. `src/ui/services/pipelines_editor.py` を削除。import は `pages.py` だけ (src・tests・scripts を grep 済み)。
  3. `src/ui/api/runs.py`: `GET /pipelines`、`GET /recent`、`POST /start` を削除。`runner.start_subprocess_run` は残す。
  4. frontend: `api/pages.ts` の `configEnvSave` (l.76-86)、`schedule*` 11 関数 (l.87-150)、型 `ScheduleEntry` / `ScheduleResponse` (l.714-740)。`api/runs.ts` の `pipelines` / `recent` / `start` と型 `PipelineOption` / `RecentRunsResponse` (`RunBrief` は残す)。`api/client.ts` の `dailyBriefs` (l.104)。`api/pivot.ts` の `PIVOT_ENTITY_TYPES`。`api/mirrorStatic.ts` の `fetchArticlesStatic` / `fetchArticleDetailStatic` (`mirrorStatic.test.ts` の該当試験も)。
  5. `write_policy.py` から該当の行。
  6. `docs/mobile-access.md:206,326` の例を `POST /api/v1/jobs/{job_id}/toggle` に替える。
- データの移行: なし。
- テスト: 削除する試験 `test_ui_app.py:128, 246`、`test_read_only_middleware.py:50` の該当行、`test_public_news_api.py:32`。追加 `test_ui_app.py::test_removed_schedule_routes_return_404`。
- 確認: `uv run pytest tests/unit` 成功、`npx tsc --noEmit` 成功、`grep -rn "api/v1/schedule" src frontend/src` が 0 件。
- 戻し方: revert。
- 完了の条件: 経路が 404。
- 利用者の判断: なし。
- コミット: `refactor(ui): remove unused schedule and runs routes`

## SF-05 「この情勢を見る」リンクが行き先を失う
- 重大度・規模: HIGH・S　依存: SF-08 と同じ部品
- 現状: `utils/intelNav.ts:46` が `/app/intel/synthesis#situation=ID`。`App.tsx` の転送は hash を捨てる。利用元は `analysis/ArticleSituations.tsx:26` と `actors/ActorDetail.tsx:218`。
- 原因: 画面の統合 (17ca62c8) で URL を作る側を直さなかった。
- 変更:
  1. `intelNav.ts`: `situationHref(id)` = `/app/threat-situation?view=basis&sub=review#situation=${encodeURIComponent(id)}`。
  2. `pages/ThreatSituationPage.tsx`: `parseInitialParams` に `sub: sp.get("sub") === "review" ? "review" : "basis"` を足し、`basisSub` の初期値にする。`window.location.hash` に `situation=` があれば `view="basis"`, `sub="review"`。URL を書く effect で `sub` を `review` のときだけ set し、`nextUrl` の末尾に `window.location.hash` を付ける (今は hash が消える)。
  3. `App.tsx` の `/app/intel/synthesis` の転送は `window.location.hash` に `situation=` があれば `situationHref` の形に移す (既に配ったリンクを生かす)。
- データの移行: なし。
- テスト: `utils/intelNav.test.ts::situationHref points to the review tab`、SF-08 のリンク歩行。
- 確認: アクター詳細の関連情勢を押すと台帳の該当カードが開く。
- 戻し方: revert。
- 完了の条件: 同上。
- 利用者の判断: なし。
- コミット: `fix(ui): make situation deep links open the ledger card`

## SF-06 写しの点検タブが「0 件」、週次振り返りが空白
- 重大度・規模: HIGH・S　依存: M7
- 現状: `/api/v1/situations?status=…` と `/api/v1/intel-graph/retrospect?weeks_ago=1` は書き出しに無く 501。`LedgerView` は「追跡中の情勢 0 件」、`WeeklyRetrospectView` は何も出ない。記事のサイドピークの関連情勢 (`/api/v1/situations/by-article/…`) も 501 で欄が黙って消える。
- 原因: 画面を写しに足すときに書き出しを足していない。失敗を空として描く。
- 変更 (隠す。2026-12-27 に決定):
  1. `ThreatSituationPage.tsx`: `useCapability().mode === "static"` のとき `BASIS_ITEMS` から `review` を除き、`basisSub` を `basis` に固定する。
  2. `DailyBriefPage.tsx`: static では日次/週次の切替を出さない。`#weekly` は日次に落とす。
  3. `ArticleSituations.tsx` と `ActorDetail.tsx` の関連情勢は static ではリンクにせず文字で出す。
  4. `LedgerView`・`WeeklyRetrospectView` には M7 の `QueryState` も入れる (運用画面の失敗表示)。
- データの移行: なし。
- テスト: `ThreatSituationPage.test.tsx::static hides the review tab`、`DailyBriefPage.test.tsx::static hides weekly`。
- 確認: ローカルで写しを開き、2 つの面が出ないこと。
- 戻し方: revert と再配信。
- 完了の条件: 写しに 0 件・空白の面が無い。
- 利用者の判断: 決定 (2026-12-27): 出さず、タブを隠す。
- コミット: `fix(mirror): hide views that are not exported`

## SF-07 写しのニュースで逆引き・絞り込みが「0 件」
- 重大度・規模: HIGH・M　依存: M7
- 追加の確認 (2026-12-27、写しの画面で全部の絞り込みを操作): `actor` と `body` も同じく 501。feed の選択肢 1,254 件のうち 696 件は写しの記事が 0 件、574 件は事象が 0 件。actor の選択肢 421 件のうち 200 件は事象が 0 件。下の変更に `actor`・`body` を含め、選択肢は写しのデータに 1 件以上ある値だけを書き出す (`export_mirror.py` が `actor-options` / `feed-options` を articles と eventnews の値で絞る)。
- 現状: `?intent` `?pir` `?affected_vendor` は `mirrorFetch` の `ARTICLES_FALLBACK_SUPPORTED` 外で 501。`?pivot_type` は `/api/v1/pivot` が無く 501。画面は「該当記事がありません」。事象ニュースの逆引きは動く。
- 原因: 書き出しに無い条件を、リンクと選択欄がそのまま出す。
- 変更 (操作ごと):
  1. 意図・SIR・影響ベンダーの選択欄 (`NewsPage` の facet): static では出さない。
  2. `DailyBriefPage.tsx:441` と `brief/WeeklyRetrospectView.tsx:122` (アクター逆引き): `intelNav.ts` に `actorPivotHref(id, mode)` を足す。static は `/app/eventnews?pivot_type=actor&pivot_value=ID`、他は現行の `/app/news?…`。
  3. `DiamondDiagram.tsx:182` と `tabs/ThreatsTab.tsx:816` (意図×検索): static ではリンクにせず文字。
  4. `analysis/EntitySection.tsx:272` (影響ベンダー): static ではリンクにせず文字。`EntitySection.tsx:42` の事象ニュース逆引きは現行のまま。
  5. 「ビューとして保存」「ここまで既読にする」は端末内保存で動くので残す。
  6. `NewsPage` の browse/pivot/search を `QueryState` にする (URL を直接開いた場合は「この版では…表示できません」)。
- データの移行: なし。
- テスト: `NewsPage.test.tsx::static hides unsupported facets`、`::unsupported filter shows unavailable, not zero`。
- 確認: 写しで `/app/news?intent=espionage` が「この版では記事の一覧を表示できません。」。
- 戻し方: revert と再配信。
- 完了の条件: 写しの画面内のリンクから 501 に到達しない。
- 利用者の判断: なし。
- コミット: `fix(mirror): remove unsupported pivots and facets from the static news view`

## SF-08 旧画面を指す内部リンク (404 や別画面に着く)
- 重大度・規模: HIGH (`/app/synthesis` は 404)・他 LOW・M　依存: SF-05 と同じ部品
- 現状: 下の表。
- 原因: 画面の統合で転送だけを足し、作る側を直さなかった。内部リンクを検査する仕組みが無い。
- 変更:
  1. `utils/intelNav.ts` に足す: `nationHref(iso?)` → `/app/threat-situation[?nation=ISO]`、`basisHref(period?)` → `/app/threat-situation?view=basis[&period=weekly]`、`sirListHref()` → `/app/threat-situation?view=sir`、`sirHref(id)` → `/app/threat-situation?view=sir&pir=ID`。`intelHref` の引数を `"threats" | "operations"` にする。
  2. 置き換え:
| ファイル:行 | 旧 | 新 |
|---|---|---|
| PirDetailPage.tsx:215 | `/app/synthesis` | `sirHref(pir.id)`、文言「→ 脅威状況で開く」(drawer 内は出さない) |
| PirDetailPage.tsx:70 | `/app/pir` | `sirListHref()` |
| AppShell.tsx:97 | `/app/intel/synthesis` | `basisHref()` |
| JpCiBoardPage.tsx:209 | `/app/intel/synthesis` | `basisHref()` |
| widgets/pir.tsx:65 | `/app/intel/synthesis` "Synthesis →" | `sirListHref()` "SIR →" |
| widgets/pir.tsx:20,28・headlines.tsx:51・PirListPage.tsx:106・CommandPalette.tsx:74・FlowPage.tsx:492,1022・PirEditPage.tsx:134・SirDefinitionsView.tsx:52 | `/app/pir[/id]` | `sirListHref()` / `sirHref(id)` |
| widgets/situation_geo.tsx:22,39,57 | `/app/intel/pmesii[#nation=]` | `nationHref(n.iso)` |
| widgets/overview.tsx:266 | `${INTEL}/pmesii` | `nationHref()` |
| widgets/situational.tsx:102 | monthly 分岐 | SF-21 で削除 |
| widgets/situational.tsx:205 | `${INTEL}#period_type=` "Synthesis →" | `basisHref(period)` "状況総括 →" |
| SynthesisTab.tsx:209 | `intelHref("pmesii")` | `nationHref()` |
| DailyBriefPage.tsx:420・brief/PirBriefSection.tsx:11 | `/app/questions` | `/app/threat-situation` |
| tabs/ThreatsTab.tsx:33 | `/app/actors` | `/app/intel/threats?mode=table` |
| RunDetailPage.tsx:105 | `/app/runs` "← 実行一覧" | `/app/schedule` "← ジョブ管理" |
| App.tsx:318,319 (g s / g p) | `goToIntel("synthesis"/"pmesii")` | `basisHref()` / `nationHref()` へ移動 |
  `widgets/overview.tsx:204-207,307` の `${INTEL}/threats` は正しいので残す。
  3. `App.tsx` の `parseRoute` を `src/routes.ts` の純関数 `resolveRoute(pathname: string, search: string): { kind: Route["kind"]; redirectTo?: string; … }` に移す (`window.location.replace` は App 側)。
- データの移行: なし。
- テスト: `frontend/src/linkWalker.test.ts::every internal href resolves without redirect` — `src/**/*.{ts,tsx}` (test と `routes.ts` を除く) から `"/app…"` と `` `/app…` `` の文字列を集め、`${…}` を `x` にし、`resolveRoute` が `unknown` でも `redirectTo` 付きでもないことを見る。例外は `components/nav.ts` の `prefixes`。`tests/unit/test_backend_links.py::test_app_links_in_python_are_canonical` — `src/**/*.py` の `/app/…` を `frontend/src/routes.canonical.json` (正の path の一覧。`linkWalker` も同じ物を検査する) と照合する。
- 確認: 2 つのテストが成功。
- 戻し方: revert。
- 完了の条件: 例外なしで成功。
- 利用者の判断: なし。
- コミット: `fix(ui): point internal links at current routes` / `test(ui): add internal link walker`

## SF-09 到達できないコードが残る
- 重大度・規模: MEDIUM・M　依存: SF-08 の後
- 現状: `pages/QuestionsPage.tsx` (import 0)。`components/Shell.tsx` の `synthesis`/`pmesii` は route が無い (`INTEL_TABS` は threats と operations だけ)。よって `SynthesisTab` 本体・`ReadView`・`GlobalSynthesisView`・`SpotlightView`・`SpotlightCard`・`PMESIITab` 本体に到達できない。`src/ui/templates/base.html` と `static/style.css` は描画されない (`TemplateResponse` 0 件)。`App.tsx` の `effectiveRoute` は直前の `OpsLoginLanding` で常に偽の枝。2 巡目の調査の「`components/charts` が未使用」は誤りで、3 箇所が import している。
- 原因: 置き換え時に旧側を消さない。
- 変更 (削除):
  1. `frontend/src/pages/QuestionsPage.tsx`。
  2. `components/tabs/SynthesisTab.tsx` の `SynthesisTab`, `ReadView`, `GlobalSynthesisView`, `SpotlightView`, `SpotlightCard` と、それらだけが使う補助・import (`tsc --noEmit` の未使用で確定)。`BasisView` / `ReviewView` は残す。
  3. `components/Shell.tsx`: `SynthesisTab` / `PMESIITab` の import と枝、`renderTabControls` の `synthesis` / `pmesii`、`VIEWS`、`PERIODS`。`TIMES` / `Seg` / `ControlBar` は残す。
  4. `components/tabs/PMESIITab.tsx`: `PMESIITab` 本体と専用の補助。`FacePanel` は残す。
  5. `state/filters.ts`: `Tab` を `"threats" | "operations"`、初期値 `tab: "threats"`。`SynthesisView` / `synthesisView` / `setSynthesisView` と `parseHash` の situation の分岐 (LedgerView は hash を自分で読む)。
  6. `components/tabs/SynthesisTab.tsx` の `canEditOperationalConfig` の利用 (SF-03 と同時に関数も)。
  7. `App.tsx` の `effectiveRoute` (`route` を直接使う) と `components/nav.ts` の `isFullOnlyPath`。`fullOnly` と `hideFullOnly` は Sidebar/CommandPalette が使うので残す。
  8. `src/ui/templates/`、`src/ui/static/style.css`、`src/ui/app.py` の `Jinja2Templates`、`TEMPLATES_DIR`、`_register_local_tz_filter`、`app.state.templates` (l.34,61,74-101,793-800)。`static/picker-overlay.js` と `/static` の mount は残す。
- データの移行: なし。
- テスト: `cd frontend && npm i -D knip` (今は入っていない) の後、`frontend/package.json` の `scripts` に `"test:dead": "knip"` を足し、未使用の export が 0 (M11)。
- 確認: `npx tsc --noEmit && npx vitest run && npm run build`、`uv run pytest tests/unit`。
- 戻し方: revert。
- 完了の条件: 上が成功し、削除した記号の grep が 0 件。
- 利用者の判断: なし。
- コミット: `refactor(ui): delete unreachable pages and tabs` / `refactor(ui): delete unused server templates`

## SF-10 写しに編集ボタンと動かないリンクが出る
- 重大度・規模: MEDIUM・M　依存: M7
- 現状: スタブが `read_only:false` なので編集が出る。STIX の `<a href="/api/v1/…/stix">` (ActorDetail.tsx:441、EventNewsDetail.tsx:644、LedgerView.tsx:175、EntitySection.tsx:112) は壊れる。`/app/article/{id}` を直接開くと「この画面では表示できません」(`isOutsideMirror` に記事の prefix が無い)。
- 原因: 静的版を表す値が無い。
- 変更:
  1. M7 のスタブと `useCapability`。
  2. STIX の 4 箇所は `cap.canUseServer` のときだけ出す。
  3. `components/nav.ts` `isOutsideMirror`: `if (pathname.startsWith("/app/article/")) return false;` を先頭に足す。
  4. 写しに無い画面へのリンク (`/app/intel/operations`、`/app/config#…`、`/app/config/sir/edit…`、ダッシュボードの `/app/history`) は `cap.canSeeOpsPages` のときだけ出す。
- データの移行: なし。
- テスト: `nav.mirror.test.ts::article detail is inside the mirror`、`useCapability.test.ts`。
- 確認: 写しで記事の直リンクが開く。編集・STIX のボタンが無い。
- 戻し方: revert と再配信。
- 完了の条件: 同上。
- 利用者の判断: なし。
- コミット: `fix(mirror): hide server-only actions in the static build`

## SF-11 運用の値が匿名公開に出る
- 重大度・規模: MEDIUM・S　依存: M6
- 現状: `db_stats`、`total_runs`、`extract_failure_rate`、`stump_body_rate`、`routing_*`、`extraction_failure_reason` (156 件)、`body_source`、収集先 1,254 件と件数、`llm_model`、SIR の内部 metadata。
- 原因: 禁止名の列挙。
- 変更: M6 の「落とす表」。`llm_model` / `news.model` と収集先の名前は残す。
- データの移行: なし。配信済みは M6 の削除手順。
- テスト: `test_export_projection.py`、契約テストの `OMITTED`。
- 確認: report の `dropped` が空 (意図した落としを除く)。書き出しに表のキーが 0 件。
- 戻し方: `mirror_drop.json` から外し許可木に足す。
- 完了の条件: 同上。
- 利用者の判断: 決定 (2026-12-27): 収集先の名前とモデル名は出し続ける (出典と AI 生成の開示)。
- コミット: M6 の 2 番目。

## SF-12 関門が「禁止を列挙する」方式 (SF-01/02/11 の根)
- 重大度・規模: HIGH・L　依存: M6
- 現状: `export_mirror.py` `_FORBIDDEN_BODY_KEYS`、`export_public_site.py` の `_FORBIDDEN_KEYS`。新しい欄は自動で公開される。標準面も詳細は辞書を丸ごと通す (今は漏れなし)。
- 原因: deny list。
- 変更: M6 全体。
- データの移行: なし。
- テスト: M6 のテスト。
- 確認: M6 の確定手順。
- 戻し方: revert。
- 完了の条件: 両方の書き出しが投影を通り、契約テストが成功。
- 利用者の判断: なし。
- コミット: M6 の 2-4。

## SF-13 写しの脅威状況で日本を狙うランサムの欄が出ない
- 重大度・規模: MEDIUM・S　依存: なし
- 現状: `ThreatSituationPage.tsx:117-120` が `fetchCyberMap(30,"all","all","all","all","report")` を呼ぶ。書き出しは `medium_up` だけ。運用画面では 15 組 (2026-12-27)。
- 原因: 書き出しの一覧と画面の呼び出しが別々に書かれている。
- 変更:
  1. `frontend/src/api/staticEndpoints.json` を新規に作る (全部):
```json
{"version":1,"endpoints":[
{"template":"/api/v1/intel-graph/synthesis?period_type={p}","params":{"p":["daily","weekly","monthly"]}},
{"template":"/api/v1/intel-graph/synthesis/by-nation?period_type={p}","params":{"p":["daily","weekly"]}},
{"template":"/api/v1/intel-graph/snapshot?time={t}","params":{"t":["7","30","90","365"]}},
{"template":"/api/v1/intel-graph/threats?time={t}","params":{"t":["7","30","90","365"]}},
{"template":"/api/v1/intel-graph/situation?time={t}","params":{"t":["7","30","90","365"]}},
{"template":"/api/v1/intel-graph/situation/nations?time={t}","params":{"t":["1","7","30","90","365"]}},
{"template":"/api/v1/jp-ci-board?days={d}","params":{"d":["1","7","30","90","365","0"]}},
{"template":"/api/v1/geo/cyber-map?days={d}&threat_class=all&source_status=all&min_importance=medium_up&pmesii=all&time_basis=report","params":{"d":["1","7","30","90","365"]}},
{"template":"/api/v1/geo/cyber-map?days=30&threat_class=all&source_status=all&min_importance=all&pmesii=all&time_basis=report","params":{}},
{"template":"/api/v1/geo/sub-country-points?days={d}&threat_class=all&source_status=all&min_importance=medium_up&time_basis=report","params":{"d":["1","7","30","90","365"]}},
{"template":"/api/v1/geo/trend?days={d}&threat_class=all&group_by=country&domain=cyber&source_status=all&min_importance=medium_up&pmesii=all","params":{"d":["7","30","90","365"]}},
{"template":"/api/v1/jp-ci-operators","params":{}},
{"template":"/api/v1/news-views","params":{}},
{"template":"/api/v1/actors","params":{}},
{"template":"/api/v1/actors/observed-summary","params":{}},
{"template":"/api/v1/questions","params":{}},
{"template":"/api/v1/pir","params":{}},
{"template":"/api/v1/spotlight?period_type=rolling7","params":{}},
{"template":"/api/v1/intel-graph/daily-briefs?limit=60&meta_only=1","params":{}},
{"template":"/api/v1/intel-graph/brief-context","params":{}},
{"template":"/api/v1/dashboard/overview?days={d}","params":{"d":["1","7","14","30","90"]}},
{"template":"/api/v1/dashboard/summary?days={d}","params":{"d":["1","7","14","30","90"]}},
{"template":"/api/v1/intel-graph/pmesii?time=30","params":{}},
{"template":"/api/v1/vulnerabilities/notable","params":{}},
{"template":"/api/v1/pir/dashboard/overview","params":{}},
{"template":"/api/v1/deep-dives?weeks={w}","params":{"w":["8","16","26","52"]}}
],
"reference":["/api/v1/vocabularies","/api/v1/feed-options","/api/v1/actor-options","/api/v1/affected-vendors","/api/v1/pir/options"]}
```
  この JSON には `/api/v1/articles?…` を入れない。SF-34 (束 0-11、本項より先) が `SCREEN_ENDPOINTS` から消し、写しは `articles.json` から絞るからである。`monthly` は今の一覧のまま入れ、SF-21 で外す。
  2. `scripts/export_mirror.py`: `SCREEN_ENDPOINTS` と `REFERENCE_ENDPOINTS` の定数を、この JSON を読む `_load_endpoints()` に置き換える (params の直積を順に展開)。`_ARTICLE_CATEGORIES`, `_ARTICLE_SEVERITY_QUERIES`, `_DEEPDIVE_WEEKS` は削除 (前の 2 つは SF-34 で先に消えていれば何もしない)。`_TIMES` / `_DASHBOARD_TIMES` は per-id ループが使うので残す。id ごとのループは Python のまま。
  3. `ThreatSituationPage` は変えない。
- データの移行: なし。
- テスト: `frontend/src/api/staticEndpoints.test.ts::screens request only exported urls` — `fetch` を差し替え、`api.synthesis` / `fetchCyberMap` / `dashboardApi.*` / `spotlightApi.list` などを既定の引数と JSON の各 params で呼び、要求 URL が展開結果に含まれること。脅威状況の引数の組を 1 件として入れる。`tests/unit/test_mirror_anonymous_export.py::test_endpoints_load_from_shared_definition`。
- 確認: 写しの脅威状況に日本向けランサムの欄が出る。
- 戻し方: revert と再配信。
- 完了の条件: 同上。
- 利用者の判断: なし (同じ集計を medium_up で既に公開している。低重要度の件が数に入る)。
- コミット: `fix(mirror): share the exported endpoint list with the screens`

## SF-14 写しのアクター画面に運用画面へのリンク
- 重大度・規模: LOW・S　依存: M7
- 現状: `DiscoveryPanel.tsx:35`、`ActorDetail.tsx:526`、`ActorsPage.tsx:127,135`。
- 原因: 静的版の判定が無い。
- 変更: 3 箇所を `cap.canSeeOpsPages` で囲む (文は残し、リンクと括弧書きを出さない)。
- データの移行: なし
- テスト: `ActorsPage.test.tsx::static hides ops links`
- 確認: 写しで該当のリンクが無い。
- 戻し方: revert と再配信。
- 完了の条件: 同上。
- 利用者の判断: なし
- コミット: SF-10 のコミットに含める。

## SF-15 写しのアクター表が書き出していない承認待ちを呼ぶ
- 重大度・規模: LOW・S　依存: M7
- 現状: `ActorsPage.tsx:31`、`ActorSyncPanel.tsx:13`、`ActorDictionaryView.tsx:27` が `/api/v1/actors/sync` を呼ぶ (除外している)。
- 原因: 同上。
- 変更: `useQuery` に `enabled: cap.canSeeOpsPages` を足し、`ActorSyncPanel` は false なら `null` を返す。
- データの移行: なし
- テスト: `ActorsPage.test.tsx::static does not request actor sync`
- 確認: 写しの通信に `actors/sync` が無い。
- 戻し方: revert。
- 完了の条件: 同上。
- 利用者の判断: なし
- コミット: SF-10 のコミットに含める。

## SF-16 SIR の「集計期間」の設定が何も効かない
- 重大度・規模: MEDIUM・S　依存: なし
- 現状: `src/pir/models.py:22,69`、`compiler.py:80`、`PirEditPage.tsx:443-455` の選択、`PirDetailPage.tsx:87,192` の表示。全 SIR が `weekly`。生成は直近 7 日の毎日 (58162d41)。
- 原因: 日次化で欄を残した。
- 変更:
  1. 画面: `PirEditPage.tsx` の「集計期間」の Selector、`PirDetailPage.tsx:192` の行、l.87 の badge を `Spotlight` (期間なし) にする。`api/pir.ts:83,207` の `window` と型 `SpotlightWindow` を消す。
  2. `src/pir/compiler.py:80`: `window` を消す。
  3. `src/pir/models.py`: `SpotlightWindow` と `window` を消す。`SpotlightConfig` は `extra="forbid"` なので、保存済みの DB の値が読めなくなる。先に `src/pir/loader.py:strip_legacy_pir_keys` に `spotlight.window` を読み捨てる処理を足す (新しい dict を作る)。
  4. `config/delivery/pir.yaml` の `window:` の 21 行を消す。`src/vocab/registry.py:247` のコメントを直す。
  5. 画面に「Spotlight は直近 7 日分を毎日作ります」と書く (PirEditPage の Spotlight の有効化の下)。
- データの移行: なし (読み捨て。次の保存で消える)。
- テスト: `tests/unit/test_pir_loader.py::test_legacy_spotlight_window_is_ignored` — `window` 付きの値が読める。
- 確認: `uv run pytest tests/unit`。デプロイ後、SIR の一覧が全件読める (`GET /api/v1/pir` の件数が前と同じ)。
- 戻し方: revert (DB の値は残るので読める)。
- 完了の条件: 画面に期間の選択が無い。
- 利用者の判断: なし
- コミット: `refactor(pir): remove the unused spotlight window setting`

## SF-17 利用者に見える語で SIR が「PIR」と出る
- 重大度・規模: MEDIUM・M　依存: M9(e) (本節が語の定義元)
- 現状: 2026-09-16 の改名で、コードの `pir` は SIR、常設の問いが PIR。下の「旧→新」が残る。2 巡目の調査の一覧のうち `PIR ブリーフ` の系統 (`pir_brief.py:251,264`、`discord_brief.py:248`、`PirBriefSection.tsx:80`) は常設の問いなので正しい。変えない。
- 原因: 語を各所に直接書いている。
- 変更:
  1. `src/pir/labels.py` (新規): `SIR_NAME = "SIR"`、`PIR_NAME = "PIR"`、`SIR_FOCUS_TITLE = "SIR Daily Focus"`、`SIR_ACHIEVEMENT_TITLE = "SIR 達成度"`。
  2. `frontend/src/utils/labels.ts`: `export const REQUIREMENT_NAME = { sir: "SIR", pir: "PIR" } as const;`
  3. 文字列:
| ファイル:行 | 旧 | 新 |
|---|---|---|
| src/digest/pir_daily_focus.py:513,529,659 | `PIR Daily Focus` | `SIR_FOCUS_TITLE` |
| 同 514 | `各 PIR 領域` | `各 SIR 領域` |
| 同 660 | `{n} PIR で match あり` | `{n} 件の SIR に該当あり` |
| src/digest/discord_brief.py:357,363 | `**PIR Daily Focus**` | `**{SIR_FOCUS_TITLE}**` |
| src/synthesis/discord.py:31 | `■ PIR 達成度` | `■ SIR 達成度` (`brief_payload.py` はこの定数を読むので追従) |
| src/pir/integration.py:154 (docstring だけ) | `PIR 達成度` | `SIR 達成度` |
| src/pipeline/runners.py:235 | `PIR {n} 領域` | `SIR {n} 領域` |
| src/forecast/burst.py:278 | ` ⚑PIR` | ` ⚑SIR` |
| src/ui/api/pir.py:315,324,402,405,453,479,498、spotlight.py:142,160 | `PIR が…` / `PIR の` | `SIR …` |
| src/ui/api/config_history.py:34 | `PIR (優先情報要件)` | `SIR (収集要求)` |
| src/ui/api/product_routing.py:30 | `PIR スポットライト` | `SIR Spotlight` |
| src/ui/api/model_tiers.py:43,47,64 | `PIR Spotlight` / `PIR compile` | `SIR Spotlight` / `SIR の構造化` |
| src/ui/services/file_catalog.py:32,64,65,71,230,231,237,289,428-435,456,462,497,560,561 | `PIR` | `SIR` (分類名 `配信・PIR` は `配信・SIR`。l.464 の環境変数名は変えない) |
| src/ui/services/actor_threat.py:186 | `PIR 掲載:` | `SIR 掲載:` |
| src/ui/services/fill_rate_audit.py:958,973,978 | `PIR LLM判定` / `PIR {id}` | `SIR …` |
| frontend DailyBriefPage.tsx:226 | `PIR Daily Focus — N 領域 (24h)` | `SIR Daily Focus — N 領域 (24h)` |
| LedgerView.tsx:151 | `PIR {n}` | `SIR {n}` |
| FlowPage.tsx:1025 | `クリックで PIR を編集` | `クリックで SIR を開く` (行き先は閲覧面) |
  LLM への指示文 (`src/pir/llm_judge.py:77,82` と `prompts/` の全部) は変えない。学習した入力が変わるため。識別子・環境変数・API path は変えない。
- データの移行: なし (過去の投稿の文は残る)。
- テスト: `tests/unit/test_requirement_labels.py::test_sir_surfaces_do_not_say_pir` — 上の表の Python ファイルの文字列定数 (AST。docstring と log を除く) に `PIR ` が無いこと。対象外は定数 `ALLOW` (pir_brief.py、discord_brief.py:248、llm_judge.py)。既存の `test_intel_discord_delivery.py:93,244`、`test_main.py:2271-2321` の期待値を直す。
- 確認: `uv run pytest tests/unit`。朝の投稿の見出しが `SIR Daily Focus`。
- 戻し方: revert。
- 完了の条件: テスト成功。
- 利用者の判断: なし (09-16 の改名の残り)。
- コミット: `fix: say SIR for collection requirements in user-visible text`

## SF-18 事象ニュースの既定で隠れる事象があることが分からない
- 重大度・規模: MEDIUM・S　依存: なし
- 現状: `EventNewsPage.tsx:32` の既定は「注意以上」。933 件中 153 件が隠れる (2 巡目の調査の測定)。（12-27 再計算: 分母は写しの期間内で公開面にもある事象。今日の値は 927 件中 151 件。写しの事象全体では割合がずっと高い）
- 原因: 既定の絞り込みを画面が言わない。
- 変更: `EventNewsPage.tsx` の一覧の上 (`{error && …}` の前) に、`isDefaultSeverity(query.severity)` のとき次の 1 行を出す (`text-[13px] text-fg-subtle`): `深刻さ「注意以上」の事象を表示しています。参考程度の事象は含みません。` と、ボタン `すべて表示` (押すと `severity.minSeverity=""`)。件数は出さない (別の問い合わせが要る)。
- データの移行: なし
- テスト: `EventNewsPage.test.tsx::default filter is announced`
- 確認: 既定で文が出て、「すべて表示」で消える。
- 戻し方: revert。
- 完了の条件: 同上。
- 利用者の判断: 既定そのものは 2026-10-04 の承認を保つ。
- コミット: `fix(ui): state the default severity filter on the event news page`

## SF-19 SIR の詳細 (閲覧) で承認と有効化ができる
- 重大度・規模: LOW・S　依存: なし
- 現状: 変更不要。`PirDetailPage.tsx:89-113` は設定への**リンク**だけで、`pirApi.approve` / `toggle` の呼び出しは無い (grep、2026-12-27)。2 巡目の調査の指摘は誤り。l.222 の Spotlight 再生成は閲覧面に残す決まり (出し分けは M7 の `cap.canWrite`)。

## SF-20 使われていない API が残る
- 重大度・規模: LOW・S　依存: flags FL-11、data DA-02/04/05
- 現状: 画面からの呼び出しが無い: `/api/v1/db-pool`、`/api/v1/export/articles.csv`、`/api/v1/semantic-search`、`/api/v1/pir/suggestions`、`/api/v1/llm-usage/local-summary`、`POST /api/v1/config/env`、`GET`/`DELETE /api/v1/notes/{article_id}`、`GET /api/v1/runs/pipelines`・`/runs/recent`・`POST /runs/start` (`api/runs.ts` に呼ばれない wrapper だけがある)、shadow の summary 4 本。`POST /prompts/{id}/blocks/preview` は使われている (`useBlockDraft.ts`)。
- 原因: 画面の置き換えで経路を残した。
- 取り下げ: `POST /prompts/{id}/blocks/preview` の削除。理由: `useBlockDraft.ts` が呼んでいる。
- 変更 (経路ごと):
| 経路 | 扱い |
|---|---|
| POST /config/env (pages.py:1044) | 削除。`config_env_save` と専用の補助。`test_ui_app.py:325`、`test_read_only_middleware.py:645`、`write_policy` の行も直す (645 は別の write 経路に差し替える) |
| GET /semantic-search (articles_feed.py:713) | 経路だけ削除 (検索の関数は他が使う)。`test_ui_app.py:574,592` |
| GET /pir/suggestions | 経路と専用の関数を削除 |
| POST /prompts/{id}/blocks/preview | 残す (`useBlockDraft.ts` が呼ぶ) |
| GET・DELETE /notes/{article_id} | 残す (PUT の空保存が削除を兼ねる。GET は CLI・調査用)。docstring に 1 行 |
| GET /runs/pipelines・/runs/recent、POST /runs/start | SF-04 (束 2-6、本項より先) で経路と wrapper を削除済み。本項では何もしない |
| GET /db-pool、GET /llm-usage/local-summary | 残す (障害調査と運用の確認で CLI から読む)。module の docstring に「画面なし・CLI 用」と 1 行 |
| GET /export/articles.csv | 削除 (2026-12-27 に決定)。`pages.py:474` の `export_articles_csv`、`test_ui_app.py:675-700`、`test_public_news_api.py:37` を直す |
| geo-rescue-shadow summary | DA-02 が削除 |
| triage / severity-c の shadow summary | data DA-05 が経路ごと削除 |
| routing-v2 の shadow summary | 残す (`routing_v2_shadow` は data の台帳で残る) |
| GET /api/health | 残す (監視が使う) |
- データの移行: なし
- テスト: `test_ui_app.py::test_removed_routes_return_404`
- 確認: `uv run pytest tests/unit`
- 戻し方: revert
- 完了の条件: 表の「削除」が 404
- 利用者の判断: 決定 (2026-12-27): CSV の出力は削除する。
- コミット: `refactor(ui): remove unused API routes`

## SF-21 廃止した月次の状況総括が書き出しと画面に残る
- 重大度・規模: LOW・S　依存: SF-13 (一覧の JSON)
- 現状: `SCREEN_ENDPOINTS` に monthly。`v1.py:474,480` が monthly を受ける。`widgets/situational.tsx:102,198` に monthly の枝。最終生成は 2026-08-31。
- 原因: 2026-09-29 の廃止で読み側を残した。
- 変更: SF-13 の JSON の `synthesis` の `p` から `monthly` を外す。`v1.py:474,480` の許可を `("daily","weekly")` にする (それ以外は weekly)。`situational.tsx` の monthly の枝と型を消し、保存された widget 設定 `period="monthly"` は `auto` 扱いにする。`api/types.ts:343,436` と `state/filters.ts:4` の `"monthly"` を消す (`filters.ts:66` の読み替えは残す)。DB の過去行は残す。
- データの移行: なし
- テスト: `tests/unit/test_ui_app.py::test_synthesis_monthly_falls_back_to_weekly`
- 確認: `grep -rn "monthly" frontend/src` が読み替えの 1 箇所だけ。
- 戻し方: revert
- 完了の条件: 同上
- 利用者の判断: なし
- コミット: `refactor: drop the retired monthly synthesis from readers`

## SF-22 websocket が閲覧専用の middleware を通らない
- 重大度・規模: LOW・S　依存: なし
- 現状: `src/ui/ws/realtime.py:77` `/ws/v1/events`。HTTP の middleware は websocket に掛からない。readonly でも認証なしで接続できる (2026-12-27 に 8002 へ接続して `101 Switching Protocols` を確認)。readonly は scheduler を持たないので流れる事象はほぼ無い。
- 原因: middleware の種類。
- 変更: `src/ui/app.py:858` 付近で、`READ_ONLY` が有効な instance では `ws_router` を登録しない。`frontend/src/hooks/useWebSocket.ts` は呼び出し側を変えず、hook の中で `useRuntimeFlags().read_only` が true なら接続しない。`useCapability` の検査 (M7) の例外にこの hook を足す。
- データの移行: なし
- テスト: `test_read_only_middleware.py::test_websocket_is_not_served_on_readonly`
- 確認: readonly (8002) への websocket 接続が失敗し、8001 は成功。
- 戻し方: revert
- 完了の条件: 同上
- 利用者の判断: なし
- コミット: `fix(security): do not serve the websocket on the readonly instance`

## SF-23 文書が存在しない denylist を指す
- 重大度・規模: LOW・S　依存: SF-03 の文書の修正と同じコミット可
- 現状: `AGENTS.md` §12 に `READ_ONLY_GET_DENYLIST` が 2 箇所、`App.tsx` と `nav.ts` のコメントにも。実装は `PUBLIC_GET_ALLOWLIST` (default-deny)。
- 原因: 2026-08-25 の反転で文書を直していない。
- 変更: `AGENTS.md` の「運用系 read API は denylist に 1 行足す」を「匿名に出すものだけ `PUBLIC_GET_ALLOWLIST` に足す。足さなければ認証が要る」にする (AGENTS.md の文は repo M12 の訂正表と同じもの。先に入った方が書く)。コメントの名前も直す。
- データの移行: なし
- テスト: repo M11 (`tests/unit/gates/`) の `test_docs_facts.py` (AGENTS.md)。`src` と `frontend/src` のコメントは下の確認の grep で見る。
- 確認: grep が 0 件。
- 戻し方: revert
- 完了の条件: 同上
- 利用者の判断: なし
- コミット: `docs: describe the public GET allowlist`

## SF-24 配信に添える STIX に tool と被害組織が無い
- 重大度・規模: LOW・S　依存: なし
- 現状: `src/cti/stix/facts.py` `facts_from_briefing` (l.126-167) は `tools` と `victim_orgs` を渡さない。`facts_from_db` は渡す (l.80,84)。briefing の metadata には `tools` と `victim_orgs` がある (`pipeline/persistence.py:589,712`)。
- 原因: 欄を足したとき片方だけ直した。
- 追加の確認 (2026-12-27): `created` と `published` も渡さないので、添付の report は `published`=生成時刻になり、同じ記事の API の書き出しと `created` が違う (docs/stix_export.md の「同じ id は同じ created」に反する)。DB 版の値は保存時の変換を通る: tool は `normalize_tool` で malware に移ることがあり、victim_org は article_type が recap / opinion / advisory なら保存せず、`normalize_victim_org_display` と `is_vendor_noise` を通る (`pipeline/persistence.py:700-766`。l.589 は別の IOC の絞り込み)。
- 変更: `persistence.py:700-766` の変換を `src/cti/stix/facts.py` から呼べる純関数 `persisted_entities(meta, article_type) -> tuple[tools, malware, victim_orgs]` に出し、保存と `facts_from_briefing` の両方が使う。`facts_from_briefing` は `created` / `published` に記事の公開時刻 (`msg.sources[0]` の時刻。無ければ取込時刻) を渡す。
- データの移行: なし
- テスト: `tests/unit/test_stix_facts.py` (新規)`::test_briefing_and_db_facts_agree_on_tools_and_victim_orgs`
- 確認: `uv run pytest tests/unit -k stix`
- 戻し方: revert
- 完了の条件: 同上
- 利用者の判断: なし
- コミット: `fix(stix): carry tools and victim orgs in briefing bundles`

## SF-25 Discord の見出しの候補が、存在しない `title_ja` を読む
- 重大度・規模: LOW・S　依存: なし
- 現状: `digest/discord_brief.py:134` が `lead.get("title_ja")`。`high_threat_digest.py` の payload にこの欄は無い (c19f627f)。
- 原因: 欄を作る側を作らなかった。
- 変更: `_title_candidates` から `ja` の行を消し、`japanese = [headline] if headline and not is_foreign_title(headline) else []` にする。docstring から `title_ja` を消す。欄を新しく作らない (YAGNI)。
- データの移行: なし
- テスト: 既存の見出しの試験が成功。`tests/unit/test_discord_brief_v3.py` の `test_english_title_replaced_by_title_ja_field` (l.141) は消す。
- 確認: `uv run pytest tests/unit -k discord_brief`
- 戻し方: revert
- 完了の条件: `grep -rn "title_ja" src/digest` が 0 件
- 利用者の判断: なし
- コミット: `refactor(digest): drop the never-populated title_ja lookup`

## SF-26 アクターの要約にモデルの生トークン `<0xE5>…` が残る
- 重大度・規模: LOW・S　依存: なし (M13 があればその関門を使う)
- 現状: `config/cti/actor_aliases.yaml:3786` (`admin_338`)。421 件中 1 件。
- 原因: `src/cti/mitre_sync.py` `translate_summary` (l.611) が出力を検査しない。
- 変更: 同関数に定数 `_RAW_BYTE_TOKEN = re.compile(r"<0x[0-9A-Fa-f]{2}>")` を足し、`out` が一致または空なら `_log.warning("mitre_sync_translate_garbled")` を出して `text` を返す (runner は「翻訳できなかった」扱いで次回に再試行する)。
- データの移行: `config/cti/actor_aliases.yaml` の `admin_338` の `（<0xE5><0x9B><0xAE>）` を消す (「lure（囮）」でよい)。git 管理の YAML なので revert できる。本番の反映は通常のデプロイ。
- テスト: `tests/unit/test_mitre_sync.py::test_garbled_translation_is_rejected`、`::test_actor_summaries_have_no_raw_byte_tokens` (YAML 全件)。
- 確認: `grep -c "<0x" config/cti/actor_aliases.yaml` が 0。
- 戻し方: revert
- 完了の条件: 同上
- 利用者の判断: なし
- コミット: `fix(cti): reject garbled MITRE summary translations`

## SF-27 ジョブ計画は版が残るのに、履歴の画面から戻せない
- 重大度・規模: MEDIUM・S　依存: なし
- 現状: `config_history.py:29` `_KNOWN_KEYS` に `job_schedules` が無い (`job_registry.py:27`)。
- 原因: 名簿の足し忘れ。
- 変更:
  1. `_KNOWN_KEYS` に `"job_schedules": "ジョブ計画"`。
  2. `revert_config` の引数に `request: Request` を足し、`_invalidate(key)` の後、`key == "job_schedules"` かつ `request.app.state.scheduler` があれば `apply_job_registry(scheduler, load_jobs())` を呼ぶ (失敗は `_log.warning("job_registry_apply_failed")` と応答の `"applied": False`)。
  3. 戻す前の値を検証する: `JobDef.model_validate` を全件に通し、失敗なら 400。
- データの移行: なし
- テスト: `tests/unit/test_config_history_api.py` (新規)`::test_job_schedules_revert_reapplies_scheduler`、`::test_every_config_key_is_registered` (`src` の `save_config(` に渡る定数の一覧が `_KNOWN_KEYS` に含まれる。例外は理由付きで列挙)。
- 確認: ローカルで時刻を変えて戻すと、`GET /api/v1/jobs` の next_run_at が元になる。
- 戻し方: revert
- 完了の条件: 同上
- 利用者の判断: なし
- コミット: `fix(ui): expose job schedules in config history and re-apply on revert`

## SF-28 接続先の URL を変えると、保存済みの API キーが新しい先へ送られる
- 重大度・規模: MEDIUM・S　依存: なし (SF-03 で遠隔の口は閉じる)
- 現状: `model_tiers.py:544` `save_llm_endpoints_api`。同じ名前の `base_url` を変えられる。l.~311-323 がキーを `base_url` に送る。登録中の接続先は 0 (2026-12-27)。
- 原因: キーが名前に結び付き、URL に結び付かない。
- 変更: `save_llm_endpoints_api` で保存の前に、現行の `load_llm_endpoints()` と名前で突き合わせる。`urlsplit` の `(scheme, hostname, port)` が変わり、`endpoint_api_key(name)` が空でないなら 400: `接続先「{name}」の URL を変えるには、先に API キーを削除してください` 。`validate_llm_endpoints` は変えない。
- データの移行: なし
- テスト: `tests/unit/test_model_tiers_api.py` (新規)`::test_changing_endpoint_host_with_stored_key_is_rejected`、`::test_same_host_path_change_is_allowed`
- 確認: `uv run pytest tests/unit -k endpoint`
- 戻し方: revert
- 完了の条件: 同上
- 利用者の判断: なし
- コミット: `fix(security): do not forward a stored endpoint key to a new host`

## 作業の順
正は [03_procedure.md](../03_procedure.md) の束の表である。下は本書の項目を束に対応させたもの。
配備 (D)・配信 (P)・`.env` の変更・古い配信の削除は、どれも利用者の承認の後に行う (03_procedure §1.4)。配備は `kuebiko` と `readonly` だけで、本番のコンテナは止めない。DB への書き込みは無い。

| 束 | 本書の項目と順 | 印 |
|---|---|---|
| 0-2 | SF-01・SF-02 の 1 コミット → 配信 → 古い配信の削除 (利用者) | P、ホスト |
| 0-11 | SF-29、SF-34 (CT-16・DA-11 と同じ束) | D、P |
| 0-12 | SF-13 → `QueryState` (M7) → SF-32 | D、P |
| 2-4 | SF-12 (M6 の 2〜4)、SF-11 → SF-21、SF-30 | D、P |
| 2-5 | SF-05、SF-08 → `useCapability` と静的スタブ → SF-06、SF-07 → SF-10、SF-14、SF-15 | D、P |
| 2-6 | `write_policy.py` → SF-04 → SF-03 → SF-23、SF-27、SF-28 | D、ホスト (`.env`) |
| 2-7 | SF-09 (2-5 の SF-05・SF-08 の後) | D、P |
| 5-4 | SF-16〜SF-18、SF-20、SF-22、SF-24 → SF-31、SF-25、SF-26、SF-33 | D (画面の分は P も) |

SF-19 は変更なし。
`utils/intelNav.ts`・`App.tsx`・`DailyBriefPage.tsx` は束 2-5 と 2-7 の両方が触る。後の束が取り込み直す。

---

## SF-29 channel の絞り込みが黙って無効になる
- 重大度・規模: HIGH・S　依存: なし
- 現状: `GET /api/v1/articles?channel=vuln` (ops も、未知の値も) が絞り込まずに全件を返す。事象ニュースの絞り込みも同じ (`_matching_article_ids`)。画面の channel の選択肢は registry から出るので、`vuln` を選ぶと全件が「vuln」として出る。30 日で posted_channel=vuln は 289 件。vuln は 2026-10-10 に registry へ加わった。
- 原因: `src/ui/api/articles_feed.py:84` の `_ALLOWED_CHANNELS` が registry の写しで、l.152 は未知の値を `None` (絞り込みなし) にする。同じ写しが `HistoryPage.tsx:108` のチップ、`digest/high_threat_digest.py:147` の `OTHER_CHANNELS` (l.95 は alert と vuln を除くのに「その他」に vuln が無い)、`discord_brief.py:39` の表示名にもある。
- 変更:
  1. `_ALLOWED_CHANNELS` を消し、`src/tools/channel_registry.py` の既存の `known_channel_ids()` に過去の値 `{"grok_daily"}` を足した集合で判定する。判定は `_build_facets` の中で行う (browse・検索・事象ニュースが共有する)。
  2. 未知の値は 400 (`{"detail": "unknown channel"}`)。無視して全件を返さない。
  3. `HistoryPage` のチップは `useChannels()` から作る。`OTHER_CHANNELS` と表示名は registry の label を使う (`vuln` を含める)。
- データの移行: なし。
- テスト: `tests/unit/test_articles_feed.py` (新規)`::test_every_registry_channel_filters` (registry の各 id で、返る行の posted_channel がその id だけ)、`::test_unknown_channel_is_rejected`。
- 確認: `curl -s 'http://127.0.0.1:8001/api/v1/articles?channel=vuln&limit=50'` の posted_channel が vuln だけ。
- 戻し方: revert。
- 完了の条件: 上の 2 テストが成功。
- 利用者の判断: なし。
- コミット: `fix(api): derive channel filter from the registry and reject unknown values`

## SF-30 写しの検索とベンダー絞り込みが運用版と違う結果を出す
- 重大度・規模: MEDIUM・M　依存: M6
- 現状 (2026-12-27、86 組を写しの絞り込み関数と運用 API で比較): category / 重要度 / 関係 / 期間 / intent / pir / actor は写しの期間内で欠けが 0。検索は写しが見出し+要点 (平均 202 字) しか見ないため大きく欠ける (運用の上位 100 件のうち写しにある事象で: 「ransomware」85、「脆弱性」52、「中国」38、「Fortinet」47/65、「CVE-2025」49/53 が落ちる)。ベンダーは写しが部分一致、運用が完全一致で、「Linux」は写しに 36 件多い（12-27 再計算）。
- 原因: `frontend/src/api/mirrorEventsFilter.ts` `matchesSearch` は headline + preview のみ。運用は事象の全版の見出しと本文 + 構成記事の題・要約・本文 (`repo_eventnews.py:315`)。
- 変更:
  1. `export_mirror.py` が事象ごとの検索用の文 (`{id: text}`) を作る。中身は公開済みの欄だけ (見出し、news の本文、構成記事の題と要約)。1 件ずつ `_gate` に通し、`_write_shards(out, "eventnews-search", texts, 64)` で `shards/eventnews-search/<NNN>.json` に書く (`SHARD_COUNTS` に `"eventnews-search": 64`。約 31MB)。`mirrorShards.ts` の `ShardKind` に足し、画面は最初の検索のときに全束を読む。M6 に family `shard:eventnews-search` (木は `{"kind":true,"shard":true,"count":true,"items":{"id":true,"item":true}}`) を `families.json` と `mirror_allow.json` に足す。試した近似で上の 5 語は 91 / 93 / 97 / 42(65 中) / 50(53 中) まで戻る (残りは記事の本文にだけある語で、写しは本文を持たない)。（12-27 再計算: この 5 値と約 31MB は、事象の metadata (判断の文・エンティティ) も含めた場合の値。上に挙げた欄だけなら約 23MB で 90 / 86 / 93 / 39 / 35。metadata を含めるかは実装で決める）
  2. 検索欄に写しでは「本文は対象外」と 1 行出す。
  3. ベンダーの一致を完全一致 (大文字小文字を無視) にする。
  4. 記事の検索 (`matchesArticleSearch`) は現状のまま (本文を持たない)。
- データの移行: なし。
- テスト: `mirrorEventsFilter.test.ts::search matches member titles`、`::vendor match is exact`。
- 確認: 写しで「Fortinet」を検索し、運用の結果と件数を比べる。
- 戻し方: revert と再配信。
- 完了の条件: 本文だけに一致する分を除いて欠けが無い。
- 利用者の判断: 決定 (2026-12-27): 束 (約 31MB) を配信に足す。
- コミット: `feat(mirror): search the published event text`

## SF-31 STIX の同じ id の中身が書き出しごとに違う
- 重大度・規模: LOW・M　依存: SF-24
- 現状: 本番の束 (記事 200、事象 60、情勢 40、アクター 80) は schema の誤り 0、ぶら下がり参照 0。ただし同じ id・同じ modified で中身が違うオブジェクトがある: intrusion-set / threat-actor の `primary_motivation` (記事ごとの intent)、被害組織 identity の sectors と名前の大小文字、malware / tool の名前の大小文字、indicator の `valid_from` (アクター束)。束の中では重複除去が最初の 1 件を黙って残す。主題が組織だけ (threat-actor) の報告には uses / targets / indicates が無い (11 束)。`MAX_MEMBERS` / `MAX_EVIDENCE` = 30 の打ち切りは仕様に無い。
- 原因: 記事ごとの値を共有オブジェクト (SDO) の欄に入れている。
- 変更 (`src/cti/stix/objects.py`、`article.py`):
  1. `primary_motivation` を actor の SDO から外し、report の kuebiko 拡張に入れる (schema に欄を足す)。
  2. 被害組織の identity から sectors を外す (sector の identity は別に targets されている)。
  3. 名前は辞書の正規表記、辞書に無ければ小文字化した値から決める。
  4. indicator の `valid_from` を固定の `REFERENCE_TS` にし、観測時刻は report 側に置く。
  5. docs/stix_export.md に 30 件の打ち切りと、組織主題には関係を張らないことを書く。
- データの移行: なし (書き出しは毎回生成)。
- テスト: `tests/unit/test_stix_stable_objects.py::test_same_id_has_same_content_across_articles`。
- 確認: `uv run pytest tests/unit -k stix`。
- 戻し方: revert。
- 完了の条件: 同上。
- 利用者の判断: 決定 (2026-12-27): 組織主題には張らない (今のまま)。仕様に書く。
- コミット: `fix(stix): keep shared objects stable across exports`

## SF-32 写しの脅威アクターと地図の絞り込みが失敗し、アクターは黙って 0 件になる
- 重大度・規模: HIGH・M　依存: M7 の `QueryState`、SF-13 (`staticEndpoints.json`)。束 0-12 で入り、`useCapability` はまだ無い
- 現状 (2026-12-27、写しで操作): `/app/intel/threats` の 国・系統・JP・高 を選ぶと `snapshot` / `threats` が 501 になり、アクター 0 件と表示する (失敗の表示なし)。`/app/map` は 全期間・地政学・ランサム・その他・報道・台帳・発生時刻・全件・高のみ・地域・セクター別 の 11 操作が 501 で、「地図データの取得に失敗しました: 501」と空のランキングになる。
- 原因: 写しは書き出した URL の組だけを持つが、画面は全部の選択肢を出す。
- 変更:
  1. 脅威アクター: static では `mirrorFetch` が `threats?time=T` の全件を読み、`nation` / `family` はアクター行の欄でブラウザ側で絞る (`snapshot` も同じ)。`JP`・`高` は記事単位の絞り込みで再現できないので static では出さない。
  2. 地図: `staticEndpoints.json` にある組になる選択肢だけを有効にする。判定は新規 `frontend/src/api/isExported.ts` の `isExported(url: string): boolean` (JSON を params の直積に展開した集合に含まれるか)。`import.meta.env.VITE_MIRROR === "1"` のときだけ使う。無い選択肢は押せない表示にし「公開版には含まれません」を添える。
  2b. ランサム (30 日) を書き出しに足す。`staticEndpoints.json` に次の 3 本を足す (`params` は `{}`)。引数の順は `frontend/src/api/geo.ts` の組み立てと同じにする。
      `/api/v1/geo/cyber-map?days=30&threat_class=ransomware&source_status=all&min_importance=medium_up&pmesii=all&time_basis=report`
      `/api/v1/geo/sub-country-points?days=30&threat_class=ransomware&source_status=all&min_importance=medium_up&time_basis=report`
      `/api/v1/geo/trend?days=30&threat_class=ransomware&group_by=country&domain=cyber&source_status=all&min_importance=medium_up&pmesii=all`
      ランサム選択中の国の記事とセクター別の推移は書き出さない (`QueryState` が「この版では…表示できません」を出す)。
  3. どちらも M7 の `QueryState` で失敗を表示する。
- データの移行: なし。
- テスト: `mirrorFetch.test.ts::threats nation filter is applied client side`、`MapPage.test.tsx::static disables unexported facets`、`isExported.test.ts::ransomware 30 days is exported`。
- 確認: 写しで全部の操作をして 501 が 0 件。
- 戻し方: revert と再配信。
- 完了の条件: 同上。
- 利用者の判断: 決定 (2026-12-27): ランサム (30 日) だけ書き出しに足す。「全期間」は足さない。
- コミット: `fix(mirror): filter actors client side and disable unexported map facets`

## SF-33 狭い画面 (390px) で一部の画面がはみ出す
- 重大度・規模: LOW・S　依存: なし
- 現状 (2026-12-27、390×844): 公開の標準面は全画面で問題なし。写し: 週刊深掘りの長い URL が切れて横に動く (160px)、根拠の画面の日時が 73px はみ出す。運用: 深掘りの URL (313px)、情報フローの「削除」ボタンが画面外 (65px)、ジョブの時間軸のラベルが切れる (25px)。地図の目印は対象外。
- 原因: 長い URL に折り返しが無い。横並びの行が縮まない。
- 変更: markdown 本文のリンクに `break-all`、行に `flex-wrap` / `min-w-0` を足す。対象は `pages/DeepDivePage.tsx` (URL)、`components/tabs/SynthesisTab.tsx` の根拠の画面 (日時)、`pages/FlowPage.tsx` (ルールの「削除」の行)、`pages/jobs/JobTimeline.tsx`・`timelineParts.tsx` (ラベル)。
- データの移行: なし。
- テスト: 自動の試験は足さない (`frontend/e2e` は無い)。手で確認する。
- 確認: 上の画面を 390px で開く。
- 戻し方: revert。
- 完了の条件: 上の 5 箇所で横に動かない。
- 利用者の判断: なし。
- コミット: `fix(ui): wrap long links and rows on narrow screens`

## SF-34 写しの絞り込み済みの記事一覧が、期間外と分析専用の行を公開し、開けない
- 重大度・規模: MEDIUM・S　依存: なし (束 0-11 で SF-13 より先に入る。`SCREEN_ENDPOINTS` を直接直す)
- 現状 (2026-12-27、書き出し済みの全 `data/api/*.json` を走査): 記事一覧のファイル 185 本のうち 85 本に、詳細の束に無い行がある (2,965 行中 944 行)。874 行は写しの期間 (30 日) より古い。70 行 (30 記事) は `analysis_only` で、`export_mirror.py:640` の「配信していない分析専用の行は写さない (公開の方針)」に反して題と要約が公開されている。どちらもクリックするとサイドピークが取得に失敗する。`articles.json` (7,488 行) は欠け 0。事象の構成記事も 11,245 中 3,787 が束に無い。
- 原因: `SCREEN_ENDPOINTS` の `/api/v1/articles?…` は API の応答をそのまま書き出し、期間と `analysis_only` の絞り込み (`_fetch_articles`) を通らない。`mirrorFetch` は全件の `articles.json` よりこのファイルを先に読む。
- 変更:
  1. `export_mirror.py` の `SCREEN_ENDPOINTS` から `/api/v1/articles?…` を全部消し、使われなくなる `_ARTICLE_CATEGORIES`・`_ARTICLE_SEVERITY_QUERIES` も消す (後の SF-13 の `staticEndpoints.json` にも入れない)。写しは `fallbackArticles` が `articles.json` から作る。`limit=5&include_summary=1` の widget 用も同じ (`include_summary` は対応済み)。
  2. 消す URL の指定 (category、min_severity、relevant_only、include_strategic、limit、include_summary) は `ARTICLES_FALLBACK_SUPPORTED` に全部ある。足さない。
  3. 事象の構成記事: `export_mirror.py` が事象の詳細の `members[]` に `has_detail: bool` (記事の束に id があるか) を足す。`frontend/src/api/eventnews.ts` の `EventNewsMember` に `has_detail?: boolean` を足し、`false` なら出典 URL へのリンクと「公開版に詳細はありません」にする。ほかの根拠のリンクは変えない。
- データの移行: なし。
- テスト: `tests/unit/test_mirror_anonymous_export.py::test_every_listed_article_has_a_detail_and_is_not_analysis_only`、`mirrorFetch.test.ts::article facets are served from the full list`。
- 確認: 書き出し後、全ファイルの `article_id` を束と照合して一覧の欠けが 0、`analysis_only` が 0。
- 戻し方: revert と再配信。
- 完了の条件: 同上。
- 利用者の判断: なし。
- コミット: `fix(mirror): build article facets from the filtered full list`

## 付録 A 許可リスト (family ごとの許可木)
`public:*` は `src/export/public_allow.json`、他は `src/export/mirror_allow.json` に、`{"<family>": <下の JSON>}` の形で入れる。上の「落とす表」のキーは既に除いてある。空配列だった欄は、API の型 (`frontend/src/api/*.ts`) と本番の応答 (2026-12-27、各 family の複数の id・窓) で確定し、下の木に足した。`public:news/{id}` の `generated` / `updated_at` / `follow_up_sources` / `citations[].source_tier` / `related.*.member_count` / `related.*.last_reported_at` と `index.items[].updated_at` / `follow_up_sources` は画面が読まない欄で、機微ではないので残す (落としてもよい)。次の 1 件だけは確定済みなのでここで直して入れる: `/api/v1/news-views` は `{"views":{"id":true,"label":true,"filters":{"*":true}}}`。

**`/api/v1/actor-options`**
```json
{"actors":{"id":true,"name":true}}
```
**`/api/v1/actors`**
```json
{"actors":{"aliases":true,"ambiguous":true,"associated_malware":true,"canonical":true,"context_cues":true,"description":true,"family":true,"first_seen":true,"id":true,"kind":true,"mitre_group":true,"mitre_ttps":true,"motivation":true,"nation":true,"notable_campaigns":true,"references":true,"source_slugs":true,"sponsor":true,"sponsor_org":true,"summary":true,"target_regions":true,"target_sectors":true,"used_by_pirs":true},"families":true}
```
**`/api/v1/actors/observed-summary`**
```json
{"summaries":{"*":{"last_month":true,"matched_names":true,"subject_total":true}}}
```
**`/api/v1/actors/{id}/history`**
```json
{"actor_id":true,"alias_usage":"**","epoch_month":true,"merged_from":true,"months":{"campaigns":"**","countries":"**","distinct_sources":true,"japan_targeted":true,"kev_hits":true,"malware":"**","month":true,"sectors":"**","subject_articles":true,"ttps":"**"},"note":true,"requested_id":true,"series":{"month":true,"subject_articles":true}}
```
**`/api/v1/actors/{id}/situations`**
```json
{"actor_id":true,"situations":{"domain":true,"kind":true,"last_evidence_at":true,"opened_at":true,"situation_id":true,"status":true,"title":true},"total":true}
```
**`/api/v1/affected-vendors`**
```json
{"vendors":true}
```
**`/api/v1/articles`**
```json
{"articles":{"analysis_only":true,"article_id":true,"category":true,"created_at":true,"event_date_label":true,"event_state":true,"feed_title":true,"id":true,"importance":true,"intent_confidence":true,"jp":true,"level":true,"malware_families":true,"posted_channel":true,"published_at":true,"relevant":true,"severity":true,"socio_political_intent":true,"strategic_weight":true,"summary":true,"technical_axis_summary":true,"title":true,"url":true,"victim_country":true,"victim_sector":true},"count":true}
```
**`/api/v1/channels`**
```json
{"builtin_ids":true,"channels":{"enabled":true,"id":true,"label":true,"order":true,"routable":true},"rule_refs":true,"webhook_masked":true,"webhook_set":true}
```
**`/api/v1/dashboard/overview`**
```json
{"actionable":{"current":true,"delta":true,"prior":true},"active_apt":{"current":true,"delta":true,"prior":true,"spiking":true},"as_of":true,"attention":{"detail":true,"href":true,"kind":true,"label":true},"importance":{"*":true},"japan_targeted":{"current":true,"delta":true,"prior":true},"kev":{"current":true,"delta":true,"new_count":true,"new_cves":true,"prior":true},"nations":{"current":true,"delta":true,"key":true,"label":true,"prior":true,"share_delta_pp":true,"share_pct":true,"share_prior_pct":true},"notable_actors":{"actor_id":true,"canonical":true,"nation":true,"sparkline":true,"tag":true,"total":true},"regions":{"current":true,"delta":true,"key":true,"label":true,"prior":true,"share_delta_pp":true,"share_pct":true,"share_prior_pct":true},"sectors":{"current":true,"delta":true,"key":true,"label":true,"prior":true,"share_delta_pp":true,"share_pct":true,"share_prior_pct":true},"source_confidence":{"news":true,"official":true,"research":true,"social":true,"unknown":true,"*":true},"vulnerabilities":{"article_id":true,"created_at":true,"cve":true,"cves":true,"cvss":true,"headline":true,"is_roundup":true,"jp":true,"kev":true,"nvd_url":true,"reasons":true,"severity":true,"tier":true,"title":true,"url":true,"actors":{"actor_id":true,"canonical":true,"nation":true,"basis":true,"count":true}},"window_days":true}
```
**`/api/v1/dashboard/summary`**
```json
{"days":true,"db_stats":{"articles":true},"summary":{"daily_posts":true,"importance":{"*":true},"posted_total":true}}
```
**`/api/v1/deep-dives`**
```json
{"items":{"candidate_count":true,"generated_at":true,"period_label":true,"recap_text":true,"selections":{"article_id":true,"composite":true,"feed_title":true,"importance":true,"pir":true,"roi":true,"title":true,"url":true}},"total":true}
```
**`/api/v1/feed-options`**
```json
{"feeds":{"title":true},"window_days":true}
```
**`/api/v1/geo/country/{iso}`**
```json
{"articles":{"article_id":true,"category":true,"created_at":true,"importance":true,"intent_confidence":true,"socio_political_intent":true,"status":true,"title":true,"url":true,"victim_sector":true,"victim_sector_label":true},"count":true,"iso":true,"label":true}
```
**`/api/v1/geo/cyber-map`**
```json
{"actors":{"actor_id":true,"label":true,"nation":true,"nation_label":true,"nation_lat":true,"nation_lon":true,"total":true,"victims":{"count":true,"iso":true,"label":true,"lat":true,"lon":true}},"excluded":{"accidental":true,"non_cyber":true,"unplaced":true},"generated_at":true,"geo_events":{"count":true,"intent_count":true,"intents":{"count":true,"intent":true},"iso":true,"label":true,"lat":true,"lon":true,"top_intent":true},"nodes":{"collected_count":true,"confidence":true,"count":true,"intent_count":true,"intents":{"count":true,"intent":true},"iso":true,"label":true,"lat":true,"lon":true,"posted_count":true,"precision":true,"sectors":{"count":true,"label":true,"sector":true},"source_count":true,"top_intent":true,"top_sector":true,"top_source":true,"top_source_share":true},"time_basis":true,"time_coverage":{"dated":true,"month_only":true,"occurred":true,"reported_only":true,"total":true,"unknown":true},"totals":{"countries":true,"placed_events":true},"unplaced_count":true,"window_days":true}
```
**`/api/v1/geo/sub-country-points`**
```json
{"generated_at":true,"points":{"article_ids":true,"count":true,"lat":true,"lon":true,"precision":true,"titles":true},"total_articles":true,"total_points":true,"unresolved_count":true,"window_days":true}
```
**`/api/v1/geo/trend`**
```json
{"buckets":true,"group_by":true,"series":{"counts":true,"key":true,"label":true}}
```
**`/api/v1/intel-graph/brief-context`**
```json
{"fired_indicators":{"indicator":true,"note":true,"scored_at":true,"situation_id":true,"title":true},"top_actors":{"count":true,"value":true},"window_label":true}
```
**`/api/v1/intel-graph/daily-briefs`**
```json
{"briefs":{"generated_at":true,"id":true,"period_label":true,"section_count":true,"slot":true,"title":true}}
```
**`/api/v1/intel-graph/daily-briefs/{id}`**
```json
{"brief":{"bluf":true,"generated_at":true,"id":true,"payload":{"alert_digest":{"counts":{"*":true},"event_total":true,"events":{"articles":true,"event_id":true,"headline":true,"is_japan":true}},"high_threats":{"evening_skipped":true,"items":{"article_id":true,"category":true,"category_label":true,"event_headline":true,"event_id":true,"is_japan":true,"source_tier":true,"title":true,"url":true},"total":true},"other_channels":{"alert":true,"japan_watch":true},"pir":{"high":true,"matches":{"feed":true,"importance":true,"tier":true,"title":true,"url":true},"summary":true,"title":true,"total":true},"pir_brief":{"headline":true,"moved":{"claim":true,"claim_unrevised":true,"confidence":true,"days_since_evidence":true,"fired_indicators":true,"missing_evidence":true,"moves":{"at":true,"count":true,"delta_type":true,"label":true,"reason":true},"open_indicators":true,"question":true,"situation_id":true},"moved_count":true,"still":{"claim":true,"claim_unrevised":true,"confidence":true,"days_since_evidence":true,"fired_indicators":true,"missing_evidence":true,"moves":{"at":true,"delta_type":true,"label":true,"reason":true,"count":true},"open_indicators":true,"question":true,"situation_id":true},"total":true,"unassessed":true,"window_hours":true},"synthesis":{"headline":true,"sections":{"key":true,"label":true,"text":true},"tradecraft":{"alternatives":true,"freshness_note":true,"indicators":true,"key_assumptions":true,"leading_assessment":true,"source_caveat":true}}},"period_label":true,"section_count":true,"slot":true,"sources":{"title":true,"url":true},"summary":true,"title":true}}
```
**`/api/v1/intel-graph/pmesii`**
```json
{"baseline_weeks":true,"cards":{"axis_id":true,"display":true,"is_degraded":true,"is_new":true,"is_spike":true,"recent_incidents":{"created_at":true,"feed_title":true,"importance":true,"title":true,"url":true},"related_actors":true,"spike_ratio_label":true,"top_countries":{"count":true,"label":true},"top_sectors":{"count":true,"label":true},"total_baseline_avg":true,"total_current":true},"focused_axis":true,"lookback_hours":true,"non_empty_count":true,"synthesis":{"article_count":true,"generated_at":true,"headline":true,"kind":true,"period_end":true,"period_start":true,"truncated":true,"weight_section":true,"truncated_note":true}}
```
**`/api/v1/intel-graph/situation`**
```json
{"cyber":{"actors":{"actor_id":true,"count":true,"label":true},"domains":{"axis":true,"count":true,"label":true},"intents":{"count":true,"intent":true},"recent":{"article_id":true,"date":true,"importance":true,"intent":true,"title":true,"url":true},"total":true,"tracked_actor_count":true,"sectors":{"sector":true,"label":true,"count":true}},"cyber_mention":{"domains":{"axis":true,"count":true,"label":true},"intents":{"count":true,"intent":true},"recent":{"article_id":true,"date":true,"importance":true,"intent":true,"title":true,"url":true},"total":true,"actors":{"actor_id":true,"label":true,"count":true},"sectors":{"sector":true,"label":true,"count":true},"tracked_actor_count":true},"cyber_target":{"actors":{"actor_id":true,"count":true,"label":true},"domains":{"axis":true,"count":true,"label":true},"intents":{"count":true,"intent":true},"recent":{"article_id":true,"date":true,"importance":true,"intent":true,"title":true,"url":true},"sectors":{"count":true,"label":true,"sector":true},"total":true,"tracked_actor_count":true},"geopolitical":{"domains":{"axis":true,"count":true,"label":true},"intents":{"count":true,"intent":true},"recent":{"article_id":true,"date":true,"importance":true,"intent":true,"title":true,"url":true},"total":true,"actors":{"actor_id":true,"label":true,"count":true},"sectors":{"sector":true,"label":true,"count":true},"tracked_actor_count":true},"label":true,"nation":true,"tempo":{"buckets":true,"coverage":{"dated":true,"event_in_window":true,"month_only":true,"occurred":true,"reported_only":true,"total":true,"unknown":true},"cyber":true,"cyber_event":true,"geopol":true,"geopol_event":true},"window_days":true}
```
**`/api/v1/intel-graph/situation/nations`**
```json
{"nations":{"cyber":true,"cyber_target":true,"geopol":true,"iso":true,"label":true,"role":true,"total":true}}
```
**`/api/v1/intel-graph/snapshot`**
```json
{"actor_lookup":{"*":true},"actors_count":true,"discovery":{"new_actors":{"actor_id":true,"aliases":true,"canonical":true,"daily_counts":true,"family":true,"is_new":true,"is_quiet_waking":true,"is_spike":true,"japan_targeted_count":true,"kind":true,"last_seen_iso":true,"matched_pir_ids":true,"mitre_group":true,"nation":true,"sparkline":true,"spike_ratio":true,"sponsor_org":true,"top_intents":true,"total_articles":true,"threat":{"tier":true,"tier_rule":true,"relevance_band":true,"capability_band":true,"activity_state":true,"relevance_factors":true,"capability_factors":true,"activity_factors":true,"coverage_note":true}},"spiking_actors":{"actor_id":true,"aliases":true,"canonical":true,"daily_counts":true,"family":true,"is_new":true,"is_quiet_waking":true,"is_spike":true,"japan_targeted_count":true,"kind":true,"last_seen_iso":true,"matched_pir_ids":true,"mitre_group":true,"nation":true,"sparkline":true,"spike_ratio":true,"sponsor_org":true,"top_intents":true,"total_articles":true,"threat":{"tier":true,"tier_rule":true,"relevance_band":true,"capability_band":true,"activity_state":true,"relevance_factors":true,"capability_factors":true,"activity_factors":true,"coverage_note":true}},"unknown_bucket_count":true,"waking_actors":{"actor_id":true,"aliases":true,"canonical":true,"daily_counts":true,"family":true,"is_new":true,"is_quiet_waking":true,"is_spike":true,"japan_targeted_count":true,"kind":true,"last_seen_iso":true,"matched_pir_ids":true,"mitre_group":true,"nation":true,"sparkline":true,"spike_ratio":true,"sponsor_org":true,"top_intents":true,"total_articles":true,"threat":{"tier":true,"tier_rule":true,"relevance_band":true,"capability_band":true,"activity_state":true,"relevance_factors":true,"capability_factors":true,"activity_factors":true,"coverage_note":true}}},"families":{"*":{"description":true,"label":true,"nation":true}},"filters":{"family":true,"high_importance_only":true,"japan_targeted_only":true,"nation":true,"pir":true,"search":true,"*":true},"lookback_days":true,"nations":true}
```
**`/api/v1/intel-graph/synthesis`**
```json
{"axes_evidence":{"*":{"label":true,"summary":true,"article_ids":true,"source_basis":{"best_tier":true,"confidence":true,"has_official_authority":true,"reason":true,"social_only":true,"source_count":true}}},"has_data":true,"latest":{"article_count":true,"chain_section":true,"cog_section":true,"generated_at":true,"headline":true,"llm_model":true,"period_end":true,"period_start":true,"pir_section":true,"spillover_section":true,"truncated":true,"weight_section":true,"truncated_note":true},"period_type":true,"tradecraft":{"alternatives":true,"forecast_alignment":true,"forecast_scorecard":{"claim":true,"reason":true,"verdict":true},"forecasts":{"claim":true,"confidence":true,"horizon":true},"freshness_note":true,"grounded_estimate":{"considered_count":true,"judgments":{"adversarial_note":true,"adversarial_refuted":true,"claim":true,"claim_type":true,"confidence":true,"confidence_basis":true,"delta_note":true,"delta_type":true,"domain":true,"evidence":{"article_id":true,"attribution_basis":true,"excerpt":true,"polarity":true,"source_tier":true},"fired_indicators":true,"hypotheses":{"consistent":true,"hypothesis":true,"inconsistent":true,"verdict":true},"id":true,"implication":true,"indicators":true,"japan_related":true,"key_assumptions":true,"leading_hypothesis":true,"ledger_now":{"confidence":true,"differs":true,"leading_hypothesis":true,"rev":true,"updated_at":true},"missing_evidence":true,"pir_ids":true,"unassessed_count":true},"model":true,"period_end":true,"period_start":true,"period_type":true,"relations":true},"headline_judgment_id":true,"indicators":true,"key_assumptions":true,"leading_assessment":true,"missing_evidence":true,"overall_assessment":{"comparable":true,"confidence":true,"confidence_label":true,"deltas":{"current":true,"direction":true,"label":true,"previous":true,"word":true},"entity_note":true,"history_windows":true,"japan":true,"japan_note":true,"japan_s3":true,"new_entities":{"category":true,"key":true,"label":true,"status":true},"pattern_note":true,"previous_note":true,"previous_total":true,"returning_entities":{"category":true,"key":true,"label":true,"status":true},"s3":true,"standing_moves":{"answer":true,"confidence":true,"move":true,"question":true},"top_patterns":{"count":true,"label":true,"s3":true},"total":true,"version":true},"source_caveat":true}}
```
**`/api/v1/intel-graph/synthesis/by-nation`**
```json
{"has_data":true,"latest":{"article_count":true,"chain_section":true,"generated_at":true,"headline":true,"llm_model":true,"overall":{"comparable":true,"confidence":true,"confidence_label":true,"deltas":{"current":true,"direction":true,"label":true,"previous":true,"word":true},"entity_note":true,"history_windows":true,"japan":true,"japan_note":true,"japan_s3":true,"new_entities":{"category":true,"key":true,"label":true,"status":true},"pattern_note":true,"previous_note":true,"previous_total":true,"returning_entities":{"category":true,"key":true,"label":true,"status":true},"s3":true,"standing_moves":{"answer":true,"confidence":true,"move":true,"question":true},"top_patterns":{"count":true,"label":true,"s3":true},"total":true,"version":true},"period_end":true,"period_start":true,"spillover_section":true},"nations":{"*":{"events":{"axis":true,"label":true,"summary":true,"article_ids":true,"matched_via":true,"source_basis":{"best_tier":true,"confidence":true,"has_official_authority":true,"reason":true,"social_only":true,"source_count":true}},"iso":true,"judgments":{"claim":true,"confidence":true,"confidence_basis":true,"domain":true,"evidence_count":true,"id":true,"indicators":true,"leading_hypothesis":true,"ledger_now":{"confidence":true,"differs":true,"leading_hypothesis":true,"rev":true,"updated_at":true},"matched_via":true,"missing_evidence":true},"label":true}},"period_type":true}
```
**`/api/v1/intel-graph/threats`**
```json
{"actors":{"actor_id":true,"aliases":true,"canonical":true,"daily_counts":true,"family":true,"is_new":true,"is_quiet_waking":true,"is_spike":true,"japan_targeted_count":true,"kind":true,"last_seen_iso":true,"matched_pir_ids":true,"mitre_group":true,"nation":true,"sparkline":true,"spike_ratio":true,"sponsor_org":true,"threat":{"activity_factors":true,"activity_state":true,"capability_band":true,"capability_factors":true,"coverage_note":true,"relevance_band":true,"relevance_factors":true,"tier":true,"tier_rule":true},"top_intents":true,"total_articles":true},"discovery":{"new_actors":{"actor_id":true,"aliases":true,"canonical":true,"daily_counts":true,"family":true,"is_new":true,"is_quiet_waking":true,"is_spike":true,"japan_targeted_count":true,"kind":true,"last_seen_iso":true,"matched_pir_ids":true,"mitre_group":true,"nation":true,"sparkline":true,"spike_ratio":true,"sponsor_org":true,"top_intents":true,"total_articles":true,"threat":{"tier":true,"tier_rule":true,"relevance_band":true,"capability_band":true,"activity_state":true,"relevance_factors":true,"capability_factors":true,"activity_factors":true,"coverage_note":true}},"spiking_actors":{"actor_id":true,"aliases":true,"canonical":true,"daily_counts":true,"family":true,"is_new":true,"is_quiet_waking":true,"is_spike":true,"japan_targeted_count":true,"kind":true,"last_seen_iso":true,"matched_pir_ids":true,"mitre_group":true,"nation":true,"sparkline":true,"spike_ratio":true,"sponsor_org":true,"top_intents":true,"total_articles":true,"threat":{"tier":true,"tier_rule":true,"relevance_band":true,"capability_band":true,"activity_state":true,"relevance_factors":true,"capability_factors":true,"activity_factors":true,"coverage_note":true}},"unknown_bucket_count":true,"waking_actors":{"actor_id":true,"aliases":true,"canonical":true,"daily_counts":true,"family":true,"is_new":true,"is_quiet_waking":true,"is_spike":true,"japan_targeted_count":true,"kind":true,"last_seen_iso":true,"matched_pir_ids":true,"mitre_group":true,"nation":true,"sparkline":true,"spike_ratio":true,"sponsor_org":true,"top_intents":true,"total_articles":true,"threat":{"tier":true,"tier_rule":true,"relevance_band":true,"capability_band":true,"activity_state":true,"relevance_factors":true,"capability_factors":true,"activity_factors":true,"coverage_note":true}}}}
```
**`/api/v1/intel-graph/threats/actor/{id}`**
```json
{"activity":{"*":{"activity_factors":true,"activity_state":true,"capability_band":true,"capability_factors":true,"coverage_note":true,"relevance_band":true,"relevance_factors":true,"tier":true,"tier_rule":true}},"actor_id":true,"child_groups":true,"cve_meta":{"*":{"jp":true,"kev":true,"tier":true}},"found":true,"jpci_sectors":{"id":true,"label":true},"known_ttps":true,"recent_articles":{"article_id":true,"created_at":true,"event_date_label":true,"event_state":true,"feed_title":true,"importance":true,"posted_channel":true,"socio_political_intent":true,"technical_axis_summary":true,"title":true,"url":true,"intent_confidence":true},"relations":{"cooccur_actors":true,"family_members":true,"related_campaigns":true},"timeline_coverage":{"dated":true,"event_in_window":true,"month_only":true,"occurred":true,"reported_only":true,"total":true,"unknown":true},"timeline_daily":true,"timeline_event":true,"timeline_event_undated":true}
```
**`/api/v1/jp-ci-board`**
```json
{"campaigns":{"actor":true,"articles":true,"intent":true,"jp_targeted":true,"nation":true,"sector_ids":true,"sectors":true,"spike":true},"changes":{"direction":true,"driver":true,"from_stage":true,"label":true,"nisc_sector":true,"to_stage":true},"generated_at":true,"intent_labels":{"*":true},"note":true,"posture":{"assessed":true,"assessed_at":true,"claim":true,"confidence":true,"confidence_basis":true,"delta_note":true,"delta_type":true,"evidence_assigned_30d":true,"evidence_assigned_direct_30d":true,"evidence_counted_30d":true,"evidence_counted_direct_30d":true,"evidence_direct_30d":true,"evidence_proximity_30d":{"direct":true,"indirect":true,"unknown":true},"evidence_proximity_counted_30d":{"direct":true,"indirect":true,"unknown":true},"evidence_related_30d":true,"fired_indicators":true,"indicators":{"horizon_days":true,"indicator":true,"opened_at":true,"status":true},"last_evidence_at":true,"leading_hypothesis":true,"leading_label":true,"missing_evidence":true,"nation":true,"nation_label":true,"question":true,"situation_id":true,"trajectory":{"at":true,"claim_head":true,"confidence":true,"delta_type":true,"note":true,"reason":true,"rev":true}},"sectors":{"counts":{"*":true},"coverage":{"note":true,"source_count":true,"tier":true},"delta":true,"designated_observed":true,"designated_total":true,"headline":true,"label":true,"nisc_sector":true,"peripheral":{"confidence":true,"event_date":true,"id":true,"importance":true,"intent":true,"intent_confidence":true,"kind":true,"operator":true,"operator_id":true,"operator_tier":true,"operators":true,"precision":true,"report_count":true,"status":true,"system_domain":true,"systemic":true,"title":true,"url":true,"actor":true,"nation":true,"allies":true,"cves":true,"kev":true},"prev_stage":true,"quiet_not_safe":true,"stage":true,"stages":{"indication":{"actor":true,"allies":true,"confidence":true,"id":true,"kind":true,"nation":true,"precision":true,"status":true,"system_domain":true,"title":true,"operator":true,"operators":true,"operator_tier":true,"importance":true,"event_date":true,"cves":true,"kev":true,"url":true,"report_count":true,"intent":true,"operator_id":true,"systemic":true},"intrusion_it":{"confidence":true,"event_date":true,"id":true,"importance":true,"intent":true,"intent_confidence":true,"kind":true,"operator":true,"operator_id":true,"operator_tier":true,"operators":true,"precision":true,"report_count":true,"status":true,"system_domain":true,"systemic":true,"title":true,"url":true,"actor":true,"nation":true,"allies":true,"cves":true,"kev":true},"ot_approach":{"confidence":true,"event_date":true,"id":true,"importance":true,"intent":true,"intent_confidence":true,"kind":true,"operator":true,"operator_id":true,"operator_tier":true,"operators":true,"precision":true,"report_count":true,"status":true,"system_domain":true,"systemic":true,"title":true,"url":true,"actor":true,"nation":true,"allies":true,"cves":true,"kev":true},"targeting":{"actor":true,"confidence":true,"id":true,"kind":true,"nation":true,"precision":true,"status":true,"system_domain":true,"title":true,"operator":true,"operators":true,"operator_tier":true,"allies":true,"importance":true,"event_date":true,"cves":true,"kev":true,"url":true,"report_count":true,"intent":true,"operator_id":true,"systemic":true}},"system_domain_mix":{"boundary":true,"it":true,"ot":true,"unknown":true},"systemic_hit":true,"threat_behavior":{"actor":true,"articles":true,"ics":true,"id":true,"intent":true,"is_new":true,"jp_targeted":true,"nation":true,"spike":true},"world_active":true},"stage_labels":{"*":true},"system_domain_labels":{"*":true},"window_days":true}
```
**`/api/v1/jp-ci-operators`**
```json
{"count":true,"operators":{"aliases":true,"canonical":true,"id":true,"sector":true},"sectors":{"*":true},"version":true}
```
**`/api/v1/news-views`**
```json
{"views":{"id":true,"label":true,"filters":{"*":true}}}
```
**`/api/v1/pir`**
```json
{"priorities":{"approved_by_user":true,"description":true,"enabled":true,"id":true,"last_match_at":true,"match_count_30d":true,"match_count_7d":true,"spotlight_enabled":true,"target_importance":true,"title":true,"used_by_questions":true},"version":true}
```
**`/api/v1/pir/dashboard/overview`**
```json
{"items":{"enabled":true,"headlines":{"article_id":true,"created_at":true,"feed_title":true,"importance":true,"matched_via":true,"posted_channel":true,"title":true,"url":true},"last_match_at":true,"match_count_30d":true,"match_count_7d":true,"pir_id":true,"sparkline_7d":true,"title":true}}
```
**`/api/v1/pir/options`**
```json
{"enabled":true,"id":true,"title":true}
```
**`/api/v1/pir/{id}`**
```json
{"description":true,"enabled":true,"id":true,"llm_judge":{"enabled":true,"question":true},"match":{"all":{"any":{"all":{"not":{"op":true,"property":true,"value":true},"op":true,"property":true,"value":true},"op":true,"property":true,"value":true},"not":{"op":true,"property":true,"value":true},"op":true,"property":true,"value":true},"any":{"all":{"not":{"op":true,"property":true,"value":true},"op":true,"property":true,"value":true},"op":true,"property":true,"value":true},"op":true,"property":true,"value":true,"not":true,"always":true},"metadata":{"approved_by_user":true,"created_at":true,"updated_at":true},"spotlight":{"enabled":true,"title":true,"window":true},"strong_signals":{"actor_nations":true,"actors":true,"countries":true,"feed_titles":true,"keywords":true,"sectors":true,"signals":true},"target_importance":true,"title":true}
```
**`/api/v1/pir/{id}/kpi`**
```json
{"channel_distribution":{"*":true},"last_match_at":true,"match_count_30d":true,"match_count_7d":true,"pir_id":true,"samples":{"article_id":true,"created_at":true,"feed_title":true,"importance":true,"matched_via":true,"posted_channel":true,"title":true,"url":true},"top_actors":true,"top_feeds":true}
```
**`/api/v1/questions`**
```json
{"questions":{"assessed":true,"assessed_at":true,"claim":true,"confidence":true,"confidence_basis":true,"delta_note":true,"delta_type":true,"evidence_assigned_30d":true,"evidence_assigned_direct_30d":true,"evidence_counted_30d":true,"evidence_counted_direct_30d":true,"evidence_direct_30d":true,"evidence_proximity_30d":{"direct":true,"indirect":true,"unknown":true},"evidence_proximity_counted_30d":{"direct":true,"indirect":true,"unknown":true},"evidence_related_30d":true,"fired_indicators":true,"indicators":{"horizon_days":true,"indicator":true,"opened_at":true,"status":true},"last_evidence_at":true,"leading_hypothesis":true,"leading_label":true,"missing_evidence":true,"nation":true,"nation_label":true,"question":true,"situation_id":true,"trajectory":{"at":true,"claim_head":true,"confidence":true,"delta_type":true,"note":true,"reason":true,"rev":true}},"summary":{"assessed":true,"moved":true,"moved_ids":true,"total":true,"unassessed":true,"window_hours":true}}
```
**`/api/v1/runtime-flags`**
```json
{"auth_available":true,"authenticated":true,"read_only":true,"remote_write":true,"static":true,"public_site_origin":true}
```
**`/api/v1/spotlight`**
```json
{"items":{"article_count":true,"caveats":true,"generated_at":true,"headline":true,"key_events":{"article_id":true,"feed_title":true,"importance":true,"published_at":true,"ref":true,"source_basis":{"best_tier":true,"confidence":true,"has_official_authority":true,"reason":true,"social_only":true,"source_count":true},"title":true,"url":true},"llm_model":true,"outlook":true,"period_end":true,"period_start":true,"period_type":true,"pir_id":true,"pir_title":true,"unknowns":true},"period_type":true}
```
**`/api/v1/spotlight/{id}`**
```json
{"article_count":true,"caveats":true,"generated_at":true,"headline":true,"key_events":{"article_id":true,"feed_title":true,"importance":true,"published_at":true,"ref":true,"source_basis":{"best_tier":true,"confidence":true,"has_official_authority":true,"reason":true,"social_only":true,"source_count":true},"title":true,"url":true},"llm_model":true,"outlook":true,"period_end":true,"period_start":true,"period_type":true,"pir_id":true,"pir_title":true,"unknowns":true}
```
**`/api/v1/vocabularies`**
```json
{"account_class":{"label":true,"order":true,"value":true},"ach_hypothesis":{"label":true,"order":true,"value":true},"activity_state":{"label":true,"order":true,"value":true},"actor_family":{"label":true,"order":true,"value":true},"actor_kind":{"label":true,"order":true,"value":true},"article_status":{"label":true,"order":true,"value":true},"article_type":{"label":true,"order":true,"value":true},"assigned_by":{"label":true,"order":true,"value":true},"capability_band":{"label":true,"order":true,"value":true},"category":{"label":true,"order":true,"value":true},"category_group":{"label":true,"order":true,"value":true},"confidence":{"label":true,"order":true,"value":true},"country":{"label":true,"order":true,"value":true},"delta_type":{"label":true,"order":true,"value":true},"detected_via":{"label":true,"order":true,"value":true},"entity_type":{"label":true,"order":true,"value":true},"event_date_basis":{"label":true,"order":true,"value":true},"forecast_scope":{"label":true,"order":true,"value":true},"forecast_verdict":{"label":true,"order":true,"value":true},"geo_precision":{"label":true,"order":true,"value":true},"grok_session_status":{"label":true,"order":true,"value":true},"health_status":{"label":true,"order":true,"value":true},"importance":{"label":true,"order":true,"value":true},"intent":{"label":true,"order":true,"value":true},"job_kind":{"label":true,"order":true,"value":true},"job_protection":{"label":true,"order":true,"value":true},"jpci_domain":{"label":true,"order":true,"value":true},"jpci_precision":{"label":true,"order":true,"value":true},"jpci_stage":{"label":true,"order":true,"value":true},"matched_via":{"label":true,"order":true,"value":true},"period_type":{"label":true,"order":true,"value":true},"pir_match_property":{"label":true,"order":true,"value":true},"pmesii_axis":{"deprecated":true,"label":true,"order":true,"value":true},"pmesii_role":{"label":true,"order":true,"value":true},"polarity":{"label":true,"order":true,"value":true},"rubric_group":{"description":true,"label":true,"order":true,"value":true},"run_status":{"label":true,"order":true,"value":true},"sector":{"label":true,"order":true,"value":true},"situation_rel_type":{"label":true,"order":true,"value":true},"situation_status":{"label":true,"order":true,"value":true},"source_tier":{"label":true,"order":true,"value":true},"stance":{"label":true,"order":true,"value":true},"taxonomy_proposal_status":{"label":true,"order":true,"value":true},"threat_tier":{"label":true,"order":true,"value":true},"transport":{"label":true,"order":true,"value":true},"trigger":{"label":true,"order":true,"value":true},"victim_size":{"label":true,"order":true,"value":true}}
```
**`/api/v1/vulnerabilities/notable`**
```json
{"as_of":true,"cards":{"actors":{"actor_id":true,"basis":true,"canonical":true,"count":true,"nation":true},"article_id":true,"created_at":true,"cve":true,"cves":true,"cvss":true,"headline":true,"is_roundup":true,"jp":true,"kev":true,"nvd_url":true,"reasons":true,"severity":true,"tier":true,"title":true,"url":true},"summary":{"by_tier":{"T0":true,"T1":true,"T2":true,"T3":true},"japan":true,"new":true,"total":true}}
```
**`articles.json`**
```json
{"articles":{"analysis_only":true,"article_id":true,"category":true,"created_at":true,"event_date_label":true,"event_state":true,"feed_title":true,"id":true,"importance":true,"intent_confidence":true,"jp":true,"level":true,"malware_families":true,"posted_channel":true,"published_at":true,"relevant":true,"severity":true,"socio_political_intent":true,"strategic_weight":true,"summary":true,"technical_axis_summary":true,"title":true,"url":true,"victim_country":true,"victim_sector":true},"count":true}
```
**`eventnews.json`**
```json
{"items":{"best_source_tier":true,"categories":true,"change_kind":true,"channels":true,"current_version":true,"entities":{"actor":true,"actor_provisional":true,"affected_product":true,"affected_vendor":true,"campaign":true,"cve":true,"involved_country":true,"ioc_domain":true,"ioc_ip":true,"ioc_md5":true,"ioc_sha1":true,"ioc_sha256":true,"ioc_url":true,"malware_family":true,"malware_type":true,"mentioned_country":true,"pir":true,"tool":true,"ttp":true,"victim_city":true,"victim_org":true},"feeds":true,"first_reported_at":true,"has_news":true,"headline":true,"id":true,"importance":true,"independent_sources":true,"intents":true,"jp":true,"last_reported_at":true,"level":true,"member_count":true,"preview":true,"relevant":true,"severity":true,"state_media_count":true,"status":true,"strategic_weight_heavy_no_level":true,"unclassified_sources":true,"vendors":true}}
```
**`meta.json`**
```json
{"counts":{"*":true},"events_oldest_reported_at":true,"events_truncated":true,"generated_at":true,"kind":true,"shards":{"*":true},"window_days":true,"with_bodies":true}
```
**`shard:article-detail`**
```json
{"count":true,"items":{"id":true,"item":{"article":{"analyst_note":true,"article_id":true,"article_type":true,"category":true,"compromise_date":true,"created_at":true,"dwell_days":true,"editorial_stance":true,"event_date":true,"event_date_basis":true,"feed_title":true,"importance":true,"intent_confidence":true,"pmesii":{"e":true,"i_cyber":true,"i_infra":true,"m":true,"p":true,"p_env":true,"s":true,"t":true},"posted_channel":true,"published_at":true,"published_at_source":true,"remediation":true,"reporting_lag_days":true,"socio_political_intent":true,"socio_political_rationale":true,"status":true,"subject_actor_confidence":true,"subject_actor_ids":true,"subject_actor_rationale":true,"subject_actor_source":true,"subject_actors":{"id":true,"label":true},"summary":true,"technical_axis_summary":true,"title":true,"url":true,"victim_country":true,"victim_country_raw":true,"victim_sector":true,"victim_sector_raw":true,"victim_size":true},"entities":{"affected":{"*":{"products":true,"vendors":true}},"cvss":{"*":{"score":true,"severity":true}},"type":true,"values":true}}},"kind":true,"shard":true}
```
**`shard:eventnews-detail`**
```json
{"count":true,"items":{"id":true,"item":{"best_source_tier":true,"change_kind":true,"corroboration":{"media":true,"tier":true},"first_reported_at":true,"id":true,"importance":true,"independent_sources":true,"last_reported_at":true,"members":{"account_class":true,"article_id":true,"contributed_new_facts":true,"feed_title":true,"has_detail":true,"index":true,"joined_at":true,"published_at":true,"source_tier":true,"summary":true,"title":true,"url":true},"metadata":{"entities":{"affected":{"*":{"products":true,"vendors":true}},"cvss":{"*":{"score":true,"severity":true}},"omitted":true,"type":true,"values":{"articles":true,"value":true}},"facets":{"key":true,"label":true,"values":{"articles":true,"value":true},"vocab":true},"judgement":{"category":{"key":true,"label":true,"values":{"articles":true,"value":true},"vocab":true},"channel":{"key":true,"label":true,"values":{"articles":true,"value":true},"vocab":true},"intent":{"key":true,"label":true,"values":{"articles":true,"value":true},"vocab":true},"intent_confidence":{"articles":true,"value":true},"pmesii":{"articles":true,"axis":true},"stance":{"key":true,"label":true,"values":{"articles":true,"value":true},"vocab":true},"texts":{"items":{"source_index":true,"text":true},"label":true},"victim_country":{"key":true,"label":true,"values":{"articles":true,"value":true},"vocab":true},"victim_sector":{"key":true,"label":true,"values":{"articles":true,"value":true},"vocab":true}},"subject_actors":{"articles":true,"id":true,"label":true}},"news":{"bluf":true,"caveats":{"paragraph":true,"section":true,"source_index":true,"text":true},"discrepancies":{"paragraph":true,"section":true,"source_index":true,"text":true},"facts":{"paragraph":true,"section":true,"source_index":true,"text":true},"fidelity":{"checked":true,"missing":{"type":true,"value":true}},"generated_at":true,"headline":true,"history":{"generated_at":true,"version":true},"key_points":true,"model":true,"resolved_ids":true,"unknowns":true,"version":true},"note":true,"related":{"children":{"id":true,"headline":true,"member_count":true,"last_reported_at":true},"parent":{"id":true,"headline":true,"member_count":true,"last_reported_at":true}},"state_media_count":true,"status":true,"unclassified_sources":true}},"kind":true,"shard":true}
```
**`public:index.json`**
```json
{"categories":true,"category_labels":{"*":true},"featured":true,"items":{"category":true,"cats":true,"countries":true,"first_reported_at":true,"follow_up_sources":true,"headline":true,"id":true,"published_at":true,"summary":true,"update_kind":true,"updated_at":true}}
```
**`public:map.json`**
```json
{"nodes":{"count":true,"iso":true,"label":true,"lat":true,"lon":true},"note":true,"placed":true,"total":true,"unplaced":true,"window_days":true}
```
**`public:meta.json`**
```json
{"bytes":true,"details":true,"generated_at":true,"items":true,"sha256":true}
```
**`public:news/{id}`**
```json
{"bluf":true,"category":true,"caveats":{"paragraph":true,"section":true,"source_index":true,"text":true},"citations":{"index":true,"published_at":true,"source":true,"source_tier":true,"title":true,"url":true},"discrepancies":{"paragraph":true,"section":true,"source_index":true,"text":true},"facts":{"paragraph":true,"section":true,"source_index":true,"text":true},"first_reported_at":true,"follow_up_sources":true,"generated":true,"headline":true,"id":true,"independent_sources":true,"key_points":true,"note":true,"published_at":true,"related":{"children":{"headline":true,"id":true,"last_reported_at":true,"member_count":true},"parent":{"headline":true,"id":true,"last_reported_at":true,"member_count":true}},"revisions":{"added":{"label":true,"type":true,"values":true},"at":true,"note":true,"quantities":true,"source":true,"url":true},"unknowns":true,"update_kind":true,"updated_at":true}
```
**`public:search.json`**
```json
{"*":true}
```
