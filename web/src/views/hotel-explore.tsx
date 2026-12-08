import { BedDouble, Building2, ChevronDown, ChevronRight, ChevronUp, Crosshair, Layers, PanelRight } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { setAsk } from "@/components/ask-store";
import { StatusIcon } from "@/components/status";
import { Tower3D } from "@/components/tower-3d";
import { Button } from "@/components/ui/button";
import { IconButton } from "@/components/ui/icon-button";
import { Segmented } from "@/components/ui/segmented";
import { EmptyState, Skeleton } from "@/components/ui/states";
import { openYourCopy, useYourCopy } from "@/data/commands";
import { copyLastDay, runOnCopy, usePromise, weekTo } from "@/data/fields/ask-graph";
import {
  aboveLimit,
  countsOf,
  floorBands,
  hourKey,
  keptLimit,
  readingAt,
  roomsOfCards,
  roomStates,
  stayText,
  useHotelNight,
  type HotelNight,
} from "@/data/fields/hotel";
import { runningNew, statusOf, useInbox, useScreenReady, type TodayItem } from "@/data/fields/today";
import { HOTEL_SITE, ROOM_STATES, STATE_WORD, type RoomState } from "@/data/hotel";
import type { Status } from "@/data/model";
import { DOCKED, useMedia } from "@/lib/use-media";
import { cn } from "@/lib/cn";
import { dayYear, time } from "@/lib/format";
import type { TowerLook } from "@/scene/tower-control";
import { AskPanel } from "@/views/agent-panel";
import { ExploreDock, ViewToolbar } from "@/views/explore-frame";
import { GraphWalk, WALK_LIMIT } from "@/views/graph-walk";

/**
 * The hotel's Explore, as the campus's: one selection (a floor, a room, a card) held in the address, two views of it
 * (the tower in 3D, and Connections, the hotel's graph walked on the visitor's copy), and the details dock. Everything
 * is read from the hotel's copy and its bundle, never from the campus: the tower, the stays and the room findings
 * (`useHotelNight`), the cards (`agent_inbox`), the walk (`agent_affected`), a room's stay (`agent_room_stays`).
 */

/** The hour the tower opens on: the evening of the last day the stays cover, as on Tonight. */
const EVENING = 20;

/** The colour token of a room tile, by its state; a room above the humidity limit takes `OVER`. Tonight's tower uses the same. */
const TONE: Readonly<Record<RoomState | "unknown", string>> = {
  rented: "text-3",
  out: "border-strong",
  arrival: "text-2",
  unrented: "scene-slab-side-a",
  ooo: "scene-edge",
  unknown: "scene-slab-side-a",
};
const OVER = "fault-fill";

/** From the tablet breakpoint the panel opens beside part of the tower; below it, it covers the whole screen. */
const SHEET = `(min-width: ${getComputedStyle(document.documentElement).getPropertyValue("--breakpoint-tablet").trim()})`;

/**
 * Where the walk starts unless the address names a node: the cooling station that serves the tower or, when the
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

/** One room's stay on the night shown, read from the copy when the room is selected. */
function useStay(room: string | null, day: string): string | null {
  const { phase } = useYourCopy(HOTEL_SITE);
  const [stay, setStay] = useState<{ room: string; text: string } | null>(null);
  useEffect(() => {
    if (phase !== "open" || !room) return;
    let live = true;
    openYourCopy(HOTEL_SITE)
      .then((copy) => copy.run("agent_room_stays", { space: room, since: day, until: day, limit: 5 }))
      .then(
        ({ rows }) => {
          if (live) setStay({ room, text: stayText(rows[0]) });
        },
        () => {
          if (live) setStay({ room, text: "The stay could not be read." });
        },
      );
    return () => {
      live = false;
    };
  }, [phase, room, day]);
  return stay?.room === room ? stay.text : null;
}

