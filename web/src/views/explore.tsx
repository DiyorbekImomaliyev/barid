import { BedDouble, Cable, ChevronRight, CircleAlert, PanelRight, X } from "lucide-react";
import { Tabs } from "radix-ui";
import { Suspense, useEffect, useMemo, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router";

import { useFlags } from "@/app/flags";
import { setAsk, useAsk } from "@/components/ask-store";
import { ConnectionPaths } from "@/components/connection-paths";
import { ErrorBoundary } from "@/components/error-boundary";
import { LaneStrip } from "@/components/lane-strip";
import { StaleBanner } from "@/components/stale-banner";
import { PlayCaption } from "@/components/play-caption";
import { usePlay } from "@/components/use-play";
import { Button } from "@/components/ui/button";
import { IconButton } from "@/components/ui/icon-button";
import { EmptyState, Skeleton } from "@/components/ui/states";
import { InfoMark } from "@/components/ui/popover";
import { Segmented } from "@/components/ui/segmented";
import { isActive } from "@/data/episodes";
import { coldWhileEmptyAt, pickEpisode, useExplore, useHops } from "@/data/explore";
import { copyLastDay, runOnCopy, usePromise, weekTo } from "@/data/fields/ask-graph";
import { useCardDetail, useScreenReady } from "@/data/fields/today";
import { SITE } from "@/data/fields/bundle";
import { HOTEL_SITE } from "@/data/hotel";
import { buildingOf } from "@/data/model";
import { affectsLine, kindOf, type NodeKind } from "@/data/topology";
import { tempText, zoneReading } from "@/data/readings";
import { useSite } from "@/data/prefs";
import { useNow } from "@/data/time";
import { cn } from "@/lib/cn";
import { tokenNumber } from "@/lib/tokens";
import { DOCKED, useMedia } from "@/lib/use-media";
import type { Focus, ZoneValue } from "@/scene/contract";
import { buildSite } from "@/scene/layout";
import type { ViewLevel } from "@/scene/twin-scene";
import { TwinView } from "@/scene/twin-view";
import { StoreQuestions } from "@/views/agent-panel";
import { GraphWalk, WALK_LIMIT } from "@/views/graph-walk";
import { Connections } from "@/views/connections";
import { BuildingInspector, EquipmentInspector, FloorInspector, SiteInspector } from "@/views/inspector";
import { Scrubber } from "@/views/scrubber";

/** Docked, the side panel names the place and the camera bar moves between levels, so the crumbs show only undocked. */
function ViewToolbar({
  crumbs,
  dockButton,
  switcher,
}: {
  crumbs: { label: string; onClick?: () => void }[] | null;
  dockButton?: ReactNode;
  switcher?: ReactNode;
}) {
  return (
    <div className="flex h-(--view-toolbar-h) shrink-0 items-center gap-3 border-b border-border-subtle bg-bg px-4">
      <h1 className="type-heading-16 text-text">Explore</h1>
      {switcher}
      {/* The schematic note is an info mark outside the canvas. */}
      <InfoMark label="About this model">
        Schematic layout, not to scale. Buildings, floors and rooms come from the building graph; positions are drawn.
      </InfoMark>
      <nav aria-label="Selection" className="ml-auto flex min-w-0 items-center gap-1 type-copy-13 text-text-2">
        {(crumbs ?? []).map((c, i) => (
          <span key={c.label} className="flex min-w-0 items-center gap-1">
            {i > 0 ? <ChevronRight aria-hidden className="size-(--icon-sm) shrink-0 text-text-3" /> : null}
            {c.onClick && i < (crumbs ?? []).length - 1 ? (
              <button type="button" onClick={c.onClick} className="truncate rounded-(--radius-sm) hover:text-text hover:underline">
                {c.label}
              </button>
            ) : (
              <span className={cn("truncate", i === (crumbs ?? []).length - 1 && "text-text")}>{c.label}</span>
            )}
          </span>
        ))}
      </nav>
      {dockButton}
    </div>
  );
}

function ExploreReady() {
  const cs = useExplore();
  const { data, names } = cs;
  const flags = useFlags();
  // One time: the values and the tints in 3D are the readings of the hour that ends at the app time.
  const now = useNow(data);
  const tNow = now.t.getTime();
  const [params, setParams] = useSearchParams();
  const empty = cs.inbox.phase === "ready" && cs.needs.length === 0;
  const running = useMemo(() => cs.episodes.filter((e) => isActive(e, tNow)), [cs.episodes, tNow]);
  const site = useMemo(() => buildSite(data.campus, cs.twin), [data, cs.twin]);
  const floorOfZone = (z: string | undefined) => (z ? (data.campus.zones.find((x) => x.id === z)?.floor ?? null) : null);

  // One selection, held in the URL. Today's links name a card; a link without one opens on the first card that needs you
  // and is running. The finding may be an ended one, or one without a card.
  const floorParam = params.get("floor");
  const finding = pickEpisode(cs, params.get("finding"), floorParam, tNow);
  const card = finding?.card ?? null;
  const siteLevel = params.get("level") === "site";
  const findingFloor = finding ? (floorOfZone(finding.zones[0]) ?? finding.floors[0] ?? null) : null;
  const floor = siteLevel || floorParam === "none" ? null : (floorParam ?? findingFloor ?? (finding ? null : "LH-L1"));
  const zoneParam = params.get("zone");
  const zone = zoneParam && floorOfZone(zoneParam) === floor ? zoneParam : null;
  const buildingParam = params.get("building");
  const buildingId = floor
    ? (data.campus.floors.find((f) => f.id === floor)?.building ?? null)
    : siteLevel
      ? null
      : (buildingParam ?? finding?.building ?? "QA-DOH-LH");
  const level: ViewLevel = siteLevel ? "site" : floor ? "floor" : "building";
  // One selection, two views of the same object. `node` holds a plant, station, unit, timetable or room.
  const view = params.get("view") === "connections" ? "connections" : "3d";
  const node = params.get("node");
  const nodeKind = node ? kindOf(data.campus, node) : null;
  const equipment = node && nodeKind && nodeKind !== "room" && nodeKind !== "zone" ? node : null;

  // The top bar's "Ask Barid" and this tab are one state.
  const ask = useAsk();
  const tab = ask ? "agent" : "inspector";
  const tabParam = params.get("tab");
  useEffect(() => {
    if (tabParam === "agent") setAsk(true);
  }, [tabParam]);
  const setTab = (v: string) => {
    setAsk(v === "agent");
  };
  const docked = useMedia(DOCKED);
  const [dockOpen, setDockOpen] = useState(params.get("dock") === "open");
  const [hoverHop] = useState<number | null>(null);
  // "How is X connected to Y": the selected node, then the next one pressed.
  const [link, setLink] = useState<{ from: string; to: string | null; picking: boolean } | null>(null);

  // The finding's path from the cooling plant, read on the copy (`web_today_path`), the same steps Review plays.
  const detail = useCardDetail(card?.id ?? null);
  const steps = detail.phase === "ready" ? detail.value.path : null;
  const hops = useHops(card?.item, steps);
  const play = usePlay(hops.length);

  const update = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(patch)) {
      if (v === null) next.delete(k);
      else next.set(k, v);
    }
    setParams(next, { replace: true });
  };
  const selectFinding = (id: string) => {
    const f = cs.episodes.find((x) => x.id === id);
    play.stop();
    update({
      finding: id,
      floor: f ? (floorOfZone(f.zones[0]) ?? f.floors[0] ?? null) : null,
      zone: null,
      level: null,
      building: null,
      node: null,
    });
    setTab("inspector");
  };
  const selectPlace = (f: string | null, b: string | null) => {
    update({ floor: f ?? "none", building: f ? null : b, level: !f && !b ? "site" : null, zone: null, node: null });
    setTab("inspector");
    if (f) setDockOpen(true);
  };
  const selectZone = (z: string | null) => {
    if (!z) {
      update({ zone: null, node: null });
      return;
    }
    const owner = finding?.zones.includes(z) ? finding : cs.episodes.find((f) => f.zones.includes(z) && isActive(f, tNow));
    update({ zone: z, node: null, floor: floorOfZone(z), level: null, ...(owner ? { finding: owner.id } : {}) });
    setTab("inspector");
    setDockOpen(true);
  };

  const focus: Focus | null = finding
    ? {
        id: finding.id,
        status: finding.status,
        building: finding.building ?? "",
        floors: finding.floors,
        zones: finding.zones,
        ahus: [
          ...new Set([
            ...data.campus.zones.filter((z) => finding.zones.includes(z.id)).map((z) => z.ahu ?? ""),
            ...(finding.unit && kindOf(data.campus, finding.unit) === "ahu" ? [finding.unit] : []),
          ]),
        ].filter(Boolean),
      }
    : null;

  const zoneValues = useMemo(() => {
    const m = new Map<string, ZoneValue>();
    // "Below target while empty" only in hours a waste rule holds there; with the unit off nobody is cooling the room.
    const cold = coldWhileEmptyAt(data.faults, tNow);
    for (const z of data.campus.zones) {
      const r = zoneReading(data, z.id, tNow);
      if (r.temp !== null) m.set(z.id, { text: `${tempText(r.temp)}°`, cold: cold.has(z.id) });
    }
    return m;
  }, [data, tNow]);
  // The selected finding lights its room groups only while it runs; an ended one is outlined but not marked.
  const activeZones = finding && !isActive(finding, tNow) ? [] : null;

  const building = data.campus.buildings.find((b) => b.id === buildingId);
  const floorObj = data.campus.floors.find((f) => f.id === floor);
  const crumbs = [
    { label: "QA-DOH Campus", onClick: () => selectPlace(null, null) },
    ...(building ? [{ label: building.name, onClick: () => selectPlace(null, building.id) }] : []),
    ...(floorObj ? [{ label: names.floor(floorObj.id), onClick: () => update({ zone: null }) }] : []),
    ...(zone ? [{ label: names.zone(zone) }] : []),
  ];
  const ariaLabel = `3D model of QA-DOH Campus. ${String(data.campus.buildings.length)} buildings, ${String(running.length)} running findings.${
    finding ? ` Selected finding: ${finding.title}.` : ""
  }${floorObj && building ? ` Open floor: ${building.name}, ${names.floor(floorObj.id)}.` : ""}`;
  // Overlays the camera must frame around: the dock sheet at 1024, the finding banner, the play caption.
  const banner = Boolean(finding) && play.active === null && !empty;
  const insets = {
    top: banner ? tokenNumber("control") + tokenNumber("space-unit") * 6 : 0,
    right: !docked && dockOpen ? tokenNumber("dock-w") : 0,
    bottom: 0,
    left: play.active !== null ? tokenNumber("caption-w") + tokenNumber("space-unit") * 8 : 0,
  };
  // The panel lists the cards that need someone, and the selected card even once it is decided.
  const common = { cs, finding: finding?.id ?? null, onFinding: selectFinding };
  const review = card ? `/findings/${encodeURIComponent(card.id)}/review` : null;
  // A node picked in Connections: a room group or a room selects its room group; equipment keeps its building in view.
  const selectNode = (id: string, kind: NodeKind) => {
    play.stop();
    // While "Connect to…" waits for its second node, a press picks it and keeps the selection.
    if (link?.picking && id !== link.from) {
      setLink({ from: link.from, to: id, picking: false });
      return;
    }
    if (kind === "zone") {
      selectZone(id);
      return;
    }
    if (kind === "room") {
      const z = data.campus.rooms.find((r) => r.id === id)?.zone ?? null;
      update({ zone: z, node: id, floor: floorOfZone(z ?? undefined), level: null });
    } else {
      const b =
        kind === "plant"
          ? (buildingId ?? (finding?.building ?? null))
          : kind === "schedule"
            ? (data.campus.schedules.find((x) => x.id === id)?.building ?? buildingId)
            : (buildingOf(data, id)?.id ?? buildingId);
      update({ node: id, zone: null, floor: "none", building: b, level: null });
    }
    setTab("inspector");
    setDockOpen(true);
  };
  const graphBuilding = buildingId ?? (finding?.building ?? null);
  const selectedNode = node ?? zone;
  const graphLine = (() => {
    if (!selectedNode) return null;
    const k = kindOf(data.campus, selectedNode);
    if (k === "zone" || k === "room") {
      const z = k === "room" ? data.campus.rooms.find((r) => r.id === selectedNode)?.zone : selectedNode;
      const u = z ? data.campus.zones.find((x) => x.id === z) : undefined;
      const name = k === "room" ? (data.campus.rooms.find((r) => r.id === selectedNode)?.name ?? "") : names.zone(selectedNode);
      return `${name} · cooled by ${u?.ahu ? names.ahu(u.ahu).toLowerCase() : "its own fan coil"}, ${names.ets(u?.ets ?? data.campus.ets.find((e) => e.building === buildingOf(data, z ?? "")?.id)?.id ?? "")}`;
    }
    return affectsLine(data.campus, running, selectedNode, tNow);
  })();
  const pathRooms = finding ? data.campus.rooms.filter((r) => finding.zones.includes(r.zone)).length : 0;
  const strip = empty ? "No open findings" : cs.inbox.phase === "loading" ? "Reading your copy" : "Select a finding";

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <StaleBanner asOf={cs.asOf} />
      <div className="relative flex min-h-0 flex-1">
        <div className="flex min-w-0 flex-1 flex-col">
          <ViewToolbar
            switcher={
              <Segmented
                label="View"
                value={view}
                onChange={(v) => {
                  update({ view: v === "3d" ? null : v });
                }}
                items={[
                  { value: "3d", label: "3D" },
                  { value: "connections", label: "Connections" },
                ]}
              />
            }
            crumbs={docked ? null : crumbs}
            dockButton={
              docked ? null : (
                <Button
                  variant="secondary"
                  size="sm"
                  aria-expanded={dockOpen}
                  onClick={() => {
                    setDockOpen((o) => !o);
                  }}
                  icon={<PanelRight aria-hidden className="size-(--icon-sm)" />}
                >
                  Details
                </Button>
              )
            }
          />
          {view === "connections" ? (
            <div className="relative flex min-h-0 flex-1 flex-col">
              <div className="flex min-h-(--lanes-header-h) shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-b border-border-subtle bg-bg py-1 pr-2 pl-4">
                {/* What the graph shows is its heading: what the selection affects, or the finding's path. */}
                <h2 className="min-w-0 flex-1 truncate type-label-14 text-text">
                  {graphLine ??
                    (finding?.building === graphBuilding ? (
                      <>
                        {finding.title}
                        {pathRooms ? <span className="type-copy-13 text-text-2"> · its path: {pathRooms} rooms</span> : null}
                      </>
                    ) : (
                      <span className="type-copy-13 text-text-2">Select anything to see what it affects</span>
                    ))}
                </h2>
                {finding && hops.length && finding.building === graphBuilding ? (
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => {
                      if (play.active !== null) {
                        play.stop();
                        return;
                      }
                      // "Show why" walks the finding's path, so a node picked earlier lets go first.
                      if (node ?? zone) update({ node: null, zone: null });
                      play.start();
                    }}
                  >
                    {play.active === null ? "Show why" : "Stop"}
                  </Button>
                ) : null}
                {selectedNode ? (
                  <Button
                    variant={link?.picking ? "secondary" : "ghost"}
                    size="sm"
                    aria-pressed={link?.picking === true}
                    icon={<Cable aria-hidden className="size-(--icon-sm)" />}
                    onClick={() => {
                      setLink(link?.picking ? null : { from: selectedNode, to: null, picking: true });
                    }}
                  >
                    {link?.picking ? "Pick a second node" : "Connect to…"}
                  </Button>
                ) : null}
              </div>
              {link?.to ? (
                <ConnectionPaths
                  site={SITE}
                  from={link.from}
                  to={link.to}
                  onClose={() => {
                    setLink(null);
                  }}
                />
              ) : null}
              <Connections
                cs={cs}
                building={graphBuilding}
                finding={finding}
                hops={hops}
                activeHop={play.active}
                selected={selectedNode}
                zone={zone}
                floor={floor}
                onSelect={selectNode}
                onBuilding={(b) => {
                  selectPlace(null, b);
                }}
                t={tNow}
                latest={now.latest}
              />
              {play.active !== null && finding ? <PlayCaption hops={hops} play={play} className="top-auto bottom-4 left-4" /> : null}
            </div>
          ) : (
            <div data-tour="twin" className="flex min-h-0 flex-1 flex-col">
              <TwinView
                className="min-h-0 flex-1"
                site={site}
                selection={{ building: buildingId, floor }}
                onSelect={selectPlace}
                onSelectZone={selectZone}
                selectedZone={zone}
                focus={focus}
                zoneValues={zoneValues}
                activeZones={activeZones}
                camera={flags.camera}
                webgl={flags.webgl === "on"}
                level={level}
                onLevel={(l) => {
                  if (l === "site") selectPlace(null, null);
                  else if (l === "building") selectPlace(null, buildingId);
                }}
                hops={play.active !== null ? hops : []}
                activeHop={play.active}
                hoverHop={hoverHop}
                followHop={play.active !== null}
                insets={insets}
                label={ariaLabel}
                // A unit picked in Connections or the panel is marked in the model too, with its name.
                plan={params.get("plan") === "1" && level !== "building"}
                onPlan={(on) => {
                  const n = new URLSearchParams(params);
                  if (on) n.set("plan", "1");
                  else n.delete("plan");
                  setParams(n, { replace: true });
                }}
                selectedUnit={nodeKind === "ahu" || nodeKind === "ets" ? equipment : null}
                selectedUnitLabel={nodeKind === "ahu" && equipment ? names.ahu(equipment) : nodeKind === "ets" && equipment ? names.ets(equipment) : null}
              >
                {empty ? (
                  <div className="absolute top-4 left-1/2 z-(--z-labels) -translate-x-1/2 rounded-(--radius-md) border border-border bg-raised px-3 py-2 type-copy-13 text-text-2 shadow-e2">
                    No open findings. {data.campus.zones.length} room groups checked.
                  </div>
                ) : null}
                {finding && play.active === null ? (
                  <div
                    className={cn(
                      "absolute top-3 left-4 z-(--z-labels) flex max-w-(--measure) items-center gap-2 rounded-(--radius-md) border border-border bg-raised p-1.5 shadow-e2",
                      !docked && "pl-3",
                    )}
                  >
                    {/* Docked, the side panel names the finding; the canvas keeps only its one action. */}
                    {docked ? null : <span className="min-w-0 truncate type-label-13 text-text">{finding.title}</span>}
                    <Button variant="secondary" size="sm" onClick={play.start} disabled={!hops.length}>
                      Show why
                    </Button>
                  </div>
                ) : null}
                {play.active !== null && review ? (
                  <PlayCaption
                    hops={hops}
                    play={play}
                    end={
                      <Link
                        to={review}
                        className="inline-flex h-(--control-sm) items-center rounded-(--radius-md) bg-accent-solid px-2.5 type-label-13 text-on-solid hover:bg-accent-solid-hover"
                      >
                        Review
                      </Link>
                    }
                  />
                ) : null}
              </TwinView>
            </div>
          )}
          {finding ? (
            <LaneStrip data={data} episode={finding} now={tNow} />
          ) : (
            <section aria-label="Evidence" className="flex h-(--lanes-header-h) shrink-0 items-center gap-3 border-t border-border bg-surface pr-2 pl-4">
              <h2 className="min-w-0 flex-1 truncate type-label-14 text-text-2">{strip}</h2>
            </section>
          )}
        </div>

        <aside
          aria-label="Details"
          hidden={!docked && !dockOpen}
          className={cn(
            "flex w-(--dock-w) shrink-0 flex-col border-l border-border bg-surface",
            !docked && "absolute inset-y-0 right-0 z-(--z-dock) shadow-e3",
          )}
        >
          <Tabs.Root value={tab} onValueChange={setTab} className="flex min-h-0 flex-1 flex-col">
            <div className="flex h-(--dock-header-h) shrink-0 items-center border-b border-border-subtle px-4">
              <Tabs.List aria-label="Dock" className="inline-flex h-(--control-sm) items-center gap-0.5 rounded-(--radius-md) bg-overlay p-0.5">
                {[
                  { v: "inspector", label: "Details" },
                  { v: "agent", label: "Ask Barid" },
                ].map((t) => (
                  <Tabs.Trigger
                    key={t.v}
                    value={t.v}
                    className="inline-flex h-full items-center gap-1.5 rounded-(--radius-sm) px-3 type-label-13 text-text-2 hover:text-text data-[state=active]:bg-raised data-[state=active]:text-text data-[state=active]:shadow-e2"
                  >
                    {t.label}
                  </Tabs.Trigger>
                ))}
              </Tabs.List>
              {!docked ? (
                <IconButton
                  label="Close details"
                  shortcut="Esc"
                  size="sm"
                  className="ml-auto"
                  onClick={() => {
                    setDockOpen(false);
                  }}
                >
                  <X className="size-(--icon)" />
                </IconButton>
              ) : null}
            </div>
            <Tabs.Content value="inspector" className="min-h-0 flex-1 overflow-y-auto">
              {equipment ? (
                <EquipmentInspector
                  {...common}
                  nodeId={equipment}
                  onNode={(id) => {
                    const k = kindOf(data.campus, id);
                    if (k) selectNode(id, k);
                  }}
                />
              ) : floor ? (
                <FloorInspector {...common} floorId={floor} zone={zone} onZone={selectZone} />
              ) : buildingId ? (
                <BuildingInspector {...common} buildingId={buildingId} onFloor={(f) => selectPlace(f, buildingId)} />
              ) : (
                <SiteInspector {...common} onBuilding={(b) => selectPlace(null, b)} />
              )}
            </Tabs.Content>
            <Tabs.Content value="agent" className="min-h-0 flex-1">
              <StoreQuestions finding={card} names={names} />
            </Tabs.Content>
          </Tabs.Root>
        </aside>
      </div>
      <Scrubber data={data} />
    </div>
  );
}

