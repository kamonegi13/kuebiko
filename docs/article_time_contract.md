# 記事の日時の約束 (2026-11-16、全体の棚卸しの後)

記事の日時を扱う部品 (取り込み・LLM の抽出・集計・画面・公開面) が守る約束。
語彙の SSoT は `src/storage/event_time.py` の `TIME_VOCAB` (UI は `frontend/src/utils/timeVocab.ts`)。
本書はその語彙の**作り方・渡し方・使い方**を決める。棚卸しの根拠は §5。

## 1. 日時の種類 (4 つ。これ以外を作らない)

| 種類 | 列 | 意味 | 作り方 |
|---|---|---|---|
| 公開時刻 | `articles.published_at` | 発行元が記事を出した時刻 | 取り込みの経路ごとに §2。**記事のページから抽出した公開日を優先**し、feed の更新日・sitemap の lastmod・取込時刻は代用 |
| 取込時刻 | `articles.created_at` | この系が記事を最初に取り込んだ時刻 | DB が書く。新着の窓 (ダイジェスト・PIR 日次・fill-rate) にだけ使う |
| 報道時刻 (錨) | `EVENT_TS_EXPR` | いつ報じられたか | 公開時刻。ただし取込より後なら取込時刻 (未来・時間帯の読み違いの防波堤)。欠けたら取込時刻 |
| 発生日 | `event_date` + `event_date_basis` + `event_date_precision` | 主題の出来事がいつ起きたか | judgment の LLM (§3)。basis が null / relative の行は発生日として使わない |

## 2. 取り込みの約束
- 時刻は**時間帯つき (aware)** で受け、UTC で保存する。時間帯の無い値は経路ごとに既定の時間帯を決めて付ける (黙って UTC とみなさない。TZ を捨てて naive にしない)。
- **抽出した公開日は保存まで運ぶ** (配信用の情報だけに使わない)。
- 代用 (取込時刻・更新日・lastmod) で埋めた公開時刻は、代用だと分かる形で残す (`articles.published_at_source`、§6)。
- Grok の投稿は**投稿の時刻** (`posted_at`) を公開時刻にする (通知メールの受信時刻ではない)。

## 3. LLM に渡す日付の約束
- LLM に渡す「報道日」「公開日」は **報道時刻 (錨) を日本時間 (Asia/Tokyo) の日付**にしたもの。SSoT は 1 関数 (`event_time.report_date_jst`)。部品ごとに `strftime` しない。
  - 理由: 画面・期間のラベルは日本時間で、UTC の日付と日本時間の日付は 39% の記事で違う (日本の朝の記事が前日になる)。
- judgment の発生日の規則 (本番 = DB の judgment_rubric 版 2、教師と同文):
  本文に明示された日付だけ。月だけなら YYYY-MM、年だけなら null。相対表現だけなら null + relative。
  例外 3 種 (当局の発表・暴露サイトへの掲載・ベンダーの勧告) は本文に日付が無ければ報道日 + disclosed。reported は使わない。
  - **追加 (11-16)**: article_type=recap (独立した複数の事案の束) は event_date=null・basis=null (主題の出来事が無い。主題のアクター・群化・publication_event がすでに同じ扱い)。プロンプトの 1 行は次の S の切替と同時、保存側の関門は先に shadow で。
    - 月次サマリー・週報・日次の集計のような**期間の集計も null** (対象期間を発生日に入れると、1 本の束が「その月に起きた 1 件」として発生日の集計に数えられる)。対象期間が要る部品は見出しから決定論で取る (11-16 時点で消費者なし)。教師 (rb7) の recap で日付を持つ 21 行 (期間の集計 16・期間の無い束 5) は `data/mlx/s27_teacher/judgment/recap_corrections.jsonl` で null に揃える。
- 状況総括・台帳・Spotlight・事象ニュースに渡す記事の日付も報道時刻 (錨) の日本時間の日付。取込時刻を渡さない。

## 4. 使う側の約束
- 「いつ報じられたか」で窓・並び・バケツを切るときは**必ず錨** (`EVENT_TS_EXPR`、同じ記事の複数行は `DEDUP_ARTICLES`)。
  `COALESCE(published_at, created_at)` の変種・`created_at` を事象の時系列に使わない。
