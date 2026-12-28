// Operations tab — 健全性所見・遅延正解ラベル・論調レビュー。

import { HealthFindingsPanel } from "../HealthFindingsPanel";
import { EditorialView } from "./operations/EditorialView";
import { TuningLabelsCard } from "./operations/TuningLabelsCard";

export function OperationsTab() {
  return (
    <div className="space-y-3">
      <div className="px-1">
        <h3 className="m-0 mb-1 text-lg font-bold text-fg tracking-tight">運用</h3>
        <div className="text-fg-muted text-sm">アクター別名・論調の運用観察と手動確認</div>
      </div>

      {/* 健全性の所見 (M3): 未解消の異常・継続日数・確認済み/閉じる */}
      <HealthFindingsPanel />

      {/* 遅延正解ラベル (凍結資産) と goldset 切替評価の常設カード */}
      <TuningLabelsCard />

      <div className="animate-fade-in pt-1">
        <EditorialView />
      </div>
    </div>
  );
}
