# 手作り辞書への依存の棚卸し (2026-11-28)

利用者の原則 (11-28): **手で作る正規化・判断の辞書は必ず腐る。辞書に頼る運用を作らない。既存の使用箇所にも適用する。**
本書は src/ config/ prompts/ と DB の設定 (config_store) を読み取り専用で調べ、「手で育てた一覧に挙動が依存している箇所」を
全部洗い出して、置き換え・降格の優先順位と測り方を決める。**コードは変えていない。**

## 0. 読み方と限界

- 種別: **A** = 外部の権威ある出典から自動同期 (MITRE・ISO など) / **B** = 定義上閉じた安定集合 (ISO の国名・NISC の分野・語彙の表示名) /
  **C** = 手で作った判断の手掛かり (語・正規表現が分類を決める) / **D** = 手で作った正規化・別名。
  混在する項目は主たる種別で数え、副の種別を併記する。
- 「最終変更」は git の最終コミット日 (括弧内は全コミット数)。**公開リポは 08-07 の初回公開で履歴が切れており、08-07・08-15 の日付は
  「その日以降触っていない」であって作成日ではない** (08-15 は区分サブディレクトリへの再編日)。古い日付は劣化の証拠ではなく、むしろ
  「誰も見直していない」の証拠として読む。
- 劣化の証拠の出どころ: (1) git の修正コミット比率 (2) DB の `_backup_*` 表 (辞書起因の当て直しの退避、行数) (3) CLAUDE.md §7 と docs の
  測定値 (4) DB の実測 (actor_alias_usage 等)。**shadow_events は 11-27 開始・docker logs は 05:43 UTC 以降の 4 時間分しか無く、
  「辞書の発火件数の時系列」は今は取れない** (§5 の提案 R4 で取れるようにする)。
- 意味ベースの部品 (本書で「代替」と呼ぶもの): `src/tools/decision_probe` (logprob の Jev 型の問い)・埋込 (snowflake、`article_embeddings` /
  `summary_embeddings`)・S/N 枠の学習済み LLM (s26r・n20rd)・`config/models/*.json` の ML (pair / relation / relevance_jp / geo_rescue /
  severity_s3 / detect / deep_dive / assign)・`article_kinds` (LLM 付与の記事種別)・`org_identity_pairs` (24,873 組の判定の記録)。
- ⚠ **代替の限界 (memory 11-27・11-28)**: Jev 型の問いは「名前の役割」では効かず、効いたのは対の判定 (特徴 + RF) だった。さらに
  `decision_probe` は 11-28 まで Gemma 3 の書式で Gemma 4 を読んでいた (旗 `DECISION_PROBE_GEMMA4_FORMAT`)。**代替を切り替える前に
  (a) 問いの書式が本番の入力と一致することをバイトで確認し、(b) 「問いなしの安い特徴の学習器」を必ず比較の腕に入れる。**
- 公開リポの線引き: 運用者固有のローカル層 (`config/local/*`) は件数だけ書き、中身は書かない。被害組織・実ドメインの名前は書かない。

## 1. 集計 (種別ごとの件数)

表の 59 行 (1 行が複数の一覧を束ねることがある) を主たる種別で数えた。モジュール直下の「8 語以上の集合・タプル・辞書」「6 交替以上の `re.compile`」の自動走査は src/ に 395 件 (表示ラベル・`__all__`・特徴名を含む) 見つかり、判断を駆動するものを表に束ねた。

| 種別 | 行数 | 内訳 (代表) |
|---|---|---|
| **C** 手作りの判断の手掛かり | **38** | 題・本文の regex と語の関門 (S1〜S6, S8〜S9, S11〜S15, S17〜S21, S26〜S28, S31, S34〜S37)、PIR の keyword 葉・match_lists・作戦名・hostile ドメイン・信頼度の host 表・TTP 裏付け語・公開面の立場の型 (G6〜G7, G9〜G12, G14〜G16) |
| **B** 閉じた安定集合 | 11 | 国・NISC・見立ての ontology・表示ラベル・ストップワード・方針の拒否リスト・語境界の機構 |
| **D** 手作りの正規化・別名 | 7 | アクター別名・マルウェア別名・ZH_TERMS・intent 別名・MITRE の手補正・Grok の経路表・組織名の法人格 |
| **A** 外部の権威から自動同期 | 1 (+部分) | 行としては MITRE 要約の和訳のみ。G1 (追加の自動適用)・G7 (技術辞書)・S29 (同期への手補正) は A を一部含む混在 |
| 対象外 | 2 | 収集先の宣言・プロンプトの指示文 |

- **C と D を合わせて 45 行 (全体の 76%)** が置き換え・降格の候補。うち優先 1〜5 (§3) が駆動する判断は、台帳の答え・配信先 (alert/vuln)・IOC・主題アクターの 4 系統。
- 「劣化の実績」(修正系コミットが半数超・当て直しの退避表・誤検出の測定値) があるのは C/D の 45 行のうち約 30 行。A/B に実績のある劣化は無い (MITRE の ICS・Mobile の欠落は同期の範囲の穴)。
- すでに意味ベースへ移行済みの良い例: 組織名の別名 (`org_alias_dict` 0 行、`org_identity_pairs` に 24,873 組の判定の記録)・地政学の救済 (学習版採用)・薄い本文の 2 段目 (logprob)。

## 2. 棚卸し表

列: 種別 / 目的と駆動する判断 / 規模 / 最終変更 / 劣化の証拠 / 意味ベースの代替 (既存) / 沈黙して劣化した場合のリスクと気付けるか。

### 2.1 設定ファイルと DB の設定

