# 被害組織ごとの記録 (per-organization record) の設計 (2026-12-11、設計のみ・未実装)

> 状態 (2026-12-28 棚卸し): partly: src/cti/victim_record.py, Step.VICTIM_RECORD, SUBJECT_HARM_GATE (flag off, decide_by 12-25); no VICTIM_RECORD* flags or consumers

## 0. 要旨

記事から取り出す欄 (被害組織・被害国・業種・深刻度の軸・被害の件数) は、どれも**「誰についての値か」を持たない**。
1 本の記事に「主題の組織」と「委託先・提供元」「取引先」「一覧の掲載先」が同時に出ると、後段の規則がそれぞれ
別の組織の値を AND で組み合わせ、どの組織にも当てはまらない結論を作る。本書はこれを、記事ごとに被害組織の行を
持つ記録 (`victims`) と、記事の主題の組織の指定に置き換える設計である。

- 段階 (a) つなぎ: alert に送る直前だけ、「主題の組織自身に被害が確認されたか」を logprob の 1 問で確かめる関門
  (`SUBJECT_HARM_GATE`)。モデル・教師は変えない
- 段階 (b) 本対処: 記録を作る課題を足し、次の S モデルの教師に入れる。後段の消費者を記録の行へ 1 つずつ読み替える
- 方針: 手作りの語の辞書に頼らない (利用者の方針、docs/dictionary_replacement_design.md)。判定は意味の問いと
  LLM の抽出に置き、決定論の部品は「本文に逐語であるか」の確かめと数の解析だけにする

## 1. 根拠になった誤り (本番で確認済み、型のみ)

| # | 部品 | 起きたこと | 混ざった「誰」 |
|---|---|---|---|
| E1 | 日本の緊急の alert (`V2.alert_jp_urgent`, `cti/jp_urgent_alert.py`) | 主題の組織は「漏えいは確認されなかった」と公表。軸は委託先 (メール配信の提供者) の事案を表していた (scope=multi_org_or_provider・impact=data_exposure・confirmation=confirmed)。本文の主題の組織の契約者数 (約 3 万) を被害件数と数え、件数の足 (1 万以上) で alert | jp = 主題の組織の国 / 軸 = 委託先 / 件数 = 主題の組織の契約者数 |
| E2 | 被害件数 (`importance_v2.stated_victim_count`) | 委託先全体の件数・会員の総数を数える。`VICTIM_COUNT_SCOPED` (語の手掛かり) で一部だけ対処 | 件数がどの組織の何の数か |
| E3 | 国別の地政学の面 | その国が主題でない記事が 47% (12-09、98 件) | 主題の国 / 絡む国 |
| E4 | 台帳の開設の根拠 (拡張の行) | 75% が別事案 (seed_filter_combo_1204、240 行) | 強い錨 victim_org を共有するだけで同じ事案とする |
| E5 | 要約 (s26r) と SIR 別の要点 | 中核の誤りの型に主体の取り違え。要点の重い誤り 3/3 が主体の取り違え | 誰が何をしたか |

E1〜E4 の共通の根: **値を作る段と値を使う段の間に「どの組織の値か」の鍵が無い**。E5 は生成の誤りで、記録を
要約などの入力に渡すと間接に効く見込み (主の目的ではない)。

## 2. 今の抽出の出力の形 (2026-12-11 のコードで確認)

### 2.1 要約 (`prompts/briefing/summarizer.j2`、基準 `config/prompts/summarizer_rubric*.yaml`、`pipeline/summary.py`)

| 欄 | 形 | 誰の値か |
|---|---|---|
| `victim_orgs` | 文字列の配列 | 直接の被害と「影響・露出」(一括流出の掲載など) の両方を**区別なく**並べる。並び順に意味は定義されていない (`DEDUP_VICTIM_PRIMARY` は「先頭 = 主たる被害組織」と見なしている) |
| `victim_country` / `victim_city` | 単一 | 「被害組織の国」。組織が複数のときどれの国かは決まっていない |
| `victim_sector` | 単一 | 同上 |
| `routing_flags.japan_targeted` | 真偽 | 日本の組織が「当事者」か (どの組織かは持たない) |
| `summary` | 文 | 主体は文の中にしか無い |

