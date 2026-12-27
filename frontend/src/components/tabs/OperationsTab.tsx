// Operations tab — inline 化 (Phase Diamond verify-fix)。
// taxonomy_review / editorial_quality を sub-tab 形式で同 tab 内で完結させる。

import { useFilters } from "../../state/filters";
import { HealthFindingsPanel } from "../HealthFindingsPanel";
import { TaxonomyView } from "./operations/TaxonomyView";
import { EditorialView } from "./operations/EditorialView";
import { TuningLabelsCard } from "./operations/TuningLabelsCard";

export function OperationsTab() {
  const f = useFilters();

  return (
    <div className="space-y-3">
      <div className="px-1">
        <h3 className="m-0 mb-1 text-lg font-bold text-fg tracking-tight">運用</h3>
        <div className="text-fg-muted text-sm">分類語彙・アクター別名・論調の運用観察と手動確認</div>
      </div>

      {/* 健全性の所見 (M3): 未解消の異常・継続日数・確認済み/閉じる */}
      <HealthFindingsPanel />

      {/* 遅延正解ラベル (凍結資産) と goldset 切替評価の常設カード */}
      <TuningLabelsCard />

      {/* サブビュー切替 (Taxonomy / Editorial) は上部コントロールバー (Shell) が担う。 */}
      {/* Active sub-view */}
      <div className="animate-fade-in pt-1">
        {f.op === "taxonomy" && <TaxonomyView />}
        {f.op === "editorial" && <EditorialView />}
      </div>
    </div>
  );
}