| ID | 項目 | 種別 | 目的と駆動する判断 | 規模 | 最終変更 | 劣化の証拠 | 既存の代替 | 沈黙劣化のリスク / 気付けるか |
|---|---|---|---|---|---|---|---|---|
| G1 | `config/cti/actor_aliases.yaml` + `actor_normalizer` | D (一部 A: MITRE 週次同期が追加を自動適用) | 言及 → アクター ID の正規化。主題アクター・帰属・国家別集計・PIR・台帳の鍵 | 373 アクター / 524 別名 / 13 family (882 名) | 11-19 (17 コミット、うち修正系 12) | 別名衝突で誤った主題 (09-27: mention 25 行・subject 19 行・actor_as_malware 227 行・revalidate 72 行を当て直し)。提案キュー 529 件のうち却下 225 (43%)・保留 18。**882 名のうち 07 月以降に 1 度でも言及に当たった名は 501 (57%)、43% は 5 か月無発火** (actor_alias_usage、全記録の上限値)。辞書外の暫定アクターは 30 日で 226 種 / 479 行 (確定アクターは 237 種 / 3,596 行 = 辞書外が種で約 49%) | 文脈でアクターか否かを問う probe (S 枠)、埋込近傍、MITRE 同期 (A) | 辞書外・衝突は言及が別アクターに付く。誤帰属は台帳・PIR に波及するが、気付けるのは承認キューを読んだときだけ |
| G2 | `actor_aliases.translated.yaml` | A | MITRE の要約の LLM 和訳 (表示のみ) | 94 アクター | 08-15 (2) | 要約は MITRE 側が更新されると古くなる (sha1 を持つ) | — | 表示が古いだけ。判断は変えない |
| G3 | `config/cti/malware_aliases.yaml` | D | マルウェア・ツール名の正規化と、マルウェアでない語の除外 (`drop`) | 80 マルウェア / 40 ツール / drop 26 / AI 基盤の除外 19 | 09-27 (6、全て修正系) | 正規化の当て直し 2 回 (08-01: 6,520 行・09-27: 12,089 行)。actor がマルウェアに化けた 227 行・ツール AI 基盤 81 行を退避して修正 | MITRE の software (A)、`article_entities` の文脈判定 | 新しい家族名が辞書外のまま別名として分裂する。fill-rate 監査には載らない |
| G4 | `config/cti/countries.yaml` | B (別名は D) | 国名・地域の正規コード (`countries.yaml` が国の SSoT) | 244 国 / 別名 878 | 10-30 (4) | 10-30 に「テヘラン」を足した (反応的) | ISO 3166 (A) で正規コードは足りる。別名は埋込近傍で代替可 | 国の取りこぼしは被害国・関与国の空として出る (fill-rate で見える) |
| G5 | `config/cti/victim_sectors.yaml` | B (別名 268 は D) | 被害業種の正規化 (NISC 14 分野への写像の前段) | 21 正規 / 別名 268 | 10-27 (5) | 11-19 に表示名を当て直し (`_backup_sector_display` 238 行) | LLM 軸の業種 (enum 拘束) | 業種が「その他」へ落ちる。fill-rate で見える |
| G6 | `config/cti/non_adversary_operations.yaml` | C | 軍事・政策・法執行の作戦名を campaign から外す | 46 名 | 09-27 (1) | 初期値は実データ 85 件の Opus 分類。**作成と同時に 220 行を当て直し** (`_backup_non_adversary_campaign`)。新しい作戦名は出るたび足す運用 | 作戦の主体 (敵対者か) を問う probe。STIX Campaign の定義に沿った 1 問 | 新しい軍事作戦名が campaign になり台帳の強い鍵として別事案を吸い寄せる (09-27 の元の不具合そのもの)。気付くのは台帳の誤統合を読んだとき |
| G7 | `config/cti/ttp_evidence.yaml` + `cti/ttp_evidence.py` | C (技術 ID・名前の照合は A: `attack_techniques.json`) | LLM が付けた ATT&CK 技術を本文の裏付け語で採否 | 33 技術 / 118 正規表現 | 09-27 (1) / コード 10-24 | 関門で精度 0.31 → 0.70 (Opus 盲検)。ICS・Mobile の技術 ID が辞書に無く実在する ID を落としていた (11-28、教師 8 件)。連番の捏造は別関門 `TTP_LIMIT` | 「本文はこの手口を述べるか」を技術ごとに問う probe (T 番号は A の辞書で実在検査) | 裏付け語が無い言い回しの手口は黙って落ちる (回収の低下)。精度だけ測っていて回収を継続測定していない |
| G8 | `config/cti/tag_registry.yaml` | B | タグの語彙定義 (envelope / threat_core / strategic) | 49 語 | 08-15 (1) | — | — | 低い |
| G9 | `config/cti/pmesii_default_mapping.yaml` | C | feed 名 → PMESII 軸、category → 軸の既定 | feed 70 / category 13 | 08-15 (1) | feed 名が変わる・増えると写像が外れる (feed は 118 本で増減する) | 記事ごとの軸の LLM 付与 (既存 `article_severity_axes` と別系統) | 新規 feed が軸なしになる。表示の集計だけ |
| G10 | `config/fetch/hostile_domains.yaml` (+ `config/local/hostile_domains.yaml`) | C | 敵対的 host の分類 → 取得ポリシー (間隔・UA・Playwright 禁止) | ccTLD 7 + 登録ドメイン 72 (ローカル層は別に同数規模) | 10-30 (2) | 新しい媒体は `fetch_profile: hostile` を購読の側で付ける運用。一覧は公開版が SSoT | ccTLD 規則 + 購読ごとの宣言 (既存) | 一覧漏れ = 通常ポリシーで取得 (礼儀・遮断のリスク)。`hostile_host_policy` ログで分類を見られる |
| G11 | `config/sources/source_reliability.yaml` (+ DB `source_reliability_overrides`) | C (host → 信頼度ティア) | 出典の信頼度ティア (official / research / social / state_media / adversary_official)。事象ニュースの序列・根拠の弱さ・⚠主張 | host 116 + 題の語 82 | 10-30 (5) | host の追加は購読ごと。`adversary_tier` は shadow のまま (一覧の精度未確認) | 出典の種別を購読登録時に 1 問で決めて DB に持つ (host 辞書でなく source 属性) | 一覧外の host はティアなし = 既定の中間扱い。気付きにくい |
| G12 | `config/sources/source_quality.yaml` | C | 出典品質の補正 | 15 行 / DB 136 B | 06-12 (DB) | — | — | 低い (規模が小さい) |
| G13 | `config/delivery/routing_rules.yaml` / DB `routing_rules` (V2 規則) | B (規則は軸・属性の構造的な条件。語を持たない) | 配信先 (alert / vuln / japan_watch / watch) を軸 (S3 など) で決める | yaml 13 規則 / DB 5 規則 | DB 10-10 (15 版) | 規則の入力 (軸・属性) の質が劣化の本体。規則自体は語彙でない | — | 規則が古くなるのは運用判断で、辞書の腐敗とは別 |
| G14 | DB `pir` の match 葉 (24 SIR) | C | SIR ごとの記事照合 (`keyword_any` など) → 評価・日次の要点・Spotlight・importance | 葉 57 (title/text の keyword_any 21 + 構造条件)・リスト値 249 | 11-28 (35 版) | 35 版 = 反応的な調整が多い。語彙は構造条件 (category / actor_nation / 被害国) と併用 | `pir_llm_judgments` (LLM 主題判定、既存) + 埋込近傍 | 語が外れた SIR は該当 0 件で静かに痩せる。KPI の件数低下で気付けるが原因は特定しにくい |
| G15 | DB `match_lists` (early_warning 32 語・emergency_directives 8 語) | C | 早期警戒語・緊急指令語で配信ルールの一部を決める (`keyword_match` で語境界照合) | 40 語 | 08-15 (3 版) | 作成以来 3 版のみ。「#OpJapan」「KillNet」など時事の語が主 | 早期警戒の型を問う probe (作戦予告・初期アクセス売買・悪用切迫の 3 問) | **緊急指令 8 語は無条件 alert (R2g)**。語が古びると緊急が来ない側に倒れ、気付くのは見逃した後 |
| G16 | `config/local/public_stance_patterns.txt` ほか | C (セキュリティ) | 公開面に運用者の立場の文を出さない関門 (型は非公開) | 7 型 (+ `push_guard_terms` 2) | 11-28 | 作成当日。型が漏れた表現を取りこぼすと匿名の公開面に出る | 立場の文かを問う probe を**追加の層**として (辞書は残す。公開の最後の関門は決定論が望ましい) | 取りこぼし = 公開面への漏れ (重い)。出口の検査 (`_final_gate`) は別の仕組み |
| G17 | `config/pipelines.yaml` / feeds / watchers / scrapers | 対象外 (入力の宣言) | 収集先の宣言 (DB が SSoT) | feeds 118・DB 83 版 | 11-20 | 収集先の宣言は判断の辞書ではない | — | — |
| G18 | `config/prompts/*.yaml`・`prompts/*.j2` の rubric 文 | 対象外 (指示文) | LLM への指示。境界の型 A〜I など | — | — | 指示は語の一致でなく LLM が解釈する。ただし rubric 内の「除外語の例」は C に近い (triage の境界) | — | 版管理済み (DB 版履歴・revert あり) |