保存先: `articles.victim_sector_*` / `victim_country_iso` / `victim_country_raw` / `victim_country_scope` (30 日すべて空で
使われていない列)、`article_entities` (entity_type=`victim_org`、組織名の集合)。

### 2.2 深刻度の軸 (`cti/severity_axes.py`、本文入力の v10、`article_severity_axes`)

「記事が報じる事象」を 1 本の値で表す 12 欄: scope / impact / confirmation / magnitude / exploitation / actor /
target / recent_action / victim_size / recoverability / credential_compromise / distribution_compromise。
`scope=multi_org_or_provider` の定義は「提供者を経由して他の組織へ及ぶ」で、**どの組織の被害の確認か**を
confirmation が持たない。impact は「最も重いもの」なので、委託先の漏えいがあれば主題の組織に被害が無くても
data_exposure になる (E1 の形)。軸は detect ML・深刻さ S3 の ML などの特徴量でもある (軸の癖ごと学習している)。

### 2.3 重要度 v2 (`cti/importance_v2.py`)

`build_inputs` が読むもの: 軸 (`corrected_axes` で件数から magnitude を直す) / `victim_country` (→ jp=affected) /
`victim_sector` (重要インフラの判定) / 本文の被害件数 `stated_victim_count` (要約 + 本文の正規表現、
`VICTIM_COUNT_SCOPED` の語の手掛かり) / 影響を受けた組織の数 `stated_org_count` / 被害額。
`_incident_severity` は scope・impact・confirmation・magnitude を**同じ組織の値と見なして** S3 / S2 を決める。

## 3. 「誰の値か」が混ざって誤る後段の消費者

| # | 消費者 | 読む値 | 混ざり方 | 記録での読み替え (§5) |
|---|---|---|---|---|
| C1 | `V2.alert_jp_urgent` (`jp_urgent_alert.jp_urgent_basis`) | jp (victim_country) ∧ 軸 confirmed ∧ 軸 impact ∧ 本文の件数 ∧ 軸 victim_size | 4 つが別々の組織でも成り立つ (E1) | **主題の行**の country=JP ∧ その行の confirmation=confirmed ∧ その行の impact ∧ その行の count (count_scope=own) ∧ その行の size |
| C2 | `V2.alert` (S3: `large_magnitude` / `provider_org_count` / `confirmed_wide_harm` / `critical_disruption`) | 軸 + 本文の件数 + 業種 | 件数・業種が主題でない組織のもの | 主題の行から深刻さの「主題の見方」を作る。`provider_org_count` は role=customer の行の数 (または本文の数) |
| C3 | `V2.vuln_extra` (`vuln_extra_basis`) | 軸の actor・scope・confirmation・impact | 事象の広がりの判定なので、混ざりの影響は小さい | 事象の軸のまま (読み替えなし)。confirmation だけ「どれかの行の確認」と一致するか影の記録で見る |
| C4 | 重要度 v2 の jp (`japan_relation`) | victim_country = JP | 提供者が日本で主題は海外、またはその逆 | 主題の行の country (affected)。他の行の JP は mentioned 相当の別の値 (`jp_supplier`) |
| C5 | 被害件数 (`stated_victim_count` + `victim_count_scope`) | 本文の数 | 委託先全体・会員数 (E2) | 行の `count_expr` (主題の行・count_scope=own)。正規表現は記録が無い記事の受け皿 |
| C6 | 被害国の関門と補い (`victim_country_gate` / `victim_country_fill`) | victim_orgs・語・履歴 | 発行元の国・被害組織でない実体の国 | 行ごとの country。articles の列は主題の行から導く (§4.3) |
| C7 | 業種 (`victim_sector`、重要インフラ盤 `jp_ci_board`、`is_critical_target_value`) | 単一の業種 | 委託先の業種が付く | 主題の行の sector。盤は行ごとに数える |
| C8 | 重複抑止の victim_org 層 (`dedup_v2` / `dedup_strict` の `DEDUP_VICTIM_PRIMARY` / `identity_dedup`) | 組織名の集合と並び順の先頭 | 本文で触れた委託先・子会社の一致で別の事案を抑止 (48 件中 9〜10 件) | 主題の行どうしだけで照合する (並び順の推定をやめる) |
| C9 | alert の重複の関門・降格 (`alert_dedup_gate` / `alert_demotion`) | victim_org が新しい語か | 委託先の名が「新しい事実」に見える | 主題の行の名だけを新しい語に数える |
| C10 | 台帳の割当・拡張 (`synthesis/grounded/clustering.expand_claim_sources`、`assessment/assignment` の強い錨、`assign_probe`、`detect_merge_gate`、`single_org_open`) | victim_org を 1 つ共有すれば同一事案 | 拡張の行の 75% が別事案 (E4) | 強い錨は主題の行の名だけ。他の行は弱い手掛かり (語の重なりと同じ重み) |
| C11 | 事象ニュースの群化 (`eventnews/grouping.build_join_entities`、`relation_features`、`identity/focus`) | victim_org を結合に使う | 委託先の名で別の事象がつながる | 結合は主題の行。提供者の行は「関係」の候補 (包含・系統) の手掛かり |
| C12 | 地図・STIX (`geocoder`、`cti/stix`) | victim_orgs すべて | 直接と露出が区別されない | role で描き分け、STIX の relationship を role から決める |
| C13 | 国別の地政学の面 (`ui/services/situation.py`) | involved_countries | 主題でない国 (E3) | 組織の記録の外。同じ原則で「主題の国」を持つかは §10 の判断 |

