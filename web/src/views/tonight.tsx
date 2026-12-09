import { ArrowDownRight, Bot, CircleAlert, CircleCheck, Clock, Droplets, Undo2 } from "lucide-react";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router";

import { showAnswer } from "@/components/ask-store";
import { approveCard, dismissCard, expectCard, memoryActions, withdrawCard } from "@/components/decide";
import { CopyStrip, OutdatedCopyBanner } from "@/components/copy-strip";
import { DismissDialog } from "@/components/dismiss-dialog";
import { ErrorBoundary } from "@/components/error-boundary";
import { StoreCard } from "@/components/finding-card";
import { MemoryPanel } from "@/components/memory-note";
import { MoreMenu } from "@/components/more-menu";
import { StaleBanner } from "@/components/stale-banner";
import { StatusIcon } from "@/components/status";
import { TourSlot } from "@/components/tour";
import { Tower3D } from "@/components/tower-3d";
import { Button } from "@/components/ui/button";
import { Disclosure, InfoMark } from "@/components/ui/popover";
import { Segmented } from "@/components/ui/segmented";
import { EmptyState, Skeleton } from "@/components/ui/states";
import { Tooltip } from "@/components/ui/tooltip";
import { WorkOrderButton } from "@/components/work-order-button";
import { Stat } from "@/components/viz";
import { openYourCopy, useYourCopy } from "@/data/commands";
import { explainedBy, recordedAnswers, type RecordedAnswer } from "@/data/fields/ask";
import {
  aboveLimit,
  countsOf,
  explainRules,
  hourKey,
  keepLimit,
  keptLimit,
  readingAt,
  stayText,
  floorBands,
  roomsOfCards,
  roomStates,
  sharedWords,
  useHotelNight,
  useKinds,
  whereLine,
  type Counts,
  type HotelNight,
} from "@/data/fields/hotel";
import {
  endedUndecided,
  isRunning,
  reasonWord,
  runningNew,
  statusOf,
  storeTime,
  useInbox,
  useScreenReady,
  type TodayItem,
} from "@/data/fields/today";
import { HOTEL_SITE, ROOM_STATES, STATE_WORD, type HotelRoom, type RoomState, type Tower } from "@/data/hotel";
import type { Status } from "@/data/model";
import { cn } from "@/lib/cn";
import { dayYear, time } from "@/lib/format";
import type { TowerLook } from "@/scene/tower-control";
import { workOrderOf } from "@/data/contract";

/** The tower tile's colour token for each state. A room above the visitor's humidity limit takes `OVER_TONE`. */
const TONES: Record<RoomState | "unknown", string> = {
  rented: "text-3",
  out: "border-strong",
  arrival: "text-2",
  unrented: "scene-slab-side-a",
  ooo: "scene-edge",
  unknown: "scene-slab-side-a",
};
const OVER_TONE = "fault-fill";

/** The hour the page opens on: the evening of the last day. */
const EVENING = 20;

function Glyph({ state }: { state: RoomState | null }) {
  if (state === "rented") return <span aria-hidden className="size-2 rounded-(--radius-sm) bg-text-2" />;
  if (state === "out") return <span aria-hidden className="size-2 rounded-(--radius-sm) border border-text-2" />;
  if (state === "arrival") return <ArrowDownRight aria-hidden className="size-(--icon-sm) text-text-2" />;
  return null;
}

function Cell({
  room,
  state,
  over,
  lit,
  selected,
  onSelect,
}: {
  room: HotelRoom;
  state: RoomState | null;
  over: boolean;
  lit: boolean;
  selected: boolean;
  onSelect: () => void;
}) {
  const fill = over ? "bg-fault-fill" : state === "unrented" ? "bg-overlay" : "bg-surface";
  const words = `${room.name}, ${state ? STATE_WORD[state] : "no stay known"}${over ? ", above your humidity limit" : ""}${lit ? ", in the selected finding" : ""}`;
  return (
    <Tooltip label={words}>
      <button
        type="button"
        onClick={onSelect}
        aria-label={words}
        aria-pressed={selected}
        data-room={room.id}
        data-state={state ?? "unknown"}
        data-over={over || undefined}
        data-lit={lit || undefined}
        className={cn(
          "relative flex h-6 items-center justify-center rounded-(--radius-sm) border",
          state === "unrented" && !over ? "border-dashed border-border-strong" : lit ? "border-text" : "border-border-subtle",
          fill,
          state === "ooo" && "hatch",
          selected && "outline-2 outline-offset-1 outline-accent",
        )}
      >
        <Glyph state={state} />
      </button>
    </Tooltip>
  );
}

