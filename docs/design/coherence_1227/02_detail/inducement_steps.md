# システムが誘発する誤り: 全 step の棚卸しと元を断つ設計 (IS-)

> [全体の整合の立て直し](../README.md) の詳細設計 — 仕組みが誘う誤り（全 step の総点検）。概要は [01_overview.md](../01_overview.md)、進める順は [03_procedure.md](../03_procedure.md)、全項目の一覧は [index.md](index.md)、共有する名前と新しい旗・表・スクリプト・所見のキーは [appendix.md](appendix.md)。
> 状態: 設計の提案。基準は main `e04164b4`、確認日は 2026-12-27。行番号は目安で、関数名で探す。

## 要約
- `STEP_REGISTRY` の 38 step をすべて棚卸しした。
- 影響が大きいもの: (1) 悪用の語が本文に無い脆弱性の公表の 42% に攻撃手法 T1190 が付く (181 件中 76)。(2) 値を持つ intent の 43% が確度 low。(3) 台帳の証拠評価は本文の先頭 4000 字しか読まない (本文の 34% が超える)。(4) 翻訳は上限で切れた訳を完訳として保存する。
- 学習と本番の違いで新しく見つけたもの: 見出し翻訳は、教師にある system 文を本番が送っていない。
- 再生は [inducement.md](inducement.md) の M14「再生の手順」を使う (`scripts/replay_generation.py`、`scripts/prod_pause.sh` の中で実行、結果は `data/eval/replay/<日付>_<名前>/report.json`、旗の `evidence_source=file:…/report.json`)。ここでは定義しない。各項目の「合格」は M14 の合格の線に足す条件である。標本の数は [verification.md](verification.md) のカードが正で、項目の値と違うときはカードに従う。旗の登録の欄は M14 の表。
- 学習した入力を変える直しは、すべて旗 (既定 off、state=judging、decide_by、evidence_source、judge_cmd) で入れる。
- モデル名の略: S = kuebiko-sft:s27det28c、N = kuebiko-sft:n21b_sft、D = 外部 (claudecode:haiku)。
- 3 巡目の設計 (`02_detail/models.md`) の M8・LM-01・LM-02・LM-07・LM-10 を前提にする。

## 棚卸し表
列: 型の必須欄は出力欄。「切り」= 字数で切る場所 (詳細は下の台帳)。「学習」= いまのモデルの教師にあるか。「一致」= 本番の入力と教師の一致。`-` は該当なし。`未照合` はバイト単位では見ていない。
content が担当する step (★) は、切り・上限・後処理・学習・一致だけを埋めた。