## 4. 新しい出力の形

### 4.1 記録 (1 記事 1 つ)

```json
{
  "subject": [0],
  "victims": [
    {
      "name": "A 社",
      "role": "subject",
      "impact": "none",
      "confirmation": "no_impact_stated",
      "count_expr": null,
      "count_scope": "population",
      "country": "JP",
      "sector": "retail",
      "size": "large"
    },
    {
      "name": "B 社",
      "role": "supplier",
      "impact": "data_exposure",
      "confirmation": "confirmed",
      "count_expr": "約 N 件",
      "count_scope": "provider_total",
      "country": "JP",
      "sector": "it_services",
      "size": "unknown"
    }
  ],
  "other_victim_count": 0
}
```

- `role` (記事の主題との関係):
  - `subject`: 記事が報じている被害の当事者 (主題の組織)。提供者自身の侵害を報じる記事では提供者が subject
  - `supplier`: subject の委託先・提供元で、そこでの侵害が subject に及んだ (または及んだ可能性がある)
  - `customer`: subject の利用者・顧客の組織で、subject の侵害の影響を受けた
  - `other`: 掲載の一覧・過去の別事案・比較で触れた被害組織
  - 被害組織でないもの (発行元・研究者・攻撃者・脆弱性の製品の提供元) は行にしない (今の `victim_orgs` の除外と同じ)
- `impact` / `confirmation`: 軸と同じ選択肢 (`severity_axes.Impact` / `Confirmation`) を**その組織について**選ぶ。
  「主題の組織は被害が確認されなかったと公表」は subject の行で `no_impact_stated`
- `count_expr`: **その組織が受けた被害の件数を表す本文の表現を逐語で** (無ければ null)。数は LLM に書かせない
  (軸の magnitude で LLM が数を取り違えた記録、`severity_axes` の docstring)。決定論の部品が (1) 本文に逐語であることを確かめ、
  (2) `importance_v2` の数の解析で数に直す。逐語でなければ捨てる (行は残す)
- `count_scope`: `own` (その組織自身の被害の件数) / `provider_total` (提供者の全体の件数) / `population` (会員・契約者などの総数) /
  `other_incident` (別事案の件数) / `none`。件数として使うのは `own` だけ
- `country`: ISO2 (解決できなければ raw を保存する)。`sector`: `config/cti/victim_sectors.yaml` の canonical へ既存の正規化
- `size`: 軸の `victim_size` と同じ選択肢
- 行の上限 6。超えた分は `other_victim_count` (流出サイトの一覧の記事など)
- `subject`: subject の行の番号 (複数可。互いに関係の示されない単独事案のまとめは、記事の範囲の関門 `article_scope` の multi と同じ扱いで subject を空にする)

### 4.2 決定論の確かめ (辞書ではない)

| 検査 | 落ちたとき |
|---|---|
| 行の `name` が題・本文に逐語で出る (`org_normalizer` の正規化の後) | 行を捨てる |
| `count_expr` が本文に逐語で出て、数に解析できる | count を null に |
| scope (軸) ≠ no_victim なのに subject が空 | 記録を「不完全」と記し、消費者は旧欄へ戻る |
| subject の行の country が要約の `victim_country` と食い違う | 記録はそのまま、食い違いをログ (`victim_record_country_mismatch`) |