/** Every room, floor by floor: the tower as a grid, for the eye and for the keyboard. */
function Rack({
  tower,
  states,
  over,
  lit,
  floor,
  room,
  onFloor,
  onRoom,
}: {
  tower: Tower;
  states: ReadonlyMap<string, RoomState | null>;
  over: ReadonlySet<string>;
  lit: ReadonlySet<string>;
  floor: number | null;
  room: string | null;
  onFloor: (f: number) => void;
  onRoom: (r: HotelRoom) => void;
}) {
  const byFloor = useMemo(() => new Map(tower.floors.map((f) => [f, tower.rooms.filter((r) => r.floor === f)])), [tower]);
  const cols = { gridTemplateColumns: `2.25rem repeat(${String(tower.perFloor)}, minmax(0, 1fr))` };
  return (
    <div className="flex flex-col gap-0.5">
      {tower.floors.map((f) => {
        const sel = floor === f;
        return (
          <div key={f} style={cols} className={cn("relative grid items-center gap-0.5 rounded-(--radius-sm) py-px", sel && "bg-accent-subtle")}>
            <button
              type="button"
              onClick={() => {
                onFloor(f);
              }}
              aria-pressed={sel}
              className={cn("h-6 rounded-(--radius-sm) pl-1 text-left type-label-13 tabular hover:text-text", sel ? "text-text" : "text-text-2")}
            >
              <span className="sr-only">Floor </span>
              {f}
            </button>
            {(byFloor.get(f) ?? []).map((r) => (
              <Cell
                key={r.id}
                room={r}
                state={states.get(r.id) ?? null}
                over={over.has(r.id)}
                lit={lit.has(r.id)}
                selected={room === r.id}
                onSelect={() => {
                  onRoom(r);
                }}
              />
            ))}
          </div>
        );
      })}
    </div>
  );
}

/** The legend draws the rack's own cells, each with the number of rooms in that state at the hour shown. */
function Legend({ counts, over, limit }: { counts: Counts; over: number; limit: number }) {
  const cell = (cls: string, glyph: ReactNode, word: string, n: number, key: string) => (
    <li key={key} data-legend={key} data-count={n} className="flex items-center gap-1.5">
      <span aria-hidden className={cn("flex h-4 w-5 items-center justify-center rounded-(--radius-sm) border", cls)}>
        {glyph}
      </span>
      {word} <span className="tabular text-text">{n}</span>
    </li>
  );
  const glyphs: Record<RoomState, [string, ReactNode]> = {
    rented: ["border-border-subtle bg-surface", <Glyph key="g" state="rented" />],
    out: ["border-border-subtle bg-surface", <Glyph key="g" state="out" />],
    arrival: ["border-border-subtle bg-surface", <Glyph key="g" state="arrival" />],
    unrented: ["border-dashed border-border-strong bg-overlay", null],
    ooo: ["hatch border-border-subtle", null],
  };
  return (
    <ul aria-label="Rooms by state" className="flex flex-wrap items-center gap-x-4 gap-y-1 type-copy-12 text-text-2">
      {ROOM_STATES.map((s) => cell(glyphs[s][0], glyphs[s][1], STATE_WORD[s], counts.byState[s], s))}
      {cell("border-border-subtle bg-fault-fill", null, `Above ${String(limit)} %`, over, "over")}
    </ul>
  );
}

