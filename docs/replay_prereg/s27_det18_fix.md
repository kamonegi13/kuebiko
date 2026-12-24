# s27 教師データ det18: det17 の凍結盲検の違反を直し、新しい標本で 1 回だけ再判定する (事前登録)

登録日: 2026-12-17 (掃引・修正・再判定の結果を見る前に固定する。以後この文書の基準・標本の規則・戻し方は変えない。変えるときは日付つきの改訂を追記する)。
親 = `data/mlx/dataset_s27_rb8_det17` (train 6,570 / valid 386)。det16・det17・既存 overlay は編集しない。作業は `data/mlx/s27_teacher/det18/` と `data/mlx/dataset_s27_rb8_det18/` だけ。
本番・DB・git のコミット・デプロイ・学習の起動はしない。Opus は claude-opus-5-5 (ClaudeCodeClient / bridge)、`CLAUDECODE_USAGE_TAG=s27_det18_fix` (盲検は `s27_det18_freeze`)。

## 背景 (det17 の凍結盲検、種 1217、n=400)

独立 2 名がともに違反とした行 17 (4.25%)・割れ 25 (6.25%) → 不合格。違反の型と該当行 (det17 の 0 始まり位置): dedup_judge 8 (reason が題に無い事実を書く 7、unclear とすべき行を duplicate とした 1、逆 1)・ach 4 (attribution_basis の researcher_assessed を政府・当局の発言に付ける 2、「前回集計 + 新着加算」の整合数が台帳と合わない 2)・ioc_verify 2 (CVE の keep/drop が案 A に反する 1、reason の根拠が候補の文脈に無い 1)・pair 1 (A が B の二次報道という推測)・triage 1 (出力に rubric_version の鍵が無い)・victim_record 1 (根拠のない country=JP)。違反の行はすべて det16 から継いだ overlay 外の行。割れ 25 行は直さず別掲のまま (`results_1217.jsonl`)。

## (a) 型ごとの直し方と母集団全体への掃引

原則: **標本の 1 行だけを直さず、同じ型の行を母集団 (det17 の該当課題の全行) で探して直す**。直すのは上の型の欄だけで、他の欄・他の行は変えない。変更は overlay (`det18/<型>/overlay.jsonl`、`backup.jsonl` = 変更前の det17 の行そのもの、`line` は **det17 の 1 始まりの行番号**、`meta.det18_<型>` に理由・元の行の messages の sha256・変更した欄) で残す。決定論で足りるものは決定論、判断が要るものだけ Opus。