### 4.3 旧欄との対応 (互換: 旧欄は主題の行から導く)

| 旧欄 | 導き方 (記録があるとき) | 記録が無いとき |
|---|---|---|
| `victim_orgs` | subject → supplier → customer → other の順の name (今の「全部並べる」と同じ中身、並びに意味が付く) | 要約の値 |
| `victim_country` / `victim_country_iso` | subject の行の country (subject が複数で国が割れたら null と `victim_country_scope`=`multi`) | 要約の値 + 関門・補い |
| `victim_sector` | subject の行の sector | 要約の値 |
| 軸 (`article_severity_axes`) | **変えない** (事象の値、ML の特徴量)。規則用の「主題の見方」を別に導く: `subject_impact` / `subject_confirmation` / `subject_count` / `subject_size` | 事象の軸をそのまま使う (今と同一) |
| `stated_victim_count` | subject の行の count (count_scope=own) | 正規表現 (今と同一) |
| `article_entities` victim_org | そのまま (名の集合)。role は新しい表に持つ | — |

保存: 新しい表 `article_victims` (article_id, ord, name, role, impact, confirmation, count, count_expr, count_scope,
country_iso, country_raw, sector, size, model, prompt_version, created_at)。本文は持たない。軸と同じく
「付けたモデル」を残す。

### 4.4 どこで作るか (案、§10 の判断 1)

| 案 | 中身 | 長所 | 短所 |
|---|---|---|---|
| **C (推奨)** 別の課題 `Step.VICTIM_RECORD` | 本文 (12,000 字) を入力に記録だけを出す。軸を付けた記事のうち scope ≠ no_victim のものだけに当てる (inline の軸の段の直後、毎時の段にも) | 軸の教師 (316 行) と要約の教師 (1,003 行) に触れない。軸の ML を作り直さなくてよい。教師は新しい課題として約 220 行で足りる。旗で丸ごと外せる | 記事ごとの LLM の呼び出しが 1 回増える (被害のある記事だけ) |
| B 軸のプロンプト v11 に欄を足す | 12 欄 + victims | 呼び出しが増えない。軸と記録が同じ読みで食い違いにくい | 軸の教師 316 行をすべて付け直す (Opus 316 回以上)。欄を足すと他の欄の出力も動きうる → 軸を使う ML を作り直す |
| A 要約のプロンプトに足す | victim_orgs を行の形に | 全記事に付く | 要約の教師 1,003 行の付け直し。出力の上限の余裕が小さい。要約の誤りと結合する |

## 5. 後段の消費者ごとの読み替え

旗は消費者の群ごとに分ける (§7)。記録が無い・不完全な記事は、すべての消費者が今の値へ戻る。

1. **C1 jp_urgent**: `jp_urgent_basis` の入力を「主題の見方」(subject の行の country・impact・confirmation・count・size) に替える。
   subject の行が JP でなく supplier の行が JP で確認済みの被害なら、その記事の主題は supplier ではないので jp_urgent にはしない
   (supplier 自身の侵害を報じる別の記事では supplier が subject になる)。法執行・記事の型の除外は今のまま
2. **C2 V2.alert の S3**: `_incident_severity` に「主題の見方」の軸を渡す (scope・exploitation・actor・target は事象の軸のまま)。
   `large_magnitude` は subject の count。`provider_org_count` は customer の行の数と本文の数の大きい方
3. **C4 jp**: subject の行の country=JP → affected。supplier / customer の行だけが JP → 新しい値 `jp_related_party` (今は affected に入る)。
   規則 `V2.japan_watch` に入れるかは別の判断 (今の挙動を保つなら入れる)
4. **C5 件数**: subject の行の count を `stated_victim_count` の代わりに。`VICTIM_COUNT_SCOPED` の語の表は記録が受け持てたら退役の候補
5. **C6・C7 国・業種**: articles の列を §4.3 で導く (段 b3。地図と盤の数が動く)
6. **C8・C9 重複抑止**: victim_org 層は subject の行どうしの一致だけ。`DEDUP_VICTIM_PRIMARY` の「先頭」の推定を置き換える
7. **C10 台帳・C11 群化**: 強い錨を subject の行の名に限る。supplier の行の一致は「関係」(包含・系統) の手掛かりにだけ使う
8. **C12 地図・STIX**: role で描き分ける (表示の変更、利用者の確認の後)
9. **E5 要約・要点**: 段 b の後に、記録を SIR 要点・事象ニュースの入力の「誰が」の欄として渡すかを別に測る (本書では設計しない)