/** One room's stay, read from the copy on demand: from check-in to check-out, with the head count. */
function useStay(room: string | null, day: string) {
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

function Panel({
  night,
  at,
  states,
  over,
  limit,
  floor,
  room,
  cardsOfRoom,
}: {
  night: HotelNight;
  at: string;
  states: ReadonlyMap<string, RoomState | null>;
  over: ReadonlySet<string>;
  limit: number;
  floor: number | null;
  room: string | null;
  cardsOfRoom: (zone: string) => string[];
}) {
  const r = night.tower.rooms.find((x) => x.id === room);
  const stay = useStay(r?.id ?? null, night.tower.lastDay);
  const hour = time(new Date(`${at}+03:00`));
  if (r) {
    const state = states.get(r.id) ?? null;
    const reading = readingAt(night.readings, r.zone, at);
    const titles = cardsOfRoom(r.zone);
    return (
      <div className="flex flex-col gap-3 p-4" data-panel="room">
        <h3 className="type-heading-16 text-text">{r.name}</h3>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 type-copy-13">
          <dt className="text-text-2">At {hour}</dt>
          <dd className="text-text" data-room-state={state ?? "unknown"}>
            {state ? STATE_WORD[state] : "No stay known"}
          </dd>
          <dt className="text-text-2">Stay</dt>
          <dd className="text-text">{stay ?? "Reading the stay"}</dd>
          <dt className="text-text-2">Temperature</dt>
          <dd className="tabular text-text" data-temp={reading.temp ?? undefined}>
            {reading.temp === null ? "No reading" : `${reading.temp.toFixed(1)}\u00a0°C`}
          </dd>
          <dt className="text-text-2">Humidity</dt>
          <dd className={cn("tabular", over.has(r.id) ? "text-fault-fg" : "text-text")} data-rh={reading.rh ?? undefined}>
            {reading.rh === null ? "No reading" : `${String(reading.rh)}\u00a0%`}
            {over.has(r.id) ? ` · above ${String(limit)}\u00a0%` : ""}
          </dd>
        </dl>
        {titles.length ? (
          <ul className="flex flex-col gap-1">
            {titles.map((t) => (
              <li key={t} className="type-copy-13 text-text">
                {t}
              </li>
            ))}
          </ul>
        ) : (
          <p className="type-copy-13 text-text-2">No finding on this room.</p>
        )}
      </div>
    );
  }
  if (floor !== null) {
    const rooms = night.tower.rooms.filter((x) => x.floor === floor);
    const counts = countsOf(new Map(rooms.map((x) => [x.id, states.get(x.id) ?? null])));
    const parts = ROOM_STATES.map((s) => ({ n: counts.byState[s], word: STATE_WORD[s].toLowerCase() })).filter((x) => x.n > 0);
    const high = rooms.filter((x) => over.has(x.id)).length;
    return (
      <div className="flex flex-col gap-2 p-4" data-panel="floor">
        <h3 className="type-heading-16 text-text">Floor {floor}</h3>
        <p className="type-copy-13 text-text-2 tabular">
          At {hour}:{" "}
          {parts.map((x, i) => (
            <span key={x.word}>
              {i > 0 ? " · " : ""}
              <span className="type-label-13 text-text">{x.n}</span> {x.word}
            </span>
          ))}
          {high ? ` · ${String(high)} above ${String(limit)}\u00a0%` : ""}
        </p>
      </div>
    );
  }
  return <p className="p-4 type-copy-13 text-text-2">Select a floor or a room.</p>;
}

/** The humidity limit: the one the stored rule uses, and the one the visitor tries. Nothing here is a finding. */
function LimitControl({ stored, limit, over, hour, onLimit }: { stored: number; limit: number; over: number; hour: string; onLimit: (v: number) => void }) {
  return (
    <div className="flex flex-col gap-2 border-t border-border-subtle p-4" data-limit-box>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <label htmlFor="rh-limit" className="type-label-13 text-text">
          Humidity limit, %
        </label>
        <input
          id="rh-limit"
          type="number"
          inputMode="numeric"
          min={30}
          max={90}
          step={1}
          value={limit}
          onChange={(e) => {
            const v = Number(e.target.value);
            if (Number.isFinite(v)) onLimit(Math.min(90, Math.max(30, Math.round(v))));
          }}
          className="h-(--control-sm) w-16 rounded-(--radius-md) border border-border bg-surface px-2 type-copy-13 text-text tabular"
        />
        {limit !== stored ? (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              onLimit(stored);
            }}
          >
            Use the rule&rsquo;s {stored}&nbsp;%
          </Button>
        ) : null}
        <InfoMark label="About the humidity limit">
          <p className="type-copy-13 text-text">
            The rule&rsquo;s own limit is {stored}&nbsp;%. Your limit marks rooms in the tower; it is not a finding, and findings keep the rule&rsquo;s limit.
          </p>
        </InfoMark>
      </div>
      <p role="status" data-over-count={over} className="flex items-center gap-1.5 type-copy-13 text-text">
        <Droplets aria-hidden className="size-(--icon-sm) text-text-2" />
        {over} {over === 1 ? "room" : "rooms"} above {limit}&nbsp;% at {hour}
      </p>
    </div>
  );
}

