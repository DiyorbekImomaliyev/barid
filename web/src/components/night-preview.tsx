import { ShieldAlert, ShieldCheck } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { FLOORS, type Hotel, type HotelFinding, type HotelRoom } from "@/data/hotel";
import type { Status } from "@/data/model";
import { HOUR } from "@/data/time";
import { cn } from "@/lib/cn";
import { floorStatusOf, roomTone, useTowerControl, type TowerLook } from "@/scene/tower-control";

/** The night shown: 22:00 to 06:00, eight hours. */
const NIGHT_HOURS = 8;

/**
 * What the sample says about each rule's night (hotel-sample.ts, the finding's own words), and nothing more:
 * - H1: unrented rooms set back to 26 °C, "never off"; a room above the 60 % humidity cap stays in dehumidify.
 * - H2: guests out; the guest's setpoint returns "when the card goes back in", at a time the sample does not know.
 * - H3: the ballroom unit stops "until 06:00", two hours before the 08:00 event.
 * - H7: humid rooms brought back to 25 °C; how fast they dry the sample does not know.
 * `fade` marks an hour whose state depends on what the sample does not know (it thins toward the morning).
 */
interface Cell {
  status: Status | null;
  fade: boolean;
}
type LaneKey = "without" | "with";
const RULE = {
  H1: { without: { status: "waste", fade: false }, with: { status: null, fade: false }, cap: 60 },
  H2: { without: { status: "waste", fade: true }, with: { status: null, fade: false }, cap: 60 },
  H3: { without: { status: "waste", fade: false }, with: { status: null, fade: false }, cap: null },
  H7: { without: { status: "fault", fade: false }, with: { status: "fault", fade: true }, cap: 65 },
} as const satisfies Record<HotelFinding["rule"], { without: Cell; with: Cell; cap: number | null }>;
/** H3's times, from the finding's words ("Stop until 06:00"; "nothing in the ballroom until 08:00"). */
const H3 = { restart: "06:00", event: "08:00" };

const hh = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Qatar", hour: "2-digit", hourCycle: "h23" });
const hhmm = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Qatar", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });

/** The tower with the action (or, for "without", tonight's tower with the rooms it would change outlined). */
function lookFor(hotel: Hotel, f: HotelFinding, lane: LaneKey): TowerLook {
  const changed = new Set(f.rooms);
  const podium = f.rule === "H3";
  if (lane === "without") return { rooms: new Map(), floors: new Map(), changed, podium };
  const cell = RULE[f.rule].with;
  const rooms: HotelRoom[] = hotel.rooms.map((r) => (changed.has(r.id) && cell.status === null ? { ...r, rule: null } : r));
  return {
    rooms: new Map(rooms.filter((r) => changed.has(r.id)).map((r) => [r.id, roomTone(r)])),
    floors: new Map(FLOORS.map((fl) => [fl, floorStatusOf(rooms, fl)])),
    changed,
    podium,
    ...(podium ? { ballroom: null } : {}),
  };
}

/** The guard, read off the sample's rooms as they are at 22:00 (no forecast). */
function guards(hotel: Hotel, f: HotelFinding): { ok: boolean; text: string }[] {
  if (f.rule === "H3") return [{ ok: true, text: `Restarts ${H3.restart} · event ${H3.event}` }];
  const rooms = hotel.rooms.filter((r) => f.rooms.includes(r.id));
  if (!rooms.length) return [];
  const rh = rooms.map((r) => r.rh);
  const lo = Math.min(...rh);
  const hi = Math.max(...rh);
  const cap = RULE[f.rule].cap;
  const range = lo === hi ? `${String(lo)}\u00a0%` : `${String(lo)}–${String(hi)}\u00a0%`;
  if (f.rule === "H7") return [{ ok: false, text: `Humidity ${range} · limit ${String(cap)}\u00a0%` }];
  const out = [{ ok: hi < cap, text: `Humidity ${range} · cap ${String(cap)}\u00a0%` }];
  const arrivals = rooms.filter((r) => r.state === "arrival").length;
  out.push({ ok: true, text: arrivals ? `${String(arrivals)} arrivals skipped` : "No arrivals" });
  return out;
}

/**
 * Tonight: preview the night on the hotel tower, before the action is approved. Placed inside the tower (as
 * its child), it shows 22:00 to 06:00 twice, without the action and with it: the tower follows the night picked, the
 * rooms the action changes are outlined, and the guard reads off the rooms as they are now. Sample data: it says
 * "Estimate", and shows no energy or money figure. No Play: each night in the sample is constant,
 * so a sweep adds nothing; the two rows, Without and With, are the control (With is picked on opening). Nothing runs.
 */