## 6. 段階

### 6.1 (a) つなぎ: 主題の組織自身の被害の関門 `SUBJECT_HARM_GATE`

- 部品: `src/semantic_gates/subject_harm.py` (`GateSpec`、`runner.decide`、記録は `semantic_gate_decisions`)。
  step は新しい `Step.SUBJECT_HARM_JUDGE` (fast ティア = 今は s26r、未学習なので課題の印は付けない)。書式は本番どおり Gemma 4 (`DECISION_PROBE_GEMMA4_FORMAT=1`)
- 当てる記事: `decide_channel` の結果が alert になる記事のうち、根拠が `V2.alert_jp_urgent` の 3 つの足。
  shadow では、加えて `V2.alert` の `large_magnitude` / `provider_org_count` も記録だけ取る (広げるかは測ってから)
- 問い (記事ごとに 1 問。件数ごとの問いにはしない — Q1 で数ごとの問いは正規表現に大きく負けた: 適合 0.44・回収 0.25 対 0.83・0.69):
  > 次の記事について答えてください。この記事の主題の組織自身 (委託先・提供元・取引先など別の組織ではなく) に、
  > 不正アクセス・情報の漏えい・業務の停止などの被害が起きたことが、記事で確認されていますか。
  > はい: 主題の組織自身の被害が確認されている / いいえ: 主題の組織自身には被害がない・確認されていないと書かれている、または被害は別の組織のもの /
  > 分からない: 記事からは決められない

  入力 = 見出し + 要約 + 本文の先頭 (段落で区切って 4,000 字)。主題の組織は問いに渡さない (`victim_orgs` の先頭が誤っている可能性があるため、モデルに読ませる)
- 較正する選択肢 = 「いいえ」。P(いいえ) ≥ t なら否。t は開発の標本だけで決める (§8.1)
- 否のときの扱い (旗 1): `jp_urgent_basis` を空にする → first-match で `V2.japan_watch` (日本の確認済みの被害は 11-29 から push のまま)。
  記事を捨てない・通知を止めない。`V2.alert` の S3 の根拠には旗 1 でも当てない (shadow の記録だけ)
- LLM が使えないとき: **fail_open** (alert のまま)。理由: つなぎは誤報を減らすためのもので、問いが使えないことを理由に alert を落とさない
- 費用: 当てる記事は jp_urgent の 13.6 件/日 + shadow の S3 で数件/日 = 20 問/日以下。1 問は前向きの計算 1 回 (本文 4,000 字で数秒)。
  記録を使い回すので同じ記事の再実行では呼ばない。配信の遅れは数秒
- 実装の注意: `semantic_gates/spec.gate_mode` は「1 の経路は未実装 (shadow と同じ)」なので、この関門で 1 の適用を実装する。
  判定は async (probe) で `decide_channel` は同期なので、inline の軸と同じく `_build_briefing` の async の段で先に問いを当て、
  結果を signals に渡す (`jp_urgent_routing.with_jp_urgent` の隣)


### 6.1.1 問いの第 1 版の測定 (12-11 夜、D1 の 42 件、Opus なし)

D1 の試験 180 件のうち jp_urgent の足が立つ 42 件 (正解 alert 37・境界 3・japan_watch 2) に、本番と同じ s26r・Gemma 4 の書式で第 1 版の問いを当てた
(DB に記録を書かない、道具は scratchpad の gate_d1.py)。

- argmax で「いいえ」は 7 件: 正解 alert 5・境界 1・japan_watch 1。**線 1 (失う alert ≤ 1) を満たさない**。
- 落とした alert 5 件はすべて同じ型: **委託先 (提供元) への不正アクセスで、主題の組織の顧客の情報が漏えい**した記事。
  正解 (Opus) と本書 §4・事前登録 subject_definition_check §2 の定義では主題の組織の data_exposure。モデルは「主題の組織自身」を
  「主題の組織自身のシステム」と読んでいる。P(いいえ) は 0.93〜0.99 で、しきい値を上げても分けられない。