### 2.2 コード内の語・正規表現・正規化表

| ID | 項目 | 種別 | 目的と駆動する判断 | 規模 | 最終変更 | 劣化の証拠 | 既存の代替 | 沈黙劣化のリスク / 気付けるか |
|---|---|---|---|---|---|---|---|---|
| S1 | `cti/roundup_detector` (`_PERIODICAL_TITLE` ほか 6 regex) | C | まとめ記事の判定 → 重要度の上限 (medium)・群化と統合からの除外・台帳の根拠・近さの統合の関門 | 正規表現 6 (題の型 41 交替) + 月名 12 | 11-22 (5、修正 4) | 11-22 に「第N回」「weekly/monthly」「this week」を外した: **30 日の当たり 232 → 196、外れた 36 件 (15.5%) は目視で誤検出**。適合 24/25 (U2 の 200 件) | `article_kinds` の LLM 種別 (roundup は既に 455/20,947 件)・pair_probe の定義問 | まとめの取りこぼし = 無関係な事象に統合・high の過大。誤検出 = 台帳の根拠から外れる。気付けるのは誤統合の検査 (週次の抜き出し) |
| S2 | `eventnews/digest_form` (3 regex) | C | 日報・ニュースレターを roundup に上書き (`EVENT_KIND_DIGEST_OVERRIDE`) | 38 交替 | 11-22 (2) | 作成の発端が「近さの統合の監査で誤り 2/52」 | `article_kinds` 再学習 | 新しい媒体の日報型は上書きされず筆頭の事象に統合される |
| S3 | `eventnews/leak_listing` | C | 流出サイトの掲載の形を見分け、頻出名の統合の候補から外す | 21 交替 | 11-21 (2) | 作成の発端が確率 0.75 以上の誤り 7 件中 6 件 (54 組) | 事象の定義 v2 の問い (`pair_probe`) | 新しい掲載の書式で再び束と 1 件が統合される |
| S4 | `pipeline/dedup_periodic` | C (月名は B) | 定期の発表の別の号を hard 重複から外す | 日付 regex 6 + 月名 (3 言語) | 11-10 (1) | shadow 2 件のみ (11-27 に on の判定は合格) | 同上 | 外れると定期の別の号が重複として**保存されず消える** (落とした記事は戻らない) |
| S5 | `cti/article_classifier` (recap / tutorial / press) | C | V1 のルーティング信号 `routing_signals` の記事の型 | 45 交替 | 08-15 (2) | 08-15 以来未見直し。V2 の配信は軸で決めるので影響は縮小 | `article_kinds` (LLM) | 影響は V1 経路のみ |
| S6 | `cti/jp_victim_floor` (`ATTACK_TITLE` / `NON_ATTACK_TITLE`) | C | 国内の小さな漏えいを low → medium に引き上げ | 攻撃語 10 / 事故語 8 | 11-28 (1) | **作成日に v2 へ (1 回目の判定で Opus が low とした記事は全て事故型だった)**。語で攻撃か事故かを分けている | 深刻さの軸 (外部の攻撃か) を S 枠が既に付与。`AXES_LOW_JP_BREACH` が同じ目的を軸で解く | 語が古びれば国内の漏えいが low のまま埋もれる / 事故が medium に上がる |
| S7 | `eventnews/zh_terms` (`ZH_TERMS`) | D | 台湾の語を日本語に置換 (事象ニュースの下書き) | 11 語対 | 11-28 (1) | 作成の発端は 3 事象で見つかった 4 語 (**反応的な追加**。語は追加するたびに足す前提) | 翻訳の学習 (n20 系) を事象ニュースの入力側に当てる・生成後に「かな無しの漢字語」を検出して再生成 (`title_zh_retry` と同型) | 台湾の語が増えるたびに公開面に出る。気付くのは読者 |
| S8 | `pipeline/briefing` の薄い本文 (`_MEDIA_STUB_KEYWORDS_EN/JA`・`_FEED_BOILERPLATE_RE`) | C | 決まり文句だけの薄い本文を要約しない (`THIN_BODY_GATE`) | 英 9 + 日 6 + 定型 regex | 10-30 / 11-20 | 調整標本で適合 88.5%・誤発火 3.6%。**「配信」を外した (10-30): 15 件中約 13 件が実在の事案**。10-30 の長さ制限も反応的な修正 | 既存: logprob の 2 段目 `THIN_BODY_PROBE` (s26r 較正 0.4073) | 誤発火 = 実在の記事が分析外 (落ちた記事は自動では取り直されない)。気付けるのは `degenerate_body` 件数 |
| S9 | `tools/block_page` | C | ボット確認・拒否画面の判定 (本文の関門・救済の入力・triage の材料の 3 か所が共用) | 13 語 | 11-20 (1) | 作成時に本番で取れた文面 3 つを追加 (反応的)。長さ・先頭の制限で誤発火を抑える | 短い本文のみ対象という構造が防御。意味ベース: 画面か記事かを問う probe (薄い本文と同じ 2 段) | 新しい画面の文面は通る → 画面の文を要約・triage に使う (D2 P1-8a の再発) |
| S10 | `cti/translate_retain_rules` (タグ・コード行) / `translate_passthrough` | C / B (URL・ハッシュの形は構造) | 翻訳の「原文の写し」判定の免除・保持行の素通し | 17 regex・語 58 / 9 regex | 11-18 (3) | shadow 2 件のみ。再現 10 記事で免除が効くのはタグ 3・コード 5 | 保持行は構造 (B) なので残す。写しの判定は埋込 cos で原文と訳の近さを見る | 免除漏れ = 正しい訳を捨てる (翻訳 26% 発火問題の型) |
| S11 | `cti/ingest_relevance` (`GEO_THEATRE_TERMS` 37 ほか) | C (県名 47 は B) | 取り込みの関連性ヒント (日本・注視国・安全保障の文脈)・地政学の戦域語 | 8 コレクション / 197 語 + regex 5 | 10-30 (6、修正 5) | **反応的な追加が続いた**: 複数形 Houthis・Tehran を足した (10-30)、外交・AI・慣用句での発火を安全保障文脈の語で絞った (10-11)、経済・文化の話題を除いた (10-08) | `relevance_jp_model.json` (ML)・埋込 | 戦域が変わると地政学の取り込みが外れる。ヒントは shadow 既定なので影響は限定 |
| S12 | `pipeline/geo_rescue_cues` | C | 地政学の救済の手掛かり (A〜D の型) → v2 の関門・学習版の特徴 | 8 集合 / 229 語 | 10-30 (1) | **学習版 (埋込 + LR) が 11-27 に本番採用**: 食い違い 60 行の正答 学習版 46 / v2 14・回収 0.960 対 0.833。手掛かりの語は学習版の特徴の一部としてまだ残る | `geo_rescue_model.json` (採用済み) | 学習版が特徴として使うため、語が古びると特徴が痩せる。学習版は probe_model 一致で監視 |
| S13 | `assessment/claim_guard` (`_DIRECTIONS`・`_NULL_DIRECTIONS`・`_DENIED_ASSERTION_RE`・`_INTERNAL_CLAIM_RE`) | C | 台帳 claim の向きが見立てと食い違うかの検出 → 書き直し・前回保持。**常設の問いの答えの質を直接決める** | 4 表 / 約 45 交替 | 11-28 (7) | **11-28 に取りこぼし修正 (P15): 検出 9 → 72 行 = 直前は 63/72 (87.5%) を見落としていた**。10-19 の主語の関門・11-10 の向きの関門とも後追い | 見立てと claim の整合を問う 3 択の probe (`claim_direction_rewrite` が既に LLM の書き直しを持つ) | 常設の問いの見立てと答えが食い違ったまま公開面に出る (実際に出ていた)。気付けるのはレビューだけ |
| S14 | `cti/law_enforcement_gate` | C | alert から当局の摘発・押収・逮捕の発表を watch へ降格 | 英 6 + 日 8 語 | 10-28 (3) | 精度 10/11・回収 10/10 (185 件)。**logprob の判定は全件「はい」に偏り退役** (代替の失敗例。11-28 に判明した書式の不具合が原因の一部かは未検証) | `alert_law_enforcement_judge` を退役済み。軸の `actor_type` / 事象種別が代替 | 新語 (例: 新しい制裁の言い回し) が alert に残る。重い誤りではない |
| S15 | `cti/importance_v2` の語・regex 群 (被害件数・被害語・復旧のみ・関連行など 15 regex、279 交替) | C | 被害件数の抽出 → 規模の帯 → **S3 判定 → alert / vuln の配信先** | 15 regex / 約 280 交替 + SEVERITY_BASES 26 | 11-28 (16、修正 12) | 10-12 に位取り・全角・誤送付の語で全面修正、10-22 に recap・kev の修正、**11-28 の被害件数の関門 (`VICTIM_COUNT_SCOPED`): 変わる 10 件で正解との一致が old 4/10 → new 10/10**。深刻さ v5 の判断 P1〜P7 を同時に反映 | S 枠の軸 (`severity_axes`)・severity_s3 の ML (shadow)・logprob の 9 問 (severity_c、shadow 停止) | 規模の帯が誤ると alert の出入りが変わる (配信の背骨)。気付けるのは配信監査だけ |
| S16 | `cti/routing_signals` (6 パターン群 ≈ 90 regex) | C | V1 のルーティング信号 (日本・重要インフラ・KEV・既知 APT・偶発漏えい) | 91 交替 | 10-10 (6) | V2 規則へ移行済み。M3b の shadow の旧経路としてのみ使われる | V2 + 軸 | 影響は旧経路のみ。**撤去候補** |
| S17 | `cti/victim_country_gate` / `victim_country_fill` / `victim_count_scope` / `involved_country_gate` | C | 被害国・関与国を付ける/外す関門 | 語 21+21+13+8+13+7 | 10-11〜11-28 | 監査 140 件で発火 30 件中 27 件が誤り (10-10) → 当て直し 2,319 行 (`_backup_victim_country_gate`)。関与国は適合率 62% → 82%、**例外語 (署名・参加) を足して 81.8 → 82.1% (差は誤差)** | 被害国の軸 (S 枠)・`article_entities` | 国の取りこぼしと付けすぎ。集計 (地図・国家別) に直接出る。fill-rate で見える |
| S18 | `cti/victim_org_filter` (VENDOR_DENYLIST 50)・`ransom_groups` (_DENYLIST 46)・`subject_backfill` (15) | C | 被害組織・ランサムグループとして扱わない名前の除外 | 約 111 名 | 08-07〜08-19 | 08-01 に victim_org 174 行を当て直し (`_backup_victim_org_purge`)。名前の一般語化 (ベンダー・グループ名) で毎月出る型 | 「この名前は被害組織か」の probe・`org_identity_pairs` | 一覧外の名前が被害組織・グループとして台帳・事象の鍵になる |
| S19 | `cti/ioc_extractor` (`_BENIGN_DOMAIN_SUBSTRINGS` 109・`_ADDITIONAL_BENIGN_DOMAINS` 162・version 文脈 41・拡張子 68 ほか) | C (拡張子は B) | IOC (ドメイン・IP) の良性除外 → IOC の質・STIX・アクター検出 | 12 集合 / 約 500 | 09-27 (3) | **`_backup_llm_ioc_noise` 446 行。良性ドメインは 109 の部分文字列に加え「追加」名の別集合 162 が継ぎ足されている** (一覧が足りずに増えた跡) | **A: 公開の人気ドメイン順位 (Tranco 型) と Public Suffix List**、`ioc_llm_verifier` (既存、LLM の検証器) | 良性ドメインが IOC として配信・STIX に出る (誤警報)。気付けるのは IOC 検証サンプル (`SAMPLE_TARGETS`) だけ |
| S20 | `cti/ioc_victim_filter` (`_HOSTING_CUE` 25) | C | 被害組織自身のホストを IOC から外す | 25 交替 | 11-15 (1) | 新しい (反応的) | `ioc_llm_verifier` | 低〜中 |
| S21 | `actor_normalizer` の cue 表 + `generic_alias_words` + `actor_candidates` + `mention_tagger._OP_GENERIC_WORDS` | C | 曖昧なアクター名 (一般語・ゲーム・OS の語) の文脈判定・非アクター語の除外・作戦名の一般語 | DEFAULT_AMBIGUOUS_CUES 19・CYBERCRIME_CONTEXT_CUES 43・GENRE 49・OS 26・非アクター名 58・元素名 27 ほか約 300 | 08-19〜09-27 | 09-27 に別名衝突を一般語の検査で修正 (mention 25・subject 19 行)。「一般語を別名に持たせない検査」自体が語彙表 | 文脈でアクターか否かを問う probe。記事埋込とアクターの要約埋込の近さ | 一般語化したアクター名 (季節・新語) が主題アクターに化ける。気付けるのは主題の目視 |
| S22 | `cti/org_normalizer` (`_JP_LEGAL` 14・`_EN_LEGAL` 24・`_DOMAIN_SUFFIX` 13) + `org_names_compatible` | D (B 寄り: 法人格は安定) | 組織名の照合キー (法人格・総称の付け外し)。**別名 (言語違い・略称・旧社名) は辞書を作らず logprob 判定の結果を記録して使う設計** | 51 語 | 10-24 (2) | `org_alias_dict` 表は 0 行 (辞書は作らない方針が効いている)。`org_identity_pairs` に 24,873 組の判定の記録 | 既存 (`org_identity` の logprob 判定 + 記録)。**この形が目標のお手本** | 法人格が新しい国で増える (低い)。接頭辞照合 (短い側 3 文字以上) は略称の誤結合の余地 |
| S23 | `cti/keyword_match` | B (機構) | 語境界つき照合の機構 (語は G14・G15 に) | 40 行 | 08-07 | — | — | 機構自体は安定 |
| S24 | `cti/diamond_model._INTENT_ALIASES` (208) + `taxonomy_normalizer` (null 16・scope 31) + `event_kind._DERIVATIVE_ALIASES` | D | LLM が返した自由な語を正規ラベルへ寄せる | 208 + 47 + 11 | 08-15〜 | 辞書が必要な理由は「LLM の出力が enum 拘束でない」こと。taxonomy の提案は 79 件中 55 件却下 (70%) | **enum 拘束の出力 (JSON schema / 文法拘束)** で別名表を不要にする。S/N は学習済みの閉じた語彙 | 新しい言い回しは「unknown」に落ちて集計から消える。fill-rate の intent 欄で見える |
| S25 | `cti/nisc_sectors` (NISC 14 分野 B・`_NISC_KEYWORDS` 139 C・`JP_CI_OPERATORS` 84 D・`SECTOR_TECH` 63 C)・`ci_operators_builtin` (1,193 語の事業者データ) | 混在: 定義 B / キーワード C / 事業者 D | 重要インフラ分野への写像・日本の重要インフラ盤・事業者の突き合わせ | 約 1,560 語 | 10-24 / 08-07 | 事業者表は DB `jp_ci_operators` (4 版、07-09 以降未更新)。事業者の統廃合・改称で古くなる | 分野を問う probe (14 択)・被害組織の埋込 | 事業者の改称・新規で被害が重要インフラに分類されない。重要インフラ盤の欠落として出る |
| S26 | `cti/ci_posture` (regex 4) + `cti/system_domain` (OT/IT 語 61) | C | 日本の重要インフラ盤の姿勢・OT/IT の判定 (表示) | 約 120 語 | 08-07 (1) | 作成以来未見直し | OT/IT を問う probe | 表示のみ (配信は変えない)。低〜中 |
| S27 | `cti/threat_actor_doctrine` (STATE_ACTOR_SECTORS 125・JP_TARGETING_ACTORS 24) | C (ドメイン知識) | 国家アクターの狙う分野・日本を狙うアクターの事前知識 → 脅威評価・盤の表示・PIR 評価 | 149 | 10-22 (3) | アクターの顔ぶれは変わる | `actor_observed_profile` (観測された実績 = データ駆動) | 古い知識が評価に残る。観測プロファイルとの乖離を見るべき |
| S28 | `cti/source_basis` (`_OFFICIAL_HOSTS` 12・`_RESEARCH_HOSTS` 21・`_RESEARCH_TITLE` 22) | C/D | 出典の種別 (公式・研究・報道) → 台帳の確度の上限 `source_basis` | 55 | 10-30 (8) | G11 と二重管理 (host 辞書が 2 か所) | G11 の source 属性へ一本化 | 新しい出典が「報道」扱いで確度が上がらない/下がる。確度は 97% が同じ分布で影響が見えにくい |
| S29 | `cti/mitre_sync` の `AGENCY_NATION` 48・`NATION_OVERRIDE` 52・`CRIMINAL_ALLOWLIST` 11 | D (A の出典への手補正) | MITRE のグループを国家・犯罪に振り分け | 111 | 11-28 (6) | 週次の同期ごとに新規グループが手補正の外に出る (承認キューで人が見る) | MITRE の属性 (A) + 国の推定の probe | 新規グループの国が空・誤り。キューで見える |
| S30 | `cti/geocoder` (国重心 244 B)・`admin1_normalizer` (県 94 + 州 36 B)・`nation_gazetteer` (短い国コード 16・日本語補足 37 D) | B (補足は D) | 被害地の座標・県の正規化 | 約 430 | 08-19〜10-24 | 10-30 に Tehran を足した (反応的) | GeoNames (A) | 地図から抜ける。fill-rate で見える |
| S31 | `assessment/name_relevance` (GENERIC_WORDS 82・`_CORP_RE` 14)・`revision_grounding` (`_GENERIC_ASCII` 119・`JP_IMPLICATION_RE` 21)・`claim_grounding` (カタカナ一般語 50・ラテン 11 ほか)・`claim_fidelity` | C | 「固有の名前か一般語か」で台帳の根拠・claim の裏付けを決める関門 (SEED_STRICT / ASSIGN_STRONG_ANCHOR / IMPL_GROUNDING / claim の固有名詞関門) | 約 400 語 | 11-04〜11-17 | **10-24 の裏付け関門の誤検出 (違反率 0.181、過半は誤検出) を「表記ゆれ・一般語の除外」の追加で直した** = 一般語リストを足して直す型そのもの。台帳の根拠の掃除は 1,023 行 | 名前が事案を特定するかの probe・埋込 (claim と根拠の近さ)・`fact_anchor` の逐語実在検査 (語彙不要) | 一般語の取りこぼし = 別事案が根拠に混ざる (開設時の根拠の 48% が別事案だった 11-28 監査)。関門の発火率で見える |
| S32 | `synthesis/grounded/hypotheses` (CYBER_CORE ほか 9 集合) | B (見立ての定義) | ACH の見立ての集合 (ontology) | 175 項目 (定義文) | 11-17 (6) | 語でなく定義の散文。語の一致は使わない | — | 定義の変更は運用判断 |
| S33 | `grok/jsonl_to_briefings` (`_SLOT1_ROUTING` 54・`_SLOT2_ROUTING` 42)・`link_relevance` (54)・`link_fetch` (regex 26) | D / C | Grok のテーマ → チャンネルの経路・参照先の関連性 | 約 175 | 08-15 / 10-24 | 参照先の関連性: 44 投稿の再現で悪化 6 + tie 1 を全て止めた (調整と測定が同じ標本) | 参照先と投稿の埋込 cos / probe | テーマ名が変わると別チャンネルへ。Grok の件数の沈黙は `zero_output_watch` が見る |
| S34 | `pipeline/summary*` (`_EXPLOIT_HIGH_SIGNAL` 32・`summary_meta` 11・`summary_grounding` 9) | C | 悪用の高信号語で重要度を引き上げ・要約のメタ文検出・薄い投稿の裏付け | 52 | 11-16〜11-28 | `GROK_SUMMARY_GROUNDING` は判定 4/40 で不合格・撤去。メタ文は 27/27 で合格だが 0.8% の稀な型 | 要約の主張が本文にあるかを問う probe | 稀な型。低〜中 |
| S35 | `tools/content_extractor` (`PAYWALL_KEYWORDS` 13)・`fetch_policy` (JS チャレンジの指紋 8)・`hostile_fetch` (添付拡張子 20) | C (取得の基盤) | 取得の失敗種別の判定 (ペイウォール・JS チャレンジ・添付) | 約 41 | 11-20 (11) | 抽出は 11 コミット中 9 が修正 (媒体ごとの抽出の誤り) | 取得結果の長さ・構造の統計 (語でなく形) | 失敗が別の理由に化けて再取得されない。`source_fetch_health` で媒体ごとに見える |
| S36 | `eventnews` の語: `urgency` (17)・`fact_anchor` (留保語 35)・`fidelity` (32)・`quantities` (数詞 28 B)・`unit_swap` (暗号資産記号 8 + 位 10) | C (数詞・月名は B) | 緊急度・留保語の引き継ぎ・数値の裏付け・単位の取り違えの直し | 約 130 | 08-25〜11-28 | 留保語の脱落検出は 1 回の作り直しで対応 (語が古びると検出漏れ)。単位の直しは 1 版 2 行が実例 | 数値・留保は**逐語の実在検査** (語彙でなく照合) を既に主軸としている | 留保語の言い回しが増えると事実の断定に化ける。事象ニュースの誤りは選抜と別の課題 (7/12) |
| S37 | `digest/trend_aggregator` (28)・`synthesis/grounded/overall_gates` (28)・`slot_render` (BANNED 15)・`pattern_gates` | C | 趨勢語・ヘッジ語・禁止語で生成物を検査 | 約 90 | 10-29〜11-20 | `禁止は指示では止まらない` の関門目録の一部。語が古びる | 生成後の probe (「この文は断定か」) | 禁止語の言い換えで関門をすり抜ける |
| S38 | `cti/content_dedup` (`_STOP_WORDS` 146・日本語 47) | B (ストップワード) | 重複判定の語の重み | 193 | 11-28 (5) | 言語固有の一般語。腐りにくい | — | 低い |
| S39 | `tools/url_normalizer` (`_TRACKING_PARAMS` 22) | B/D | URL の追跡パラメタ除去 (重複判定の鍵) | 22 | 08-07 | 新しい追跡パラメタは増える | 公開リスト (ClearURLs 等 A) | 同じ記事が別 URL として二重取込 (dedup の後段が拾う) |
| S40 | `vocab/registry` 表示ラベル (672 語)・`diamond_model` ラベル | B | 画面・配信の表示名 (SSoT) | 約 700 | — | 表示のみ | — | 判断を変えない |
| S41 | `tools/llm_client.FORBIDDEN_MODEL_PREFIXES` (19)・`logging_config.SENSITIVE_KEYS` | B (方針) | 中華系モデルの拒否・機密マスク。**セキュリティの方針で意図的な一覧** | 19 + 9 | — | CLAUDE.md §4 で「コード所有」と定めている | — | 新しい中華系モデル名は追加が要る (方針どおり) |

