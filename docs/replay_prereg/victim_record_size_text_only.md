# 被害組織の記録の size を「記事に書かれた規模の根拠」だけにする (第 5.1 版、事前登録)

2026-12-13。Opus を呼ぶ前に書く。結果は末尾の「結果」に追記する。

## 1. 動機と決定 (利用者承認)

第 5 版の `size` は定義が「書かれていない = unknown」と曖昧で、Opus が記事に根拠がないのに世界知識で large 等を付けている
(det15 の victim_record の主題の行 146 行中約 75 行が本文に規模の手掛かりなし)。
**size は「記事に書かれた規模の根拠」だけを読み取る項目**にする。組織の実際の規模は別途 RAG/台帳で引く (後続の別作業、この作業の対象外)。
`country`・`sector` にも同じ「分からなければ null」の曖昧さがあるが今回は触らない (量の見積りだけ報告する)。

## 2. 変更

- 指示の size の 1 行だけを書き換える (第 5.1 版)。他の行は逐語のまま。`data/eval/per_org_gold_1212/instruction_v51.txt` と
  `src/cti/victim_record_instruction.txt` はバイト一致。sha256 = `c301095ec95f65135f5f13f094bf83136f6bd169580cc0c03c03a8cb8b70c097`
  (`src/cti/victim_record.py` の `INSTRUCTION_SHA256`)。
- 新しい size の 1 行: 記事に規模の根拠が書かれているときだけ large (大企業・大規模組織・中央省庁と書かれている/従業員数・売上・上場・「大手」「大規模」等) /
  medium (中堅・地方自治体) / small (小規模・個人事業)。書かれていなければ unknown (一般に知られている組織でも、記事に根拠が無ければ unknown)。
  組織の種別が記事の名前から明らかな中央省庁・地方自治体は、種別の記述があるものとして扱う。

## 3. 対象

size が unknown でない victim 行を持つ記事 (行の size は第 5 版の記録の値):
- (a) det15 (`data/mlx/dataset_s27_rb8_det15`) の victim_record の全行 374 のうち 162 記事・257 行
- (b) C1 再測定用に `results_REP_v5` の集約記録 (`aggregate_v5.py`、status=ok) の REP 180 件のうち 47 記事・64 行
- (c) 教師 T・T2 (victim_record_v5.jsonl・victim_record_v5_t2.jsonl) のうち det15 に入っていない記事 58 記事・103 行
  (教師 v5.1 を T・T2 の全行で作るため。det16 には使わない)

合計 267 記事 424 行。対象の一覧は `data/eval/per_org_gold_1212/targets_size51.json` (sha256 先頭 `ac6fae30b6ca6653`)。

## 4. 判定の道具と規則 (固定)

- 道具: `data/eval/per_org_gold_1212/label_size51.py` (sha256 `4eda21a467813e0328690933af13063611af6b8d93dfebfaa478a155ee4c565b`)。
  判定の指示 (RUBRIC) の sha256 `26d9dea8dd25c086fcacb3a597030a647742c52448cb020a8831d47a2263b465`。
- 判定者: Opus 5.5 (claude-opus-5-5、effort high)。1 記事につき 1 回の呼び出しで、その記事の対象の行の組織名の一覧をまとめて問う。
  入力は見出し・本文 (12,000 字まで)・組織名の一覧。**元の size・記録の他の欄は見せない**。
- 各組織について large/medium/small/unknown と根拠の引用 (記事から逐語)。引用が見出し・本文に逐語で無い非 unknown の回答は、その回に限り unknown とみなす (決定論)。
- 2 回独立 (pass1・pass2)。行ごとに 2 回が一致すればその値。割れた行を持つ記事だけ 3 回目 (pass3) を行い、3 回の多数決、3 つ割れたら unknown。
  欠け (行が返らない) は割れとして扱う。
- Opus の呼び出し (キャッシュ外) は合計 700 回で止める。`adjudication_cache` 経由・pid 排他・外側の再実行ループなし。先に 1 件試す。GPU・psql・docker は使わない。
- 事前の見込み (線ではない): 2 回の一致率は行単位で 8 割以上。size が unknown に落ちる行は det15 の主題の行で約 5 割 (本文に手掛かりなしが約 75/146)。

## 5. 教師 v5.1 と det16

- `data/mlx/teacher/victim_record_v51.jsonl`: T・T2 の教師の全行 (487) の prompt を第 5.1 版の指示に差し替え (src の `build_victim_record_prompt` で入力をバイト一致で再構築)、
  completion は size だけを上で決まった値に更新 (他の欄・キー順は不変)。判定の対象外 (もともと全行 unknown) の行は size 不変。
- `det16` = det15 の victim_record の全行 (train/valid の所属は det15 のまま) を教師 v5.1 の同じ記事の行に置き換えたもの。det15 は変更しない。
- 関門: verify の victim_record の検査 (全行が本番の `build_victim_record_prompt` とバイト一致・出力が `VictimRecord` に通る)・audit・check_eval_disjoint・gate_s27 (--baseline det15、max-seq 13200)。13 項目 passed が目標。

## 6. C1・C5 の再測定

