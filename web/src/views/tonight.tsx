import { ArrowDownRight, Check, ShieldCheck, Undo2 } from "lucide-react";
import { Suspense, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router";

import { decide, undo as undoDecision, useDecisions } from "@/data/decisions";
import { HOTEL_KEY } from "@/data/hotel";
import { HOTEL_FIELDS } from "@/data/source";
import { forcedStateOf } from "@/data/states";
import { useData } from "@/data/use-data";

import { StatusIcon } from "@/components/status";
import { Disclosure } from "@/components/ui/popover";
import { Stat } from "@/components/viz";
import { NightPreview } from "@/components/night-preview";
import { Tower3D } from "@/components/tower-3d";
import { StaleBanner } from "@/components/stale-banner";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/states";
import { toast } from "@/components/ui/toast-store";
import { Tooltip } from "@/components/ui/tooltip";
import { FLOORS, PER_FLOOR, type Hotel, type HotelFinding, type HotelRoom } from "@/data/hotel";
import { cn } from "@/lib/cn";

const STATE_WORD: Record<HotelRoom["state"], string> = {
  occupied: "Guest in",
  out: "Rented, guest out",
  unrented: "Unrented",
  arrival: "Arrival tonight",
  ooo: "Out of order",
};

function Glyph({ room, onFill }: { room: HotelRoom; onFill: boolean }) {
  const tone = onFill ? "bg-text" : "bg-text-2";
  const line = onFill ? "border-text" : "border-text-2";
  if (room.state === "occupied") return <span aria-hidden className={cn("size-2 rounded-(--radius-sm)", tone)} />;
  if (room.state === "out") return <span aria-hidden className={cn("size-2 rounded-(--radius-sm) border", line)} />;
  if (room.state === "arrival") return <ArrowDownRight aria-hidden className="size-(--icon-sm) text-text-2" />;
  return null;
}

function Cell({ room, selected, onSelect }: { room: HotelRoom; selected: boolean; onSelect: () => void }) {
  const fill = room.rule === "H7" ? "bg-fault-fill" : room.rule ? "bg-waste-fill" : room.state === "unrented" ? "bg-overlay" : "bg-surface";
  const tip = `Room ${room.id} · ${room.since} · set ${room.setpoint.toFixed(1)}\u00a0°C · valve ${String(room.valve)}\u00a0% · ${String(room.rh)}\u00a0% RH`;
  return (
    <Tooltip label={tip}>
      <button
        type="button"
        onClick={onSelect}
        aria-label={`Room ${room.id}, ${STATE_WORD[room.state]}${room.rule ? ", needs you" : ""}`}
        aria-pressed={selected}
        // For the facts check: the night preview's room count and humidity range must match the rack's rooms.
        data-rule={room.rule ?? undefined}
        data-rh={room.rh}
        className={cn(
          "relative flex h-6 items-center justify-center rounded-(--radius-sm) border",
          // Unrented reads apart from the other neutral cells in dark too (dashed outline).
          room.state === "unrented" && !room.rule ? "border-dashed border-border-strong" : "border-border-subtle",
          fill,
          room.state === "ooo" && "hatch",
          selected && "outline-2 outline-offset-1 outline-accent",
        )}
      >
        <Glyph room={room} onFill={Boolean(room.rule)} />
      </button>
    </Tooltip>
  );
}

/** The legend draws the rack's own cells, so each swatch reads exactly like a room in it. */
function Legend() {
  const cell = (cls: string, glyph: ReactNode, word: string) => (
    <span className="flex items-center gap-1.5">
      <span aria-hidden className={cn("flex h-4 w-5 items-center justify-center rounded-(--radius-sm) border", cls)}>
        {glyph}
      </span>
      {word}
    </span>
  );
  const dot = <span className="size-2 rounded-(--radius-sm) bg-text-2" />;
  const hollow = <span className="size-2 rounded-(--radius-sm) border border-text-2" />;
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 type-copy-12 text-text-2">
      {cell("border-border-subtle bg-surface", dot, "Guest in")}
      {cell("border-border-subtle bg-surface", hollow, "Guest out")}
      {cell("border-border-subtle bg-surface", <ArrowDownRight className="size-(--icon-sm) text-text-2" />, "Arriving")}
      {cell("border-dashed border-border-strong bg-overlay", null, "Unrented")}
      {cell("hatch border-border-subtle", null, "Out of order")}
      {cell("border-border-subtle bg-waste-fill", null, "Needs you")}
      {cell("border-border-subtle bg-fault-fill", null, "Too humid")}
    </div>
  );
}