/** The selection, read from the address: a floor (by its id, as Review's links name it), a room or a room group, and a card or finding. */
interface Selection {
  floor: number | null;
  room: string | null;
  card: TodayItem | null;
  /** The rooms the selected card or finding is on (their zones), to outline. */
  zones: ReadonlySet<string>;
}

function selectionOf(params: URLSearchParams, night: HotelNight | null, items: readonly TodayItem[]): Selection {
  const rooms = night?.tower.rooms ?? [];
  const asked = params.get("finding");
  // A link names a card, or one of the findings a card holds.
  const finding = asked ? night?.findings.find((f) => f.id === asked) : undefined;
  const card = items.find((i) => i.card.id === asked || i.card.finding.id === asked || (finding?.card ?? null) === i.card.id) ?? null;
  const zones = new Set<string>(
    card ? (night?.findings.filter((f) => f.card === card.card.id).map((f) => f.zone) ?? card.card.where.zones) : finding ? [finding.zone] : [],
  );
  // A room named by itself, by its room group, or as the node Connections walks from: one selection, two views.
  const named = [params.get("room"), params.get("zone"), params.get("node")].filter((x): x is string => x !== null);
  const room = named.flatMap((id) => rooms.find((r) => r.id === id || r.zone === id) ?? [])[0] ?? null;
  const floorParam = params.get("floor");
  const level = floorParam === "none" ? null : (rooms.find((r) => r.floorId === floorParam)?.floor ?? (floorParam && /^\d+$/.test(floorParam) ? Number(floorParam) : null));
  // With no floor named, a room opens its floor and a card its highest floor, as Tonight does.
  const cardFloor = [...zones].flatMap((z) => rooms.find((r) => r.zone === z)?.floor ?? []).sort((a, b) => b - a)[0] ?? null;
  const floor = room?.floor ?? (floorParam !== null ? level : cardFloor);
  return { floor, room: room?.id ?? null, card, zones };
}

/** Floor up, the open floor, floor down, a tick for each floor (coloured where a card needs you), and All. */
function FloorStepper({ floors, floor, bands, onFloor }: { floors: readonly number[]; floor: number | null; bands: ReadonlyMap<number, Status>; onFloor: (f: number | null) => void }) {
  const up = [...floors].sort((a, b) => a - b);
  const step = (dir: 1 | -1) => {
    const i = floor === null ? (dir > 0 ? -1 : up.length) : up.indexOf(floor);
    const next = up[Math.min(up.length - 1, Math.max(0, i + dir))];
    if (next !== undefined) onFloor(next);
  };
  return (
    <div className="absolute top-3 right-3 z-(--z-labels) flex w-16 flex-col items-center gap-1 rounded-(--radius-md) border border-border bg-raised py-1 shadow-e2">
      <IconButton label="Floor up" size="sm" tooltipSide="left" disabled={floor === up.at(-1)} onClick={() => { step(1); }}>
        <ChevronUp className="size-(--icon)" />
      </IconButton>
      <span className="type-label-13 tabular text-text" data-floor-shown={floor ?? "all"}>
        {floor ?? "All"}
      </span>
      <IconButton label="Floor down" size="sm" tooltipSide="left" disabled={floor === up[0]} onClick={() => { step(-1); }}>
        <ChevronDown className="size-(--icon)" />
      </IconButton>
      <div className="my-1 flex w-6 flex-col gap-px" aria-hidden>
        {floors.map((f) => (
          <span
            key={f}
            className={cn(
              "h-0.5 rounded-(--radius-full)",
              f === floor ? "bg-accent" : bands.get(f) === "fault" ? "bg-fault-fill" : bands.has(f) ? "bg-waste-fill" : "bg-border-strong",
            )}
          />
        ))}
      </div>
      {floor !== null ? (
        <button type="button" onClick={() => { onFloor(null); }} className="h-6 w-10 rounded-(--radius-sm) type-label-12 text-text-2 hover:bg-hover hover:text-text">
          All
        </button>
      ) : null}
    </div>
  );
}