注: `cti/ioc_llm_verifier.SAMPLE_TARGETS`・`ml_s_dependency`・`task_prefix` は設定の登録簿であり判断の辞書ではないので対象外。

## 3. 優先順位 (置き換え・降格する C/D)

評価軸は (a) 駆動する判断の重さ (配信・公開面・台帳) × (b) 劣化の実績 (§2 の証拠) × (c) 既存の意味ベースの部品がすぐ使えるか。

### 優先 1: 台帳 claim の向きの語表 (S13) — 常設の問いの答えが公開面に出る

- 理由: 取りこぼし 87.5% (63/72)。語の一覧を直すたびに過去が当たり直される (旗 `LEDGER_CLAIM_DIRECTION_GATE` は on)。
- 代替: 見立て (悪化 / 改善 / 横ばい / 閾値越え) と claim の整合を 3 択で問う logprob の probe を**追加の関門** (shadow) として置き、語表の検出と並べて記録する。`claim_direction_rewrite.j2` の書き直し経路は既に LLM で、検出だけが語表。
- 測り方: 過去 30 日の改訂 3,298 件から、語表の検出 72 件 + 非検出の層化 200 件を抜き、Opus 2 回独立 (割れは unclear) で「向きが食い違うか」を正解にする。事前登録: 回収 0.90 以上・適合 0.85 以上を満たすまで shadow。しきい値は正解を見る前に固定。比較の腕に「問いなし (見立て × claim の埋込 cos + RF)」を必ず入れる。