function Rack({
  hotel,
  floor,
  room,
  onFloor,
  onRoom,
}: {
  hotel: Hotel;
  floor: number | null;
  room: string | null;
  onFloor: (f: number) => void;
  onRoom: (r: HotelRoom) => void;
}) {
  const byFloor = useMemo(() => new Map(FLOORS.map((f) => [f, hotel.rooms.filter((r) => r.floor === f).sort((a, b) => a.n - b.n)])), [hotel]);
  const cols = "grid grid-cols-[var(--range-label-w)_repeat(20,minmax(0,1fr))] items-center gap-0.5";
  return (
    <div className="flex flex-col gap-1">
      <div className={cn(cols, "type-copy-12 text-text-2")}>
        <span className="pl-1">Floor</span>
        <span className="col-span-10 border-b border-border-subtle pb-0.5 text-center">South</span>
        <span className="col-span-10 border-b border-border-subtle pb-0.5 text-center">North</span>
      </div>
      <div className={cn(cols, "type-copy-12 text-text-2 tabular")}>
        <span />
        {/* The room numbers are an axis, labelled at each side's ends; every cell names its room. */}
        {Array.from({ length: PER_FLOOR }, (_, i) => (
          <span key={i} className="text-center">
            {i % 10 === 0 || i % 10 === 9 ? String(i + 1).padStart(2, "0") : ""}
          </span>
        ))}
      </div>
      {FLOORS.map((f) => {
        const rooms = byFloor.get(f) ?? [];
        const sel = floor === f;
        return (
          <div key={f} className={cn(cols, "relative rounded-(--radius-sm) py-0.5", sel && "bg-accent-subtle")}>
            {sel ? <span aria-hidden className="absolute inset-y-1 -left-1.5 w-0.5 rounded-(--radius-full) bg-accent" /> : null}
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
            {rooms.map((r) => (
              <Cell
                key={r.id}
                room={r}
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

function FindingRow({
  f,
  done,
  onAct,
  onUndo,
  onShow,
  onPreview,
  previewing,
}: {
  f: HotelFinding;
  done: boolean;
  onAct: () => void;
  onUndo: () => void;
  onShow: () => void;
  /** Absent when the night would look the same with the action (H7: the rooms are still humid at 22:00). */
  onPreview?: (() => void) | undefined;
  previewing: boolean;
}) {
  // The previewed card is pinned first and scrolled into view, so its action sits under the preview.
  const card = useRef<HTMLElement>(null);
  const clicked = useRef(false);
  useEffect(() => {
    if (previewing) card.current?.scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }, [previewing]);
  // Moving the card back to its place drops the focus; give it back to the button that was pressed.
  useLayoutEffect(() => {
    if (!clicked.current) return;
    clicked.current = false;
    const btn = card.current?.querySelector<HTMLButtonElement>("button[aria-pressed]");
    if (btn && document.activeElement !== btn) btn.focus();
  }, [previewing]);
  return (
    <article ref={card} aria-labelledby={`h-${f.id}`} className="flex flex-col gap-2 rounded-(--radius-md) border border-border bg-surface px-4 pt-3.5 pb-3">
      <header className="flex items-start gap-2.5">
        {done ? <Check aria-hidden className="mt-0.5 size-(--icon) text-text-2" /> : <StatusIcon status={f.status} className="mt-0.5" />}
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <h3 id={`h-${f.id}`} className={cn("type-label-14", done ? "text-text-2" : "text-text")}>
            {f.title}
          </h3>
          {f.floors.length ? (
            <button type="button" onClick={onShow} className="w-fit text-left type-copy-13 text-text-2 hover:text-accent hover:underline">
              {f.place}
            </button>
          ) : (
            <p className="type-copy-13 text-text-2">{f.place}</p>
          )}
          {/* The guard is visible before the click, not only under "Why"; it stays after, because it keeps holding. */}
          <p className="flex items-center gap-1 type-copy-12 text-text-2">
            <ShieldCheck aria-hidden className="size-(--icon-sm) shrink-0 text-text-3" />
            {f.guardShort}
          </p>
        </div>
      </header>
      {done ? (
        // After the click the card says what changed and keeps the way back, in place.
        <div role="status" className="ml-6.5 flex items-center gap-2 rounded-(--radius-md) bg-ok-subtle px-3 py-2">
          <Check aria-hidden className="size-(--icon-sm) shrink-0 text-ok-fg" />
          <span className="min-w-0 flex-1 type-label-13 text-text">{f.done}</span>
          <Button variant="ghost" size="sm" icon={<Undo2 aria-hidden className="size-(--icon-sm)" />} onClick={onUndo}>
            Undo
          </Button>
        </div>
      ) : (
        <div className="flex items-start gap-2 pl-6.5">
          <Disclosure summary="Why" className="min-w-0 flex-1" buttonClassName="type-copy-12">
            <div className="mt-1 flex max-w-(--measure-narrow) flex-col gap-1.5">
              <p className="type-copy-12 text-text-2">{f.why}</p>
              <p className="flex items-start gap-1.5 type-copy-12 text-text-2">
                <ShieldCheck aria-hidden className="mt-0.5 size-(--icon-sm) shrink-0 text-text-3" />
                {f.guard}
              </p>
            </div>
          </Disclosure>
          {onPreview ? (
            <Button
              variant="ghost"
              size="sm"
              aria-pressed={previewing}
              className="aria-pressed:bg-overlay aria-pressed:text-text"
              onClick={() => {
                clicked.current = true;
                onPreview();
              }}
            >
              Preview night
            </Button>
          ) : null}
          <Button variant="primary" size="sm" onClick={onAct}>
            {f.action}
          </Button>
        </div>
      )}
    </article>
  );
}

function RoomPanel({ hotel, floor, room }: { hotel: Hotel; floor: number | null; room: string | null }) {
  const r = hotel.rooms.find((x) => x.id === room);
  if (r) {
    const f = hotel.findings.find((x) => x.rooms.includes(r.id));
    return (
      <div className="flex flex-col gap-3 p-4">
        <h3 className="type-heading-16 text-text">Room {r.id}</h3>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 type-copy-13">
          <dt className="text-text-2">State</dt>
          <dd className="text-text">
            {STATE_WORD[r.state]} <span className="text-text-3">· {r.since}</span>
          </dd>
          <dt className="text-text-2">Setpoint</dt>
          <dd className="tabular text-text">{r.setpoint.toFixed(1)}&nbsp;°C</dd>
          <dt className="text-text-2">Room</dt>
          <dd className="tabular text-text">{r.temp.toFixed(1)}&nbsp;°C</dd>
          <dt className="text-text-2">Cooling valve</dt>
          <dd className="tabular text-text">{r.valve}&nbsp;% open</dd>
          <dt className="text-text-2">Humidity</dt>
          <dd className={cn("tabular", r.rh > 65 ? "text-fault-fg" : "text-text")}>{r.rh}&nbsp;%</dd>
        </dl>
        {f ? (
          <p className="flex items-start gap-1.5 type-copy-13 text-text">
            <StatusIcon status={f.status} size="sm" className="mt-1" />
            {f.title}
          </p>
        ) : (
          <p className="type-copy-13 text-text-2">Nothing to do in this room.</p>
        )}
      </div>
    );
  }
  if (floor !== null) {
    const rooms = hotel.rooms.filter((x) => x.floor === floor);
    const count = (st: HotelRoom["state"]) => rooms.filter((x) => x.state === st).length;
    // The floor's stats in words, zeros left out ("7 in · 1 out · 12 unrented").
    const parts = (
      [
        ["occupied", "in"],
        ["out", "out"],
        ["arrival", "arriving"],
        ["unrented", "unrented"],
      ] as const
    )
      .map(([st, word]) => ({ n: count(st), word }))
      .filter((x) => x.n > 0);
    return (
      <div className="flex flex-col gap-3 p-4">
        <div className="flex items-center justify-between">
          <h3 className="type-heading-16 text-text">Floor {floor}</h3>
        </div>
        <p className="type-copy-13 text-text-2 tabular">
          {parts.map((x, i) => (
            <span key={x.word}>
              {i > 0 ? " · " : ""}
              <span className="type-label-13 text-text">{x.n}</span> {x.word}
            </span>
          ))}
        </p>
      </div>
    );
  }
  return <p className="p-4 type-copy-13 text-text-2">Select a floor or a room.</p>;
}

/** Tonight: the hotel chief engineer's home. Sample data throughout. */
function TonightReady() {
  const [params] = useSearchParams();
  const loaded = useData(HOTEL_FIELDS).hotel;
  // Forced empty: the hotel with nothing to report, as the campus shows it.
  const base = useMemo<Hotel>(
    () => (forcedStateOf(params) === "empty" ? { ...loaded, findings: [], rooms: loaded.rooms.map((r) => ({ ...r, rule: null })) } : loaded),
    [loaded, params],
  );
  // Actions go in the shared decision store (keys "hotel:H1"…), so the Inbox badge counts the same "need you" as the strip.
  const decisions = useDecisions();
  const done = useMemo(() => new Set([...decisions.keys()].filter((k) => k.startsWith(HOTEL_KEY)).map((k) => k.slice(HOTEL_KEY.length))), [decisions]);
  const hotel = useMemo<Hotel>(() => {
    const off = new Set(base.findings.filter((f) => done.has(f.id)).flatMap((f) => f.rooms));
    return {
      ...base,
      rooms: base.rooms.map((r) => (off.has(r.id) ? { ...r, rule: null, setpoint: r.rule === "H7" ? 25 : r.rule === "H2" ? r.setpoint + 2.5 : 26 } : r)),
      findings: base.findings.filter((f) => !done.has(f.id)),
    };
  }, [base, done]);
  const top = useMemo(() => {
    const counts = new Map<number, number>();
    for (const r of base.rooms) if (r.rule) counts.set(r.floor, (counts.get(r.floor) ?? 0) + 1);
    return [...counts.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? null;
  }, [base]);
  // Preview the night on the tower before approving (`?preview=H1` opens one from a link, on its floor).
  // An approved finding leaves `hotel.findings`, so its preview closes.
  const [preview, setPreview] = useState<string | null>(params.get("preview"));
  const [floor, setFloor] = useState<number | null>(() => base.findings.find((f) => f.id === preview)?.floors[0] ?? top);
  const [room, setRoom] = useState<string | null>(null);
  const previewing = hotel.findings.find((f) => f.id === preview && f.rule !== "H7");
  // The previewed card goes first, under the preview; after approval it stays there with its Undo.
  const pinned = base.findings.find((f) => f.id === preview && f.rule !== "H7")?.id;
  const ordered = pinned ? [...base.findings].sort((a, b) => Number(b.id === pinned) - Number(a.id === pinned)) : base.findings;
  const n = (rule: string) => base.findings.find((f) => f.rule === rule && !done.has(f.id))?.rooms.length ?? 0;
  const act = (f: HotelFinding) => {
    decide(HOTEL_KEY + f.id, { kind: "approved", at: new Date(base.now) });
    toast(f.done, () => {
      undoDecision(HOTEL_KEY + f.id);
    });
  };
  const undo = (f: HotelFinding) => {
    undoDecision(HOTEL_KEY + f.id);
  };

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <StaleBanner asOf={new Date(base.now)} />
      <div className="mx-auto flex max-w-(--content-max) flex-col gap-4 px-6 pt-5 pb-10">
        <header className="flex flex-col gap-2">
          <div className="flex items-baseline gap-3">
            <h1 className="type-heading-24 text-text">Tonight</h1>
          </div>
          <div role="status" aria-label="Hotel status" className="flex flex-wrap items-center gap-x-5 gap-y-1">
            <Stat icon={<StatusIcon status="waste" size="sm" />} value={hotel.findings.length} word="need you" />
            <Stat icon={<StatusIcon status="fault" size="sm" />} value={n("H7")} word="humid" more="rooms above 65 % humidity" />
            <Stat value={`${String(hotel.rented)}/${String(hotel.rooms.length)}`} word="rented" />
          </div>
        </header>

        <div className="grid grid-cols-12 items-start gap-4">
          <section aria-labelledby="rack" className="col-span-8 flex flex-col gap-3 rounded-(--radius-md) border border-border bg-surface p-4">
            {/* The rack names itself (South, North, L17 to L3); the heading stays for the outline. */}
            <h2 id="rack" className="sr-only">
              Room rack
            </h2>
            <Rack
              hotel={hotel}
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
            <Legend />
            {/* The picked floor or room reads right under the rack it was picked in. */}
            <div className="-mx-4 -mb-4 border-t border-border-subtle">
              <RoomPanel hotel={hotel} floor={floor} room={room} />
            </div>
          </section>

          <div className="col-span-4 flex flex-col gap-4">
            {/* The tower, the screen's own picture, sits above the fold again, shorter; the first action still shows. */}
            <section aria-label="Tower" className="overflow-hidden rounded-(--radius-md) border border-border bg-surface">
              <Tower3D
                className="h-(--tower-h-side)"
                hotel={hotel}
                floor={floor}
                room={room}
                onFloor={(f) => {
                  setFloor(f);
                  setRoom(null);
                }}
                onRoom={(id) => {
                  setRoom(id);
                  setFloor(hotel.rooms.find((r) => r.id === id)?.floor ?? floor);
                }}
                label={`Hotel tower in 3D, sample data. ${floor !== null ? `Floor ${String(floor)} is open.` : "All floors closed."} Floors with a coloured band have rooms that need you.`}
              >
                {previewing ? <NightPreview hotel={hotel} finding={previewing} /> : null}
              </Tower3D>
            </section>
            {/* The first action sits above the fold, beside the rack, not under it. */}
            <section aria-labelledby="needs" className="flex flex-col gap-3">
              <div className="flex h-6 items-center justify-between">
                <h2 id="needs" className="flex items-center gap-2 type-label-14 text-text">
                  Needs you <span className="type-label-13 tabular text-text-3">{hotel.findings.length}</span>
                </h2>
              </div>
              <div className="flex flex-col gap-3">
                {ordered.map((f) => (
                  <FindingRow
                    key={f.id}
                    f={f}
                    done={done.has(f.id)}
                    onAct={() => {
                      act(f);
                    }}
                    onUndo={() => {
                      undo(f);
                    }}
                    onShow={() => {
                      setFloor(f.floors[0] ?? null);
                      setRoom(f.rooms[0] ?? null);
                    }}
                    // H7's tower does not change with the action at 22:00, so a preview would show nothing.
                    onPreview={
                      f.rule === "H7"
                        ? undefined
                        : () => {
                            setPreview(preview === f.id ? null : f.id);
                            setFloor(f.floors[0] ?? floor);
                          }
                    }
                    previewing={preview === f.id}
                  />
                ))}
              </div>
            </section>
          </div>
        </div>
      </div>
    </div>
  );
}

function TonightLoading() {
  return (
    <div className="min-h-0 flex-1 overflow-hidden" role="status" aria-busy="true" aria-label="Loading tonight">
      <div className="mx-auto flex max-w-(--content-max) flex-col gap-4 px-6 pt-5">
        <h1 className="type-heading-24 text-text">Tonight</h1>
        <Skeleton className="h-6 w-1/2" />
        <div className="grid grid-cols-12 gap-4">
          <Skeleton className="col-span-8 h-96 w-full" />
          <div className="col-span-4 flex flex-col gap-4">
            <Skeleton className="h-(--tower-h-side) w-full" />
            <Skeleton className="h-40 w-full" />
          </div>
        </div>
      </div>
    </div>
  );
}

export function Tonight() {
  return (
    <Suspense fallback={<TonightLoading />}>
      <TonightReady />
    </Suspense>
  );
}
