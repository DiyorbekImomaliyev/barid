import { Pause, Play } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { wastingAt } from "@/components/lanes/build";
import { StatusIcon } from "@/components/status";
import { useCampus } from "@/data/campus";
import { highest, type Finding, type Status } from "@/data/model";
import { HOUR, useNow } from "@/data/time";

import { cn } from "@/lib/cn";
import { duration, tokenNumber } from "@/lib/tokens";
import { useTwinControl } from "@/scene/twin-control";
import type { CampusData } from "@/data/source";

/** One replayed hour: when it starts, and each floor that wasted in it (with its finding's status). */
export interface DayHour {
  from: number;
  floors: Map<string, Status>;
}

/** The replay: 24 hours, a tick every 6. Its pace is `--dur-replay-hour`; the gap above the bar is three spacing units. */
const DAY = { hours: 24, tickEvery: 6 };

const hhmm = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Qatar", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const hh = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Qatar", hour: "2-digit", hourCycle: "h23" });
const dayOf = (t: number) => new Date(t + 3 * HOUR).toISOString().slice(0, 10);

/**
 * The last 24 hours before `now`, hour by hour: which floors cooled rooms nobody used, by the same rule as the
 * lanes and the 3D tints (`wastingAt`: a finding's hourly recipe; a finding with no recipe counts every hour).
 */
function dayHours(data: CampusData, findings: readonly Finding[], now: number): DayHour[] {
  const zoneFloor = new Map(data.campus.zones.map((z) => [z.id, z.floor]));
  const out: DayHour[] = [];
  for (let k = 0; k < DAY.hours; k++) {
    // The reading for the hour that ends at `end` (the app's "now" is the end of the last full hour).
    const end = now - (DAY.hours - 1 - k) * HOUR;
    const floors = new Map<string, Status>();
    for (const f of findings) {
      for (const z of f.zones) {
        const fl = zoneFloor.get(z);
        if (!fl || !wastingAt(data, [f], z, end)) continue;
        floors.set(fl, highest([f.status, floors.get(fl) ?? null]) ?? f.status);
      }
    }
    out.push({ from: end - HOUR, floors });
  }
  return out;
}

/**
 * Today's card: a day on the campus. Placed inside the twin (as its child), it replays the last 24 hours:
 * floors light in their finding's colour in the hours they cooled rooms nobody used; a strip marks those hours, a clock
 * names the one shown. At rest it shows now. Reduced motion: no playback; the strip still marks every hour and a
 * click or the arrow keys show one. Idle, it runs nothing (the twin renders on demand).
 */
