import { Plus } from "lucide-react";
import { useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { StatusIcon } from "@/components/status";
import { ZoomPan } from "@/components/zoom-pan";
import type { FindingPlace } from "@/data/episodes";
import { coldWhileEmptyAt, wastingZonesAt, type ExploreState } from "@/data/explore";
import type { Status } from "@/data/model";
import { scheduleWords, type Hop } from "@/data/paths";
import { tempText, zoneReading } from "@/data/readings";
import type { Campus } from "@/data/types";
import { localDay, readingIndex } from "@/data/time";
import { etsOf, kindOf, scheduleOf, unitOf, type NodeKind, type Reach } from "@/data/topology";
import { cn } from "@/lib/cn";
import { int } from "@/lib/format";

/** Six columns, left to right, in the order of "Show why". */
const COLS = ["Cooling plant", "Cooling stations", "Air units", "Room groups", "Rooms", "Timetable"] as const;
/** Column widths in px at 1440; spare width goes to the gaps. */
// The stations column fits "8 kWh of cooling an hour" without truncating.
const COL_W = [108, 184, 108, 224, 120, 140];
const PAD = 16;
const MIN_GAP = 20;
const MAX_GAP = 72;
const H_RICH = 44;
const H_ROW = 30;
const GAP_Y = 8;
/** Rooms open in steps once the column is expanded, so a long list grows without hiding any. */
const ROOM_STEP = 24;

interface GNode {
  id: string;
  kind: NodeKind | "more";
  col: number;
  name: string;
  sub?: string | undefined;
  value?: string | undefined;
  cold?: boolean;
  status?: Status | null;
  parents: string[];
  /** A station of another building: drawn quiet, one click opens that building. */
  other?: string;
  h: number;
  y: number;
}

/** A station is named by its building's first word when the full name would be cut short. */
const shortName = (name: string) => (name.length > 14 ? (name.split(" ")[0] ?? name) : name);

const plural = (n: number, one: string, many: string) => `${String(n)} ${n === 1 ? one : many}`;

const DAY_WORD: Record<string, string> = { term: "Term day", break: "Break day", closed: "Closed day", saturday: "Closed day", ramadan: "Ramadan day" };

/** Places each column's nodes near the nodes they link to, top to bottom, without overlaps (a tidy tree, never a tangle). */
function place(cols: GNode[][], anchorOf: (n: GNode) => number[]) {
  for (const col of cols) {
    let bottom = 0;
    for (const n of col) {
      const a = anchorOf(n);
      const want = a.length ? a.reduce((s, v) => s + v, 0) / a.length - n.h / 2 : bottom;
      n.y = Math.max(want, bottom);
      bottom = n.y + n.h + GAP_Y;
    }
  }
}

/** The column a step of a finding's path stands over: plant, station, unit, room group, rooms; the rule has none. */
const HOP_COL: Readonly<Record<string, number>> = { CoolingPlant: 0, ETS: 1, AHU: 2, VAV: 2, Zone: 3, Rooms: 4 };
const hopCol = (hop: Pick<Hop, "role">): number | null => HOP_COL[hop.role] ?? null;

/** The units a finding is on: its own unit, or the units of its room groups. */
function findingUnits(c: Campus, finding: Pick<FindingPlace, "zones" | "unit">): string[] {
  const units = finding.zones.map((z) => unitOf(c, z)).filter((x): x is string => Boolean(x));
  return finding.unit && kindOf(c, finding.unit) !== "ets" ? [finding.unit, ...units] : units;
}

/** The ids on the path: what the selection reaches on the copy, or the finding's units and room groups, with their stations. */
function pathKeep(c: Campus, selected: string | null, reach: Reach | null, finding: FindingPlace | null): Set<string> | null {
  let ids: string[];
  if (selected) {
    ids = [c.plant.id, selected, ...(reach?.all ?? [])];
  } else if (finding) {
    ids = [c.plant.id, ...(finding.unit ? [finding.unit] : []), ...findingUnits(c, finding), ...finding.zones];
  } else return null;
  const stations = ids.filter((u) => kindOf(c, u) === "ahu" || kindOf(c, u) === "fcu").map((u) => etsOf(c, u) ?? "");
  return new Set([...ids, ...stations]);
}

export interface ConnectionsProps {
  cs: Pick<ExploreState, "data" | "names" | "twin">;
  /** The building followed down to its rooms (Explore's selection). */
  building: string | null;
  finding: FindingPlace | null;
  hops: Hop[];
  /** The step "Show why" is on, if it is playing. */
  activeHop: number | null;
  /** The selected node: a plant, station, unit, timetable, room group or room id. */
  selected: string | null;
  /** What the selected node serves and what serves it, walked on the copy (`agent_affected`); null while it runs. */
  reach: Reach | null;
  /** The room group in view (Explore's zone), so its rooms open. */
  zone: string | null;
  floor: string | null;
  onSelect: (id: string, kind: NodeKind) => void;
  onBuilding: (id: string) => void;
  t: number;
  latest: boolean;
  children?: ReactNode;
}

export function Connections({ cs, building, finding, hops, activeHop, selected, reach: walk, zone, floor, onSelect, onBuilding, t, latest, children }: ConnectionsProps) {
  const { data, names } = cs;
  const c = data.campus;
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(984);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(() => {
      setWidth(el.clientWidth);
    });
    ro.observe(el);
    return () => {
      ro.disconnect();
    };
  }, []);

  const day = localDay(t - 1);
  const pathMode = Boolean(finding?.building === building && building && !selected);
  // The graph opens on the path only (the finding's, or the selection's supply and reach); the rest
  // folds into counts, and a count opens everything.
  const viewKey = `${building ?? ""}|${selected ?? ""}|${finding?.id ?? ""}`;
  const [expanded, setExpanded] = useState<{ key: string; rooms: number } | null>(null);
  const showAll = expanded?.key === viewKey;
  const roomCount = showAll ? expanded.rooms : 0;
  const expand = (more: boolean) => {
    setExpanded({ key: viewKey, rooms: showAll && more ? roomCount + ROOM_STEP : ROOM_STEP });
  };

  const graph = useMemo(() => {
    if (!building) return null;
    const b = c.buildings.find((x) => x.id === building);
    if (!b) return null;
    const ets = c.ets.find((e) => e.building === building);
    const zones = c.zones.filter((z) => c.floors.find((f) => f.id === z.floor)?.building === building);
    const units = [...new Set(zones.map((z) => z.ahu ?? z.terminal).filter((x): x is string => Boolean(x)))].sort(
      (p, q) => (c.ahus.some((a) => a.id === p) ? 0 : 1) - (c.ahus.some((a) => a.id === q) ? 0 : 1) || p.localeCompare(q),
    );
    const zoneOrder = [...zones].sort((p, q) => units.indexOf(unitOf(c, p.id) ?? "") - units.indexOf(unitOf(c, q.id) ?? "") || p.id.localeCompare(q.id));
    const cold = coldWhileEmptyAt(data.faults, t);
    const wasting = wastingZonesAt(data.faults, t);
    const meter = data.series.streams[`${b.code}-M-CHW`]?.[readingIndex(data, t)] ?? null;
    const dayType = data.daily.get(day)?.day_type ?? null;

    // Rooms open for the room groups in view: the selected one, else the finding's, else the open floor's.
    const selKind = selected ? kindOf(c, selected) : null;
    const reach = selected && selKind !== "zone" && selKind !== "room" ? (walk?.zones ?? []).filter((z) => zones.some((x) => x.id === z)) : null;
    const focusZones = zone
      ? [zone]
      : reach
        ? selKind === "plant" || selKind === "ets"
          ? []
          : reach
        : finding?.building === building
          ? finding.zones
          : floor
            ? zones.filter((z) => z.floor === floor).map((z) => z.id)
            : [];

    // What stays drawn: the path, or everything once a count is opened.
    const keep = pathKeep(c, showAll ? null : selected, walk, showAll || finding?.building !== building ? null : finding);
    const kept = <T extends GNode>(xs: T[]) => (keep ? xs.filter((n) => keep.has(n.id)) : xs);
    const folded = (xs: GNode[], col: number, one: string, many: string): GNode[] => {
      const n = keep ? xs.filter((x) => !keep.has(x.id)).length : 0;
      return n ? [{ id: `more-${String(col)}`, kind: "more", col, name: plural(n, one, many), parents: [], h: H_ROW, y: 0 }] : [];
    };

    const plant: GNode = {
      id: c.plant.id,
      kind: "plant",
      col: 0,
      name: names.plant,
      sub: `${String(c.ets.length)} buildings`,
      parents: [],
      h: H_RICH,
      y: 0,
    };
    const stations: GNode[] = [...c.ets]
      .sort((p, q) => (p.id === ets?.id ? -1 : q.id === ets?.id ? 1 : names.building(p.building).localeCompare(names.building(q.building))))
      .map((e) => {
        const n = c.zones.filter((z) => (z.ahu ? c.ahus.find((a) => a.id === z.ahu)?.ets === e.id : z.ets === e.id)).length;
        const mine = e.id === ets?.id;
        return {
          id: e.id,
          kind: "ets" as const,
          col: 1,
          name: shortName(names.building(e.building)),
          sub: mine ? (meter !== null ? `${int(meter)} kWh of cooling an hour` : `Feeds ${String(n)} room groups`) : `${String(n)} room groups`,
          status: cs.twin.buildingStatus.get(e.building) ?? null,
          parents: [c.plant.id],
          ...(mine ? {} : { other: e.building }),
          h: H_RICH,
          y: 0,
        };
      });
    const unitNodes: GNode[] = units.map((u) => {
      const isAhu = c.ahus.some((a) => a.id === u);
      const fan = data.series.streams[`${u}.FAN_STATUS`]?.[readingIndex(data, t)] ?? null;
      const fz = c.zones.find((z) => z.terminal === u && !z.ahu);
      return {
        id: u,
        kind: isAhu ? ("ahu" as const) : ("fcu" as const),
        col: 2,
        name: isAhu ? names.ahu(u) : "Own fan coil",
        sub: isAhu
          ? fan === null
            ? scheduleWords(c.schedules.find((s) => s.id === scheduleOf(c, u, day))?.name)
            : fan > 0.5
              ? "Running"
              : "Off"
          : fz
            ? names.zone(fz.id)
            : "",
        parents: [etsOf(c, u) ?? ""],
        h: H_RICH,
        y: 0,
      };
    });
    const zoneNodes: GNode[] = zoneOrder.map((z) => {
      const r = zoneReading(data, z.id, t);
      const st = cs.twin.zoneStatus.get(z.id) ?? null;
      const now = st && (latest || wasting.has(z.id)) ? st : null;
      return {
        id: z.id,
        kind: "zone" as const,
        col: 3,
        name: names.zone(z.id),
        value: r.temp === null ? undefined : `${tempText(r.temp)}\u00a0°C`,
        cold: cold.has(z.id) && now !== null,
        status: now,
        parents: [unitOf(c, z.id) ?? ""],
        h: H_ROW,
        y: 0,
      };
    });
    // The rooms of the room groups in view; once the column is opened, every room of the building, in steps.
    const order = (p: { zone: string }, q: { zone: string }) => zoneOrder.findIndex((z) => z.id === p.zone) - zoneOrder.findIndex((z) => z.id === q.zone);
    const all = c.rooms.filter((r) => zones.some((z) => z.id === r.zone)).sort(order);
    const focused = all.filter((r) => focusZones.includes(r.zone));
    const roomsIn = showAll ? [...focused, ...all.filter((r) => !focusZones.includes(r.zone))].slice(0, Math.max(focused.length, roomCount)) : focused;
    const others = all.length - roomsIn.length;
    const roomNodes: GNode[] = roomsIn.map((r) => ({ id: r.id, kind: "room" as const, col: 4, name: r.name, parents: [r.zone], h: H_ROW, y: 0 }));
    if (others)
      roomNodes.push({
        id: "more-rooms",
        kind: "more",
        col: 4,
        // A plain count, so nothing looks missing; each press adds up to ROOM_STEP more.
        name: `${String(roomsIn.length)} of ${String(all.length)} rooms`,
        parents: [],
        h: H_ROW,
        y: 0,
      });
    // The timetables these rooms' units follow today; a room is "on" the timetable its unit runs to.
    const sched = new Map<string, string[]>();
    for (const r of roomsIn) {
      const s = scheduleOf(c, unitOf(c, r.zone) ?? "", day);
      if (s) sched.set(s, [...(sched.get(s) ?? []), r.id]);
    }
    const schedNodes: GNode[] = [...sched.entries()].map(([id, rooms]) => ({
      id,
      kind: "schedule" as const,
      col: 5,
      name: scheduleWords(c.schedules.find((s) => s.id === id)?.name),
      sub: dayType ? (DAY_WORD[dayType] ?? dayType) : undefined,
      parents: rooms,
      h: H_RICH,
      y: 0,
    }));

    const stationCol = [...kept(stations), ...folded(stations, 1, "other building", "other buildings")];
    const unitCol = [...kept(unitNodes), ...folded(unitNodes, 2, "other unit", "other units")];
    const zoneCol = [...kept(zoneOrder.length ? zoneNodes : []), ...folded(zoneNodes, 3, "other room group", "other room groups")];
    const cols = [[plant], stationCol, unitCol, zoneCol, roomNodes, schedNodes];
    const byId = new Map(cols.flat().map((n) => [n.id, n]));
    const centre = (id: string) => {
      const n = byId.get(id);
      return n ? n.y + n.h / 2 : null;
    };
    // Room groups first, top-down; rooms next to their group; units and the station centred on what they feed.
    place([zoneCol], () => []);
    const restZones = zoneCol.filter((z) => !focusZones.includes(z.id)).map((z) => z.y + z.h / 2);
    place([roomNodes], (n) => (n.kind === "more" ? (roomsIn.length ? [] : restZones) : n.parents.map(centre).filter((v): v is number => v !== null)));
    place([unitCol], (n) => zoneCol.filter((z) => z.parents.includes(n.id)).map((z) => z.y + z.h / 2));
    const mine = stationCol.filter((s) => !s.other && s.kind !== "more");
    place([mine], (n) => unitCol.filter((u) => u.parents.includes(n.id)).map((u) => u.y + u.h / 2));
    let bottom = (mine[0]?.y ?? 0) + H_RICH + GAP_Y * 3;
    for (const s of stationCol.filter((x) => x.other ?? x.kind === "more")) {
      s.y = bottom;
      bottom += s.h + GAP_Y;
    }
    place([[plant]], () => [(mine[0]?.y ?? 0) + H_RICH / 2]);
    place([schedNodes], (n) => n.parents.map(centre).filter((v): v is number => v !== null));
    const height = Math.max(...cols.flat().map((n) => n.y + n.h)) + PAD;
    return { cols, byId, height, roomsIn, focusZones, folded: Boolean(keep) };
  }, [c, data, building, names, cs.twin, t, latest, day, zone, floor, finding, selected, walk, showAll, roomCount]);

  if (!graph) {
    return (
      <div className="flex min-h-0 flex-1 items-center justify-center bg-canvas p-8">
        <p className="type-copy-13 text-text-2">Select a building to follow its cooling from the plant to the rooms.</p>
        {children}
      </div>
    );
  }

  // Columns sit at fixed widths; the spare width goes into the gaps, so edges have room to bend.
  const spare = width - PAD * 2 - COL_W.reduce((s, w) => s + w, 0);
  const gap = Math.min(MAX_GAP, Math.max(MIN_GAP, spare / 5));
  const xs = COL_W.map((_, i) => PAD + COL_W.slice(0, i).reduce((s, w) => s + w, 0) + gap * i);
  const innerW = (xs[5] ?? 0) + (COL_W[5] ?? 0) + PAD;
  // The column titles (with the path's step numbers) stay pinned while the canvas pans.
  const headH = pathMode ? 64 : 32;

  // What is lit: the selection's supply path and everything it affects, or the finding's path.
  let lit: Set<string> | null = null;
  if (selected) {
    lit = new Set([selected, ...(walk?.all ?? [])]);
    for (const n of graph.cols[5] ?? []) if (n.parents.some((p) => lit?.has(p)) || n.id === selected) lit.add(n.id);
  } else if (pathMode && finding) {
    const units = findingUnits(c, finding);
    const station = finding.unit && kindOf(c, finding.unit) === "ets" ? [finding.unit] : [];
    lit = new Set([c.plant.id, ...station, ...units.map((u) => etsOf(c, u) ?? ""), ...units, ...finding.zones, ...graph.roomsIn.map((r) => r.id)]);
    for (const n of graph.cols[5] ?? []) lit.add(n.id);
  }
  const dim = (id: string) => lit !== null && !lit.has(id);
  const playing = hops.find((h) => h.n === activeHop);
  const activeCol = playing ? hopCol(playing) : null;

  const edges: { d: string; on: boolean; key: string }[] = [];
  // Rooms join their timetable through one bracket, not one line each: the column stays a list, never a fan.
  const roomRight = (xs[4] ?? 0) + (COL_W[4] ?? 0);
  const bx = roomRight + gap * 0.4;
  for (const n of graph.cols[5] ?? []) {
    const ys = n.parents
      .map((p) => graph.byId.get(p))
      .filter((m): m is GNode => Boolean(m))
      .map((m) => m.y + m.h / 2);
    if (!ys.length) continue;
    const top = Math.min(...ys);
    const bot = Math.max(...ys);
    const on = lit !== null && !dim(n.id) && n.parents.some((p) => !dim(p));
    const ticks = ys.map((y) => `M${String(roomRight)} ${String(y)} H${String(bx)}`).join(" ");
    const mid = (top + bot) / 2;
    const x2 = xs[5] ?? 0;
    const y2 = n.y + n.h / 2;
    const xm = (bx + x2) / 2;
    edges.push({
      key: `bracket>${n.id}`,
      d: `${ticks} M${String(bx)} ${String(top)} V${String(bot)} M${String(bx)} ${String(mid)} C${String(xm)} ${String(mid)} ${String(xm)} ${String(y2)} ${String(x2)} ${String(y2)}`,
      on,
    });
  }
  for (const n of graph.cols.flat()) {
    if (n.kind === "schedule") continue;
    for (const p of n.parents) {
      const m = graph.byId.get(p);
      if (!m) continue;
      const x1 = (xs[m.col] ?? 0) + (COL_W[m.col] ?? 0);
      const x2 = xs[n.col] ?? 0;
      const y1 = m.y + m.h / 2;
      const y2 = n.y + n.h / 2;
      const xm = (x1 + x2) / 2;
      edges.push({
        key: `${p}>${n.id}`,
        d: `M${String(x1)} ${String(y1)} C${String(xm)} ${String(y1)} ${String(xm)} ${String(y2)} ${String(x2)} ${String(y2)}`,
        on: lit !== null && !dim(p) && !dim(n.id),
      });
    }
  }

  return (
    <div ref={box} className="relative flex min-h-0 flex-1 flex-col bg-canvas">
      <ZoomPan
        width={innerW}
        height={graph.height + 16 + headH}
        label="Connections"
        header={{
          height: headH,
          node: COLS.map((label, i) => {
            const hop = pathMode ? hops.find((h) => hopCol(h) === i) : undefined;
            return (
              <div key={label} className="absolute top-2 flex flex-col gap-0.5" style={{ left: xs[i], width: COL_W[i] }}>
                <span className={cn("flex items-center gap-1.5 type-label-12", activeCol === i ? "text-text" : "text-text-3")}>
                  {hop ? (
                    <span
                      className={cn(
                        "inline-flex size-(--badge) items-center justify-center rounded-(--radius-full) type-label-12 tabular",
                        activeCol === i ? "bg-accent-solid text-on-solid" : "border border-accent text-accent",
                      )}
                    >
                      {hop.n}
                    </span>
                  ) : null}
                  {label}
                </span>
                {hop ? <span className="line-clamp-2 type-copy-12 text-text-2">{hop.short}</span> : null}
              </div>
            );
          }),
        }}
      >
      <div aria-hidden style={{ width: innerW, height: headH }} />
      <div className="relative shrink-0" style={{ width: innerW, height: graph.height + 16 }}>
        <svg aria-hidden className="absolute inset-0 overflow-visible" width={innerW} height={graph.height + 16}>
          <g transform="translate(0 16)">
            {edges
              .sort((p, q) => Number(p.on) - Number(q.on))
              .map((e) => (
                <path
                  key={e.key}
                  d={e.d}
                  fill="none"
                  strokeWidth={e.on ? 2 : 1}
                  className={cn(e.on ? "stroke-accent" : "stroke-border-strong", lit !== null && !e.on && "opacity-40")}
                />
              ))}
          </g>
        </svg>
        {graph.cols.map((col, ci) => (
          <ul key={COLS[ci]} aria-label={COLS[ci]} className="contents">
            {col.map((n) => {
              const isSel = n.id === selected;
              const quiet = lit !== null ? dim(n.id) : Boolean(n.other);
              const rich = n.h === H_RICH;
              const common = cn(
                "absolute flex items-center gap-2 rounded-(--radius-sm) border bg-surface px-2 text-left transition-opacity duration-(--dur-2)",
                n.status && !quiet ? "border-2 border-waste-fill" : "border-border",
                isSel && "outline-2 outline-offset-2 outline-accent",
                quiet && "opacity-45",
                activeCol === ci && !dim(n.id) && "border-accent",
                n.kind !== "more" && "hover:border-border-strong",
              );
              const style = { left: xs[ci], top: n.y + 16, width: COL_W[ci], height: n.h };
              if (n.kind === "more") {
                // Every folded count is a button that opens the whole graph, drawn as one (solid edge, fill, a plus).
                return (
                  <li key={n.id} className="contents">
                    <button
                      type="button"
                      data-more={n.id}
                      onClick={() => {
                        expand(n.id === "more-rooms");
                      }}
                      className="absolute flex items-center gap-1 rounded-(--radius-sm) border border-border-strong bg-overlay px-2 text-left type-label-12 text-text-2 hover:bg-hover hover:text-text"
                      style={style}
                    >
                      <Plus aria-hidden className="size-(--icon-sm) shrink-0" />
                      {n.name}
                    </button>
                  </li>
                );
              }
              return (
                <li key={n.id} className="contents">
                  <button
                    type="button"
                    aria-pressed={isSel}
                    data-lit={lit?.has(n.id) ? "" : undefined}
                    title={n.name}
                    onClick={() => {
                      if (n.other) onBuilding(n.other);
                      else onSelect(n.id, n.kind as NodeKind);
                    }}
                    className={common}
                    style={style}
                  >
                    {n.status ? <StatusIcon status={n.status} size="sm" /> : null}
                    {rich ? (
                      <span className="flex min-w-0 flex-1 flex-col">
                        <span className="truncate type-label-13 text-text">{n.name}</span>
                        {n.sub ? (
                          <span title={n.sub} className="truncate type-copy-12 text-text-2">
                            {n.sub}
                          </span>
                        ) : null}
                      </span>
                    ) : (
                      <>
                        <span className="min-w-0 flex-1 truncate type-copy-13 text-text">{n.name}</span>
                        {n.value ? <span className={cn("shrink-0 type-label-12 tabular", n.cold ? "text-cold-fg" : "text-text-2")}>{n.value}</span> : null}
                      </>
                    )}
                  </button>
                </li>
              );
            })}
          </ul>
        ))}
      </div>
      </ZoomPan>
      {children}
    </div>
  );
}