function RulesNote({ night }: { night: HotelNight }) {
  const words = explainRules(night.rules);
  return (
    <Disclosure summary="The two room rules" buttonClassName="type-copy-12">
      <div className="mt-1.5 flex max-w-(--measure-narrow) flex-col gap-1.5" data-rules>
        <p className="type-copy-13 text-text">{words.reference}</p>
        <p className="type-copy-13 text-text-2">{words.rented}</p>
        <p className="type-copy-13 text-text-2">{words.unrented}</p>
        <p className="type-copy-13 text-text-2">{words.back}</p>
        <p className="type-copy-13 text-text-2">{words.dehumidify}</p>
        <p className="type-copy-13 text-text-2">{words.limit}</p>
      </div>
    </Disclosure>
  );
}

function ReviewedRow({ item }: { item: TodayItem }) {
  const { card } = item;
  const d = card.decision;
  const at = storeTime(d?.at);
  const what =
    card.state === "approved"
      ? `Approved · work order ${workOrderOf(card)}`
      : card.state === "dismissed"
        ? `Dismissed: ${reasonWord(d?.reason_code ?? null)}`
        : card.state === "withdrawn"
          ? "Approval withdrawn, kept on record"
          : "Decided";
  return (
    <li className="flex items-center gap-2.5 px-4 py-2.5" data-decided={card.id}>
      {card.state === "approved" ? (
        <Clock aria-hidden className="size-(--icon) shrink-0 text-text-2" />
      ) : (
        <CircleCheck aria-hidden className="size-(--icon) shrink-0 text-text-3" />
      )}
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="truncate type-label-14 text-text">{card.title}</span>
        <span className="truncate type-copy-12 text-text-2">
          {what}
          {at ? ` · ${dayYear(at)} ${time(at)}` : ""}
        </span>
      </span>
      {card.state === "approved" || card.state === "verified" ? <WorkOrderButton item={item} site={HOTEL_SITE} look="icon" /> : null}
      {card.state === "approved" ? (
        <Button
          variant="ghost"
          size="sm"
          icon={<Undo2 aria-hidden className="size-(--icon-sm)" />}
          onClick={() => {
            void withdrawCard(card, HOTEL_SITE);
          }}
        >
          Undo
        </Button>
      ) : null}
    </li>
  );
}