export function CampusDay({ findings: given, className }: { findings?: readonly Finding[]; className?: string }) {
  const cs = useCampus();
  const { t } = useNow(cs.data);
  const control = useTwinControl();
  const findings = given ?? cs.needs;
  const now = t.getTime();
  const hours = useMemo(() => dayHours(cs.data, findings, now), [cs.data, findings, now]);
  const last = hours.length - 1;
  const [at, setAt] = useState<number | null>(null);
  const [hover, setHover] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const reduce = useMemo(() => matchMedia("(prefers-reduced-motion: reduce)").matches, []);
  const shown = hover ?? at ?? last;
  const hour = hours[shown];
  const max = Math.max(1, ...hours.map((h) => h.floors.size));
  const bar = useRef<HTMLDivElement>(null);

  // The model follows the hour shown; the twin keeps the bar clear of the frame.
  useEffect(() => {
    control?.setFloorStatus(hour?.floors ?? null);
  }, [control, hour]);
  useEffect(() => {
    const el = bar.current;
    if (!control || !el) return;
    const ro = new ResizeObserver(() => {
      control.setBottomInset(el.offsetHeight + tokenNumber("space-unit") * 3);
    });
    ro.observe(el);
    return () => {
      ro.disconnect();
      control.setBottomInset(0);
      control.setFloorStatus(null);
    };
  }, [control]);

  // Playback: one hour per step, from 24 hours ago to now, then rest. Only while playing does anything tick.
  useEffect(() => {
    if (!playing) return;
    const id = window.setInterval(() => {
      setAt((a) => {
        const next = (a ?? -1) + 1;
        if (next >= last) {
          setPlaying(false);
          return null;
        }
        return next;
      });
    }, duration("dur-replay-hour"));
    return () => {
      window.clearInterval(id);
    };
  }, [playing, last]);

  const toggle = () => {
    if (playing) {
      setPlaying(false);
      return;
    }
    setAt(at === null || at >= last ? 0 : at);
    setPlaying(true);
  };
  const pick = (i: number | null) => {
    setPlaying(false);
    setAt(i === null || i >= last ? null : Math.max(0, i));
  };
  const indexAt = (clientX: number) => {
    const r = (bar.current?.querySelector("[data-strip]") ?? bar.current)?.getBoundingClientRect();
    if (!r) return null;
    return Math.min(last, Math.max(0, Math.floor(((clientX - r.left) / r.width) * hours.length)));
  };

  if (!hour) return null;
  const resting = shown === last && hover === null && at === null;
  const today = dayOf(now - HOUR);
  const dayWord = dayOf(hour.from) === today ? "Today" : "Yesterday";
  const n = hour.floors.size;
  const status = highest(hour.floors.values());
  const valueText = `${dayWord} ${hhmm.format(new Date(hour.from))}: ${n === 0 ? "no floor" : `${String(n)} ${n === 1 ? "floor" : "floors"}`} cooled for nobody`;

  return (
    <div
      ref={bar}
      className={cn(
        "absolute inset-x-3 bottom-3 z-(--z-labels) flex items-center gap-3 rounded-(--radius-sm) border border-border bg-surface/85 py-2 pr-3 pl-2",
        className,
      )}
    >
      {reduce ? null : (
        <button
          type="button"
          onClick={toggle}
          aria-label={playing ? "Pause the last 24 hours" : "Play the last 24 hours"}
          className="inline-flex size-(--control) shrink-0 items-center justify-center rounded-(--radius-full) bg-overlay text-text hover:bg-hover"
        >
          {playing ? <Pause aria-hidden className="size-(--icon)" /> : <Play aria-hidden className="size-(--icon) translate-x-px" />}
        </button>
      )}
      <div className="flex w-30 shrink-0 flex-col">
        <span className="type-heading-16 tabular text-text">{resting ? "Now" : hhmm.format(new Date(hour.from))}</span>
        <span className="flex items-center gap-1 type-copy-12 tabular text-text-2">
          {status ? <StatusIcon status={status} size="sm" /> : null}
          {n === 0 ? "none wasting" : `${String(n)} ${n === 1 ? "floor" : "floors"} wasting`}
          {resting ? null : <span className="sr-only">, {dayWord}</span>}
        </span>
      </div>
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        {/* Each column is an hour; its height is the floors that cooled rooms nobody used, in their finding's colour. */}
        <div
          data-strip
          role="slider"
          tabIndex={0}
          aria-label="The last 24 hours: when floors cooled rooms nobody used"
          aria-valuemin={0}
          aria-valuemax={last}
          aria-valuenow={shown}
          aria-valuetext={valueText}
          onPointerMove={(e) => {
            setHover(indexAt(e.clientX));
          }}
          onPointerLeave={() => {
            setHover(null);
          }}
          onClick={(e) => {
            pick(indexAt(e.clientX));
          }}
          onKeyDown={(e) => {
            const step = e.key === "ArrowLeft" ? -1 : e.key === "ArrowRight" ? 1 : 0;
            if (step) pick(Math.min(last, Math.max(0, shown + step)));
            else if (e.key === "Home") pick(0);
            else if (e.key === "End") pick(null);
            else return;
            e.preventDefault();
          }}
          className="relative flex h-7 cursor-pointer items-end gap-px rounded-(--radius-sm) outline-offset-2 focus-visible:outline-2 focus-visible:outline-accent"
        >
          {hours.map((h, i) => {
            const st = highest(h.floors.values());
            return (
              <span key={h.from} className="relative flex h-full flex-1 items-end">
                {/* A wasting hour is at least a quarter high, so one floor still reads; a quiet hour is a hairline (as in the night preview). */}
                <span
                  className={cn("w-full rounded-t-(--radius-sm)", st === "fault" ? "bg-fault-fill" : st ? "bg-waste-fill" : "h-0.5 bg-border")}
                  style={st ? { height: `${String(Math.max(25, (h.floors.size / max) * 100))}%` } : undefined}
                />
                {i === shown ? <span aria-hidden className="absolute -inset-x-px -top-1 -bottom-1 rounded-(--radius-sm) border border-text" /> : null}
              </span>
            );
          })}
        </div>
        <div aria-hidden className="relative h-3.5 type-copy-12 tabular text-text-2">
          {hours.map((h, i) =>
            i % DAY.tickEvery === 0 ? (
              <span key={h.from} className="absolute -translate-x-1/2" style={{ left: `${String(((i + 0.5) / hours.length) * 100)}%` }}>
                {hh.format(new Date(h.from))}
              </span>
            ) : null,
          )}
          <span className="absolute right-0">now</span>
        </div>
      </div>
    </div>
  );
}
