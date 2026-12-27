// 健全性の所見 (M3) パネル。OperationsTab (/app/intel/operations) の先頭に表示する。

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ackHealthFinding,
  fetchHealthFindings,
  resolveHealthFinding,
  type HealthFindingItem,
} from "../api/pages";
import { canEditOperationalConfig, useRuntimeFlags } from "../hooks/useRuntimeFlags";
import { QueryState } from "./QueryState";
import { THEAD } from "./tableChrome";

const SEVERITY_JA: Record<HealthFindingItem["severity"], string> = {
  critical: "重大",
  warn: "注意",
  info: "情報",
};

const SEVERITY_TONE: Record<HealthFindingItem["severity"], string> = {
  critical: "bg-danger-soft text-danger",
  warn: "bg-warning-soft text-warning",
  info: "bg-surface-3 text-fg-muted",
};

function isAcked(item: HealthFindingItem): boolean {
  if (!item.ack_until) return false;
  const ts = Date.parse(item.ack_until);
  return Number.isFinite(ts) && ts > Date.now();
}

export function HealthFindingsPanel() {
  const qc = useQueryClient();
  const flags = useRuntimeFlags();
  const canEdit = canEditOperationalConfig(flags);

  const query = useQuery({
    queryKey: ["health-findings", "open"],
    queryFn: () => fetchHealthFindings("open"),
  });

  const ackMut = useMutation({
    mutationFn: (key: string) => ackHealthFinding(key, 7, ""),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["health-findings"] });
    },
  });

  const resolveMut = useMutation({
    mutationFn: (key: string) => resolveHealthFinding(key),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["health-findings"] });
    },
  });

  const busy = ackMut.isPending || resolveMut.isPending;

  return (
    <div className="bg-surface-1 border border-border-subtle rounded-lg overflow-hidden">
      <div className="px-4 py-2.5 border-b border-border-subtle flex justify-between items-center gap-2">
        <h3 className="m-0 text-md font-semibold text-fg">健全性の所見</h3>
        <span className="text-fg-subtle text-xs">
          未解消の異常と継続日数 (確認済み・手動クローズ)
        </span>
      </div>

      <QueryState
        query={query}
        what="健全性の所見"
        isEmpty={(d) => d.items.length === 0}
        emptyText="未解消の所見はありません"
      >
        {(data) => (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className={THEAD}>
                <tr>
                  <th className="text-left px-4 py-2 w-20">重要度</th>
                  <th className="text-left px-4 py-2">内容</th>
                  <th className="text-right px-4 py-2 w-20">日数</th>
                  {canEdit && <th className="text-right px-4 py-2 w-48">操作</th>}
                </tr>
              </thead>
              <tbody>
                {data.items.map((item) => {
                  const acked = isAcked(item);
                  return (
                    <tr
                      key={item.key}
                      className={`border-t border-border-subtle ${acked ? "opacity-65" : ""}`}
                    >
                      <td className="px-4 py-2 align-top">
                        <span
                          className={`inline-block text-xs px-2 py-0.5 rounded font-semibold ${
                            SEVERITY_TONE[item.severity]
                          }`}
                        >
                          {SEVERITY_JA[item.severity]}
                        </span>
                      </td>
                      <td className="px-4 py-2 align-top">
                        <div className="text-fg text-xs font-medium">{item.title}</div>
                        <div className="text-fg-subtle text-[11px] font-mono mt-0.5 flex flex-wrap items-center gap-2">
                          <span>{item.key}</span>
                          {acked && (
                            <span className="px-1.5 py-0.2 rounded bg-surface-3 text-fg-muted font-sans">
                              確認済み
                            </span>
                          )}
                          {item.reopen_count > 0 && (
                            <span className="font-sans">再発 {item.reopen_count} 回</span>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-2 align-top text-right text-fg tnum text-xs whitespace-nowrap">
                        {Math.max(0, item.age_days)} 日
                      </td>
                      {canEdit && (
                        <td className="px-4 py-2 align-top text-right whitespace-nowrap">
                          <div className="inline-flex items-center gap-1.5">
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => ackMut.mutate(item.key)}
                              className="rounded border border-border-default bg-surface-2 px-2 py-1 text-xs text-fg hover:bg-surface-3 disabled:opacity-50"
                            >
                              7 日確認済みにする
                            </button>
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => resolveMut.mutate(item.key)}
                              className="rounded border border-border-default bg-surface-2 px-2 py-1 text-xs text-fg-muted hover:bg-surface-3 disabled:opacity-50"
                            >
                              閉じる
                            </button>
                          </div>
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </QueryState>
    </div>
  );
}