function Rows({ rows }: { rows: [string, string, (string | undefined)?][] }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 type-copy-13">
      {rows.map(([k, v, cls]) => (
        <div key={k} className="contents">
          <dt className="text-text-2">{k}</dt>
          <dd className={cn("tabular text-text", cls)}>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

/** The cards that need someone, each a button that selects it; the selected one opens its Review. */
function CardList({ items, selected, onCard }: { items: readonly TodayItem[]; selected: string | null; onCard: (id: string) => void }) {
  if (!items.length) return <p className="type-copy-13 text-text-2">No card needs you here.</p>;
  return (
    <ul className="-mx-2 flex flex-col">
      {items.map(({ card }) => (
        <li key={card.id}>
          <button
            type="button"
            aria-current={card.id === selected}
            onClick={() => {
              onCard(card.id);
            }}
            className={cn("flex min-h-(--row) w-full items-center gap-2 rounded-(--radius-sm) px-2 py-1 text-left type-copy-13 text-text hover:bg-hover", card.id === selected && "bg-accent-subtle")}
          >
            <StatusIcon status={statusOf(card)} size="sm" />
            <span className="min-w-0 flex-1">{card.title}</span>
            <ChevronRight aria-hidden className="size-(--icon-sm) shrink-0 text-text-3" />
          </button>
        </li>
      ))}
    </ul>
  );
}

function Details({
  night,
  sel,
  at,
  states,
  over,
  limit,
  needs,
  onCard,
  onWalk,
}: {
  night: HotelNight;
  sel: Selection;
  at: string;
  states: ReadonlyMap<string, RoomState | null>;
  over: ReadonlySet<string>;
  limit: number;
  needs: readonly TodayItem[];
  onCard: (id: string) => void;
  onWalk: (id: string) => void;
}) {
  const { tower } = night;
  const r = tower.rooms.find((x) => x.id === sel.room);
  const stay = useStay(r?.id ?? null, tower.lastDay);
  const hour = time(new Date(`${at}+03:00`));
  const cardOn = (zones: ReadonlySet<string>) => needs.filter((i) => night.findings.some((f) => f.card === i.card.id && zones.has(f.zone)));
  const card = sel.card ? (
    <section className="flex flex-col gap-2 rounded-(--radius-md) border border-border p-3" data-dock-card={sel.card.card.id}>
      <div className="flex items-start gap-2">
        <StatusIcon status={statusOf(sel.card.card)} size="sm" />
        <h3 className="min-w-0 flex-1 type-label-13 text-text">{sel.card.card.title}</h3>
      </div>
      <p className="type-copy-12 text-text-2 tabular">
        {sel.zones.size} {sel.zones.size === 1 ? "room" : "rooms"} outlined in the tower
      </p>
      <div className="flex flex-wrap gap-2">
        <Link
          to={`/findings/${encodeURIComponent(sel.card.card.id)}/review?site=hotel`}
          className="inline-flex h-(--control-sm) items-center rounded-(--radius-md) bg-accent-solid px-2.5 type-label-13 text-on-solid hover:bg-accent-solid-hover"
        >
          Review
        </Link>
        <Button variant="ghost" size="sm" icon={<Crosshair aria-hidden className="size-(--icon-sm)" />} onClick={() => { onWalk(sel.card?.card.finding.id ?? ""); }}>
          Walk from here
        </Button>
      </div>
    </section>
  ) : null;

  if (r) {
    const state = states.get(r.id) ?? null;
    const reading = readingAt(night.readings, r.zone, at);
    return (
      <div className="flex flex-col gap-4 p-4" data-panel="room">
        <header className="flex items-center gap-2">
          <BedDouble aria-hidden className="size-(--icon) text-text-2" />
          <h2 className="type-heading-16 text-text">{r.name}</h2>
          <span className="ml-auto type-copy-12 text-text-2 tabular">Floor {r.floor}</span>
        </header>
        <Rows
          rows={[
            [`At ${hour}`, state ? STATE_WORD[state] : "No stay known"],
            ["Stay", stay ?? "Reading the stay"],
            ["Temperature", reading.temp === null ? "No reading" : `${reading.temp.toFixed(1)}\u00a0°C`],
            ["Humidity", reading.rh === null ? "No reading" : `${String(reading.rh)}\u00a0%${over.has(r.id) ? ` · above ${String(limit)}\u00a0%` : ""}`, over.has(r.id) ? "text-fault-fg" : undefined],
          ]}
        />
        <Button variant="secondary" size="sm" className="self-start" icon={<Crosshair aria-hidden className="size-(--icon-sm)" />} onClick={() => { onWalk(r.id); }}>
          What serves it
        </Button>
        {card}
        <CardList items={cardOn(new Set([r.zone]))} selected={sel.card?.card.id ?? null} onCard={onCard} />
      </div>
    );
  }
  if (sel.floor !== null) {
    const rooms = tower.rooms.filter((x) => x.floor === sel.floor);
    const counts = countsOf(new Map(rooms.map((x) => [x.id, states.get(x.id) ?? null])));
    const high = rooms.filter((x) => over.has(x.id)).length;
    return (
      <div className="flex flex-col gap-4 p-4" data-panel="floor">
        <header className="flex items-center gap-2">
          <Layers aria-hidden className="size-(--icon) text-text-2" />
          <h2 className="type-heading-16 text-text">Floor {sel.floor}</h2>
          <span className="ml-auto type-copy-12 text-text-2 tabular">{rooms.length} rooms</span>
        </header>
        <Rows
          rows={[
            ...ROOM_STATES.filter((s) => counts.byState[s] > 0).map((s): [string, string] => [STATE_WORD[s], String(counts.byState[s])]),
            ...(high ? [[`Above ${String(limit)}\u00a0%`, String(high), "text-fault-fg"] as [string, string, string]] : []),
          ]}
        />
        <p className="-mt-2 type-copy-12 text-text-3">At {hour}. Select a room for its stay and readings.</p>
        {card}
        <CardList items={cardOn(new Set(rooms.map((x) => x.zone)))} selected={sel.card?.card.id ?? null} onCard={onCard} />
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-4 p-4" data-panel="tower">
      <header className="flex items-center gap-2">
        <Building2 aria-hidden className="size-(--icon) text-text-2" />
        <h2 className="type-heading-16 text-text">Hotel tower</h2>
        <span className="ml-auto type-copy-12 text-text-2 tabular">
          {tower.floors.length} floors · {tower.rooms.length} rooms
        </span>
      </header>
      {card}
      <CardList items={needs} selected={sel.card?.card.id ?? null} onCard={onCard} />
    </div>
  );
}

export function HotelExplore() {
  const [params, setParams] = useSearchParams();
  const view = params.get("view") === "connections" ? "connections" : "3d";
  const night = useHotelNight();
  const { inbox } = useInbox(HOTEL_SITE);
  const docked = useMedia(DOCKED);
  const sheet = useMedia(SHEET);
  const [dockOpen, setDockOpen] = useState(params.get("dock") === "open");
  const [hour, setHour] = useState(EVENING);
  useEffect(() => {
    if (params.get("tab") === "agent") setAsk(true);
  }, [params]);

  const data = night.phase === "ready" ? night.value : null;
  const items = useMemo(() => (inbox.phase === "ready" ? inbox.value.items : []), [inbox]);
  const needs = useMemo(() => items.filter((i) => runningNew(i.card)), [items]);
  const sel = selectionOf(params, data, items);

  const at = data ? hourKey(data.tower.lastDay, hour) : "";
  const limit = keptLimit() ?? data?.rules.humidityLimit ?? 0;
  const states = useMemo(() => (data ? roomStates(data.tower, data.stays, data.findings, at, data.readings) : new Map<string, RoomState | null>()), [data, at]);
  const over = useMemo(() => (data ? aboveLimit(data.tower, data.readings, at, limit) : new Set<string>()), [data, at, limit]);
  const byCard = useMemo(() => roomsOfCards(data?.findings ?? []), [data]);
  const floorOfZone = useMemo(() => new Map((data?.tower.rooms ?? []).map((r) => [r.zone, r.floor])), [data]);
  const picked = sel.card?.card.id ?? null;
  const bands = useMemo(
    () => floorBands<Status>(needs.map(({ card }) => ({ id: card.id, tone: statusOf(card) })), byCard, (z) => floorOfZone.get(z), picked, "fault"),
    [needs, byCard, floorOfZone, picked],
  );
  const lit = useMemo(() => new Set((data?.tower.rooms ?? []).filter((r) => sel.zones.has(r.zone)).map((r) => r.id)), [data, sel.zones]);
  const look = useMemo<TowerLook>(() => {
    const rooms = new Map<string, string>();
    for (const r of data?.tower.rooms ?? []) rooms.set(r.id, over.has(r.id) ? OVER : TONE[states.get(r.id) ?? "unknown"]);
    return { rooms, floors: bands, changed: lit };
  }, [data, states, over, bands, lit]);

  // Connections starts at the address's node, else the selected room, else the selected card's finding, else the tower's station.
  const selectedStart = params.get("node") ?? sel.room ?? sel.card?.card.finding.id ?? null;
  const fallback = usePromise(view === "connections" && !selectedStart ? `${HOTEL_SITE}|start` : null, hotelStart);
  const start = selectedStart ?? (fallback.phase === "ready" ? fallback.value : null);
  useScreenReady(view === "3d" ? night.phase !== "loading" && inbox.phase !== "loading" : selectedStart !== null || fallback.phase !== "loading");

  const update = (patch: Record<string, string | null>, push = false) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(patch)) {
      if (v === null) next.delete(k);
      else next.set(k, v);
    }
    setParams(next, { replace: !push });
  };
  const floorId = (f: number | null) => (f === null ? "none" : (data?.tower.rooms.find((r) => r.floor === f)?.floorId ?? String(f)));
  const selectFloor = (f: number | null) => {
    update({ floor: floorId(f), room: null, zone: null, node: null });
    // On a phone the panel covers the tower, so stepping through floors leaves it shut until Details is pressed.
    if (f !== null && sheet) setDockOpen(true);
  };
  const selectRoom = (id: string) => {
    const r = data?.tower.rooms.find((x) => x.id === id);
    update({ room: id, zone: null, floor: r ? floorId(r.floor) : null, node: null });
    setDockOpen(true);
  };
  const selectCard = (id: string) => {
    update({ finding: id === picked ? null : id, floor: null, room: null, zone: null, node: null });
  };
  const walk = (id: string) => {
    update({ view: "connections", node: id }, true);
  };

  // A guest room's room group is named by the room's number; the store names the rooms, not their groups.
  const groupNumber = useMemo(() => new Map((data?.tower.rooms ?? []).map((r) => [r.zone, r.number])), [data]);
  const nameOf = (id: string) => {
    const n = groupNumber.get(id);
    return n ? `Room group ${n}` : null;
  };

  const hourText = data ? time(new Date(`${at}+03:00`)) : "";
  const crumbs = [
    { label: "Hotel tower", onClick: () => { selectFloor(null); } },
    ...(sel.floor !== null ? [{ label: `Floor ${String(sel.floor)}`, onClick: () => { update({ room: null, zone: null }); } }] : []),
    ...(sel.room ? [{ label: data?.tower.rooms.find((r) => r.id === sel.room)?.name ?? sel.room }] : []),
  ];

  return (
    <div className="relative flex min-h-0 flex-1">
      <div className="flex min-w-0 flex-1 flex-col">
        <ViewToolbar
          about="Schematic tower, not to scale. Floors and guest rooms come from the hotel's graph; positions are drawn."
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
          crumbs={docked || view === "connections" ? null : crumbs}
          dockButton={
            docked ? null : (
              <Button variant="secondary" size="sm" aria-expanded={dockOpen} onClick={() => { setDockOpen((o) => !o); }} icon={<PanelRight aria-hidden className="size-(--icon-sm)" />}>
                <span className="max-tablet:sr-only">Details</span>
              </Button>
            )
          }
        />
        {view === "connections" ? (
          fallback.phase === "error" ? (
            <p className="p-6 type-copy-13 text-text-2">{fallback.error.message}</p>
          ) : start ? (
            <GraphWalk
              site={HOTEL_SITE}
              start={start}
              nameOf={nameOf}
              onStart={(id) => {
                update({ node: id }, true);
              }}
            />
          ) : (
            <div role="status" aria-busy="true" aria-label="Walking the graph" className="flex flex-col gap-3 p-6">
              <Skeleton className="h-8 w-64" />
              <Skeleton className="h-64 w-full" />
            </div>
          )
        ) : data ? (
          <>
            <div className="relative flex min-h-0 flex-1" data-bands={[...bands.keys()].sort((a, b) => a - b).join(" ")}>
              <Tower3D
                className="min-h-0 flex-1"
                tower={data.tower}
                look={look}
                floor={sel.floor}
                room={sel.room}
                onFloor={selectFloor}
                onRoom={selectRoom}
                label={`Hotel tower in 3D at ${hourText}. ${sel.floor !== null ? `Floor ${String(sel.floor)} is open.` : "All floors closed."} Floors with a coloured band have cards that need you.`}
              />
              <FloorStepper floors={data.tower.floors} floor={sel.floor} bands={bands} onFloor={selectFloor} />
            </div>
            <div className="flex min-h-(--lanes-header-h) shrink-0 flex-wrap items-center gap-x-4 gap-y-1 border-t border-border bg-surface px-4 py-1">
              <label htmlFor="explore-hour" className="type-label-13 text-text">
                Hour shown
              </label>
              <input
                id="explore-hour"
                type="range"
                min={0}
                max={23}
                step={1}
                value={hour}
                onChange={(e) => {
                  setHour(Number(e.target.value));
                }}
                aria-valuetext={`${hourText}, ${dayYear(new Date(`${at}+03:00`))}`}
                className="w-48 accent-accent max-tablet:w-32"
              />
              <span data-hour className="type-copy-13 text-text-2 tabular">
                {hourText}, {dayYear(new Date(`${at}+03:00`))}
              </span>
            </div>
          </>
        ) : night.phase === "error" ? (
          <EmptyState className="flex-1" icon={Building2} title="Barid could not load the tower" alert body={`${night.error.message} Nothing was changed in the building.`} />
        ) : (
          <div role="status" aria-busy="true" aria-label="Loading the hotel tower" className="flex min-h-0 flex-1 items-center justify-center bg-canvas">
            <span className="type-copy-13 text-text-3">Loading the hotel tower</span>
          </div>
        )}
      </div>
      <ExploreDock
        docked={docked}
        open={dockOpen}
        onClose={() => {
          setDockOpen(false);
        }}
        details={
          data ? (
            <Details night={data} sel={sel} at={at} states={states} over={over} limit={limit} needs={needs} onCard={selectCard} onWalk={walk} />
          ) : (
            <div className="flex flex-col gap-3 p-4">
              <Skeleton className="w-2/3" />
              <Skeleton className="h-16 w-full" />
            </div>
          )
        }
        agent={<AskPanel site={HOTEL_SITE} card={picked} />}
      />
    </div>
  );
}
