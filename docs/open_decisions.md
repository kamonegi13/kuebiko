# 未決の判断一覧 (Open Decisions)

> 運用・設計の文書に散らばっていた**利用者の判断待ち**を 1 か所に集約した一覧 (RP-22)。
> 実行タスクと期日管理の唯一の SSoT は [04_master_worklist_by_phase.md](design/north_star_master/04_master_worklist_by_phase.md)。
> 決まったらこの表から行を消し、元の文書と統合ロードマップに結果を記録する。
> `docs/design/coherence_1227/04_decisions.md` および flags `FL-01` / `FL-08` で決定済みの事項は載せない。

| 日付 | 問い | 対応タスク / 推奨 | 元の文書 |
|---|---|---|---|
| 2026-11-18 | 台帳の意味的根拠付け (semantic grounding) を実装するか | **`P4-08`**: Phase 4 収束後の O4 盲検で最終判定 | [ledger_semantic_grounding_design.md](ledger_semantic_grounding_design.md) |
| 2026-11-28 | 事象同一性 v3 の読み取り変更 (`event_identity_reading_v3`) を採用するか | **`P4-04`**: L2 単一エンジン統合時に要否を再判定 | [event_identity_reading_v3_proposal.md](event_identity_reading_v3_proposal.md) |
| 2026-11-28 | 重複排除ルール I-4 を確定ラインで再確認・適用するか | **`P4-04`**: L2 統合時に replay 偽陽性 0 を確かめて判定 | [replay_prereg/dedup_rule_i2_i4.md](replay_prereg/dedup_rule_i2_i4.md) |
| 2026-12-13 | `vuln_notability` P1 (`kev_rederive_shadow`) の本番昇格・通知可否 | **`P4-01b`**: 蓄積済 shadow から 40 件人手確認し適合 >=0.9 で判定（`P1-10` 残件を移管） | [replay_prereg/vuln_notability_1213.md](replay_prereg/vuln_notability_1213.md) |
| 2026-12-28 | ローカル KB (`kb_entities` 等) の Stage 2 展開 (`KB_PROMPT_FACT_CARD_STEPS` 等) | **`P4-02c` / `P4-06a` / `G-0228`**: Stage 1 完了 (`2be39a22`)。`local_kb` 救済 0/11 原因分析と `geo_*` 同等性比較の上で Stage 2 範囲を確定 | [design/local_kb_world_knowledge/README.md](design/local_kb_world_knowledge/README.md) |
| 2026-12-30 | 全 35+ LLM ステップ適正化 & North Star 統合（Phase 4 骨格収束） | **`04_master_worklist_by_phase.md`**: Phase 0–3・Hardening・公開面/Phase 2a 完了済。全残件・期日ゲートを統合マスターへ一本化済 | [design/north_star_master/04_master_worklist_by_phase.md](design/north_star_master/04_master_worklist_by_phase.md) |
| 2027-01-01 | 弱規則のみで 30 日超延命している `active` 情勢 99 件 (M14) を休眠化するか | **`P4-01a`**: 事前点検（対象 99 件の重要案件有無確認）後に休眠化/維持を確定（`P4-04`/`P4-08` 前提） | [design/north_star_master/04_master_worklist_by_phase.md](design/north_star_master/04_master_worklist_by_phase.md) |
| 2027-01-01 | `kuebiko-sft:s26r` の例外期限 (`2027-02-28`) 後の `fast`/`reasoning` 戻し先をどうするか | **`G-0228`**: `P2-GATE` 案 1 で `s28` 凍結中のため、① 1 世代前戻し先ルールの恒久化、② `gemma4:26b` へ切替＋`s26r` 削除、のいずれかを期限前に確定 | [design/north_star_master/04_master_worklist_by_phase.md](design/north_star_master/04_master_worklist_by_phase.md) |
| 2027-01-01 | 記事本文 (`articles.body`) の保持期間方針 (`BODY_PURGE_DAYS` 停止中) | **`P4-08`**: 容量監視付き無期限保持を正式決定するか、保持日数を設定するか最終確認 | [design/north_star_master/00_overview.md](design/north_star_master/00_overview.md) |

> **クローズ済履歴**:
> - **2026-12-31 (Phase 0-13b, 14 件)**: 精度目標確定 (`north_star_kpi_rules.md` へ一本化)、全体構造再設計・機能整理残件・s27 教師計画・PIR 階層/ブリーフ/概念 LLM 判定・`geo_leadlag`・埋め込み候補しきい値・`O3-ALERT-REPLAY`・`cnru_translate`・`thin_body_s`・`triage_value_probe`・§11 台帳掃除。
> - **2027-01-01 (Phase 2a & 計画統合)**:
>   - `per_org_record` v5 採否 (`2026-12-12`): `article_victims` として毎時ジョブ (`86358c8c`)・Tier0 公開安全ゲート (`778874a2`) へ本番導入済としてクローズ。後続の C1–C7 昇格・`local_kb` 改善は統合ロードマップの **`P4-02b` / `P4-02c`** で追跡する。
>   - 7 旗（`PIR_FOCUS_CLAIM_GATE`, `TRANSLATE_RETAIN_LINES_V2`, `SUBJECT_HARM_GATE`, `EVENTNEWS_ISOLATED_MEMBER`, `EVENTNEWS_CAVEAT_ASOF`, `SUMMARY_EVENT_DATE_CHECK`, `LEDGER_REFRESH_GATE`）を 10 項目手順で完全撤去済。残余観測旗の期日・基準は `config/runtime_flags.yaml` および `04_master_worklist_by_phase.md` を SSoT とする。