| 型 | 母集団 | 検出 | 直し方 |
|---|---|---|---|
| triage: 出力に `rubric_version` の鍵が無い | triage 全 1,059 行 | 決定論: 入力に `rubric_version: <値>` の出力指定があるのに出力 JSON に鍵が無い行 | その値 (入力の指定 = meta.rubric と同じ `2026-10-08.8-flat`) を `importance`・`reason` の後ろに足す。入力に指定の無い行 (meta.rubric が probe-labels 系の 80 行) は足さない。値が決められない行は除外せず報告 |
| dedup_judge: reason が題に無い事実を書く等 | dedup_judge 全 162 行 (train 154 + valid 8) | Opus 1 行 1 回 (high): 題 A・B だけを材料に、現行 reason の各主張が題に書かれているか (grounded) と、現行の verdict が題から支えられるか。**verdict は維持** | grounded=false の行の reason だけを、題の事実だけを根拠に verdict を支える 1 文へ付け直す。verdict を題から支えられないと判定された行は、reason を直さず、題だけの独立判定 2 回 (verdict 非公開) で再判定し、2 回とも現行と違う verdict の行だけを**報告する (直さない)** |
| pair: reason が推測 (二次報道・関係) を書く | pair 全 70 行 | Opus 1 行 1 回 (high): reason の各主張が記事 A・B の入力に書かれているか。**same_event は維持** | grounded=false の行の reason だけ、両記事の事実だけに限って付け直す |
| ioc_verify: reason の根拠語が文脈に無い / CVE が案 A に反する | ioc_verify 全 205 行 | 決定論 (a) CVE を drop したのに文脈に悪用・KEV・PoC・攻撃の語がある (b) reason が「悪用の記述なし」と書くのに文脈にその語がある (c) reason の KEV が文脈に無い (d) reason の英字の固有語が候補一覧全体のどこにも無い (一般語・技術語の許容表あり) (e) 説明なしの CVE 羅列 (3 件以上の CVE が文脈にあり悪用の語が無い) の keep | 検出された**行**を det17 の ioc と同じ v4 の決まり (`ioc/RUBRIC_v4.md`、案 A) で Opus 1 行 1 回付け直し、**検出された候補だけ**新しい action・reason を採る (他の候補は変えない)。採る前に新 reason が (d) を満たし、新 action が (a)(c) に当たらないことを決定論で検査する |
| ach: attribution_basis | ach (`[task: ach]`) 全 188 行 | 決定論: 証拠の excerpt に政府・当局・機関・当局者の語がある evidence を全件抽出 (語表は `ach/build.py`)。Opus 1 行 1 回 (high): 抽出した証拠だけ、雛形の attribution_basis の定義に照らして付け方が明らかに誤りか | 明らかに誤り (定義と矛盾) のときだけ値を直す (他の欄・他の証拠は変えない)。境界は変えない |
| ach: 整合数 (前回集計 + 新着加算) | ach 全 188 行 | 決定論: 前回集計と出力の集計を全仮説で比べ、(i) 前回より減る (ii) 仮説の欠け (iii) 件数が証拠より多い等の**算術として不可能**な行を検出 | 算術として不可能な行だけ直す。**証拠の polarity と集計の対応 (再報道を数えない K4 の線引き) は利用者判断待ちのため触らない**。det17 の標本の 2 行 (ach 2800・3481) は K4 の型 (supports があり leading が増えず他仮説が増える) で、直さず報告する |
| victim_record: 根拠のない country=JP | victim_record のうち det17 の geo overlay が触っていない行 (`meta.det17_geo_sector` が無い 257 行) から `overlay_rest.jsonl` の 33 行 (盲検不合格のため再利用しない) を除いた行 | 範囲が大きいため **country=JP の値を持つ行**に絞る。geo_sector の事前登録 (`s27_det17_country_sector.md`) の「明らか」の定義・引用の機械照合・独立 2 回 (割れは 3 回目) をそのまま使う | 2 回とも根拠なしの値だけを null (他の欄は変えない)。名前の語 (株式会社・日本・都道府県名等) や本文の所在地の述べは根拠あり |

割れ 25 行 (種 1217) は直さない。K4・ach_aux の ground の扱い・det17 で適用を見送った overlay も変えない。

## (b) 再判定の基準 (前回と同じ)

det18 の組み立て後、次をすべて満たすと凍結する (`dataset_s27_rb8_det18/FROZEN.md`)。
1. 関門 13 項目すべて passed (`gate_s27.py`、`S27_GATE_IOC_OUTPUT_ONLY=1` = det17 補遺 1 と同じ設定、tokenizers あり・max_seq 13,200)。
2. `check_eval_disjoint.py` の報告が det16・det17 と同一で、origin が `new` の重なりが 0 (det17 補遺 2 の読み)。
3. `audit_s27_det.py` の flags が det17 と比べ新しい違反の型・件数が増えていない。
4. **新しい無作為標本の盲検**: 対象 = det18 の全 20 課題、課題ごとに 20 行 (20 未満の課題は全行)、種 `1218` (`random.Random(1218)`、課題名順)。判定者 = Opus 独立 2 名 (別呼び出し、互いの結果を見せない)、1 行 1 呼び出し・effort high、渡すもの・判定の指示・違反の定義は種 1217 の `blind_freeze.py` / `task_defs.py` と**同一** (変更しない)。2 名とも違反 = 違反、片方だけ = 割れ (別掲、10% 以下を目安)。**合格 = 課題ごとの違反 0 行 かつ 全体の違反率 2% 以下**。
   - 標本の規則: 種 1217 の標本 (`det17/freeze/sample_1217.json` の 400 行) および det17 の過去の盲検標本 (`det17/*/blind*`・`judgments*`・`k6_miss/results.json` に出る行) と重ならない行から抽出する (det18 で変更した行は除かず、母集団に入れる = 凍結する全体の推定)。足りない課題 (pir_focus の全行が過去の標本・overlay 済みなど) は重なる行を許し、重なりの数を結果に開示する。

## (c) 未達のときの手順

再判定が未達 (課題ごと 0 行・全体 2% 以下のどちらか、または関門・重なり・audit のどれか) なら、**直さず、未達の課題と型・該当行を報告して止まる**。再判定は 1 回まで (種 1218 の 1 回)。FROZEN.md は作らない。種を変えての引き直しはしない。