| step | 枠 | prompt / rubric | 入力の組み立て | 出力 | 切り | 上限 | 後処理 | 学習 | 一致 |
|---|---|---|---|---|---|---|---|---|---|
| article_summary ★ | S | briefing/summarizer.j2 / summarizer_rubric v8 (= v8r8) | briefing.py:225-245 | SummaryOutput | 本文 40000 (先頭) | 4096 / 拒否 800 | 暴走の作り直し、繰り返し、メタ文、clamp | 884 | 229/229 行 |
| ioc_llm_verify | S | inline / ioc_llm_verifier_rubric | ioc_llm_verifier.py | 判定の一覧 | CVE 数の上限、context 200 (先頭) | 3000 | 抽出の除外 | 182 | 14/14 行 |
| judgment_classify | S | inline / judgment_rubric v3 | build_judgment_prompt:340 | intent ほか。空・unknown あり | 本文 8000 (先頭) | 4096 | recap の日付の関門、出所の規則 | 352 | **7 行が違う** (LM-10) |
| triage | S | triage_flat_rubric | _triage_content:141 | importance (3 値)、reason | 概要/本文 1500 (先頭) | 400 | 失敗は medium | 1008 | 933 行の前後が一致 (75 行は PIR 版) |
| triage_geo_rescue | S | 同上 (flat) | filters._rescue_geopolitical | 同上 | 同上 | 400 | medium に抑える | 印なし | 同じ文面 (LM-08) |
| geo_rescue_judge | S | logprob の問い | geo_rescue_judge.py | yes/no の確率 | 題+preview | 1 | しきい値・学習版 | 228 | 固定部は一致 (教師の全行、5 巡目) |
| dedup_cluster_judge | S | inline | dedup_judge.py:45 | verdict (unclear あり) | 題のみ | 4096 | None は取り込む | 154 | system 一致 |
| pair_judge | S | inline | pair_judge.build_prompt:47 / pair_probe_v3 | same_event, reason | 要約 420 (生成の経路) | 512 | None = 判定なし | 64 / probe 94 | 固定部は一致 (教師の全行、5 巡目) |
| event_kind | S | inline (SYSTEM_V2) | event_kind.py:146 | kind (other あり) | 要約 400 (先頭) | 4096 | 失敗は既定の種別 | 408 | system 一致。教師も 400 で切れている |
| severity_axes | S | inline (PROMPT_BODY) | build_body_prompt | 9 欄。各欄に『分からないとき』 | 本文 12000 (切れた印つき) | 550 | 失敗は欠測 | 304 | 62/62 行 |
| digest_deep_dive_select | N | digest/deep_dive_rubric | deep_dive_selector.py | 全候補に点 (必須) | 要約 600 | 12000 | しきい値で 0 件可、重複除去 | 336 | 97% |
| digest_deep_dive ★ | N | digest/weekly_recap*.j2 | llm_digest.py | sections | 要約 600 | 12000 | 空の節の扱い | 83 | 100% |
| synthesis_detect | S | synthesis/detect_ml_select ほか | stateful の detect | claim の一覧 | 題 90・媒体 18、記事 500 件 | 8000 | claim の関門 | 印なし (LM-11) | - |
| detect_claim_write | S | synthesis/detect_cluster_claim.j2 | writer_articles_v2 | claim, domain, skip_reason | 題 90 | 600 | 200 字で切る、関門 | 176 | 22/23 行 |
| pir_daily_focus ★ | S | digest/pir_daily_focus.j2 / rubric v6.3 | pir_daily_focus.py | 節ごとの短文 | 段落の抜粋 | 1536 | claim の関門 (shadow) | 176 | content が確認 |
| pir_llm_judge | S | llm_judge.compose_judge_prompt | build_judge_prompt:120 | matched, reason | 本文 2000 (先頭) | 400 | 失敗は翌日 | 399 | 4/4 行。教師も 2000 |
| pir_spotlight ★ | N | spotlight/*.j2 / pir_spotlight_rubric | spotlight/generator.py | headline ほか | 要約 300、前回 600 | 3072/6144 | staged の検査 | 265 | 47% (中央値) |
| actor_sync | N | inline | mitre_sync 系 | 提案 | MITRE の参照数 | 2000（12-27 再計算） | 人の承認 | 118 | 固定部は一致 (教師の全行、5 巡目) |
| relevance_jp_cascade | - | inline | - | bool | 400 | 400 | - | なし | 呼び手なし (LM-07) |
| thin_body_judge | S | logprob | briefing の薄い本文 | 確率 | 600 未満だけ | 1 | しきい値 | 印なし | - |
| pir_focus_claim_judge ★ | S | logprob | pir_daily_focus:157 | 確率 | - | 1 | shadow | 525 | 固定部は一致 (教師の全行、5 巡目) |
| assign_evidence_judge | gemma4 | logprob | assign_probe.py | 確率 | 要約 600 | 1 | しきい値 | 対象外 | - |
| org_identity_judge | S | logprob/inline | org_identity.py | 確率 | 文脈 130 字 | 1 | shadow | 341 | 固定部は一致 (教師の全行、5 巡目) |
| article_scope_judge | S | logprob | semantic_gates/article_scope | 選択 | - | 1 | shadow | 161 | 固定部は一致 (教師の全行、5 巡目) |
| claim_direction_judge | S | logprob | semantic_gates/claim_direction | 選択 | - | 1 | shadow | 印なし | - |
| subject_harm_judge | S | logprob | subject_harm.py | 確率 | 段落 1 つ | 1 | shadow | 印なし | - |
| victim_record | S | inline | victim_record.py | 記録の一覧 | 本文 12000 | 4096 | - | 339 | 本番の呼び手なし |
| pir_compile | D | inline | compiler.py:380 | 条件。空の一覧可 | 既知アクター 200 | 2048 | 未知語を除去、人が確認 | 外部 | - |
| selector_proposal | D | inline | _source_html_preview | selector | HTML の抜粋 | - | プレビューで確認 | 外部 | - |
| precise_search | D | inline | planner / reranker | 検索計画・点 | 要約 240 | 定数 | - | 外部 | - |
| assistant_chat | D | inline | assistant/orchestrator | 計画と回答 | 履歴 N 回、道具の結果は件数で切る | - | 「無ければそう述べる」指示あり | 外部 | - |
| article_translate | N | inline (system) | body_translator / title_translation / mitre_sync | 訳文 (自由文) | 分割 5000 (段落)、参考要約 180 | 1024–6144 / 見出し 200 | 化け・写しの関門 | 1161 | 本文は一致。**見出しは system が違う** |
| synthesis_narrative ★ | N | render_v9 / render_patterns / overall | grounded | 節 | 主張の行を字数で切る | 6000/10000/1200 | 関門 | 108 | render_v9 は 0 行 (LM-06) |
| event_news ★ | N | eventnews/refine_v9_slim.j2 | generator.py | facts ほか | 本文 body_cap 2600–12000 (先頭)、記事 8 本 | 6144/8192 | anchor・識別子・conflict の関門 | 820 | 一致 |
| discrepancy_check ★ | N | eventnews/discrepancy_check.j2 | discrepancy_check.py | 行 | 要約 600、抜粋 1800 | 2048 | 規則の候補 | 386 | 21/21 行 |
| synthesis_analysis ★ | S | ground_ach / ground_incremental | passes, stateful | ACH | 本文 4000、過去 1500 (先頭) | 8000 | 引用の照合、台帳の関門 | 155 | 6 行が違う / 初回の行なし |
| ledger_ach_aux ★ | S | adversarial ほか | adversary.py | 反証 | 400 | 4000 | - | 64 | 12/12 行 |
| embed | arctic | - | 各所 | ベクトル | geo 2000 ほか | - | - | - | - |

## 切り詰めの台帳 (I4)
本文の分布 (30 日、本文あり 7,674 件): 中央値 2,995 字、90% 点 8,657、99% 点 25,710（12-27 再計算）。
「CVE 喪失」= 切った後ろにだけ CVE がある件数。「更新喪失」= 切った後ろに更新・訂正の行がある件数。

| 上限 | 使う場所 | 切れる割合 | CVE 喪失 / 更新喪失 | 方針違反 | 置き換え |
|---|---|---|---|---|---|
| 1400〜 | event news の題・媒体 (`_MEMBER_FIELD_CHAR_CAP`) | 実害なし | - | いいえ | そのまま |
| 1500 | triage の概要、editorial_stance | 71% (保存本文で) | 507 / 98 | はい | IS-04。教師も 65% がここで切れている |
| 1500 | 台帳の過去ソース | 同上 | 同上 | **はい** | IS-03 |
| 2000 | pir_llm_judge、geo の埋め込み | 66% | 397 / 90 | はい | IS-04 |
| 2600〜12000 | event news の本文 (body_cap) | 5.5〜56%（12-27 再計算） | - | はい (先頭のみ) | content の担当。抜粋の関数は IS-03 を使う |
| 3000 | ioc_extractor の LLM (呼び手なし) | - | - | - | IS-08 で削除 |
| 4000 | 台帳の新着ソース | 34% | 151 / 40 | **はい (証拠を字数で切る)** | IS-03 |
| 8000 | judgment_classify | 12% | 66 / 10 | はい | IS-04 (日付・主体が後ろにある記事) |
| 12000 | severity_axes、victim_record | 5.5% | 47 / 5 | 軽い (切れた印あり) | そのまま |
| 40000 | article_summary | 0.4% | 7 / 1 | 軽い | 切れた印を足す (IS-04 に含める) |
| 100000 | 保存 | 0.1% | - | - | そのまま |
| 要約 300/400/420/600 | spotlight、event_kind、pair、recap、deep_dive_select、assign | 82% / 68% / 66% / 46% (30 日、9,121 件) | 4.9% / 4.0% / 3.9% / 2.4% が CVE を失う。更新の語は 9.5% / 7.3% / 7.0% / 4.5% | はい | IS-05 |
| 題 90・媒体 18 | detect・nominate・status_synthesis の一覧 | 元の題の 10% が超える | - | はい | IS-05 |
| 抜粋 120 (主張の 120/200 はログと理由の文字列だけ) | claim の書き直し (`claim_guard.py`) | 本番は切らない。反転の書き直しは全部 `with_direction=True` で抜粋を全文で渡す。120 字の切りは通らない分岐 (抜粋 12,701 件中 2,116 件が 120 字超) | - | いいえ | そのまま |
| Discord の欄の上限 | 表示 | - | - | 表示の制約 | surfaces の担当 |

## 前のモデル向けの上限と、途中の出力の公開
- 上限に当たった割合 (14 日): 要約 1.1%、翻訳 6144 で 0.6%、event news 0.7%、拒否要約 22%、pir_daily_focus 2.2%、他は 0.5% 以下（ほかに digest_deep_dive が 4 回中 1 回）（12-27 再計算）。上限の引き上げが要るのは拒否要約だけ (LM-02)。
- **構造化出力の救済** (`_repair_truncated_json`) は全 step で働く。到達を見ているのは総括の 2 か所だけ。→ IS-06。
- **自由文の生成** (翻訳) は切れた出力をそのまま保存する。→ IS-02。

## 誘発の一覧
| ID | 型 | step / 成果物 | 影響 | 元の直し | 学習した入出力を変えるか | replay | 残す後段の検査 |
|---|---|---|---|---|---|---|---|
| IS-01 | I1/I6 | 要約の ATT&CK | 悪用の記述が無い公表の 42% に T1190 | 指示を「観測した行動だけ」に | はい | 要る | 引用の関門は残す |
| IS-02 | I4/I9 | 翻訳 | 上限到達 26 件/14 日が完訳扱い | 分割して訳し直す | いいえ | 不要 | 化けの関門は残す |
| IS-03 | I4 | 台帳の ACH | 本文の 34% が後ろを読まれない | 構造を見る抜粋 | はい (入力の内容) | 要る | 引用の照合は残す |
| IS-04 | I4 | triage・judgment・PIR 判定 | 12〜71% | 同じ抜粋の関数 | はい | 要る | なし |
| IS-05 | I4/I5 | 要約・題を渡す step | 47〜86% が切れる | 文の境界で切る、題は切らない | はい | 要る | なし |
| IS-06 | I9 | 全構造化 step | 件数は少ない | 救済を許す step を明示 | いいえ | 不要 | M8 の記録 |
| IS-07 | I8 | 見出し翻訳 | 全 via_n 呼び出し | 教師と同じ system を送る | はい (教師へ戻す) | 要る | 化けの関門 |
| IS-08 | I1/I6 | IOC の LLM 補完 | 呼び手なし | 削除 | いいえ | 不要 | - |
| IS-09 | I1/I6 | judgment の intent | 値の 43% が low | 今は変えない。見張りだけ。次の教師で直す | いいえ | 不要 | - |
| IS-10 | I1/I6 | 台帳の更新の欄 | 構造のみ | 生成は変えない。入力に日本の語が無ければ、含意を生成の後に落とす | いいえ | 不要 (V11 は保存済みの出力に当てる) | 含意の決定論の処理 |
| IS-11 | I1/I8 | 被害業種の「未知」 | 未知の印が 0/1404 | 使う側を退役 (JB-13) | いいえ | 不要 | - |
| IS-12 | I1 | 既定値の寄せ (article_type→breaking、stance→factual、triage 失敗→medium) | 型 46% が breaking。題で 60 件読むと約 10% が別の型 | 直さない。測るだけ | - | - | - |
| IS-13 | I8 | 学習した 8 step の固定部 | 教師の文が本番の今の prompt と違う | 一致の検査に登録、次の教師で直す | - | 次の教師 | - |

効果を示せなかったもの: 見出し翻訳の参考要約からの混入、claim の書き直しの圧力 (I9)、PIR 判定の人格文。いずれも「仕組みのみ」。
誘発が無いことを確かめたもの: 被害国・業種・都市・被害組織 (null の道がある。製品の提供元を被害者にした例は 0)、severity_axes (各欄に『分からないとき』)、dedup_judge (unclear がある)、assistant の回答 (データが無ければ述べる)。

---

## IS-01 脆弱性の公表に攻撃手法を付けさせている

> 12-27 の試しの結果（[pilot_result.md](pilot_result.md) の「設計への反映」）を、この節に反映してある。

- 重大度・規模: HIGH・M　依存: M8、replay の仕組み　型: I1、I6
- 現状: summarizer_rubric v8 の `mitre_techniques` の節が「低信頼度でも候補は列挙してよい」「明示が無くても挙動が読み取れれば mapping」「公開アプリ脆弱性悪用 → T1190」と指示する。14 日の category=vulnerability で、深刻さの軸が disclosed_only の 237 件中 136 件 (57%) に T1190 が保存されている (2026-12-27)。ただしこの中には本文が悪用に触れる記事が含まれる。語の有無で分けた値は category が advisory の記事も含む投稿済みの disclosed_only 278 件が母集団で (上の 237 件の内訳ではない)、悪用の語が無い 181 件では 76 件 (42%)、悪用の語がある 97 件では 75 件。category=vulnerability の投稿済みに限ると、語が無い 151 件中 67 件 (44%)、ある 86 件中 69 件。語は本文に大文字小文字を区別せず当てる `exploited|in the wild|actively|under attack|zero[- ]?day|0day|KEV(単語)|悪用(が|を|された|されて|されている)?(確認|観測|中)|実際に悪用|ゼロデイ|在野利用|已被利用` （12-27 再計算）。教師 (S の summary 884 行) は、脆弱性・注意喚起で T1190 の 46 行を全部読むと公表だけの行は約 7 行で、公表だけの行に対する付与は約 8% (3〜15%)。教師はこの癖を強くは持たない。元は指示の文と汎化。引用の関門は「引用が本文にあるか」を見るので、脆弱性の説明文を引けば通る。
- 原因: 「後処理で絞る」前提の指示。公開版の最初のコミット b7deec8d より前の経緯は追えない。教師も同じ指示で作られている (I8)。
- 変更の順 (V12): **先に決定論の腕を測り、線 (外した 40 件のうち実際の悪用を書くものが 2 件以下) を満たせば、それを出して下の指示文の変更は行わない**。
  - 決定論の腕: 旗 `SUMMARY_TTP_AXIS_FILTER` (`0`|`shadow`|`1`、既定 0)。`src/ui/services/severity_axes_job.py` が軸を保存した後、`exploitation='disclosed_only'` の記事の `article_entities` から `ttp` の T1190 を外す (repo に消す関数を足す)。`shadow` は消さず event `ttp_axis_filter_would_drop` `{article_id}` を書く。`1` でも同じ event を書き、戻すときはそこから入れ直す。許可リストは `src/ops/shadow_event_sink.py`。
  - テスト: `tests/unit/test_severity_axes_job.py::test_ttp_filter_shadow_keeps_entity`、`::test_ttp_filter_drops_only_t1190_for_disclosed_only`
- 変更 (決定論の腕が線に届かないときの指示文の案):
  1. 新 `config/prompts/summarizer_rubric_v9_ttp.yaml` (config_store の版 8 = `config/prompts/summarizer_rubric_v8r8.yaml` の写し。基の `summarizer_rubric.yaml` ではない)。`mitre_techniques` の節を次に置き換える:
     ```
     MITRE ATT&CK Technique ID。**記事が「実際に行われた攻撃の行動」として書いているものだけ**を挙げる。
     脆弱性の公表・修正・CVSS の説明だけで、悪用や攻撃の記述が無い記事は空配列。
     「悪用されうる」「攻撃者は〜できる」は行動ではない。PoC の公開だけも行動ではない。
     対応の例 (行動が書かれているときだけ):
     (v8 の対応表をそのまま)
     無ければ空配列。空配列は正しい答え。
     ```
     「低信頼度でも候補は列挙」「明示的な記載がなくても」の 2 文を消す。`mitre_evidence` の節に「仮定・可能性の文を引用にしない」を 1 行足す。
  2. `src/prompts/rubric_store.py`: `_load_v8r4_override` (:123) と同じ形で `_load_candidate_override()` を足す。旗 `SUMMARIZER_RUBRIC_CANDIDATE` (値 `0`|`v9_ttp`、既定 0)。`load_rubric` の先頭に置く。
  3. `config/runtime_flags.yaml` に項目 (欄は M14 の旗の表)。
- データの移行: なし。過去の T1190 は消さない (消すなら data 台帳で別に決める)。
- 学習との関係: 指示文が変わる = 学習した入力が変わる。**replay が要る**。
  - 標本: V12 のとおり (公表だけ 70、悪用あり 30、脆弱性以外 20)。
  - 合格 (M14 の線に足す条件): V12 の守りのとおり。T1190 が 15% 以下。悪用ありの 30 件で T1190 の減りが 2 件以下。重要度の一致 95% 以上。
- テスト: `tests/unit/test_rubric_candidate.py::test_flag_off_uses_db_rubric`、`…::test_v9_ttp_has_no_low_confidence_instruction`、`…::test_v9_differs_from_v8_only_in_mitre_sections`
- 確認: 旗 on の 7 日後、次が 25% 以下:
  ```sql
  SET statement_timeout='20s';
  WITH a AS (SELECT DISTINCT article_id FROM articles WHERE created_at::timestamptz > now()-interval '7 days' AND category='vulnerability' LIMIT 5000)
  SELECT count(*) n, count(*) FILTER (WHERE EXISTS(SELECT 1 FROM article_entities e WHERE e.article_id=a.article_id AND e.entity_type='ttp' AND upper(e.value) LIKE 'T1190%')) t1190
  FROM a JOIN (SELECT DISTINCT ON (article_id) article_id, exploitation FROM article_severity_axes ORDER BY article_id, created_at DESC) x USING(article_id)
  WHERE x.exploitation='disclosed_only';
  ```
- 戻し方: 旗を 0。
- 完了の条件: replay 合格 → on → 上の値 → 既定に焼き込み (DB の版として保存)。 実験カード: verification.md V12。
- 利用者の判断: 「脆弱性が許す行動」を別の意味として残すか。推奨 = 残さない (観測だけ)。残すなら欄を分ける設計が要り、出力の形が変わる。
- コミット: `feat(prompts): add candidate summarizer rubric for observed-only techniques`

## IS-02 上限で切れた翻訳を完訳として保存する
- 重大度・規模: HIGH・S　依存: なし　型: I4、I9
- 現状: `src/cti/body_translator.py` `_generate_translation` (:350 付近) は応答の文字列だけを返す。`broken_translation_reason` (:284) は JSON の形と原文の写しだけを見る。14 日で `article_translate` の上限到達が 26 回 (6144 が 20 回) (2026-12-27)。画面は欠けた訳を全訳として出す。
- 原因: 到達の信号 (`watch_truncation`) を総括でしか使っていない。
- 変更:
  1. `_generate_translation` で `with watch_truncation() as probe` を掛ける。`probe.truncated` なら `TranslationCappedError(TranslationBrokenError)` を投げる。
  2. `_translate_chunk`: この例外を捕まえたら、そのチャンクを `split_for_translation(chunk, max_chars=len(chunk)//2)` で分け、順に訳して `\n\n` でつなぐ。分割は 1 回まで。分けても切れたら例外を上へ (今の失敗の扱い = 部分訳を保存しない)。
  3. `src/cti/mitre_sync.py:620` と `pipeline/title_translation.py:199` も同じ見張り。到達したら原文のまま (今の失敗の扱い)。
  4. 外部クライアントは信号が無い (`observed=False`)。翻訳は local_only なので対象外。
- データの移行: 過去分は特定できない (llm_usage に記事 id が無い)。何もしない。画面の再翻訳の操作で直せる。
- 学習との関係: プロンプトは同じ。チャンクが短くなるだけ。replay 不要。
- テスト: `tests/unit/test_body_translator.py::test_capped_chunk_is_split_and_retranslated`、`…::test_twice_capped_chunk_is_not_saved`
- 確認: デプロイ後、ログ `translation_chunk_capped_split` が出る件数と `hit_token_cap` の件数が合う。
- 戻し方: revert。
- 完了の条件: 切れた出力が `body_ja` に入る経路が無い。 実験カード: verification.md V17。
- 利用者の判断: なし
- コミット: `fix(translation): never store a capped translation as complete`

## IS-03 台帳の証拠評価が本文の先頭しか読まない
- 重大度・規模: HIGH・M　依存: replay　型: I4
- 依存の追加: AN-21 (割当の関門) が有効になった後の更新を標本にする。有効にならなかったときは、関門が落とすはずの割当を含む更新を除いて標本にする。
- 現状: `src/synthesis/grounded/passes.py:434` `truncate_body` は先頭 4000 字 (過去ソースは `pipeline.py:48` の 1500)。呼び手 `pipeline.py:114-116`、`stateful.py:443-445`。本文の 34% が 4000 を超え、151 件は CVE が、40 件は更新・訂正の行が後ろにだけある (30 日、2026-12-27)。引用の照合は全文で行うので、読ませていない所の証拠は出てこないだけで気付けない。
- 原因: prompt の長さを字数で抑えた (b7deec8d)。
- 変更:
  1. 新 `src/tools/excerpt.py`:
     `select_excerpt(text: str, *, cap: int, keywords: Sequence[str] = ()) -> str`。
     - `len(text) <= cap` ならそのまま。
     - 段落 (空行、無ければ改行) に分ける。必ず入れる: 先頭の段落 (cap の 40% まで)、末尾の段落 1 つ、更新・訂正の印 (`Update|Updated|Correction|追記|訂正|更新`) で始まる段落。
     - 次に点を付けて順に足す: CVE・数字を含む +2、keywords (状況の題の固有名・識別子) を含む +3、否定の語 (`not|no evidence|denied|否定|確認されていない`) +2。
     - 元の順に並べ、抜いた所に `(中略)` を入れる。合計は cap 以下。段落の途中で切らない (1 段落が cap を超える場合だけ文の境界で `trim_to_boundary`)。
  2. `truncate_body` の呼び手 2 か所を、旗 `LEDGER_EXCERPT_MODE` (`head`|`select`、既定 head) で切り替える。`select` のとき keywords は状況の claim と題から作る (`claim_grounding` の固有名抽出を再利用。無ければ空)。
  3. cap は変えない (4000 / 1500)。prompt の長さは同じ。
  4. registry に旗。
- データの移行: なし
- 学習との関係: 文面の形は同じ。中身の選び方が変わり `(中略)` が入る。**replay が要る** (ACH の教師は先頭切り)。
  - 標本: 本文が 4000 を超えるソースを含む更新 60 件。
  - 合格 (M14 の線に足す条件): 後ろにある事実が証拠に採られる件が増える。引用の照合の失敗率が悪化しない。leading の不当な反転が無い (人が読む)。
- テスト: `tests/unit/test_excerpt.py::test_short_text_unchanged`、`…::test_keeps_update_paragraph_at_end`、`…::test_keeps_paragraph_with_cve_after_cap`、`…::test_never_exceeds_cap`、`…::test_order_preserved_with_omission_mark`
- 確認: 旗 on の 14 日後、ログ `ledger_excerpt` (元の長さ、採った段落数) があり、引用の破棄率が前の 14 日以下。
- 戻し方: 旗を head。
- 完了の条件: replay 合格して on。 実験カード: verification.md V10。
- 利用者の判断: cap を上げる案 (8000) もある。推奨 = 選び方を変える (prompt が伸びない)。8000 の場合は S の 1 回の時間がほぼ倍。
- コミット: `feat(tools): add structure-aware excerpt selection` → `feat(ledger): use it behind LEDGER_EXCERPT_MODE`

## IS-04 triage・判断分類・PIR 判定の先頭切り
- 重大度・規模: MEDIUM・S　依存: IS-03　型: I4
- 現状: triage 1500 (`article_triage.py:148`)、PIR 判定 2000 (`llm_judge.py:125`)、判断分類 8000 (`judgment_classifier.py:360`)、要約 40000 (`briefing.py:232`)。切れる割合は台帳の表。
- 原因: 同上。
- 変更: 旗 `EXCERPT_MODE_STEPS` (csv、既定 空。値 `triage,pir_judge,judgment,summary`) に入っている step だけ `select_excerpt` を使う。keywords: PIR 判定は SIR の題と判定基準の語。他は空。要約の 40000 は切るときに末尾へ `\n(本文はここで切れています)` を足す (severity_axes と同じ文。学習した入力が変わるので、`EXCERPT_MODE_STEPS` に `summary` がある場合だけ足す。同じ再生に入れる)。
- データの移行: なし
- 学習との関係: **replay が要る**。triage は教師の 65% が 1500 で切れている形。step ごとに別々に判定する。
  - 合格 (M14 の線に足す条件): triage は high→low の反転が 0、他は欄の値の改善が読める。
- テスト: `tests/unit/test_excerpt.py::test_flag_off_matches_current_triage_prompt` (バイト一致)、`…::test_flag_on_uses_selector`
- 確認: replay の結果ファイル。
- 戻し方: 旗を空。
- 完了の条件: step ごとに採否が記録される。 実験カード: verification.md V14。
- 利用者の判断: なし
- コミット: `feat(llm): optional structure-aware excerpts for judgement steps`

## IS-05 要約と題を字数で切って次の step へ渡す
- 重大度・規模: MEDIUM・S　依存: replay　型: I4、I5
- 現状: `event_kind.py:149` (400)、`pair_judge.py:60` (420)、`deep_dive_selector.py:134` (600)、`llm_digest.py:62` (600)、`assign_probe.py:77` (600)、`spotlight/*.j2:46-47` (300。**Spotlight の切り方は IN-08 (b) が持ち、本項目は触らない**)、`prompts/synthesis/{detect_new,detect_ml_select,nominate,detect_cluster_claim,status_synthesis}*.j2` (題 80/90、媒体 18/20)。14 日の要約の 72% が 400 字超、題の 10% が 90 字超。
- 原因: 同上。
- 変更:
  1. 要約: 各呼び手の `s[:N]` を `trim_to_boundary(s, N)[0]` (`src/tools/text_budget.py:25`) に。上限の値は変えない。旗 `SUMMARY_TRIM_BOUNDARY` (csv の step、既定 空)。
  2. 題: template の `|truncate(80|90)` を `|truncate(200)` に (題が 200 を超えることはほぼ無い)。`detect_cluster_claim.j2` は旗で分岐できるよう、描画の引数 `title_limit` を足し、既定 90。
  3. assign の問いはしきい値つきの logprob。変えるなら `SEED_PROBE_QUESTION_SHA` と測り直しが要る。**今回は変えない**。
- データの移行: なし
- 学習との関係: **replay が要る** (event_kind の教師は 400 で切れた形。detect_claim の教師も題を切った形)。event_kind は pair_model・relation の特徴なので、種別の一致率が V15 の線 (A 対 A2 の一致 − 1 ポイント以上) を満たすときだけ採る (下がるなら ML の学び直しが要る)。
- テスト: `tests/unit/test_text_budget.py::test_trim_ends_at_sentence`、`tests/unit/test_detect_prompt_titles.py::test_title_not_cut_at_90_when_enabled`
- 確認: replay。
- 戻し方: 旗を空。
- 完了の条件: step ごとに採否。 実験カード: verification.md V15。
- 利用者の判断: なし
- コミット: `fix(prompts): cut summaries at sentence boundaries and stop cutting titles`

## IS-06 途中で切れた構造化出力を黙って使う
- 重大度・規模: MEDIUM・S　依存: M8　型: I9
- 現状: `llm_client.py:391-400` (claude_code_client.py:146、openai_compat_client.py:162 も) が切れた JSON を閉じて検証を通す。到達を見るのは総括の 2 か所と、M8 の `summarize_article` だけ (設計)。
- 原因: 救済が全 step 共通で、呼び手が選べない。
- 変更 (M8 の拡張):
  1. `src/tools/model_tiers.py` `StepSpec` に `salvage: bool = False`。True にする step: article_summary (summarize_article が到達を見る)、synthesis_narrative、synthesis_analysis、pir_spotlight、event_news (後段の関門が欠けを見る)。
  2. `ProvenanceClient.generate_structured` (M8) で `watch_truncation` を掛ける。`probe.salvaged` で `spec.salvage` が False なら `LLMStructuredOutputError("truncated")` を投げる。True なら通して `_log.warning("llm_salvaged_used", step=…)`。
  3. 内側の probe (呼び手が掛けたもの) にも印が届くよう、ProvenanceClient は新しい probe を作らず、`llm_truncation` に `current_probe()` を足して、あればそれを読む。
  4. 外部クライアント 2 つにも `note_salvaged()` を足す。
- データの移行: なし
- 学習との関係: 入出力は変わらない。失敗になった呼び出しは各 step の今の失敗の扱いへ行く (triage は medium、pair は None)。
- テスト: `tests/unit/test_provenance.py::test_salvaged_output_rejected_for_strict_step`、`…::test_salvaged_output_kept_for_allowed_step`
- 確認: 7 日後、`llm_salvaged_used` と失敗の件数を数え、strict の step で失敗が 1% 未満。
- 戻し方: 全 step を True。
- 完了の条件: 救済した出力がログ無しに使われない。 実験カード: verification.md V18。
- 利用者の判断: なし
- コミット: `feat(llm): make truncated-JSON salvage an explicit per-step choice`

## IS-07 見出し翻訳の入力が教師と違う
- 重大度・規模: MEDIUM・S　依存: replay　型: I8
- 現状: `dataset_n21b_sft_v2` の見出し翻訳 200 行は system「あなたは CTI (サイバー脅威インテリジェンス) アナリスト向けの翻訳者です。指示に従い自然な日本語の見出し 1 行のみを出力してください。」を持つ。本番 `title_translation.py:199` は system を送らない。印 `[task: translate]` の位置も system と user で違う。
- 原因: 組み立て script が足した (確認: `data/mlx/n21b_teacher/assemble_n21b.py` :228 が `TITLE_SYS` を system に入れる。出力を作った `run_new_tasks.py` :118 は user 文だけを送る)。一致を見る仕組みが無い (LM-10)。
- 変更:
  1. `title_translation.py` に `TITLE_SYSTEM_PROMPT` (上の文) を足し、旗 `TITLE_SYSTEM=1` のとき `generate(prompt, system=TITLE_SYSTEM_PROMPT, …)`。既定 0。対象は via_n の経路だけ (S の作り直しは変えない)。
  2. LM-10 の parity script に system 文の一致を足す。
- データの移行: なし
- 学習との関係: 学習した形に合わせる変更。**replay が要る** (100 見出し)。教師の形に合わせるだけの変更なので、M14 の「合わせるだけの変更」の線を使う (形式の失敗と原文の写しが増えず、読んで悪化が無い)。
- テスト: `tests/unit/test_title_translation.py::test_via_n_sends_trained_system_when_enabled`
- 確認: replay。
- 戻し方: 旗を 0。
- 完了の条件: on にして焼き込み。 実験カード: verification.md V16。
- 利用者の判断: なし
- コミット: `fix(translation): send the trained system prompt for title translation`

## IS-08 呼び手の無い「IOC を補わせる」prompt
- 重大度・規模: LOW・S　依存: なし　型: I1
- 現状: `src/cti/ioc_extractor.py:695-760` `extract_iocs_with_context` は正規表現が 0 件のときに「崩れた CVE・ハッシュ」や通称を出させる。呼び手は無い。`config_loader.py:367` に同名の欄。
- 原因: 使われなくなった経路の残り。
- 変更: 関数と、それだけが使う補助関数を削除。`config_loader.py:367` の欄と、yaml の同名の行 (`grep -rn extract_iocs_with_context config src tests`) を削除。pydantic が未知の欄を拒まないことを確認。LM-07 と同じ束 (3-1) で行う。
- データの移行: なし
- テスト: `uv run pytest tests/unit` が通る。
- 確認: grep が 0 件。
- 戻し方: revert。
- 完了の条件: 削除。 実験カード: verification.md V18。
- 利用者の判断: なし
- コミット: `refactor(cti): remove the unused LLM IOC completion`

## IS-09 弱い根拠でも intent を書かせている

> 12-27 の試しの結果（[pilot_result.md](pilot_result.md) の「設計への反映」）を、この節に反映してある。

- 重大度・規模: MEDIUM・S　依存: IS-12 (見張り)　型: I1、I6
- 現状: judgment_rubric v3 の intent の節が「弱い証拠を unknown に倒さない」。14 日で値のある 1,818 件のうち low が 780 件 (43%)、high は 126 件。geopolitical は 1,177 件中 549 件に付く。画面と件数の集計は low も同じに数える。
- 原因: 意図して入れた指示 (過剰確信だけを禁じ、弱い根拠を unknown にしない)。判断分類の rubric と軸分類の prompt の両方にある。理由の記録はこのリポジトリに無い (この指示は公開版の最初の commit から在る)。
- 変更: **現状維持**。指示の文も、画面と集計での `low` の扱いも変えない。旗もコードも作らない。
  1. `low` の割合を見張る。IS-12 の見張りに `intent_low` を足す (束 4-7)。
  2. 次の教師の条件に「根拠が無ければ unknown」を入れる ([inducement.md](inducement.md) の「次の教師に必ず入れること」の 14)。
- 採らない (12-27):
  - 指示の文を「具体的な事実が無ければ unknown」に替える案。試しの 12 件で、unknown は 6 → 7 件しか増えず、high の 1 件が medium に下がり、線 (high が 1 件も動かない) を満たさなかった。旗 `JUDGMENT_RUBRIC_CANDIDATE` は作らない。
  - `low` を表示や集計から外す案。読み手の列挙と画面の設計が別に要る。
- データの移行: なし
- 学習との関係: 変えない。次の教師で直す。
- テスト: IS-12 の `test_finding_per_field_at_threshold` に `intent_low` を含める。
- 確認: `content.default_value_share:intent_low` の所見が、しきい値を超えたときだけ出る。
- 戻し方: なし (変更が無い)。
- 完了の条件: 見張りが動き、次の教師の一覧に載っている。
- 利用者の判断: 04 の #46 (根拠があるときだけ書かせる) は、次の教師で行う。
- コミット: IS-12 に含める。

## IS-10 台帳の更新で欄を必ず埋めさせる

> 12-27 の試しの結果（[pilot_result.md](pilot_result.md) の「設計への反映」）を、この節に反映してある。

- 重大度・規模: LOW・S　依存: AN-21 (標本)　型: I1、I6
- 依存の追加: AN-21 (割当の関門) が有効になった後の更新を標本にする。有効にならなかったときは、関門が落とすはずの割当を含む更新を除いて標本にする。
- 現状: ground_incremental の「key_assumptions / missing_evidence / indicators を各 1-3 件」と「implication: 日本の防衛・運用への意味」。欄が空でも正しい道が無い (implication は空可)。indicators は予測の元になる。教師 (S の ach 155 行、全件) は 3 欄を必ず 2〜3 件で埋め (0 件・1 件の行は無い)、implication も 155/155 で非空。implication が日本に触れる 102 行のうち 78 行は新着の証拠に日本の語が無い (43 行は前回の判定にも無い)。**教師がこの行動を教えている: はい**。
- 原因: 分析の形をそろえる指示。
- 変更: **生成は変えない**。指示の文も出力の形もそのままで、生成の後に決定論で落とす。
  1. 旗 `LEDGER_IMPLICATION_GATE` (`0`|`1`、既定 0)。
  2. `src/synthesis/grounded/incremental.py` の `incremental_ground_and_score` で、`ClaimAnalysis` を組み立てるときに見る。1 で、その回にモデルへ渡した新着ソースと前回の抜粋のどちらにも日本の語 (verification.md 3.3 の `J`) が無ければ、`implication` を空文字にする。保存されないので、画面・総括・Spotlight・STIX にも出ない。前回の含意で埋め戻さない。
  3. 落とした回数をログ `ledger_implication_dropped` に出す (情勢の id と文字数だけ。本文は出さない)。
  4. key_assumptions・missing_evidence・indicators は今のまま変えない。空の行は次の教師で教える。
- 採らない (12-27 の試し):
  - 含意の指示文を消し、形からも `implication` を外す案。9 件中 3 件で出力の上限に達して壊れた。
  - 指示の文で空を許す案 (0〜3 件、「無ければ空」)。書くべき 5 件のうち 3 件まで空にした。旗 `LEDGER_RUBRIC_CANDIDATE` と `ground_incremental_rubric_empty_ok.yaml` は作らない。
- データの移行: なし。過去の改訂は直さない。
- 学習との関係: 変えない (入力も出力の形も同じ)。含意が空の例は次の教師に入れる。
- テスト (`tests/unit/test_ground_incremental_prompt.py`): `test_implication_dropped_without_japan_evidence`、`test_implication_kept_with_japan_evidence`、`test_implication_gate_does_not_change_prompt_or_schema`、`test_implication_gate_off_is_unchanged`
- 確認: 保存済みの出力に当てて、落ちる行を読む (V11)。on の後、含意が空の判定で、画面と総括の描画が壊れない。総括の描画は判定ごとに含意の節 (`implication_clause`) を必ず書かせるので、空のときに新しい日本への影響を作っていないかも 10 件読む。作っていれば on にしない。
- 戻し方: 旗を 0。落とした値は戻らない (次の更新から書かれる)。
- 完了の条件: V11 の判定と採否の記録。 実験カード: verification.md V11。
- 利用者の判断: 04 の #47 のとおり (根拠があるときだけ日本の含意を書く)。on の前に承認を取る。
- コミット: `feat(synthesis): drop ledger implications without japan evidence`

## IS-11 被害業種の「未知の値」の信号が死んでいる
- 重大度・規模: LOW・S (作業は jobs JB-13 に含む)　依存: jobs JB-13　型: I1、I8
- 現状: prompt が業種を 21 語に限る。14 日の 1,404 件で `victim_sector_raw` は 21 語だけ、`victim_sector_canonical='uncategorized'` は 0 件 (2026-12-27)。`src/taxonomy/proposal_generator.py` はこの値だけを読むので、提案は出ない。
- 原因: 抽出の指示を閉じた一覧にした。未知の語を出す道が無い。
- 変更: jobs JB-13 (週次の分類見直しの退役) で行う。本書の追加の変更は無い。「その他」を未知として拾う案は採らない (「その他」は正しい答えでもある)。
- データの移行: なし
- 学習との関係: なし (prompt と出力は変えない)。
- テスト: JB-13 のテスト。本書の追加なし。
- 確認: JB-13 の確認 (grep が 0 件、テストが通る)。
- 戻し方: JB-13 のコミットを revert。
- 完了の条件: `uncategorized` を読むコードとジョブが残っていない (JB-13 の grep が 0 件、ジョブ一覧に `weekly-taxonomy-review` が出ない)。 実験カード: verification.md V18。
- 利用者の判断: なし (JB-13 の中)。
- コミット: JB-13 の `refactor: retire weekly taxonomy review` に含む。単独のコミットは無い。

## IS-12 既定値への寄せ (測るだけ)
- 重大度・規模: LOW・S　依存: jobs M3　型: I1
- 現状: prompt は「難しければ breaking」「迷ったら factual_report」と指示する。14 日の記事 (article_id ごとに最新の 1 行) で、article_type は 3,702 件中 breaking 1,987 件 (54%)、editorial_stance は 2,816 件中 factual_report 2,432 件 (86%) (2026-12-27。上の表の 46% は行単位の値)。triage の失敗は medium、event_kind の失敗は `other` になる。5 巡目: 本番の breaking 60 件を題だけで読み (article_id の md5 順)、明らかに別の型は 6 件 (10%、95% 区間 5〜20%)。論評・分析が中心。
- 原因: 値を必ず入れるための既定の指示と、失敗時に処理を止めないための既定値。
- 変更: 生成は直さない。測るだけを足す。
  1. 新 `src/ops/default_value_share.py`: `check_default_value_share(repo, now) -> list[Finding] | None`。jobs M3 の型を使う。`MONITORS` に `default_value_share` として登録する。finding key は `content.default_value_share:<field>` (`article_type`、`editorial_stance`、`triage_fallback`、`intent_low`)。
  2. 値は 14 日の窓で次の SELECT で取る (先頭に `SET statement_timeout='20s';`。repo の既存の接続で実行)。
     ```sql
     WITH r AS (
       SELECT DISTINCT ON (article_id) article_type, editorial_stance, socio_political_intent, intent_confidence FROM articles
       WHERE created_at::timestamptz > now() - interval '14 days'
       ORDER BY article_id, created_at DESC)
     SELECT count(*) FILTER (WHERE coalesce(article_type,'') <> ''),
            count(*) FILTER (WHERE article_type = 'breaking'),
            count(*) FILTER (WHERE coalesce(editorial_stance,'') <> ''),
            count(*) FILTER (WHERE editorial_stance = 'factual_report'),
            count(*) FILTER (WHERE coalesce(socio_political_intent,'') NOT IN ('','unknown')),
            count(*) FILTER (WHERE coalesce(socio_political_intent,'') NOT IN ('','unknown') AND intent_confidence = 'low')
     FROM r;
     SELECT coalesce(sum(triage_error_count),0), coalesce(sum(total_fetched),0) FROM runs
     WHERE started_at::timestamptz > now() - interval '14 days';
     ```
     triage の割合は「失敗の件数 ÷ 取得件数」で、下限の目安。
  3. 所見の detail に割合と分母を入れる。しきい値を超えたときだけ severity `info` で出す。しきい値: breaking 70% 以上、factual_report 95% 以上、triage_fallback 2% 以上、intent_low 60% 以上 (12-27 は 43%。IS-09) (定数にする)。分母が 100 未満なら `None` (判定しない)。
  4. event_kind の失敗は DB に残らない (ログ `event_kind_classify_failed` だけ)。今回は測らない。
- 直す項目にする条件: 所見が 2 週続けて出たら、その欄の値が既定値の記事を 50 件読む。20% 以上が別の値であるべきなら、直しの項目を起こす (IS-09 と同じ「分からない」を許す形、replay を通す)。
- データの移行: なし
- 学習との関係: なし。
- テスト: `tests/unit/test_default_value_share.py::test_no_finding_below_threshold`、`…::test_finding_per_field_at_threshold`、`…::test_none_when_sample_too_small`
- 確認: M3 の monitor 実行後、`health_findings` に異常が無いか、`content.default_value_share:` の行が割合つきである。
- 戻し方: revert。
- 完了の条件: monitor が `MONITORS` にあり、テストが通る。 実験カード: verification.md V18。
- 利用者の判断: なし
- コミット: `feat(ops): monitor the share of default values in classification fields`

## IS-13 教師の固定部が本番の今の prompt と違う step がある
- 重大度・規模: MEDIUM・M　依存: LM-10　型: I8
- 現状 (教師の全行を機械照合、2026-12-27。印と system の位置は全 step で一致):

  | step (枠) | 違い | 行数 |
  |---|---|---|
  | judgment (S) | article_type の定義と event_date の行が DB 版 3 と違う (教師の作成 script が独自の文を持った。LM-10) | 352/352 |
  | ioc_verify (S) | 教師は rubric v2 の 1 行を持つ。本番は版 1 で、v2 を読む呼び手が無い | 182/182 |
  | ach (S) | 教師は本番に無い下書きの文 2 種を持ち、本番の版 7 の指示 5 行が無い。初回の ACH と常設の問いの行は 0 | 151〜155/155 |
  | deep_dive_select (N) | 点の基準の 2 行が古い `deep_dive_rubric.j2` の文。本番は DB 版 5 | 336/336 |
  | event_news (N) | 識別子の注意が v8 の長い箇条。本番の v9_slim は短い | 707/820 |
  | synthesis の総括 (N) | 旧 3 欄の形。本番は pattern_note / entity_note / japan_note の分割で、新しい形の行は 0 | 旧 44/108、新 0 |
  | translate (N) | 識別子の差し込みの指示行を持つ。本番は `TRANSLATE_IDENTIFIER_SLOTS=0` で送らない | 181/1161 |
  | spotlight (N) | 本番の「台帳と矛盾させない」の行が無い | 265/265 |

- 原因: 教師を本番の組み立て関数ではなく写した文面で作り、本番の文を後で変えても教師を見直す仕組みが無い。
- 変更: 今のモデルは変えない (再学習は当面しない)。LM-10 の parity 検査に、上の各 step の「本番の固定行が教師に在るか」を step ごとに 1 件ずつ登録し、次の組み立ての関門に入れる。ioc_llm_verifier の版は、次の教師の前に v1 と v2 のどちらを本番にするか決める。
- データの移行: なし
- 学習との関係: 次の教師で直す (下の一覧)。
- テスト: LM-10 の parity テストに step ごとの fixture を足す。
- 確認: 次の組み立てで差が 0 行。
- 戻し方: なし (検査の追加だけ)。
- 完了の条件: 上の 8 step が検査に登録されている。
- 利用者の判断: なし
- コミット: `test(prompts): assert training frames match production prompts per step`
- 出力の質への影響は測っていない (対の生成が要る)。

## 3 巡目の設計との関係
- LM-01: 出力の形の測定はそのまま。IS-01 で mitre の欄が短くなるので、先に IS-01 の replay で長さも見る。
- LM-02 / M8: 変更なし。IS-06 が M8 に「救済は step ごとの明示」を足す。
- LM-07: 削除の列に IS-08 を足す。
- LM-10: parity の確認に system 文の一致と、印の位置 (system / user) を足す。

## 次の教師に必ず入れること
一覧は [inducement.md](inducement.md) の「次の教師に必ず入れること」に統合した (本書の分は 13〜19)。

## 作業の順
束の割り当てと順の正は [03_procedure.md](../03_procedure.md)。
印: [D] デプロイ、[W] DB 書き込み、[C] 旗・設定 (利用者の承認)、[H] ホスト (GPU を使う replay)。
1. IS-02 [D] — 学習に触れず、欠けた訳が今も保存される。
2. IS-06 [D] — M8 の包みの後。
3. IS-08 [D] — LM-07 と同じ週。
4. 再生の仕組み (M14、`scripts/replay_generation.py`)。リポジトリの中だけ。`prod_pause.sh` (host M4) が出来る前は `pstop.py` (verification.md 3.2)
5. IS-01 [D][H][C]
6. IS-03 → IS-04 → IS-05 [D][H][C]
7. IS-07 [D][H][C]
8. IS-10 [D][C] — V11 の後。IS-09 は IS-12 の見張りに含める (生成は変えない)。
9. IS-11 は jobs の JB-13 で。IS-12 は M3 の見張り (`content.default_value_share`) だけを足す。
