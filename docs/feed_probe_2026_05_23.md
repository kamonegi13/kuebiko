# Feed Availability Probe Report

> 状態: 記録 (現行の仕様ではない) — 2026-12-28 棚卸し (One-off 19-site probe; no code consumer)

Probed 19 watcher sites.

## サマリー

- RSS 発見: **5** / 19 件
- Cloudflare blocking: 1 件
- 調査失敗: 0 件

| watcher | RSS | sitemap | Cloudflare | 推奨 |
|---|---|---|---|---|
| `acled` | ❌ | ✅ | ⚠ detected | 🔧 sitemap watcher 維持 (RSS 不在) or Web Feed 化検討 |
| `bsi_germany` | ❌ | — | — | ⚙ Web Feed pilot 候補 (RSS / sitemap 共になし) |
| `ccdcoe` | ❌ | ✅ | ⚠ detected | 🔧 sitemap watcher 維持 (RSS 不在) or Web Feed 化検討 |
| `csa_singapore` | ❌ | ✅ | — | 🔧 sitemap watcher 維持 (RSS 不在) or Web Feed 化検討 |
| `enisa` | ❌ | ✅ | — | 🔧 sitemap watcher 維持 (RSS 不在) or Web Feed 化検討 |
| `hudson` | ✅ | ✅ | — | ✅ **Inoreader RSS 購読追加** (1 候補) |
| `ifri` | ✅ | ✅ | ⚠ detected | ✅ **Inoreader RSS 購読追加** (1 候補) |
| `ipa` | ❌ | ✅ | — | 🔧 sitemap watcher 維持 (RSS 不在) or Web Feed 化検討 |
| `isw` | ❌ | ✅ | ⚠ detected | 🔧 sitemap watcher 維持 (RSS 不在) or Web Feed 化検討 |
| `lookout` | ❌ | ✅ | ⚠ detected | 🔧 sitemap watcher 維持 (RSS 不在) or Web Feed 化検討 |
| `ncsc_nz` | ❌ | — | — | ⚙ Web Feed pilot 候補 (RSS / sitemap 共になし) |
| `nicter_blog` | ✅ | ✅ | — | ✅ **Inoreader RSS 購読追加** (1 候補) |
| `nozomi` | ❌ | ✅ | ⚠ detected | 🔧 sitemap watcher 維持 (RSS 不在) or Web Feed 化検討 |
| `orf_india` | ❌ | ✅ | ⚠ detected | 🔧 sitemap watcher 維持 (RSS 不在) or Web Feed 化検討 |
| `wilson_center` | ❌ | ✅ | — | 🔧 sitemap watcher 維持 (RSS 不在) or Web Feed 化検討 |
| `nicter_report` | ❌ | — | — | ⚙ Web Feed pilot 候補 (RSS / sitemap 共になし) |
| `lac_watch` | ✅ | — | — | ✅ **Inoreader RSS 購読追加** (1 候補) |
| `north_38` | ❌ | — | 🚧 block | 🚧 Cloudflare ブロック → 自前 watcher 維持 |
| `project_zero` | ✅ | — | — | ✅ **Inoreader RSS 購読追加** (1 候補) |

## 詳細

### `acled` — https://acleddata.com/

- RSS: 発見できず
- sitemap: https://acleddata.com/sitemap.xml
- Cloudflare: detected
- 推奨: 🔧 sitemap watcher 維持 (RSS 不在) or Web Feed 化検討

### `bsi_germany` — https://www.bsi.bund.de/

- RSS: 発見できず
- sitemap: —
- Cloudflare: absent
- 推奨: ⚙ Web Feed pilot 候補 (RSS / sitemap 共になし)

### `ccdcoe` — https://ccdcoe.org/

- RSS: 発見できず
- sitemap: https://ccdcoe.org/sitemap.xml
- Cloudflare: detected
- 推奨: 🔧 sitemap watcher 維持 (RSS 不在) or Web Feed 化検討

### `csa_singapore` — https://www.csa.gov.sg/

- RSS: 発見できず
- sitemap: https://www.csa.gov.sg/sitemap.xml
- Cloudflare: absent
- 推奨: 🔧 sitemap watcher 維持 (RSS 不在) or Web Feed 化検討

### `enisa` — https://www.enisa.europa.eu/

- RSS: 発見できず
- sitemap: https://www.enisa.europa.eu/sitemap.xml
- Cloudflare: absent
- 推奨: 🔧 sitemap watcher 維持 (RSS 不在) or Web Feed 化検討

### `hudson` — https://www.hudson.org/

- RSS URLs:
  - `https://www.hudson.org/rss.xml`
- Recent 5 items:
  - Is Belarus About to Enter the Russian War?
  - Interpretations of the Trump–Xi Summit
  - The Historic Indictment of Raul Castro
  - Drones Helping in Hormuz
  - America’s Digital Blind Spot: Why the Clarity Act Is a National Security Imperative
- sitemap: https://www.hudson.org/sitemap.xml
- Cloudflare: absent
- 推奨: ✅ **Inoreader RSS 購読追加** (1 候補)

### `ifri` — https://www.ifri.org/