function ExploreLoading() {
  return (
    <div className="flex min-h-0 flex-1 flex-col" role="status" aria-busy="true" aria-label="Loading the campus twin">
      <div className="flex min-h-0 flex-1">
        <div className="flex min-w-0 flex-1 flex-col">
          <div className="flex h-(--view-toolbar-h) items-center gap-3 border-b border-border-subtle px-4">
            <h1 className="type-heading-16 text-text">Explore</h1>
            <Skeleton className="h-(--control-sm) w-40" />
          </div>
          <div className="relative flex min-h-0 flex-1 items-center justify-center bg-canvas">
            <span className="type-copy-13 text-text-3">Loading the campus twin</span>
          </div>
          <div className="flex h-(--lanes-header-h) items-center border-t border-border bg-surface px-4">
            <Skeleton className="w-48" />
          </div>
        </div>
        <div className="flex w-(--dock-w) flex-col gap-4 border-l border-border bg-surface p-4">
          <Skeleton className="h-(--control-sm) w-44" />
          <Skeleton className="w-3/5" />
          <Skeleton className="h-20 w-full" />
          <Skeleton className="w-4/5" />
          <Skeleton className="h-28 w-full" />
        </div>
      </div>
      <div className="h-(--scrubber-h) border-t border-border bg-surface" />
    </div>
  );
}