### 優先 2: 記事の型の題の正規表現群 (S1・S2・S3・S4・S5) — 重複・統合・重要度の上限を決める

- 理由: 同じ問い (この記事は「束・日報・掲載・定期の号」か) を 5 か所の別々の正規表現で解いており、11-22 だけで誤検出 15.5% の修正と日報の上書きの追加が出た。1 つの `article_kinds` 分類 (LLM、既に 20,947 行) に集約できる。
- 代替: `article_kinds` に `periodical` / `digest` / `listing` を足して学習し直し (S 枠)、題の regex は shadow の比較用に降格。統合の最終防衛は `pair_probe` の定義 v2 の問い (AUC 0.971、既に shadow)。
- 測り方: 各 regex の発火記事 (30 日) + 非発火の層化抽出 300 件を Opus で型付け。新しい種別の分類が regex の回収を満たし、regex が当てた誤検出を減らせるかを McNemar で比較 (事前登録)。regex の発火は shadow_events に出して並べる。

### 優先 3: 被害件数・被害語の regex 群 (S15) — S3 → alert/vuln の配信先

- 理由: 12/16 が修正コミット。1 つの関門 (`VICTIM_COUNT_SCOPED`) で 4/10 → 10/10 の差が出る = 現行の抽出は 4 割しか当たらない層がある。配信の背骨なので影響が最大。
- 代替: 軸の付与 (S 枠、既存) に「この組織の被害規模 (本文の逐語引用つき)」の欄を足し、**引用の実在は決定論 (`fact_anchor` の逐語検査、語彙不要) で検査**。regex は引用の検査に回り、語の判断は持たない。
- 測り方: 21 日の breach/incident 1,978 件から規模の帯の Opus 正解 300 件。現行・VICTIM_COUNT_SCOPED・新方式の 3 腕で帯の一致を比較。alert の再現 (14 日) で出入りの差を出す (`routing_v2_shadow` の枠組み)。