REP の size の付け直し (上の (b)) を使い、`c1_jp_urgent_v5.py` の写し `c1_jp_urgent_v51.py` で測り直す。size 以外 (読み込み・併用式・選ぶ主題の行の規則・線) は同一。
線は D1 の線のまま: **R_alert ≥ 0.546・P_strict ≥ 0.949**。第 5 版の結果 (R_alert 0.586・P_strict 0.969、`c1_result_v5.json`) との差と、alert が変わった記事の型を報告する。
C5 (`c5_count_v5.py` の写し `c5_count_v51.py`、size は使わないので値は変わらない見込み) も同じ要領で測る (Opus 不要)。
**線に届かなくても adoption を覆さない (判断は利用者に返す)。結果を見て規則を変えない。**
補足: C1 の写しの size は記録の `victim_size` に使われる。REP の size を付け直した値で記録の size を上書きして読む (他の欄は REP の第 5 版の記録のまま)。

## 結果

結果 (2026-12-13、規則は事前登録のまま)。

**付け直し** (Opus 5.5 high、キャッシュ外の呼び出し 546 回 = 2 回独立 534 + 3 回目 12 + 試し 2 − 重複。上限 700): 対象 267 記事・424 行。
2 回が一致した行 412/424 (97.2%)、割れて 3 回目の多数決で決まった行 12、決まらず unknown になった行 0。最終: unknown 239・large 142・medium 41・small 2。
遷移 (第 5 版の size → 新): 
| 集合 | 行 | large→unknown | medium→unknown | small→unknown | medium→large | large→medium | 不変 |
|---|---|---|---|---|---|---|---|
| det15 | 257 | 131 | 2 | 2 | 5 | 1 | 116 |
| REP | 64 | 39 | 0 | 2 | 1 | 0 | 22 |
| 教師のみ | 103 | 59 | 4 | 0 | 1 | 0 | 39 |
large の根拠なしが過半 (det15 の large 225 行のうち 131 行 = 58% が unknown に)。

**教師 v5.1** (`data/mlx/teacher/victim_record_v51.jsonl`、487 行): size が変わった行 136・行内の遷移 large→unknown 190・medium→unknown 6・small→unknown 2・medium→large 6・large→medium 1。他の欄・キー順は不変。
**det16** (`data/mlx/dataset_s27_rb8_det16`、train 6,614・valid 386): victim_record 374 行 (train 355・valid 19) を置換。size の分布 (行) unknown 639・large 98・medium 22・small 2。
関門: victim_record の検査 374 行全てが本番の関数とバイト一致・VictimRecord に通る (違反 0)・audit は det15 と同一・check_eval_disjoint は det15 と同一 (victim_record の重なり 0)・
gate_s27 (--baseline det15、max-seq 13200) **13 項目 passed** (違反 0)。

**C1 再測定** (REP の size を付け直して読む。`c1_jp_urgent_v51.py`、他は第 5 版と同一):
| | R_alert | P_strict | alert の数 (件/日) | 誤報 | 失う alert (うち正解 alert) | 増える alert (うち正解 alert) |
|---|---|---|---|---|---|---|
| 第 5 版 | 0.586 | 0.969 | 43 (13.6) | 2 | 6 (4) | 5 (4) |
| 第 5.1 版 | 0.552 | 0.989 | 40 (12.5) | 1 | 9 (7) | 5 (5) |
線 (R_alert ≥ 0.546・P_strict ≥ 0.949): **R_alert 0.552 は線を 0.006 だけ上回って合格・P_strict 0.989 は合格** (R_alert の Wilson 区間は 0.485〜0.715 で線をまたぐ)。
alert が変わった記事 5 件の型: 4 件は主題の行の size が large → unknown に変わり、`jp_urgent_size` の根拠 (大規模) が立たなくなって alert から外れた
(正解が alert の 3 件 = 大手の事業会社・コンサルのグループ・大手のインフラ事業者の被害で、記事に規模の根拠が書かれていない / 正解が japan_watch の 1 件 = 大学の施設で誤報が 1 件減った)。
1 件は medium → large (記事に規模の根拠が見つかり alert が増えた、正解は alert)。**架空化**: 第 5 版の R_alert は、世界知識で付いた large に支えられていた分が約 0.03 ある。
記事に書かれた規模だけを読む定義に合わせると、有名な大組織の被害が alert から外れるのは設計どおりで、組織の実際の規模を後段 (RAG/台帳) で引くと戻る見込み (この作業の対象外)。
**C5** (被害件数の帯): 第 5 版と全く同じ値 (size は件数に効かない)・線に届く。

**country・sector の同種の曖昧さの見積り** (det15 の victim_record 374 行・761 行の victim 行、決定論の粗い数え。触らない):
country が付いた 645 行のうち、記事の見出し・本文に国名・別名 (`config/cti/countries.yaml`) が出ない行が 333 (52%、主題の行 292 のうち 159)。
日本語の記事の法人格 (株式会社) などで国を推定した行を多く含むため上限の見積り。
sector が付いた 688 行のうち、業種の語がそのまま本文に出ない行が 537 (78%、主題の行 304 のうち 234)。業種は分類ラベルで逐語では出にくいため、こちらは粗い上限にすぎない。
