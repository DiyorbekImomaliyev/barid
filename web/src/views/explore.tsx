import { ChevronDown, ChevronRight, ChevronUp, CircleAlert, Maximize2, PanelRight, X } from "lucide-react";
import { Tabs } from "radix-ui";
import { Suspense, useEffect, useMemo, useState, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { useFlags } from "@/app/flags";
import { setAsk, useAsk } from "@/components/ask-store";
import { ErrorBoundary } from "@/components/error-boundary";
import { StaleBanner } from "@/components/stale-banner";
import { defaultZone, findingLanes, hasLanes, wastingAt, zoneWasteMask } from "@/components/lanes/build";
import { EvidenceLanes } from "@/components/lanes/evidence-lanes";
import { PlayCaption } from "@/components/play-caption";
import { usePlay } from "@/components/use-play";
import { Button } from "@/components/ui/button";
import { IconButton } from "@/components/ui/icon-button";
import { EmptyState, Skeleton } from "@/components/ui/states";
import { InfoMark } from "@/components/ui/popover";
import { Segmented } from "@/components/ui/segmented";
import { useCampus } from "@/data/campus";
import type { Finding } from "@/data/model";
import { buildingOf } from "@/data/model";
import { pathOf } from "@/data/paths";
import { affectsLine, kindOf, type NodeKind } from "@/data/topology";
import { coldZonesAt, tempText, zoneReading } from "@/data/readings";
import { readingIndex, setViewTime, useNow } from "@/data/time";
import { cn } from "@/lib/cn";
import { tokenNumber } from "@/lib/tokens";
import { DOCKED, useMedia } from "@/lib/use-media";
import type { Focus, ZoneValue } from "@/scene/contract";
import { buildSite } from "@/scene/layout";
import type { ViewLevel } from "@/scene/twin-scene";
import { TwinView } from "@/scene/twin-view";
import { AgentPanel } from "@/views/agent-panel";
import { Connections } from "@/views/connections";
import { BuildingInspector, EquipmentInspector, FloorInspector, SiteInspector } from "@/views/inspector";
import { Scrubber } from "@/views/scrubber";

const HERO = "J-3b8f8a29288e";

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
  const cs = useCampus();
  const { data, facts, names } = cs;
  const flags = useFlags();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const empty = cs.findings.length === 0;
  const site = useMemo(() => buildSite(data.campus, cs.twin), [data, cs.twin]);

  // One selection, held in the URL.
  const fp = params.get("finding");
  const finding: Finding | null = fp === "none" ? null : (cs.needs.find((f) => f.id === (fp ?? HERO)) ?? null);
  const siteLevel = params.get("level") === "site";
  const fz = finding ? defaultZone(finding.id) : null;
  const findingFloor = fz ? (data.campus.zones.find((z) => z.id === fz)?.floor ?? null) : (finding?.floors[0] ?? null);
  const floorParam = params.get("floor");
  const floor = siteLevel || floorParam === "none" ? null : (floorParam ?? findingFloor ?? (finding ? null : "LH-L1"));
  const zoneParam = params.get("zone");
  const zone = zoneParam && data.campus.zones.find((z) => z.id === zoneParam)?.floor === floor ? zoneParam : null;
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
  // The bottom has one focal point. The strip opens as its takeaway line only, at every level; the
  // lanes open on demand (and while "Show why" plays, which points at them). `?lanes=open` opens them for a link or a shot.
  const [lanesPref, setLanesPref] = useState<boolean | null>(flags.lanes === "closed" || empty ? false : params.get("lanes") === "open" ? true : null);
  // The lanes open with the two rows the takeaway names; the others open on request.
  const docked = useMedia(DOCKED);
  const [dockOpen, setDockOpen] = useState(params.get("dock") === "open");
  const [hoverHop] = useState<number | null>(null);

  const hops = useMemo(() => (finding ? pathOf(data, finding, names, facts) : []), [data, finding, names, facts]);
  const play = usePlay(hops.length);
  const lanesOpen = lanesPref ?? play.active !== null;

  const update = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(patch)) {
      if (v === null) next.delete(k);
      else next.set(k, v);
    }
    setParams(next, { replace: true });
  };
  const selectFinding = (id: string) => {
    const f = cs.needs.find((x) => x.id === id);
    const z = defaultZone(id);
    play.stop();
    update({
      finding: id,
      floor: (z ? data.campus.zones.find((x) => x.id === z)?.floor : f?.floors[0]) ?? null,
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
    const owner = finding?.zones.includes(z) ? finding : cs.needs.find((f) => f.zones.includes(z));
    update({ zone: z, node: null, floor: data.campus.zones.find((x) => x.id === z)?.floor ?? null, level: null, ...(owner ? { finding: owner.id } : {}) });
    setTab("inspector");
    setDockOpen(true);
  };

  const focus: Focus | null = finding
    ? {
        id: finding.id,
        status: finding.status,
        building: finding.building,
        floors: finding.floors,
        zones: finding.zones,
        ahus: [...new Set(data.campus.zones.filter((z) => finding.zones.includes(z.id)).map((z) => z.ahu ?? ""))].filter(Boolean),
      }
    : null;

  // One time: the values and the tints in 3D are the readings of the hour that ends at the app time.
  const now = useNow(data);
  const tNow = now.t.getTime();
  const zoneValues = useMemo(() => {
    const m = new Map<string, ZoneValue>();
    const cold = coldZonesAt(data, tNow);
    for (const z of data.campus.zones) {
      const r = zoneReading(data, z.id, tNow);
      // "below target while empty" only in hours the waste rule holds; with the unit off nobody is cooling the room.
      if (r.temp !== null) m.set(z.id, { text: `${tempText(r.temp)}°`, cold: cold.has(z.id) && wastingAt(data, cs.needs, z.id, tNow) });
    }
    return m;
  }, [data, tNow, cs.needs]);
  const activeZones = useMemo(() => {
    if (!finding || !hasLanes(finding.id)) return null;
    const i = readingIndex(data, tNow);
    return finding.zones.filter((z) => zoneWasteMask(data, finding.id, z)?.[i] ?? false);
  }, [data, finding, tNow]);
  const activeRole = play.active !== null ? hops.find((h) => h.n === play.active)?.role : undefined;
  const lanesHighlight = activeRole === "zones" || activeRole === "rooms" ? "waste" : activeRole === "timetable" ? "calendar" : null;

  const lanes = useMemo(() => (finding ? findingLanes(data, facts, names, finding, zone) : null), [data, facts, names, finding, zone]);

  const building = data.campus.buildings.find((b) => b.id === buildingId);
  const floorObj = data.campus.floors.find((f) => f.id === floor);
  const crumbs = [
    { label: "QA-DOH Campus", onClick: () => selectPlace(null, null) },
    ...(building ? [{ label: building.name, onClick: () => selectPlace(null, building.id) }] : []),
    ...(floorObj ? [{ label: names.floor(floorObj.id), onClick: () => update({ zone: null }) }] : []),
    ...(zone ? [{ label: names.zone(zone) }] : []),
  ];
  const ariaLabel = `3D model of QA-DOH Campus. ${String(data.campus.buildings.length)} buildings, ${String(cs.needs.length)} findings.${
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
  const common = { cs, finding: finding?.id ?? null, onFinding: selectFinding };
  // A node picked in Connections: a room group or a room selects its room group; equipment keeps its building in view.
  const selectNode = (id: string, kind: NodeKind) => {
    play.stop();
    if (kind === "zone") {
      selectZone(id);
      return;
    }
    if (kind === "room") {
      const z = data.campus.rooms.find((r) => r.id === id)?.zone ?? null;
      update({ zone: z, node: id, floor: data.campus.zones.find((x) => x.id === z)?.floor ?? null, level: null });
    } else {
      const b =
        kind === "plant"
          ? (buildingId ?? finding?.building ?? null)
          : kind === "schedule"
            ? (data.campus.schedules.find((x) => x.id === id)?.building ?? buildingId)
            : (buildingOf(data, id)?.id ?? buildingId);
      update({ node: id, zone: null, floor: "none", building: b, level: null });
    }
    setTab("inspector");
    setDockOpen(true);
  };
  const graphBuilding = buildingId ?? finding?.building ?? null;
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
    return affectsLine(cs, selectedNode, tNow);
  })();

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
              <div className="flex h-(--lanes-header-h) shrink-0 items-center gap-3 border-b border-border-subtle bg-bg pr-2 pl-4">
                {/* What the graph shows is its heading: what the selection affects, or the finding's path. */}
                <h2 className="min-w-0 flex-1 truncate type-label-14 text-text">
                  {graphLine ??
                    (finding?.building === graphBuilding ? (
                      <>
                        {finding.title}
                        <span className="type-copy-13 text-text-2">
                          {" "}
                          · its path: {data.campus.rooms.filter((r) => finding.zones.includes(r.zone)).length} rooms
                        </span>
                      </>
                    ) : (
                      <span className="type-copy-13 text-text-2">Select anything to see what it affects</span>
                    ))}
                </h2>
                {finding && !empty && finding.building === graphBuilding ? (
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
              </div>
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
                {finding && play.active === null && !empty ? (
                  <div
                    className={cn(
                      "absolute top-3 left-4 z-(--z-labels) flex max-w-(--measure) items-center gap-2 rounded-(--radius-md) border border-border bg-raised p-1.5 shadow-e2",
                      !docked && "pl-3",
                    )}
                  >
                    {/* Docked, the side panel names the finding; the canvas keeps only its one action. */}
                    {docked ? null : <span className="min-w-0 truncate type-label-13 text-text">{finding.title}</span>}
                    <Button variant="secondary" size="sm" onClick={play.start}>
                      Show why
                    </Button>
                  </div>
                ) : null}
                {play.active !== null && finding ? (
                  <PlayCaption
                    hops={hops}
                    play={play}
                    end={
                      <Link
                        to={`/findings/${finding.id}/review`}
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
          <section
            aria-label="Evidence"
            className={cn("flex shrink-0 flex-col border-t border-border bg-surface", lanesOpen && lanes ? "" : "h-(--lanes-header-h)")}
          >
            <div className="flex h-(--lanes-header-h) shrink-0 items-center gap-3 pr-2 pl-4">
              {empty || !finding ? (
                <h2 className="min-w-0 flex-1 truncate type-label-14 text-text-2">{empty ? "No open findings" : "Select a finding"}</h2>
              ) : !lanes ? (
                <h2 className="min-w-0 flex-1 truncate type-label-14 text-text-2">No hourly lanes yet</h2>
              ) : (
                <div className="flex min-w-0 flex-1 items-center gap-2">
                  {/* A takeaway title, the place, and the sentence one click away. */}
                  <h2 className="shrink-0 type-label-14 text-text">{lanes.takeaway}</h2>
                  <span className="min-w-0 truncate type-copy-12 text-text-2" title={lanes.place}>
                    {lanes.place.split(" · ").at(-1)}
                  </span>
                  <InfoMark label="About this evidence">
                    <span className="type-copy-13 text-text">{flags.lanes === "loading" ? "Loading readings" : lanes.headline}</span> Hourly readings.
                  </InfoMark>
                </div>
              )}
              {/* The strip is the short story for the selection; every row, any place and long ranges are Charts' job. */}
              {lanes && finding && lanesOpen ? (
                <button
                  type="button"
                  onClick={() => {
                    const q = new URLSearchParams({ finding: finding.id, building: finding.building, ...(zone ? { zone } : {}) });
                    void navigate(`/charts?${q.toString()}`);
                  }}
                  className="inline-flex h-(--control-sm) shrink-0 items-center gap-1.5 rounded-(--radius-md) px-2 type-label-13 text-text-2 hover:bg-hover hover:text-text"
                >
                  <Maximize2 aria-hidden className="size-(--icon-sm)" />
                  All rows in Charts
                </button>
              ) : null}
              {!lanes ? null : lanesOpen ? (
                <IconButton
                  label="Hide the readings"
                  size="sm"
                  onClick={() => {
                    setLanesPref(false);
                  }}
                >
                  <ChevronDown className="size-(--icon)" />
                </IconButton>
              ) : (
                <button
                  type="button"
                  aria-expanded={false}
                  onClick={() => {
                    setLanesPref(true);
                  }}
                  className="inline-flex h-(--control-sm) shrink-0 items-center gap-1.5 rounded-(--radius-md) px-2 type-label-13 text-text-2 hover:bg-hover hover:text-text"
                >
                  Show the readings
                  <ChevronUp aria-hidden className="size-(--icon-sm)" />
                </button>
              )}
            </div>
            {lanesOpen && lanes ? (
              <EvidenceLanes
                key={`${finding?.id ?? ""}-${zone ?? ""}`}
                set={lanes}
                rows={lanes.story}
                now={tNow}
                onTime={setViewTime}
                highlight={lanesHighlight}
                className="min-h-0 flex-1"
                mode={flags.lanes === "nodata" || flags.lanes === "loading" ? flags.lanes : "ready"}
              />
            ) : null}
          </section>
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
                  { v: "agent", label: "Questions" },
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
              <AgentPanel cs={cs} finding={finding ?? cs.findings.find((f) => f.id === HERO)} state={flags.agent} onZone={selectZone} />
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
          <div className="flex h-(--lanes-h) flex-col gap-3 border-t border-border bg-surface p-4">
            <Skeleton className="w-48" />
            <Skeleton className="h-16 w-full" />
            <Skeleton className="w-3/4" />
            <Skeleton className="h-16 w-full" />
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

export function Explore() {
  return (
    <ErrorBoundary fallback={(e, retry) => <ExploreError error={e} retry={retry} />}>
      <Suspense fallback={<ExploreLoading />}>
        <ExploreReady />
      </Suspense>
    </ErrorBoundary>
  );
}
