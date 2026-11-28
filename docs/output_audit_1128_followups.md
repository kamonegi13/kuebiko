# 出力監査 11-28 (状況総括・台帳) の直しの残り — 設計メモ

対象: docs/output_audit_1128_synthesis.md の P4 (供給元の侵害の下流が別々の情勢に分かれる)・P5 (まとめ記事の開設)
と、P12 (「日本標的の攻撃」SIR の定義) の定義の変更案。ブランチ `fix/synthesis-audit-1128` では実装していない
(P4・P5 は設計が要る、P12 は定義の変更 = 利用者が API で行う)。

## 1. P4 供給元の侵害と下流の公表 (親子の情勢)

### 現状

- 開設は被害組織ごと。同じ SaaS の侵害の下流で 25 情勢・供給元自体で 4 情勢が active (監査 §3.2)
- 開設の重複ガード (`stateful.py` の `match_claim` + 埋め込みの確認) は「供給元の名前を共有する別の被害組織」を
  別の事案と判定する。これは正しい (下流の被害組織は別の事案) が、束ねる型が無い
- P1 の当て直し (`LEDGER_SEED_CLUSTER_FILTER`) で残る無関係の根拠の多くもこの型 (下流の別の被害組織の記事が
  供給元の名前で関連ありになる)。監査の Opus の判定も「別の下流の公表」を無関係としたりしなかったりで割れている

### 設計案

1. **親の決め方 (決定論)**: 情勢の claim と根拠記事の entity に、`affected_product` / `victim_org` で
   「供給元」の役割を持つ名前 (委託先・提供者・プラットフォームの語と共起、`pattern_gates.ROUTE_WORDS` と同じ語彙)
   があり、その名前を主題にした情勢 (claim の主語がその名前) が active なら、それを親の候補にする
2. **列**: `situations.parent_situation_id` (NULL 可、1 段だけ。親の親は作らない)。付けるのは開設時と
   毎時の再評価の後の 1 回 (`situation_dup_scan` と同じ場所)。外すのは undo (`merged_into` と同じ型の戻し)
3. **消費者 (必須 3 点セット §7)**:
   - 状況総括 (パターン版): 親の下に「下流の公表 N 社 (うち今回 M 社)」の 1 行で畳み、子をパターンの件数に数えない
     (612 では 8 件中 3 件がこの型)
   - 台帳カード・Spotlight: 子に「親: {供給元の侵害}」のリンク
   - fill-rate 監査: `situations.parent_situation_id` の付いた active の割合
4. **seed の関連の判定 (P1 の次の版)**: 子の情勢では、親の名前だけで一致する記事を関連ありにしない
   (= 名前の照合から親の名前を除く)。親では下流の記事を関連ありのままにする
5. **旗**: `LEDGER_PARENT_SITUATION=0|shadow|1`。shadow は親の候補をログだけ。判定は、shadow の 1 週間の
   親子の組を 30 組抜いて Opus で「同じ供給元の侵害の下流か」(線 9 割) を見てから
6. **最小の代替** (列を足さない): `pattern_sections.chain_section` が共通の実体 (製品・組織名) で同じ供給元の
   事案を 1 行に束ねる。総括の水増しだけを直し、台帳の分裂は残る

## 2. P5 まとめ記事の開設

### 現状

- まとめ記事は群化・統合からは外れる (`models.ROUNDUP_KIND`、`EVENT_KIND_DIGEST_OVERRIDE`) が、detect の候補には残り、
  1 件の事案として開設される (監査 21/108 件が「別々の複数事案を 1 つにしている」)
- `LEDGER_SEED_STRICT` は seed の後ろの拡張からまとめ記事を外すが、塊そのもの (seed) は見ない

### 設計案

1. **関門の位置**: `stateful.py` の開設ループ、重複ガードの前。塊の記事に `roundup_detector.is_roundup_article`
   (種別は `article_kinds`、`_load_seed_kinds` が既に引いている) と `eventnews.digest_form.is_newsletter_article`
   を当てる
2. **規則**: 塊の記事が**すべて**まとめ記事・日報なら開設しない (`detect_bundles` に outcome=skipped・
   reason=`roundup_only`)。一部だけなら、そのまとめ記事を seed から外す (P1 の seed の絞り込みと同じ場所で、
   外した数を `seed_dropped` に足す)
3. **claim の固有名詞が既存の情勢と一致するとき** (同じ会社の別の公表) は二重開設の救済 (`LEDGER_DUP_RESCUE`) に
   回す — ただし救済は名前の重なりで別事案を結んだ (10/10 別事案、11-17) ので、P4 の親子と合わせて設計し直す
4. **旗**: `LEDGER_OPEN_ROUNDUP_GATE=0|shadow|1`。当て直し (LLM なし) は直近 30 日の開設 457 件の塊に
   規則を当て、止まる開設の数と、監査の 21 件のうち止まる数を数える。線: 止める開設のうち監査で「まとめ」と
   された割合 8 割以上 (判定は事前登録の後)

## 3. P12 「日本標的の攻撃」SIR の定義の変更案 (利用者が API で行う)

ブランチで照合条件に leaf `has_actor` (帰属 = 主題アクターがある) を足した。定義は DB (config_store, key=pir)
にあり、変更は利用者の判断で API から行う (版履歴に残り revert できる)。

- 現行の `pir_jp_targeted.match`: 被害国 JP (地政学を除く) ∨ (侵害・インシデント・マルウェア ∧ 題に「日本・日系」)
- 案: 両方の枝に「`has_actor` ∨ 題に「標的・狙」」を AND する

```json
{"all": [
  {"any": [
    {"all": [{"property": "victim_country", "op": "eq", "value": "jp"},
             {"not": {"property": "category", "op": "in", "value": ["geopolitical"]}}]},
    {"all": [{"property": "category", "op": "in", "value": ["breach", "incident", "malware"]},
             {"property": "title", "op": "keyword_any", "value": ["日本", "日系"]}]}
  ]},
  {"any": [
    {"property": "has_actor", "op": "is_true"},
    {"property": "title", "op": "keyword_any", "value": ["標的", "狙"]}
  ]}
]}
```

- 再現 (直近 14 日の配信記事、SQL の近似): 現行の該当 513 件 (うち「日本企業への侵害」と重なる 492 件 = 96%) →
  案 21 件 (うち重なる 16 件)。主題アクターの付与は主題評価済みの行だけなので、ランサムウェアの被害の記事で
  アクターが付かない行は落ちる。件数が 1/25 に減るので、Spotlight の最小記事数 (5) を下回る週がありうる
- 手順: `GET /api/v1/pir` で現値を読み、`pir_jp_targeted` の `match` だけを差し替えて保存 (ローカルの full instance)。
  戻しは `POST /api/v1/config-history/pir/revert`