### 優先 4: IOC の良性除外の一覧 (S19・S20) — 外部の権威ある一覧へ (A に寄せる)

- 理由: 一覧が 109 → +162 と増え続け、それでも `_backup_llm_ioc_noise` 446 行。一覧を手で育てる運用そのもの。
- 代替: 人気ドメイン順位 (Tranco 型の公開リスト、週次取得) と Public Suffix List を A として同期し、順位上位は良性とみなす。ホスト名の文脈 (被害組織自身) は `ioc_llm_verifier`。手作りの 271 部分文字列は A で覆えない残りだけに縮める。
- 測り方: 直近 14 日の IOC (ドメイン) 全件に対し、現行の除外・順位リストの除外・両方を並べ、差分 200 件を Opus で「IOC として価値があるか」判定 (事前登録)。依存を足す前に PyPI・配布元の確認 (CLAUDE.md §4)。

### 優先 5: 「この名前は何を指すか」の手作り片 (S18・S21・G1 の補助表・G6)

- 理由: 一般語化したアクター名・ベンダー名・作戦名・ランサムグループ名を除く一覧が 6 か所に散らばり (約 400 語)、09-27 に 5 種類の当て直し (計 約 560 行)。辞書本体 (G1) は A + 承認キューで足りているが、補助の一覧が腐る。
- 代替: 「この言及は (アクター / マルウェア / 被害組織 / 作戦 / 一般語) のどれか」を文脈つきで問う probe を言及の確定の最後に置く。`org_identity` の「判定を記録して使う」形 (表 `org_identity_pairs`、辞書を作らない) に揃える。G1 には「5 か月無発火の別名」の月次レポートを足す (削除は自動にしない)。
- 測り方: 辞書外の暫定アクター 226 種と確定アクターの文脈を層化 300 件、Opus で種類を判定。現行の一覧・probe・埋込 RF の 3 腕。