export function ExploreError({ error, retry }: { error: Error; retry: () => void }) {
  return (
    <EmptyState
      className="flex-1 bg-canvas"
      icon={CircleAlert}
      title="Barid could not load the campus"
      level={1}
      body={`${error.message} Nothing was changed. Check the connection and try again.`}
      action={
        <Button variant="secondary" onClick={retry}>
          Try again
        </Button>
      }
    />
  );
}

/**
 * Explore draws the campus's graph; the hotel's tower, its rooms and the units that serve them are drawn on Tonight.
 * On the hotel this page says so and reads nothing, so no campus figure appears under the hotel's name.
 */
/**
 * Where the hotel's walk starts unless the URL names a node: the cooling station that serves the tower or, when the
 * station reaches more than one walk draws, its first riser, which reaches every fan coil, room group and guest room on
 * its side of the tower.
 */
async function hotelStart(): Promise<string | null> {
  const overview = await runOnCopy(HOTEL_SITE, "agent_campus_overview", { limit: 1 });
  const station = overview.rows[0]?.ets;
  if (typeof station !== "string") return null;
  const window = weekTo((await copyLastDay(HOTEL_SITE)) ?? new Date().toISOString().slice(0, 10));
  const walk = await runOnCopy(HOTEL_SITE, "agent_affected", { id: station, ...window, limit: WALK_LIMIT });
  const reached = walk.rows[0]?.reached;
  const riser = walk.rows.find((r) => r.label === "Collection")?.id;
  return typeof reached === "number" && reached > walk.rows.length && typeof riser === "string" ? riser : station;
}