## (d) 費用

Opus の費用の上限は **$200** (bridge の使用量ログのタグ `s27_det18_fix` と `s27_det18_freeze` の合計)。質のための追加は報告のうえ可。見積り: 直しの掃引 約 600 回 ($70 前後)・盲検 800 回 ($85 前後)。上限に近づいたら止めて報告する。

## (e) 戻し方

det18 は新しいディレクトリ。det16・det17・各 overlay・backup は無変更。やめるなら `data/mlx/dataset_s27_rb8_det18` を削除し det17 (または det16) を使う。型ごとの修正だけ戻すなら該当 `det18/<型>/backup.jsonl` を同じ手順 (行番号は det17 基準) で当てる。凍結後に直す場合は学習後の評価の結果に基づく (FROZEN.md に記す)。

## 補遺 1 (2026-12-17、盲検の前に追記)

**triage の rubric_version は適用しない**。決定論の掃引は、入力が `rubric_version` を指定する triage 979 行**すべて** (残り 80 行は probe 由来で指定なし) で出力にこの鍵が無いと確認した (「他行から補う」値は無い。入力の指定値 = meta.rubric は一意)。979 行に足して組み立てると、関門 13 項目の `2_output_schema` が `extra_key:rubric_version` で 979 件 FAIL (本番の TriageDecision は `extra="ignore"` で鍵を読まず、関門の出力スキーマは importance・reason のみ)、`8_length_vs_baseline` の triage 出力 p50 も +20% で FAIL する。関門の定義を変えない・入力 (本番の prompt) を変えない方針のため、triage は**変更しない** (overlay は `det18/triage/not_applied/` に残すだけで適用しない)。盲検の指摘 (出力に鍵が無い) は、本番の prompt が要求する鍵を本番のスキーマが読まない矛盾に由来し、直すには本番の prompt か関門のスキーマの変更 (利用者判断) が要る。再判定では triage の同型の指摘が残りうる。

## 結果 (2026-12-17、種 1218、1 回だけ・凍結しない)

- 掃引と修正 (overlay は `det18/<型>/`、det17 基準の行番号): dedup_judge 162 行を掃引し reason 62 行を付け直し (verdict 維持。verdict を題から支えられない行は 1 行 = train 4608、独立 2 回とも現行 different と逆の duplicate → **報告のみ・未修正**)・pair 70 行を掃引し 12 行・ioc_verify 205 行を掃引し検出 27 行から 26 行・51 候補 (action の反転 9)・ach の attribution_basis は 97 行・179 証拠を確認し 41 行・49 証拠を直し (整合数の算術検査は 188 行で不可能な行 0 = 直すものなし、K4 は触らず)・victim_record は country=JP を持つ 70 行・118 値を確認し 15 行・17 値を null に。triage は補遺 1 のとおり**適用せず**。確定済み v4 の ioc 行は案 A に明らかに反する CVE の drop だけ直した。
- 組み立て: `dataset_s27_rb8_det18` (train 6,570 / valid 386、置換 dedup 62・pair 12・ioc 26・ach 41・victim_record 15 = 156 行、行の追加・削除なし)。関門 13 項目すべて passed (`S27_GATE_IOC_OUTPUT_ONLY=1`、tokenizers<1)。check_eval_disjoint は det17 と同一 (new 0)。audit の flags は空 (情報の件数は ioc の v4 確定行 22→19 一致・dedup の 1116 の付け直し 2→1 一致・関門 18 の `*_confirmed の抜粋に留保語` 7→23 に増加。後者は ach の govt_confirmed への付け直しで増えた)。
- 盲検 (n=400・独立 2 名 800 回、victim_record だけ過去の判定と重なる 20 行): 両名とも違反 **26 行 (6.5%)**、割れ 16 行 (4.0%) → **不合格** (全体 2% 以下も課題ごと 0 行も未達: ach 9・ach_aux 2・dedup_judge 5・geo_judge 1・ioc_verify 4・judgment 1・pir_focus 1・victim_record 3)。FROZEN.md は作らない。基準 (c) により**直さず止まる**。
- 費用: 掃引・修正 約 $56 (639 回)・盲検 約 $85 (800 回) = 累計 約 $141 (上限 $200 内)。