- 12-11 の誤報 (主題の組織の情報は漏えいしていない) と、この型 (主題の組織の情報が委託先で漏えいした) を、第 1 版の問いは分けていない。

判断: 第 1 版はデプロイしない (shadow も記録の材料として誤った問いになる)。問いの第 2 版は「主題の組織が持つ情報 (顧客・従業員の情報を含む) が、
委託先経由を含めて漏えいした、または主題の組織の業務が止まったことが確認されているか」の向きに直す。**D1 は採点に使った標本なので第 2 版の
調整には使わない**。第 2 版は §8.1 の新しい標本 S-H (Opus の正解) の開発側で文面を選び、試験側と D1 で線を測る。

### 6.2 (b) 本対処: 記録の課題と次の S モデル

1. **b0 仕様の凍結**: §4 の形・課題の文面・印 `[task: victim_record]` を固定する。`task_prefix.STEP_TRAINED_ONLY_FAMILIES` に次の S 系統だけで登録する
   (claim_support・article_scope と同じ仕組み。今のモデルでは印が空 = 今と同一)
2. **b1 教師**: 約 220 記事。層は「軸の scope が multi_org_or_provider」「被害組織が 2 つ以上」「日本の確認済みの被害」「単一の組織」「流出サイトの掲載」「無作為」。
   Opus 1 回で記録を作り、§4.2 の検査 + 2 回目の独立の判定を subject の指定と subject の行の confirmation だけに当て (安い 2 択)、割れた行は外す。
   評価の標本・D1・Q1 と記事 id が重ならないこと (`check_eval_disjoint`)。全行を本番の関数で描画した入力とバイトで比べる (s27 計画 §11 の関門)
3. **b2 shadow**: 次の S への切替のあと `VICTIM_RECORD=shadow` で記録を作って保存するだけ (消費者は今のまま)。今のモデル (s26r) は課題を学習していないので、切替の前は動かさない
4. **b3 消費者の切替**: §5 の順 (C1・C2・C4・C5 → C8・C9 → C10・C11 → C6・C7・C12)。群ごとに旗を shadow → 1。
   1 にしたら `importance_v2.RULE_VERSION` を上げる (過去の記録の付け直し)。つなぎの関門は C1 の切替で役目を終え、退役する

## 7. 旗の名前 (案、すべて `0|shadow|1`、コードの既定 0、`config/runtime_flags.yaml` に登録)

| 旗 | 範囲 | compose の既定 | 判定期日 (案) |
|---|---|---|---|
| `SUBJECT_HARM_GATE` | §6.1 のつなぎ | shadow | shadow の開始から 14 日 |
| `VICTIM_RECORD` | 記録を作って保存する (b2) | 0 (次の S の切替と同時に shadow) | 切替から 14 日 |
| `VICTIM_RECORD_ROUTING` | C1・C2・C4・C5 (主題の見方を規則へ) | 0 | b2 の後 |
| `VICTIM_RECORD_IDENTITY` | C8〜C11 (重複抑止・台帳・群化の錨) | 0 | b2 の後 |
| `VICTIM_RECORD_FIELDS` | C6・C7・C12 (articles の旧欄・地図・盤) | 0 | 利用者の確認の後 |

registry には各旗の `decision` (戻し方)・`doc` (本書) を書き、`test_runtime_flags_registry` の走査に合わせる。
配信の規則セット (DB の routing_rules) は変えない (property の中身だけが変わる) ので、規則セットの版の revert は要らない。

## 8. 測り方 (事前登録の線の案。結果を見る前に固定する)

Opus の正解は少数しか作れない前提 (残り予算 約 $150)。**既存の正解を先に使い、新しい Opus は最後に使う**。
1 回の実費は本文の長さで変わるので、着手の前に bridge の記録で 10 回分を測り、下の回数が予算に収まるかを確かめる。
収まらなければ (b) の教師から削る (つなぎの測定と評価は削らない)。

### 8.1 つなぎ (SUBJECT_HARM_GATE)

| 材料 | 中身 | Opus |
|---|---|---|
| D1 の試験 180 件 (`alert_japan_urgent_d1.md`、正解 alert 66) | jp_urgent が当たり正解が alert の記事で、関門が否にした数 (失う alert) | 0 回 |
| 新しい標本 S-H | jp_urgent の候補を 12-11 以降の本番の記録と過去 60 日の再現 (`jp_urgent_basis` を保存済みの軸で当てる) から取り、軸の scope=multi_org_or_provider 40 件 + それ以外 20 件。正解 = 「主題の組織自身の被害が確認されているか」(はい / いいえ / 境界) | 60 × 2 + 割れ ≈ 130 回 |