### 次点 (優先 6〜10)

6. **地政学の手掛かり語 (S11・S12)**: 学習版が本番採用済み。手掛かり語を特徴から外した埋込のみの学習版を shadow で作り、回収の差が線 (0.02 以内) なら語を捨てる。取り込みヒント (S11) は shadow のまま `relevance_jp_model` へ寄せる。
7. **薄い本文・画面・日報の決まり文句 (S8・S9)**: 既存の logprob の 2 段目 (`THIN_BODY_PROBE`) を主にし、語は段 1 の安い前置きに降格 (今は逆)。11-28 の書式修正後の再較正が前提。
8. **台帳の根拠の一般語リスト (S31)**: `fact_anchor` 型の逐語実在検査と、claim と根拠の埋込 cos で一般語リストを置換。誤検出の記録 (10-24: 0.181) が評価の出発点。
9. **早期警戒・緊急指令語 (G15) と SIR の keyword 葉 (G14)**: 緊急指令 8 語は無条件 alert なので、語を残すなら「発火の記事を毎週裁定する」(統合の週次抜き出しと同じ仕組み) ことを条件にする。長期は probe。
10. **正規化表 (S7 ZH_TERMS・S24 intent aliases)**: 出力を enum / 文法で拘束して別名表を不要にする。ZH_TERMS は事象ニュースの入力に `title_zh_untranslated` の検出と同型の再生成。