function HotelExplore() {
  const [params, setParams] = useSearchParams();
  const overview = usePromise(`${HOTEL_SITE}|start`, hotelStart);
  const start = params.get("node") ?? (overview.phase === "ready" ? overview.value : null);
  useScreenReady(overview.phase !== "loading");
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex h-(--view-toolbar-h) shrink-0 items-center gap-3 border-b border-border-subtle bg-bg px-4">
        <h1 className="type-heading-16 text-text">Explore</h1>
        <span className="type-label-13 text-text-2">Connections</span>
        <Link to="/tonight" className="ml-auto inline-flex items-center gap-1.5 type-label-13 text-text-2 hover:text-text">
          <BedDouble aria-hidden className="size-(--icon-sm)" />
          The tower in 3D
        </Link>
      </div>
      {overview.phase === "error" ? (
        <p className="p-6 type-copy-13 text-text-2">{overview.error.message}</p>
      ) : start ? (
        <GraphWalk
          site={HOTEL_SITE}
          start={start}
          onStart={(id) => {
            const n = new URLSearchParams(params);
            n.set("node", id);
            setParams(n);
          }}
        />
      ) : null}
    </div>
  );
}

export function Explore() {
  // `?site=` is read here too: the shell sets the site after the first render, and the campus graph must never start
  // loading under the hotel's name.
  const param = useSearchParams()[0].get("site");
  const site = useSite();
  if (param === "hotel" || (param !== "campus" && site === "hotel")) return <HotelExplore />;
  return (
    <ErrorBoundary fallback={(e, retry) => <ExploreError error={e} retry={retry} />}>
      <Suspense fallback={<ExploreLoading />}>
        <ExploreReady />
      </Suspense>
    </ErrorBoundary>
  );
}