- S-H を記事 id の奇数・偶数で開発 / 試験に分ける。t は開発で「失う alert が 0 で否の数が最大」となる値
- 線 (試験 + D1):
  1. 失う alert: D1 の正解 alert のうち否にした数 ≤ 1 (42 件中)、かつ S-H 試験の正解「はい」のうち否にした率 ≤ 5%
  2. 否の適合: 否にした記事のうち正解「いいえ」の割合 ≥ 0.8 (Wilson の下限も併記)
  3. 効き: S-H 試験の正解「いいえ」のうち否にした率 ≥ 0.5
- 1〜3 を満たせば旗 1 の候補 (利用者判断)。1 を満たさなければ採らない (線・材料は動かさない)
- 参考: 同じ型の問い (深刻さ、`alert_severity_probe.md`) は s26r の Gemma 3 の書式で弱く、Gemma 4 の書式で改善した。今の本番は Gemma 4

### 8.2 本対処 (記録)

| 測るもの | 材料 | Opus | 線 (案) |
|---|---|---|---|
| 主題の被害件数の帯 | Q1 の試験 98 件 (正解 `subject_victim_count`、正規表現 R は帯の一致 0.829・≥10 万の適合 0.833・回収 0.689) | 0 回 | 帯の一致 ≥ R、かつ ≥10 万の適合・回収がどちらも R − 0.02 以上 |
| jp_urgent の再現 | D1 の 180 件で、記録から作った主題の見方で規則を当てる | 0 回 | R_alert ≥ D1 の 0.576 − 0.03、P_strict ≥ 0.949 |
| 主題の指定と行の確認 | 新しい評価の標本 80 件 (層は b1 と同じ、教師と独立) | 80 × 2 + 割れ ≈ 180 回 | subject の一致 ≥ 0.90、subject の行の confirmation の一致 ≥ 0.85、存在しない名の行 (§4.2 で捨てた行) ≤ 5% |
| 台帳の拡張 | `seed_filter_combo_1204` の D1 の正解 240 行 (別事案 181) を、錨を subject に限った規則で採点し直す | 0 回 | 別事案の行の割合 75% → 50% 以下、関係ありの行を失う率 ≤ 10% |
| 重複抑止 | `DEDUP_VICTIM_PRIMARY` の監査 48 件 | 0 回 | 誤った抑止 9〜10 → 3 以下、正しい抑止を失う ≤ 1 |

⚠ Q1 の試験と D1 は既に判定に使った標本 (判定を見た後)。記録の仕組みはこれらで調整しないこと、使うのは採点だけであることを、事前登録に書く。

Opus の見込み: つなぎ 130 + 教師 220 + 評価 180 = **約 530 回**。

## 9. 危険と戻し方

| 危険 | 対策 | 戻し方 |
|---|---|---|
| つなぎの否が本当の alert を落とす | 否は japan_watch (push のまま) に下げるだけ。線 1 (失う alert) を主の線にする | `SUBJECT_HARM_GATE=0` (.env の行を消す) |
| role の付け間違い (提供者の侵害の記事で subject を利用者にする等) で、誤りの向きが変わるだけになる | b2 の shadow で旧欄との食い違いを日次で数え、群ごとに切り替える | 群ごとの旗を 0 |
| 軸の意味を変えて ML が崩れる | 軸は変えない (§4.3)。規則用の主題の見方は別の値 | — |
| 教師と本番の入力の食い違い (印・書式・本文の切り方) | 全行のバイト比較を切替の関門にする | 次の S の切替の戻し (model_tiers の版・RESIDENT_SLOTS) と `VICTIM_RECORD=0` |
| 記録の無い過去の記事と混ざる (窓の集計が二重の基準になる) | 消費者は記事ごとに記録の有無で読み分ける。集計の画面に「記録あり」の割合を出す | — |
| 一覧の記事 (流出サイトの掲載・多数の被害者) で行が溢れる | 行の上限 6 + `other_victim_count`、範囲の関門 (article_scope) が multi・bulletin なら subject を空に | — |
| 公開リポに実例が漏れる | 本書・テスト・コミットの例は「A 社」「B 社」だけ。教師・正解は data/ (gitignore) | — |