### 撤去できるもの (置き換えでなく不要化)

- S16 `routing_signals` / S5 `article_classifier`: V2 規則が配信を決めているので旧経路の撤去を検討 (M3b の shadow の旧側として使う間は残す)。
- S28 `source_basis` の host 一覧: G11 に一本化 (二重管理の解消)。

## 4. 残す (A / B)

| 項目 | 種別 | 残す理由 |
|---|---|---|
| MITRE の週次同期 (アクター・技術辞書 `attack_techniques.json`) | A | 外部の権威が更新する。**ICS・Mobile の欠落 (11-28 修正) は同期の範囲の穴で、辞書の腐敗ではない**。次回の週次同期で解消 |
| `countries.yaml` の正規コード・`geocoder` の国重心・`admin1` の県/州 | B | ISO・行政区画で閉じている。別名 (878) だけは D |
| NISC の 14 分野・`CANONICAL` | B | 制度が定義する閉集合 |
| `hypotheses` の ontology・`tag_registry`・`vocab/registry` の表示名・`diamond_model` のラベル | B | 定義であって判断の手掛かりではない。語の一致で何も決めない |
| `routing_rules` (V2 規則) | B | 軸・属性への構造的な条件 (語を持たない)。腐るのは入力の質で、規則ではない |
| `FORBIDDEN_MODEL_PREFIXES`・`SENSITIVE_KEYS` | B (方針) | セキュリティの方針として意図的にコード所有。語が増えるのは方針どおり |
| `content_dedup` のストップワード・数詞・月名・URL の構造 (ハッシュ・IP の形) | B | 言語・形式の安定集合 |
| `org_normalizer` の法人格 (D だが B 寄り) | D→B | 法人格は閉じて遅い。別名は辞書にせず判定の記録 (`org_identity_pairs`) で扱う方針が機能している (`org_alias_dict` 0 行) |
| `hostile_domains` の ccTLD 規則 | B | 規則であって個別の列挙でない。個別ドメイン 72 は購読ごとの宣言へ寄せる (G10) |
| `public_stance_patterns` (ローカル層) | C (セキュリティ) | 公開面の最後の関門は決定論が望ましい。probe は追加の層にする |

## 5. 横断の規約 (提案。新しい辞書を作らないための歯止め)

- **R1 辞書を足す前の関門**: 新しい語・regex を足す PR は、(1) 同じ判断に既存の意味ベース部品が無いか (2) 事前登録した正解で適合・回収を測ったか、を必須にする (「新しい分析列」の必須 3 点セットと同じ形式)。「出た誤りを 1 件直す語の追加」は単独では許可しない。
- **R2 反応的な追加の可視化**: 辞書の修正コミットは件名に `dict:` を付け、月次で件数を出す (`git log --grep` で足りる)。上の「修正系比率」が上がる辞書から置換する。
- **R3 辞書の期限**: C/D の辞書は `config/runtime_flags.yaml` と同様に `decide_by` を持つ登録簿に載せ、期限までに「置換・維持 (理由つき)・撤去」を決める。
- **R4 発火の記録**: 辞書の発火を `shadow_events` の許可リスト (`SHADOW_EVENT_ALLOWLIST`) に 1 イベント `dict_hit` (辞書 ID・件数のみ、本文なし) で足す。今は発火の時系列が取れないので、劣化が測れない。語の本文はログに出さない。
- **R5 置換の手順 (全項目共通)**: (a) 正解の標本を結果を見る前に作る (Opus 2 回独立・割れは unclear) (b) 既存の語を**そのまま残して**意味ベースを shadow で並走 (c) 比較の腕に「問いなしの安い特徴の学習器」を入れる (d) 事前登録の線 (回収・適合・誤抑止) を満たしたら旗で切替・語は降格 (e) 戻しは旗 1 つ (CLAUDE.md §7 の変更ログに戻し方を書く)。
- **R6 同じ標本で選んだしきい値を採用の根拠にしない** (CLAUDE.md §7 の投資継続判定の原則): 新しい標本の再確認を期日つきで入れる。

## 6. 調べ切れていないこと

- `src/ui/` の画面内の語 (フィルタ・ラベル)・`src/ops/` の語・`scripts/` の語は対象外 (本番の判断を駆動しない)。
- 自動走査は「モジュール直下で 8 語以上の集合・タプル・辞書」と「6 交替以上の `re.compile`」を拾う。関数内に埋めた語や、数語ずつ散らばる条件は漏れうる。表の件数は**下限**。
- 辞書ごとの発火件数の時系列は取れていない (shadow_events は 11-27 開始、docker logs は 4 時間)。R4 で取る。
- `prompts/`・`config/prompts/` の指示文の中の例示語 (除外語の例・境界の型) は辞書として数えていない (G18)。
