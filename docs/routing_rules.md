# Discord ルーティングルール仕様

`config/delivery/routing_rules.yaml` は初回起動時の seed ファイルであり、稼働中の正は DB (`app_config_versions`, key=`routing_rules`) である。`scripts/export_config_seeds.py` で DB の版を seed へ書き戻すとコメントが上書きされるため、仕様説明をここに集約する (FL-12)。

## 評価モデル

- 上から順に評価し、**最初に `when` 条件が一致したルールの `channel` を採用**する (first-match)。
- 順序が優先度 (tier) を、AND がゲートを表現する。
- ルールの編集・履歴確認・復元は Web UI の設定画面、または `config_store` 経由で行う。

## 条件式 (`when`) の構文

条件は「型付きプロパティ」の boolean 式に統一されている。利用可能なプロパティ一覧の SSoT は `src/cti/routing_rules.py` の `PROPERTY_CATALOG` である。

- **葉 (leaf)**: `{property: <id>, op: <op>, value: <val>}`
  - `boolean`: `op = is_true | is_false` (例: `kev`, `zero_day`, `japan_critical`)
  - `str`: `op = eq | ne | in | not_in` (`category` は `in_config` も可)
  - `set`: `op = in | not_in` (`actor_nation`, `keyword_list`)
  - `number`: `op = gte | gt | lte | lt | eq` (`max_cvss`)
- **結合**:
  - `{all: [...]}` (AND)
  - `{any: [...]}` (OR)
  - `{not: <葉|結合>}`
  - `{always: true}` / 条件 0 個 = 全件該当 (catch-all)
- **後方互換**: 旧形 (`{flag: x}` / `{field: {op: val}}`) も読み込み時に正規化される。

## `label` と `enabled`

- `label`: 「このルールが何をするか」の人向け表示名 (UI の主表示。`id` は識別子・監査用)。省略可能だが、設定しておくことで画面上で意図を判読できる。
- `enabled`: `false` でルールを一時無効化できる (既定 `true`)。

## 設計メモ (代表的なルールの意図)

- **早期警戒 (I&W)**: 確証前の兆候 (速報・予告・売買広告等) を `alert` へ上げる場合は、希釈防止のため日本関連または敵性国家アクターとの接続を条件とする。
- **政府機関の緊急指令 (CISA ED / JPCERT 緊急 / IPA 緊急対策情報)**: 稀少かつ見落とせないクラスのため、日本関連・敵性国家の限定なしで `alert` へ上げる。
- **検証**: `src/cti/routing_rules.py` の `validate_routing_rules()` で全ルールの channel と条件式を検証する。
