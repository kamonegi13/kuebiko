// 「アクター」統合ワークスペース (/app/intel/threats)。
// 同一の actor_id 母集団 (349 体、休眠含む) を 2 モードで扱う:
//   - トリアージ (既定): 左レール (脅威度/変化) + 観測・Diamond・TTP・IOC・行動史
//   - 全件表: 旧アクター辞書の棚卸し表 / カード一覧 (MITRE 未レビューは設定へ案内)
// 脅威マップは別軸 (ランサム台帳・地政学中心) のため独立ページ (/app/map) とし、
// 相互リンク (threatMapHref ↔ アクター詳細ドロワー) で往復する。
import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import { useFilters } from "../state/filters";
import { useWebSocket } from "../hooks/useWebSocket";
import { pageContainer } from "../components/Page";
import {
  Chip,
  ControlBar,
  FamilySelect,
  NationSelect,
  Seg,
  TIMES,
} from "../components/Shell";
import { DiscoveryPanel } from "../components/DiscoveryPanel";
import { QueryError } from "../components/QueryState";
import { ThreatsTab } from "../components/tabs/ThreatsTab";
import { threatMapHref } from "../utils/intelNav";
import { ActorsPage } from "./ActorsPage";

type ActorListMode = "rail" | "table";

const LIST_MODE_ITEMS: { v: ActorListMode; label: string }[] = [
  { v: "rail", label: "トリアージ" },
  { v: "table", label: "全件表" },
];

function parseInitialParams(): { mode: ActorListMode; actorId: string | null } {
  if (typeof window === "undefined") {
    return { mode: "rail", actorId: null };
  }
  const sp = new URLSearchParams(window.location.search);
  const mode: ActorListMode = sp.get("mode") === "table" ? "table" : "rail";
  const actorId = sp.get("actor") || null;
  return { mode, actorId };
}

export function ThreatsPage() {
  const f = useFilters();
  const qc = useQueryClient();
  const initial = parseInitialParams();
  const [mode, setMode] = useState<ActorListMode>(initial.mode);

  useEffect(() => {
    if (initial.actorId) {
      f.selectActor(initial.actorId);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const sp = new URLSearchParams(window.location.search);
    if (mode === "table") sp.set("mode", "table");
    else sp.delete("mode");
    sp.delete("actor");
    sp.delete("view");
    const qs = sp.toString();
    const nextUrl = qs
      ? `${window.location.pathname}?${qs}${window.location.hash}`
      : `${window.location.pathname}${window.location.hash}`;
    if (`${window.location.pathname}${window.location.search}${window.location.hash}` !== nextUrl) {
      window.history.replaceState(null, "", nextUrl);
    }
  }, [mode]);

  const snapshotQuery = useQuery({
    queryKey: ["snapshot", f.time, f.nation, f.family, f.japan_only, f.high_only, f.search],
    queryFn: () =>
      api.snapshot({
        time: f.time,
        nation: f.nation,
        family: f.family,
        japan_only: f.japan_only,
        high_only: f.high_only,
        search: f.search,
      }),
    enabled: mode === "rail",
  });
  const snapshot = snapshotQuery.data;
  const isStatic = import.meta.env.VITE_MIRROR === "1";

  useWebSocket((ev) => {
    if (ev.type === "article_posted" || ev.type === "actor_new" || ev.type === "spike_alert") {
      qc.invalidateQueries({ queryKey: ["snapshot"] });
      qc.invalidateQueries({ queryKey: ["threats"] });
    }
  });

  const families = snapshot?.families || {};
  const nations = snapshot?.nations || [];

  const handleOpenActor = (actorId: string) => {
    f.selectActor(actorId);
    setMode("rail");
  };

  return (
    <div className="flex flex-col" data-has-control-bar="">
      <ControlBar>
        <Seg items={LIST_MODE_ITEMS} value={mode} onChange={setMode} />
        {mode === "rail" && (
          <>
            <Seg items={TIMES} value={f.time} onChange={(v) => f.setFilter("time", v)} />
            <NationSelect f={f} nations={nations} />
            <FamilySelect f={f} families={families} />
            {!isStatic && (
              <>
                <Chip on={f.japan_only} onClick={() => f.toggleChip("japan_only")}>JP</Chip>
                <Chip on={f.high_only} onClick={() => f.toggleChip("high_only")}>高</Chip>
              </>
            )}
            <span className="ml-auto text-[12.5px] tnum text-fg-subtle bg-surface-2 border border-border-subtle rounded-md h-7 leading-7 px-2">
              系統 <span className="text-fg font-semibold">{Object.keys(families).length}</span>
            </span>
          </>
        )}
      </ControlBar>

      <div className={`${pageContainer("wide")} space-y-2`}>
        {mode === "rail" && snapshotQuery.error && !snapshot && (
          <div className="pt-2">
            <QueryError
              what="アクターの概況"
              error={snapshotQuery.error}
              onRetry={() => void snapshotQuery.refetch()}
            />
          </div>
        )}
        <div className="animate-fade-in pt-1 min-h-[480px]">
          {mode === "rail" ? (
            <ThreatsTab
              actorLookup={snapshot?.actor_lookup || {}}
              onOpenMap={(actorId, timeDays) => {
                window.location.href = threatMapHref(actorId, timeDays);
              }}
            />
          ) : (
            <ActorsPage
              embedded
              onSelectActor={(actor) => handleOpenActor(actor.id)}
            />
          )}
        </div>
        {mode === "rail" && snapshot && <DiscoveryPanel snapshot={snapshot} />}
      </div>
    </div>
  );
}