export function NightPreview({ hotel, finding, className }: { hotel: Hotel; finding: HotelFinding; className?: string }) {
  const control = useTowerControl();
  const start = new Date(hotel.now).getTime();
  const hours = useMemo(() => Array.from({ length: NIGHT_HOURS }, (_, k) => start + k * HOUR), [start]);
  const [lane, setLane] = useState<LaneKey>("with");
  const rule = RULE[finding.rule];
  const looks = useMemo(() => ({ without: lookFor(hotel, finding, "without"), with: lookFor(hotel, finding, "with") }), [hotel, finding]);
  const guard = useMemo(() => guards(hotel, finding), [hotel, finding]);

  useEffect(() => {
    control?.setLook(looks[lane]);
  }, [control, looks, lane]);
  useEffect(
    () => () => {
      control?.setLook(null);
    },
    [control],
  );

  const n = finding.rooms.length;
  const what = finding.rule === "H3" ? "ballroom unit" : `${String(n)} ${n === 1 ? "room" : "rooms"}`;
  const lanes: { key: LaneKey; word: string; cell: Cell }[] = [
    { key: "without", word: "Without", cell: rule.without },
    { key: "with", word: "With", cell: rule.with },
  ];
  const describe = (c: Cell) =>
    c.status === null
      ? "nothing cooled for nobody"
      : `${c.status === "fault" ? "too humid" : "cooled for nobody"}${c.fade ? " until a time the sample does not know" : " all night"}`;

  return (
    <div data-preview={finding.id} className={cn("flex flex-col gap-2 border-t border-border px-3 pt-2.5 pb-3", className)}>
      <div className="flex min-w-0 items-center gap-2">
        <span className="shrink-0 rounded-(--radius-full) border border-border-strong px-1.5 type-label-12 text-text-2">Estimate</span>
        <span className="min-w-0 truncate type-label-13 text-text">
          {finding.action}{" "}
          <span className="text-text-2" data-preview-rooms={finding.rule === "H3" ? undefined : n}>
            · {what}
          </span>
        </span>
        <span className="ml-auto shrink-0 type-copy-12 tabular text-text-2" data-preview-from={hh.format(new Date(start))}>
          {hh.format(new Date(start))}–{hh.format(new Date(start + NIGHT_HOURS * HOUR))}
        </span>
      </div>

      {/* Two nights, hour by hour: each row is one; the tower shows the row picked. */}
      <div role="radiogroup" aria-label={`Tonight, ${hhmm.format(new Date(start))} to 06:00, an estimate`} className="flex flex-col gap-0.5">
        {lanes.map((l) => {
          const on = lane === l.key;
          return (
            <button
              key={l.key}
              type="button"
              role="radio"
              aria-checked={on}
              aria-label={`${l.word} the action: ${describe(l.cell)}`}
              onClick={() => {
                setLane(l.key);
              }}
              className={cn(
                "flex h-5 items-center gap-2 rounded-(--radius-sm) px-1 outline-offset-1 focus-visible:outline-2 focus-visible:outline-accent",
                on ? "bg-overlay" : "hover:bg-hover",
              )}
            >
              <span className={cn("w-12 shrink-0 text-left type-label-12", on ? "text-text" : "text-text-2")}>{l.word}</span>
              <span className="relative flex h-3 flex-1 items-center gap-px">
                {hours.map((t, k) => {
                  const c = l.cell;
                  // A night whose end the sample does not know thins toward the morning, to a quarter.
                  const alpha = c.fade ? 1 - (0.75 * k) / (NIGHT_HOURS - 1) : 1;
                  return (
                    <span key={t} className="relative flex h-full flex-1 items-center">
                      <span
                        className={cn(
                          "w-full rounded-(--radius-sm)",
                          c.status === "fault" ? "h-full bg-fault-fill" : c.status ? "h-full bg-waste-fill" : "h-0.5 bg-border-strong",
                        )}
                        style={{ opacity: alpha }}
                      />
                    </span>
                  );
                })}
                {/* H3: the unit starts again at 06:00 for the 08:00 event (blue is the cooling path). */}
                {finding.rule === "H3" && l.key === "with" ? <span aria-hidden className="absolute -right-1 size-2 rounded-(--radius-full) bg-accent" /> : null}
              </span>
            </button>
          );
        })}
        <div aria-hidden className="relative mr-1 ml-15 h-3.5 type-copy-12 tabular text-text-2">
          {hours.map((t, k) =>
            k % 2 === 0 ? (
              <span key={t} className="absolute" style={{ left: `${String((k / NIGHT_HOURS) * 100)}%` }}>
                {hh.format(new Date(t))}
              </span>
            ) : null,
          )}
          <span className="absolute right-0">{hh.format(new Date(start + NIGHT_HOURS * HOUR))}</span>
        </div>
      </div>

      {guard.length ? (
        <ul aria-label="Guard" className="flex flex-wrap gap-x-3 gap-y-1">
          {guard.map((g) => (
            <li key={g.text} className="flex items-center gap-1 type-copy-12 tabular text-text-2">
              {g.ok ? (
                <ShieldCheck aria-label="Holds" className="size-(--icon-sm) shrink-0 text-ok-fg" />
              ) : (
                <ShieldAlert aria-label="Not met" className="size-(--icon-sm) shrink-0 text-fault-fg" />
              )}
              {g.text}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