- RSS URLs:
  - `https://www.ifri.org/rss.xml`
- Recent 5 items:
  - Donald Trump, enfin rattrapé par la justice?
  - Rencontre avec Tidjane Thiam : Impact du contexte macroéconomique sur les marchés émergents
  - Boko Haram dans la région de l’extrême-Nord du Cameroun : L’arbre qui cache la forêt
  - Les villes africaines peuvent-elles être un moteur de développement économique pour l’Afrique ?
  - Lapidation au Nigeria : «La radicalité religieuse, seule boussole» d'une partie de la population musulmane
- sitemap: https://www.ifri.org/sitemap.xml
- Cloudflare: detected
- 推奨: ✅ **Inoreader RSS 購読追加** (1 候補)

### `ipa` — https://www.ipa.go.jp/

- RSS: 発見できず
- sitemap: https://www.ipa.go.jp/sitemap.xml
- Cloudflare: absent
- 推奨: 🔧 sitemap watcher 維持 (RSS 不在) or Web Feed 化検討

### `isw` — https://understandingwar.org/

- RSS: 発見できず
- sitemap: https://understandingwar.org/sitemap.xml
- Cloudflare: detected
- 推奨: 🔧 sitemap watcher 維持 (RSS 不在) or Web Feed 化検討

### `lookout` — https://www.lookout.com/

- RSS: 発見できず
- sitemap: https://www.lookout.com/sitemap.xml
- Cloudflare: detected
- 推奨: 🔧 sitemap watcher 維持 (RSS 不在) or Web Feed 化検討

### `ncsc_nz` — https://www.ncsc.govt.nz/

- RSS: 発見できず
- sitemap: —
- Cloudflare: absent
- 推奨: ⚙ Web Feed pilot 候補 (RSS / sitemap 共になし)

### `nicter_blog` — https://blog.nicter.jp/

- RSS URLs:
  - `https://blog.nicter.jp/index.xml`
- Recent 5 items:
  - EthereumとSolanaで名前解決するマルウェアによるDDoS攻撃
  - NICTER観測統計 - 2025年10月～12月
  - Xiongmai DVR の既知の脆弱性を悪用したレジデンシャルプロキシ化事例の観測
  - 修正された ASUS 製 WiFi ルーターの AiCloud 機能の脆弱性について
  - 暗号通貨のマイニングをするRondoDox
- sitemap: https://blog.nicter.jp/sitemap.xml
- Cloudflare: absent
- 推奨: ✅ **Inoreader RSS 購読追加** (1 候補)

### `nozomi` — https://www.nozominetworks.com/

- RSS: 発見できず
- sitemap: https://www.nozominetworks.com/sitemap.xml
- Cloudflare: detected
- 推奨: 🔧 sitemap watcher 維持 (RSS 不在) or Web Feed 化検討

### `orf_india` — https://www.orfonline.org/

- RSS: 発見できず
- sitemap: https://www.orfonline.org/sitemap.xml
- Cloudflare: detected
- 推奨: 🔧 sitemap watcher 維持 (RSS 不在) or Web Feed 化検討

### `wilson_center` — https://www.wilsoncenter.org/

- RSS: 発見できず
- sitemap: https://www.wilsoncenter.org/sitemap.xml
- Cloudflare: absent
- 推奨: 🔧 sitemap watcher 維持 (RSS 不在) or Web Feed 化検討

### `nicter_report` — https://www.nicter.jp/

- RSS: 発見できず
- sitemap: —
- Cloudflare: absent
- 推奨: ⚙ Web Feed pilot 候補 (RSS / sitemap 共になし)

### `lac_watch` — https://www.lac.co.jp/lacwatch/

- RSS URLs:
  - `https://www.lac.co.jp/lacwatch/feed.xml`
- Recent 5 items:
  - OSSサプライチェーン汚染の連鎖：今起きている異変
  - &quot;すごうで 2025&quot; レポート
  - &quot;すごうで 2025&quot;の活動
  - 標的型攻撃の対策はどう進める？攻撃の進行プロセスを踏まえた多層防御で最新の脅威から自社を守る
  - DLPとは？情報漏えい対策に必要な仕組みや機能、メリットを分かりやすく解説
- sitemap: —
- Cloudflare: absent
- 推奨: ✅ **Inoreader RSS 購読追加** (1 候補)

### `north_38` — https://www.38north.org/

- RSS: 発見できず
- sitemap: —
- Cloudflare: blocking
- 推奨: 🚧 Cloudflare ブロック → 自前 watcher 維持

### `project_zero` — https://projectzero.google/

- RSS URLs:
  - `https://projectzero.google/feed.xml`
- Recent 5 items:
  - A 0-click exploit chain for the Pixel 10: When a Door Closes, a Window Opens
  - On the Effectiveness of Mutational Grammar Fuzzing
  - A Deep Dive into the GetProcessHandleFromHwnd API
  - Bypassing Administrator Protection by Abusing UI Access
  - Breaking the Sound Barrier, Part II: Exploiting CVE-2024-54529
- sitemap: —
- Cloudflare: absent
- 推奨: ✅ **Inoreader RSS 購読追加** (1 候補)