/** The hotel's recorded answers, read once the screen is ready, so the first view waits for nothing new. */
function useAnswersWhenReady(ready: boolean): readonly RecordedAnswer[] {
  const [answers, setAnswers] = useState<readonly RecordedAnswer[]>([]);
  useEffect(() => {
    if (!ready) return;
    let live = true;
    // A failed read shows no link here; Ask Barid itself says why it has no answers.
    recordedAnswers(HOTEL_SITE).then(
      (value) => {
        if (live) setAnswers(value);
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [ready]);
  return answers;
}

/** A card from the hotel's inbox: the store card, plus where it is in words, what its rooms share, and the action. */
function HotelCard({
  item,
  tower,
  selected,
  explained,
  onSelect,
  onDismiss,
}: {
  item: TodayItem;
  tower: Tower;
  selected: boolean;
  /** The recorded answer that explains this card, if one does. */
  explained: RecordedAnswer | null;
  onSelect: () => void;
  onDismiss: () => void;
}) {
  const { card } = item;
  // The first view can draw the card before the copy opens; a decision waits for the copy.
  const copyOpen = useYourCopy(HOTEL_SITE).phase === "open";
  const where = whereLine(card);
  // The place line already names the card's floors; what else its rooms share (a riser, a unit) is the graph's news.
  const beyond = (card.where.shared ?? []).filter((id) => !tower.rooms.some((r) => r.floorId === id));
  const kinds = useKinds(beyond);
  const shared = beyond.length ? sharedWords({ ...card, where: { ...card.where, shared: beyond } }, tower, kinds) : null;
  // One room is named; many are counted, and "Show rooms in the tower" lights them.
  const one = card.where.rooms === 1 && card.where.room_names?.length === 1 ? card.where.room_names[0] : null;
  return (
    <StoreCard
      item={item}
      selected={selected}
      brief
      place={<span className="type-copy-13 text-text-2">{where.place}</span>}
      memory={<MemoryPanel card={card} act={memoryActions(card, HOTEL_SITE)} />}
      actions={
        <div className="flex items-center gap-1">
          <MoreMenu title={card.title} onDismiss={onDismiss} />
          <Link
            to={`/findings/${encodeURIComponent(card.id)}/review?site=hotel`}
            className="inline-flex h-(--control) items-center rounded-(--radius-md) px-3 type-label-14 text-text-2 hover:bg-hover hover:text-text"
          >
            Review
          </Link>
          <Button
            variant={isRunning(card) ? "primary" : "secondary"}
            disabled={!copyOpen}
            onClick={() => {
              void approveCard(item, HOTEL_SITE);
            }}
          >
            Approve
          </Button>
        </div>
      }
    >
      <div className="flex flex-col gap-1 pl-6.5">
        {where.rooms ? (
          <p className="type-copy-13 text-text" data-where>
            {one ?? where.rooms}
          </p>
        ) : null}
        {shared ? (
          <p className="type-copy-13 text-text-2" data-shared>
            What they share: <span className="text-text">{shared}</span>
          </p>
        ) : null}
        {/* The store's action, quoted; its first two lines here, all of it on Review. */}
        <p data-agent-text="" className="line-clamp-1 type-copy-13 text-pretty text-text-2" data-action>
          {card.recommended_action}
        </p>
        <div className="flex flex-wrap items-center gap-1">
          <Button variant="ghost" size="sm" aria-pressed={selected} className="w-fit aria-pressed:bg-overlay aria-pressed:text-text" onClick={onSelect}>
            {selected ? "Hide rooms in the tower" : "Show rooms in the tower"}
          </Button>
          {explained ? (
            <Button
              variant="ghost"
              size="sm"
              data-explained={explained.id}
              icon={<Bot aria-hidden className="size-(--icon-sm)" />}
              onClick={() => {
                showAnswer(HOTEL_SITE, explained.id);
              }}
            >
              Ask Barid explained this
            </Button>
          ) : null}
        </div>
      </div>
    </StoreCard>
  );
}

function CardFrames() {
  return (
    <div role="status" aria-busy="true" aria-label="Loading the findings" className="flex flex-col gap-3">
      {[0, 1, 2].map((i) => (
        <div key={i} className="flex flex-col gap-3 rounded-(--radius-md) border border-border bg-surface p-4">
          <Skeleton className="w-3/5" />
          <Skeleton className="w-2/5" />
          <Skeleton className="w-4/5" />
          <Skeleton className="h-6 w-1/3" />
        </div>
      ))}
    </div>
  );
}

function TonightScreen() {
  const { copy, inbox, retry } = useInbox(HOTEL_SITE);
  const night = useHotelNight();
  const [params, setParams] = useSearchParams();
  const all = params.get("list") === "all";
  const [hour, setHour] = useState(EVENING);
  const [floor, setFloor] = useState<number | null>(null);
  const [room, setRoom] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  const [trial, setTrial] = useState<number | null>(keptLimit);
  const [dismissing, setDismissing] = useState<TodayItem | null>(null);
  const ready = inbox.phase === "ready" && night.phase === "ready";
  useScreenReady(ready);
  const answers = useAnswersWhenReady(ready);

  const items = useMemo(() => (inbox.phase === "ready" ? inbox.value.items : []), [inbox]);
  const needs = items.filter((i) => runningNew(i.card));
  const ended = items.filter((i) => endedUndecided(i.card));
  const toApply = items.filter((i) => i.card.state === "approved");
  const others = items.filter((i) => i.card.state !== "new" && i.card.state !== "approved");

  const data = night.phase === "ready" ? night.value : null;
  const stored = data?.rules.humidityLimit ?? 0;
  const limit = trial ?? stored;
  const at = data ? hourKey(data.tower.lastDay, hour) : "";
  const states = useMemo(() => (data ? roomStates(data.tower, data.stays, data.findings, at, data.readings) : new Map<string, RoomState | null>()), [data, at]);
  const counts = useMemo(() => countsOf(states), [states]);
  const over = useMemo(() => (data ? aboveLimit(data.tower, data.readings, at, limit) : new Set<string>()), [data, at, limit]);
  const byCard = useMemo(() => roomsOfCards(data?.findings ?? []), [data]);
  const zoneRoom = useMemo(() => new Map((data?.tower.rooms ?? []).map((r) => [r.zone, r])), [data]);
  const lit = useMemo(() => new Set([...(byCard.get(picked ?? "")?.keys() ?? [])].flatMap((z) => zoneRoom.get(z)?.id ?? [])), [byCard, picked, zoneRoom]);
  const titleOf = useMemo(() => new Map(items.map((i) => [i.card.id, i.card.title])), [items]);

  // The floors that carry a running card nobody has decided: a band on the floor, as Today colours its twin.
  // With a card picked, only that card's floors.
  const bands = useMemo(
    () =>
      floorBands<Status>(
        needs.map(({ card }) => ({ id: card.id, tone: statusOf(card) })),
        byCard,
        (zone) => zoneRoom.get(zone)?.floor,
        picked,
        "fault",
      ),
    [needs, byCard, zoneRoom, picked],
  );
  const bandsText = [...bands.keys()].sort((a, b) => a - b).join(" ");

  const look = useMemo<TowerLook>(() => {
    const rooms = new Map<string, string>();
    for (const r of data?.tower.rooms ?? []) rooms.set(r.id, over.has(r.id) ? OVER_TONE : TONES[states.get(r.id) ?? "unknown"]);
    return { rooms, floors: bands, changed: lit };
  }, [data, states, over, bands, lit]);

  const pick = (item: TodayItem) => {
    const next = picked === item.card.id ? null : item.card.id;
    setPicked(next);
    if (next && data) {
      const rooms = [...(byCard.get(next)?.keys() ?? [])].flatMap((z) => zoneRoom.get(z) ?? []);
      const first = rooms.map((r) => r.floor).sort((a, b) => b - a)[0];
      if (first !== undefined) setFloor(first);
      setRoom(null);
    }
  };
  const setLimit = (v: number) => {
    setTrial(v === stored ? null : v);
    keepLimit(v === stored ? null : v);
  };

  const hourText = data ? time(new Date(`${at}+03:00`)) : "";
  const list = (item: TodayItem) => (
    <HotelCard
      key={item.card.id}
      item={item}
      tower={data?.tower ?? { floors: [], rooms: [], perFloor: 0, lastDay: "" }}
      selected={picked === item.card.id}
      explained={explainedBy(answers, item.card)}
      onSelect={() => {
        pick(item);
      }}
      onDismiss={() => {
        setDismissing(item);
      }}
    />
  );

  return (
    <div className="flex min-h-0 flex-1 flex-col" data-first-cards-ms={inbox.phase === "ready" ? Math.round(inbox.value.at) : undefined}>
      {inbox.phase === "ready" ? <StaleBanner asOf={new Date(performance.timeOrigin + inbox.value.at)} /> : null}
      <OutdatedCopyBanner copy={copy} />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex max-w-(--content-max) flex-col gap-4 px-6 pt-5 pb-10 max-tablet:px-4">
          <header className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
            <h1 className="type-heading-24 text-text">Tonight</h1>
            <CopyStrip copy={copy} />
          </header>
          <TourSlot name="start" />
          <div role="status" aria-label="Hotel status" className="flex flex-wrap items-center gap-x-5 gap-y-1">
            <Stat icon={<StatusIcon status="waste" size="sm" />} value={inbox.phase === "ready" ? needs.length : "–"} word="need you" />
            <Stat
              value={data ? `${String(counts.rented)}/${String(counts.total)}` : "–"}
              word={data ? `rented, ${String(counts.share)} %` : "rented"}
              more="Rented rooms over all guest rooms at the hour shown"
            />
          </div>

          <div className="grid grid-cols-12 items-start gap-4">
            <section aria-labelledby="rack" className="col-span-7 flex flex-col gap-3 rounded-(--radius-md) border border-border bg-surface p-4 max-tablet:order-2 max-tablet:col-span-full">
              <h2 id="rack" className="sr-only">
                Room rack
              </h2>
              {data ? (
                <>
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                    <label htmlFor="hour" className="type-label-13 text-text">
                      Hour shown
                    </label>
                    <input
                      id="hour"
                      type="range"
                      min={0}
                      max={23}
                      step={1}
                      value={hour}
                      onChange={(e) => {
                        setHour(Number(e.target.value));
                      }}
                      aria-valuetext={`${hourText}, ${dayYear(new Date(`${at}+03:00`))}`}
                      className="w-48 accent-accent"
                    />
                    <span data-hour className="type-copy-13 text-text-2 tabular">
                      {hourText}, {dayYear(new Date(`${at}+03:00`))}
                    </span>
                  </div>
                  {/* The key sits above the rack: 27 floors push anything below it out of the first screen. */}
                  <Legend counts={counts} over={over.size} limit={limit} />
                  <Rack
                    tower={data.tower}
                    states={states}
                    over={over}
                    lit={lit}
                    floor={floor}
                    room={room}
                    onFloor={(f) => {
                      setFloor(f === floor ? null : f);
                      setRoom(null);
                    }}
                    onRoom={(r) => {
                      setFloor(r.floor);
                      setRoom(r.id);
                    }}
                  />
                  <div className="-mx-4 border-t border-border-subtle">
                    <Panel
                      night={data}
                      at={at}
                      states={states}
                      over={over}
                      limit={limit}
                      floor={floor}
                      room={room}
                      cardsOfRoom={(zone) => [...byCard].filter(([, rooms]) => rooms.has(zone)).flatMap(([id]) => titleOf.get(id) ?? [])}
                    />
                    <LimitControl stored={stored} limit={limit} over={over.size} hour={hourText} onLimit={setLimit} />
                  </div>
                  <RulesNote night={data} />
                </>
              ) : night.phase === "error" ? (
                <EmptyState icon={CircleAlert} title="Barid could not load the rooms" alert body={`${night.error.message} Nothing was changed in the building.`} />
              ) : (
                <Skeleton className="h-96 w-full" />
              )}
            </section>

            <div className="col-span-5 flex flex-col gap-4 max-tablet:order-1 max-tablet:col-span-full">
              {data ? (
                <section aria-label="Tower" data-bands={bandsText} className="overflow-hidden rounded-(--radius-md) border border-border bg-surface">
                  <Tower3D
                    className="h-(--tower-h-side)"
                    tower={data.tower}
                    look={look}
                    floor={floor}
                    room={room}
                    onFloor={(f) => {
                      setFloor(f);
                      setRoom(null);
                    }}
                    onRoom={(id) => {
                      setRoom(id);
                      setFloor(data.tower.rooms.find((r) => r.id === id)?.floor ?? floor);
                    }}
                    label={`Hotel tower in 3D at ${hourText}. ${floor !== null ? `Floor ${String(floor)} is open.` : "All floors closed."} ${picked !== null && bands.size > 0 ? "The coloured bands are the floors of the selected finding." : "Floors with a coloured band have findings that need you."}`}
                  />
                </section>
              ) : (
                <Skeleton className="h-(--tower-h-side) w-full" />
              )}

              <section aria-labelledby="needs" className="flex flex-col gap-3">
                <div className="flex h-(--control-sm) items-center justify-between">
                  <h2 id="needs" className="sr-only">
                    {all ? "All findings" : "Needs you"}
                  </h2>
                  <Segmented
                    label="Which findings"
                    value={all ? "all" : "needs"}
                    onChange={(v) => {
                      const n = new URLSearchParams(params);
                      if (v === "all") n.set("list", "all");
                      else n.delete("list");
                      setParams(n, { replace: true });
                    }}
                    items={[
                      {
                        value: "needs",
                        label: (
                          <>
                            Needs you <span className="type-label-12 tabular text-text-2">{inbox.phase === "ready" ? needs.length : "–"}</span>
                          </>
                        ),
                      },
                      {
                        value: "all",
                        label: (
                          <>
                            All <span className="type-label-12 tabular text-text-2">{inbox.phase === "ready" ? items.length : "–"}</span>
                          </>
                        ),
                      },
                    ]}
                  />
                </div>
                {inbox.phase === "loading" ? (
                  <CardFrames />
                ) : inbox.phase === "error" ? (
                  <div className="rounded-(--radius-md) border border-border bg-surface">
                    <EmptyState
                      icon={CircleAlert}
                      title="Barid could not load tonight's findings"
                      alert
                      body={`${inbox.error.message} Nothing was changed in the building.`}
                      action={
                        <Button variant="secondary" onClick={retry}>
                          Try again
                        </Button>
                      }
                    />
                  </div>
                ) : needs.length || (all && ended.length) ? (
                  <>
                    {needs.map(list)}
                    {all && ended.length ? (
                      <h3 className="mt-2 flex h-8 items-center gap-2 type-label-14 text-text-2">
                        Ended <span className="type-label-13 tabular text-text-3">{ended.length}</span>
                      </h3>
                    ) : null}
                    {all ? ended.map(list) : null}
                  </>
                ) : (
                  <div className="rounded-(--radius-md) border border-border bg-surface">
                    <EmptyState
                      icon={CircleCheck}
                      title="Nothing is running that needs you"
                      body={items.length ? "Faults that have ended are under All." : "Barid found nothing on your copy."}
                    />
                  </div>
                )}
                {toApply.length ? (
                  <section className="flex flex-col gap-2">
                    <h3 className="mt-2 flex h-8 items-center gap-2 type-label-14 text-text">
                      To apply <span className="type-label-13 tabular text-text-3">{toApply.length}</span>
                    </h3>
                    <ul className="divide-y divide-border-subtle overflow-hidden rounded-(--radius-md) border border-border bg-surface">
                      {toApply.map((i) => (
                        <ReviewedRow key={i.card.id} item={i} />
                      ))}
                    </ul>
                  </section>
                ) : null}
                {all && others.length ? (
                  <section className="flex flex-col gap-2">
                    <h3 className="mt-2 flex h-8 items-center gap-2 type-label-14 text-text">
                      Decided <span className="type-label-13 tabular text-text-3">{others.length}</span>
                    </h3>
                    <ul className="divide-y divide-border-subtle overflow-hidden rounded-(--radius-md) border border-border bg-surface">
                      {others.map((i) => (
                        <ReviewedRow key={i.card.id} item={i} />
                      ))}
                    </ul>
                  </section>
                ) : null}
              </section>
            </div>
          </div>
        </div>
      </div>
      {dismissing ? (
        <DismissDialog
          card={dismissing.card}
          open
          onOpenChange={(o) => {
            if (!o) setDismissing(null);
          }}
          onDismiss={(code, note) => dismissCard(dismissing.card, code, note, reasonWord(code), HOTEL_SITE)}
          onExpect={(fields) => expectCard(dismissing.card, fields, HOTEL_SITE)}
        />
      ) : null}
    </div>
  );
}

/** Tonight: the hotel's rooms at the hour shown, and the findings that need the person, read from their copy of the hotel's graph. */
export function Tonight() {
  return (
    <ErrorBoundary
      fallback={(error, retry) => (
        <EmptyState
          className="flex-1"
          icon={CircleAlert}
          title="Barid could not load tonight's findings"
          level={1}
          body={`${error.message} Nothing was changed in the building.`}
          action={
            <Button variant="secondary" onClick={retry}>
              Try again
            </Button>
          }
        />
      )}
    >
      <TonightScreen />
    </ErrorBoundary>
  );
}