## 10. 判断を仰ぐ点

1. 記録をどこで作るか (§4.4。C = 別の課題を推奨)
2. 教師をいつ入れるか: s27 に入れるか、次の S モデル (s28) か
3. つなぎで否と出たときの扱い: japan_watch に下げる (推奨) か、push を止めるか
4. つなぎを当てる範囲: jp_urgent だけ (推奨) か、V2.alert の large_magnitude / provider_org_count も最初から含めるか
5. Opus 予算の配分 (約 530 回) と実費の確認。Q1 の開発用 120 件の正解 (`subject_victim_count`) を b1 の教師に流用してよいか
6. 段 b3 の旧欄の上書き (地図・重要インフラ盤の数が動く、画面に見える変化)
7. 国別の地政学の面 (E3) の「主題の国」を同じ設計に含めるか、別の文書にするか

## 11. 関係する文書・部品

- 誤りの記録: docs/component_accuracy_ledger.md (§2・§3.5)、docs/ledger_materials_1210/ledger_synthesis_pir.md (§11.1)、docs/replay_prereg/seed_filter_combo_1204.md
- 先行の事前登録: docs/replay_prereg/alert_japan_urgent_d1.md (D1)、alert_victim_count_q1.md (Q1)、alert_severity_probe.md
- 部品: src/cti/jp_urgent_alert.py・src/pipeline/jp_urgent_routing.py・src/cti/importance_v2.py・src/cti/victim_count_scope.py・
  src/cti/severity_axes.py・src/semantic_gates/ (spec・runner・article_scope)・src/tools/decision_probe.py・src/tools/task_prefix.py・
  src/tools/model_registry.py・src/synthesis/grounded/clustering.py・src/cti/dedup_strict.py
- 教師: docs/s27_teacher_plan.md (§11 のバイト比較、§17〜18 の印の登録の型)

## 12. 第 5 版の決定 (2026-12-12、利用者承認)

C1 の再現 (data/eval/consumer_replay_1212) で、記録の形が 1 行に impact・confirmation を 1 つずつしか持てないことが alert の取りこぼしの主因と分かった
(失った 7 件のうち 5 件が「不正アクセスは確認、流出は可能性」の型)。新しい標本 60 件のパイロット
([docs/replay_prereg/per_org_record_v5_pilot.md](../replay_prereg/per_org_record_v5_pilot.md)) で、各行に `access_confirmed`
(その組織自身への侵入・不正アクセス・侵害が本文で確認されているか) を足した第 5 版が 4 線すべて合格した。

- **確認済みの被害の見方 (併用式)**: `access_confirmed ∨ (confirmation == confirmed ∧ impact == data_exposure)`。
  委託先・提供元が侵害され主題の組織自身への侵入が書かれていない型 (顧客情報の漏えいは確認済み) は `access_confirmed` が false になるため、
  従来の欄との併用で扱う。`access_confirmed` の意味 (自組織への侵入) は保つ。
- **教師**: 第 4 版の教師 377 行は v5 で付け直す (v5 は侵入が確認で流出が可能性の型で confirmation を possible に寄せるため互換がない)。
  付け直し後に C1 を再測定する (教師の付け直しだけでは合格としない)。
- src/ の `Victim` (`access_confirmed`) / 指示 / `INSTRUCTION_SHA256` / 併用式 `is_harm_confirmed` は更新済み (2026-12-13、旗も消費者もまだ無いので出力は不変)。

## 13. 第 5.1 版 (2026-12-13、利用者承認): size は記事に書かれた規模の根拠だけ

第 5 版の size は「書かれていない = unknown」が曖昧で、本文に根拠がないのに世界知識で large が付いていた (det15 の主題の行 146 行中約 75 行)。
指示の size の 1 行だけを「記事に規模の根拠が書かれているときだけ large/medium/small、無ければ unknown」に変えた (`INSTRUCTION_SHA256` c301095e…、教師・det16・C1 の再測定は [docs/replay_prereg/victim_record_size_text_only.md](../replay_prereg/victim_record_size_text_only.md))。
組織の実際の規模は後段 (RAG/台帳) で引く別作業。country・sector の同種の曖昧さは今回触らない。
