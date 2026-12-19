// 「脅威」統合ワークスペース (/app/intel/threats)。
// 旧 3 画面 (脅威アクター / 脅威マップ / アクター辞書) を 1 画面へ統合:
//   - アクター (既定): 「トリアージ (左レール+詳細)」と「全件表 (棚卸し表/カード)」を切替
//   - マップ: ビューポート固定の地理可視化 (?actor= / ?days= で相互連動)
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
import { ThreatsTab } from "../components/tabs/ThreatsTab";
import { ActorsPage } from "./ActorsPage";
import { MapPage } from "./MapPage";

type ThreatView = "actors" | "map";
type ActorListMode = "rail" | "table";

const VIEW_ITEMS: { v: ThreatView; label: string }[] = [
  { v: "actors", label: "アクター" },
  { v: "map", label: "マップ" },
];

const LIST_MODE_ITEMS: { v: ActorListMode; label: string }[] = [
  { v: "rail", label: "トリアージ" },
  { v: "table", label: "全件表" },
];

function parseInitialParams(): {
  view: ThreatView;
  mode: ActorListMode;
  actorId: string | null;
} {
  if (typeof window === "undefined") {
    return { view: "actors", mode: "rail", actorId: null };
  }
  const sp = new URLSearchParams(window.location.search);
  const view: ThreatView = sp.get("view") === "map" ? "map" : "actors";
  const mode: ActorListMode = sp.get("mode") === "table" ? "table" : "rail";
  const actorId = sp.get("actor") || null;
  return { view, mode, actorId };
}

export function ThreatsPage() {
  const f = useFilters();
  const qc = useQueryClient();
  const initial = parseInitialParams();
  const [view, setView] = useState<ThreatView>(initial.view);
  const [mode, setMode] = useState<ActorListMode>(initial.mode);
  const [mapActorId, setMapActorId] = useState<string | undefined>(() =>
    initial.view === "map" && initial.actorId ? initial.actorId : undefined,
  );

  // ?actor=<id> (旧 /app/actors?actor=<id> や他画面からの転送) を初回に選択へ反映
  useEffect(() => {
    if (initial.view === "actors" && initial.actorId) {
      f.selectActor(initial.actorId);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const sp = new URLSearchParams(window.location.search);
    if (view === "actors") sp.delete("view");
    else sp.set("view", view);
    if (view === "actors" && mode === "table") sp.set("mode", "table");
    else sp.delete("mode");
    if (view === "map" && mapActorId) sp.set("actor", mapActorId);
    else if (view === "actors") sp.delete("actor");
    const qs = sp.toString();
    const nextUrl = qs
      ? `${window.location.pathname}?${qs}${window.location.hash}`
      : `${window.location.pathname}${window.location.hash}`;
    if (`${window.location.pathname}${window.location.search}${window.location.hash}` !== nextUrl) {
      window.history.replaceState(null, "", nextUrl);
    }
  }, [view, mode, mapActorId]);

  const { data: snapshot } = useQuery({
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
    enabled: view === "actors" && mode === "rail",
  });

  useWebSocket((ev) => {
    if (ev.type === "article_posted" || ev.type === "actor_new" || ev.type === "spike_alert") {
      qc.invalidateQueries({ queryKey: ["snapshot"] });
      qc.invalidateQueries({ queryKey: ["threats"] });
    }
  });

  const families = snapshot?.families || {};
  const nations = snapshot?.nations || [];

  const handleOpenMap = (actorId: string) => {
    setMapActorId(actorId);
    setView("map");
  };

  const handleOpenActor = (actorId: string) => {
    f.selectActor(actorId);
    setMode("rail");
    setView("actors");
  };

  return (
    <div className="flex flex-col">
      <ControlBar>
        <Seg items={VIEW_ITEMS} value={view} onChange={setView} />
        {view === "actors" && (
          <Seg items={LIST_MODE_ITEMS} value={mode} onChange={setMode} />
        )}
        {view === "actors" && mode === "rail" && (
          <>
            <Seg items={TIMES} value={f.time} onChange={(v) => f.setFilter("time", v)} />
            <NationSelect f={f} nations={nations} />
            <FamilySelect f={f} families={families} />
            <Chip on={f.japan_only} onClick={() => f.toggleChip("japan_only")}>JP</Chip>
            <Chip on={f.high_only} onClick={() => f.toggleChip("high_only")}>高</Chip>
            <span className="ml-auto text-[12.5px] tnum text-fg-subtle bg-surface-2 border border-border-subtle rounded-md h-7 leading-7 px-2">
              系統 <span className="text-fg font-semibold">{Object.keys(families).length}</span>
            </span>
          </>
        )}
      </ControlBar>

      {view === "map" ? (
        <MapPage
          embedded
          initialActorId={mapActorId}
          onOpenActor={handleOpenActor}
        />
      ) : (
        <div className={`${pageContainer("wide")} space-y-2`}>
          <div className="animate-fade-in pt-1 min-h-[480px]">
            {mode === "rail" ? (
              <ThreatsTab
                actorLookup={snapshot?.actor_lookup || {}}
                onOpenMap={handleOpenMap}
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
      )}
    </div>
  );
}