- 「いつ起きたか」は発生日 (`occurred_date_clause`)。
- 「新しく入ったもの」は取込時刻 (新着のダイジェスト等)。
- 期間・日付の境目は日本時間。表示は formatJst (既存どおり)。

## 5. 棚卸しで見つかった食い違い (11-16、確認済み)
| # | 層 | 食い違い | 重さ |
|---|---|---|---|
| T1 | 取り込み | 一覧系 watcher (HTML 一覧・Playwright・lastmod の無い sitemap) で、ページから抽出した公開日が保存されず取込時刻のまま (`briefing._resolve_published` の結果を保存側が使わない。watcher の 98.7% が取込と 20 分以内) | 高 |
| T2 | 取り込み | Grok の投稿が投稿の時刻でなく通知メールの受信時刻で保存 (30 日 1,680 件に 189 値) | 中 |
| T3 | 取り込み | 時間帯の無い feed の時刻を UTC とみなし未来日 (iThome 60 日で 380/481 件、+8h) / ransomware.live が TZ を捨てる / Grok の posted_at の naive で例外の恐れ | 中 |
| T4 | 取り込み | RSS の updated・sitemap の lastmod (更新日) を公開時刻にし、代用の印が無い | 中 (列の追加が要る → §6) |
| T5 | LLM | judgment・軸・severity_c に渡す報道日が UTC の日付 | 中 |
| T6 | LLM | recap の event_date の規則が無く、教師 (週報で null 4 / disclosed 3) と本番 (recap 286 件中 occurred 25・disclosed 27) が割れる | 中 |
| T7 | LLM | 旧定義の残骸: `_PROMPT_TEMPLATE_LEGACY` と seed `config/prompts/judgment_rubric.yaml` が旧規則 (報道日で埋めて reported)。DB の版が無い・合成失敗・`JUDGMENT_COMPOSER=0` で黙って旧規則に戻る。案内文 (rubric_guide・rubric_field_stats) も古い | 低 (戻すと黙って意味が変わる) |
| T8 | LLM | 例外 3 種の判定が 2 つ (プロンプト = 中身 / `publication_event` = 出所)。本番は LLM が reported を出さないので `resolve_publication_basis` は新しい行で何もしない | 中 (§6) |
| T9 | LLM | 軸の `recent_action` に消費者が無い (§7 の write-only)。定義も 2 つ | 低 (§6) |
| T10 | 使う側 | 脅威アクター・PMESII の spike / waking / スパークラインが取込時刻で集計 (§7 の原則に正面から反する) | 中 |
| T11 | 使う側 | 状況総括・台帳の LLM に渡す「報道 MM-DD」が取込時刻 (`get_article_grounding`、21.9% が錨と別の日) | 中 |
| T12 | 使う側 | 報道時刻の式が 2 種 (`window_clause` 等の上限なしの COALESCE)。錨のリテラル検査はこの変種を素通しする | 低〜中 |
| T13 | 使う側 | Spotlight の前期のラベルが UTC の日付で 1 日ずれ / key_events の日付が取込時刻 / alert の重複判定の時間差の左右が別の基準 / 事象ニュースのプロンプトのメンバー時刻が UTC の ISO | 低 |
| T14 | 監査 | fill-rate の番兵 `event_date_cyber` が basis を見ず、reported の廃止 (改善) を後退として出す | 低 |

