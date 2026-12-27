// アクター辞書の定義管理 — 設定【定義】タブ (S7)。
//
// 配置基準 (CLAUDE.md §11):「専用ページは閲覧のみ、定義の変更は設定カテゴリ」。
// `/app/actors` (アクター辞書) と脅威アクター面は**閲覧**に専念し、canonical・別名・
// 国・スポンサー等の**定義の変更**はここに集約する。
//
// ⚠ **編集フォーム自体は動かさず載せ替えるだけ**にする。辞書には identity 8 原則
// (id 不変 / merge = redirect 墓標) と alias 衝突検証があり、フォームの中身に手を
// 入れると検証を壊す危険がある (`src/cti/actor_editor.py` が核心)。
//
// 移設の 3 要件 (docs/settings_consolidation_plan.md §4):
//   ①効果  … 保存時の alias 衝突検証 (400 で拒否) が担う
//   ②参照関係 … used_by_pirs (この別名を変えると名指しが外れる SIR)
//   ③成績  … 言及記事数は閲覧面 (脅威アクター) が持つ
import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, Pencil, RefreshCw } from "lucide-react";

import { pagesApi, type ActorRecord } from "../../api/pages";
import { useCapability } from "../../hooks/useCapability";
import { Drawer } from "../../components/Drawer";
import { ActorEditForm } from "../actors/ActorDetail";
import { ActorSyncPanel } from "../actors/ActorSyncPanel";
import { QueryError } from "../../components/QueryState";

export function ActorDictionaryView() {
  const cap = useCapability();
  const qc = useQueryClient();
  const actorsQ = useQuery({ queryKey: ["actors"], queryFn: () => pagesApi.getActors() });
  const { data, isLoading } = actorsQ;
  const syncQ = useQuery({
    queryKey: ["actor-sync"],
    queryFn: () => pagesApi.getActorSync(),
    enabled: cap.canSeeOpsPages,
  });
  const { data: sync } = syncQ;
  const [editing, setEditing] = useState<ActorRecord | null>(null);
  const [syncOpen, setSyncOpen] = useState(false);
  const [filter, setFilter] = useState("");

  const actors = useMemo(() => {
    const all = data?.actors ?? [];
    const q = filter.trim().toLowerCase();
    if (!q) return all;
    return all.filter(
      (a) =>
        a.canonical.toLowerCase().includes(q) ||
        a.id.toLowerCase().includes(q) ||
        (a.aliases ?? []).some((x) => x.toLowerCase().includes(q)),
    );
  }, [data, filter]);

  if (isLoading) return <div className="text-sm text-fg-subtle">読み込み中…</div>;
  if (actorsQ.error && !data) {
    return <QueryError what="アクター辞書" error={actorsQ.error} onRetry={() => void actorsQ.refetch()} />;
  }

  if (editing) {
    return (
      <div className="space-y-3">
        <button
          onClick={() => setEditing(null)}
          className="text-xs text-fg-muted hover:text-fg"
        >
          ← 辞書一覧へ
        </button>
        <ActorEditForm
          actor={editing}
          families={data?.families ?? []}
          readOnly={false}
          onSaved={() => {
            qc.invalidateQueries({ queryKey: ["actors"] });
            setEditing(null);
          }}
          onCancel={() => setEditing(null)}
        />
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div className="flex items-center gap-3 flex-wrap">
          <h3 className="m-0 text-lg font-bold text-fg tracking-tight">アクター辞書</h3>
          <span className="text-xs text-fg-subtle">{actors.length} 件</span>
          <a
            href="/app/intel/threats?mode=table"
            className="inline-flex items-center gap-1 text-xs text-fg-muted hover:text-accent"
          >
            <ExternalLink className="h-3.5 w-3.5" />
            脅威評価・活動を見る
          </a>
          {sync && (
            <button
              type="button"
              onClick={() => setSyncOpen(true)}
              className={`inline-flex items-center gap-1 px-2.5 py-1 rounded text-xs cursor-pointer ${
                sync.pending_count > 0
                  ? "font-medium bg-accent-subtle text-accent border border-accent hover:bg-accent hover:text-white"
                  : "text-fg-subtle border border-border-subtle hover:text-fg-muted"
              }`}
              title="MITRE 同期の状態・承認待ち提案を確認"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              {sync.pending_count > 0
                ? `MITRE 同期レビュー待ち ${sync.pending_count} 件`
                : `MITRE 同期済 ${sync.synced_actors}/${sync.total_actors}`}
            </button>
          )}
        </div>
        <input
          type="search"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="名前・別名で検索"
          className="bg-surface-2 border border-border-subtle rounded px-2 py-1.5 text-sm text-fg w-48"
        />
      </div>

      <p className="m-0 text-sm text-fg-muted">
        別名を変えると、そのアクターを**名指ししている SIR** の該当が静かに外れる。
        下の「参照 SIR」を確認してから編集する。
      </p>

      <div className="space-y-1.5">
        {actors.map((a) => (
          <div
            key={a.id}
            className="bg-surface-1 border border-border-subtle rounded p-2.5 flex items-start justify-between gap-3"
          >
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="text-sm font-semibold text-fg">{a.canonical}</span>
                <span className="font-mono text-[11px] text-fg-subtle">{a.id}</span>
                {a.nation && (
                  <span className="text-[11px] text-fg-subtle border border-border-default rounded px-1">
                    {a.nation}
                  </span>
                )}
              </div>
              <div className="mt-0.5 text-[12px] text-fg-subtle">
                別名 {(a.aliases ?? []).length} 件
                {a.used_by_pirs && a.used_by_pirs.length > 0 ? (
                  <> · 参照 SIR: {a.used_by_pirs.join(", ")}</>
                ) : (
                  <> · 参照 SIR なし</>
                )}
              </div>
            </div>
            <button
              onClick={() => setEditing(a)}
              className="shrink-0 inline-flex items-center gap-1 text-xs text-fg-muted hover:text-accent border border-border-subtle rounded px-2 py-1"
            >
              <Pencil className="h-3.5 w-3.5" /> 編集
            </button>
          </div>
        ))}
      </div>

      <Drawer isOpen={syncOpen} onClose={() => setSyncOpen(false)} title="MITRE 同期レビュー">
        {syncOpen && <ActorSyncPanel readOnly={false} />}
      </Drawer>
    </div>
  );
}