## 6. 判断の結果 (11-28 利用者判断) と残り
- **T4 (決定、11-28 実装)**: `articles.published_at_source` を足した。値は page / feed / feed_updated / lastmod / post (Grok の投稿時刻) / ingest (出どころが取れず取込時刻) / placeholder (一覧系 watcher の代用)。SSoT は `article_model.PUBLISHED_SOURCES`。全 transport が付け、`_resolve_published` (本処理・prefetch 共通) が置き換えたときは page。**旧行は遡及せず NULL = 不明**。消費者は fill-rate 監査 `published_at_source` と記事詳細 API の `published_at_source`。
- **T8 (決定、11-28 実装)**: 例外 3 種 (当局の発表・暴露サイト・勧告) の判定は決定論の `publication_event` を唯一の出どころにする。LLM が日付を出さなかった (null / relative) 発表の出所の記事には、報道日 (日本時間) + disclosed を `apply_source_rule_event_date` が付ける。reported→disclosed の `resolve_publication_basis` は互換のため残す (本番の LLM は reported を出さず実質何もしない)。旗 `EVENT_DATE_SOURCE_RULE_ONLY=0|shadow|1` (コード 0 / compose shadow)。**直近 30 日の posted 9,074 行の再現: 変わる行 76 (0.84%、authority 53・advisory 14・leak_site 9)**。出所の規則に当たる 279 行のうち 191 は既に disclosed。プロンプトの例外 3 種の文は s27 の教師と同時に外す (LLM が出した disclosed を決定論と食い違わせないため、それまでは併存)。
- **T9 (決定: 外す。ただし s27 の教師と同時)**: 軸の `recent_action` は消費者が無い (write-only)。外すと教師・出力の形が変わるので**いまは触らない**。計画:
  1. s27 の教師 (軸) の生成プロンプト・スキーマ・正解から `recent_action` を除く (定義が `cti/severity_axes` とプロンプトの 2 か所にあるので両方)。
  2. `severity_axes` のスキーマ・正規化・保存列・`severity_c` の特徴量・detect/severity_s3 の学習特徴から参照を外す。参照が残っていないかをテストで固定する (grep 関門)。
  3. s26r 系の評価・ML (detect・severity_s3 ほか) を s27 の軸で学び直した版に同時に差し替える (片方だけ戻さない。CLAUDE.md §7 の 10-27・11-17 の切替と同じ手順)。
  4. DB の既存列・過去の軸は触らない (読み手が無くなるだけ)。戻しはモデルの版履歴と ML の退避ファイル。
- T6 のプロンプトの 1 行と T5 は、教師の入力とそろえるため次の S (s27) の教師にも同じ変更を当てる。

## 7. 直した状況 (11-16 夜、feat/article-time-contract = feat/time-ingest + feat/time-consumers + feat/time-llm、未マージ・未デプロイ)
| # | 状況 | 旗 |
|---|---|---|
| T1 | 済 (persistence.resolve_persisted_published)。⚠ 本文を先に取ってある記事 (thin prefetch の経路) は `_resolve_published` を通らないので置き換わらない (残り) | なし |
| T2 | 済 (grok_subarticle_source に posted_at) | なし |
| T3 | ransomware の TZ・Grok の naive は済。RSS の未来日は数えるだけ (ログ published_future)。feed ごとの時間帯の補正は判断待ち | なし |
| T4 | 済 (11-28、`published_at_source`。旧行は NULL。§6) | なし |
| T5 | 済 (event_time.llm_report_date → report_date_jst)。軸・severity_c は錨でなく公開時刻のまま (取込の上限なし) | LLM_REPORT_DATE_TZ (コード utc / compose jst) |
| T6 | 保存側の関門は済 (侵害開始日も null)。プロンプトの 1 行は s27 と同時。教師は judgment/recap_corrections.jsonl | RECAP_EVENT_DATE_NULL (コード 0 / compose shadow) |
| T7 | 済 (legacy・seed を本番の版 2 と同文に、案内文も) | なし (挙動不変) |
| T8 | 済 (11-28、決定論の規則を唯一の出どころに。§6) | EVENT_DATE_SOURCE_RULE_ONLY (コード 0 / compose shadow) |
| T9 | 計画のみ (§6、s27 の教師と同時) | — |
| T10〜T12 | 済。`COALESCE(published_at, created_at)` の変種は src/ 全体でテストが禁止 | なし |
| T13 | 済 (Spotlight のラベル・key_events・alert の重複判定)。残り: Spotlight の候補に渡す `created_at_jst`・alert_dedup_shadow の左右・事象ニュースのプロンプトのメンバー時刻 (学習済みの入力の形のため据え置き) | なし |
| T14 | 済 | なし |
