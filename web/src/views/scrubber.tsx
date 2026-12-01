import { Pause, Play } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";

import { IconButton } from "@/components/ui/icon-button";
import { MenuSelect } from "@/components/ui/popover";
import { Hint } from "@/components/hint";
import { hintDone } from "@/components/tour-store";
import { Tooltip } from "@/components/ui/tooltip";
import { clampTime, DAY, HOUR, localDay, setViewTime, timeWindow, useNow } from "@/data/time";

import { cn } from "@/lib/cn";
import { day, dayTime, dayYear, time, weekday } from "@/lib/format";
import type { ExploreData } from "@/data/source";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const KIND_WORD: Record<string, string> = {
  ramadan: "Ramadan",
  academic_term: "Term",
  eid: "Eid",
  holiday: "Closed",
  public_holiday: "Holiday",
  summer_work_ban: "Midday work ban",
};
type Range = "day" | "week" | "month" | "year";
type Speed = "1" | "4" | "16" | "64";
const TICK_MS = 100;

const at0 = (iso: string) => new Date(`${iso}T00:00:00+03:00`).getTime();
const dayFmt = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Qatar", day: "numeric" });
const wdFmt = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Qatar", weekday: "short" });

/** The track's span for a range, around the current time; the year view spans the whole window. */
function domain(range: Range, t: number, win: { min: number; max: number }): { t0: number; t1: number } {
  const d0 = at0(localDay(t));
  if (range === "day") return { t0: d0, t1: d0 + DAY };
  if (range === "week") return { t0: d0 - 6 * DAY, t1: d0 + DAY };
  if (range === "month") {
    const m = localDay(t).slice(0, 7);
    const next = new Date(`${m}-01T00:00:00+03:00`);
    next.setUTCMonth(next.getUTCMonth() + 1);
    return { t0: at0(`${m}-01`), t1: next.getTime() };
  }
  return { t0: at0(localDay(win.min)), t1: at0(localDay(win.max)) + DAY };
}

/** The first of each month from `t0` to `t1`, as instants. */
function monthStarts(t0: number, t1: number): number[] {
  const local = new Date(t0 + 3 * HOUR);
  const out: number[] = [];
  for (let i = 0; ; i++) {
    const t = Date.UTC(local.getUTCFullYear(), local.getUTCMonth() + i, 1) - 3 * HOUR;
    if (t >= t1) return out;
    if (t >= t0) out.push(t);
  }
}

/**
 * The scrubber moves the one app time. Play advances it (1× = one hour a second); speed and range
 * are one menu each; the track is a slider (← → an hour, ⇧ a day, Home, End). The time can stand anywhere in
 * `timeWindow`, the year to the store's last day; the rest of the track is context. The year view plays the whole
 * window: the faults and the calendar it shows come from the store for every hour of it.
 */
export function Scrubber({ data }: { data: Pick<ExploreData, "meta" | "campus"> }) {
  const [range, setRange] = useState<Range>("month");
  const [speed, setSpeed] = useState<Speed>("16");
  const [playing, setPlaying] = useState(false);
  const { t: now, latest } = useNow(data);
  const tNow = now.getTime();
  const win = timeWindow(data);
  const { t0, t1 } = domain(range, tNow, win);
  const pct = (t: number) => ((t - t0) / (t1 - t0)) * 100;
  const clampPct = (v: number) => Math.min(100, Math.max(0, v));
  const playFrom = range === "year" ? win.min : Math.max(win.min, t0 + HOUR);
  const go = (t: number) => {
    setViewTime(clampTime(data, t));
  };

  // Play: advance by `speed` hours a second, in 100 ms ticks; stop at the latest data.
  const nowRef = useRef(tNow);
  useEffect(() => {
    nowRef.current = tNow;
  }, [tNow]);
  useEffect(() => {
    if (!playing) return;
    let carry = 0;
    const id = window.setInterval(() => {
      carry += (Number(speed) * TICK_MS) / 1000;
      const whole = Math.floor(carry);
      if (!whole) return;
      carry -= whole;
      const next = nowRef.current + whole * HOUR;
      if (next >= win.max) {
        setViewTime(null);
        setPlaying(false);
      } else setViewTime(next);
    }, TICK_MS);
    return () => {
      window.clearInterval(id);
    };
  }, [playing, speed, win.max]);

  const toggle = () => {
    if (playing) {
      setPlaying(false);
      return;
    }
    // At the latest data, Play replays what the track shows: the whole window in the year view, else its span.
    if (latest) setViewTime(playFrom);
    setPlaying(true);
  };

  const bands = useMemo(
    () =>
      data.campus.events
        .filter((e) => ["ramadan", "academic_term", "public_holiday"].includes(e.kind))
        .sort((p, q) => (p.kind === "ramadan" ? 1 : 0) - (q.kind === "ramadan" ? 1 : 0))
        .map((e) => ({ ...e, a: at0(e.first_day), b: at0(e.last_day) + DAY })),
    [data],
  );
  const labels = useMemo(() => {
    const out: { t: number; text: string }[] = [];
    if (range === "year") for (const t of monthStarts(t0, t1)) out.push({ t, text: MONTHS[new Date(t + 3 * HOUR).getUTCMonth()] ?? "" });
    else if (range === "month") for (let t = t0; t < t1; t += 7 * DAY) out.push({ t, text: dayFmt.format(new Date(t + 12 * HOUR)) });
    else if (range === "week") for (let t = t0; t < t1; t += DAY) out.push({ t, text: wdFmt.format(new Date(t + 12 * HOUR)) });
    else for (let h = 0; h < 24; h += 6) out.push({ t: t0 + h * HOUR, text: `${String(h).padStart(2, "0")}:00` });
    return out;
  }, [range, t0, t1]);

  const track = useRef<HTMLDivElement>(null);
  const fromPointer = (e: PointerEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    go(t0 + ((e.clientX - r.left) / r.width) * (t1 - t0));
  };
  const key = (e: KeyboardEvent<HTMLDivElement>) => {
    hintDone("time");
    const by = e.shiftKey ? DAY : HOUR;
    if (e.key === "ArrowLeft") go(tNow - by);
    else if (e.key === "ArrowRight") go(tNow + by);
    else if (e.key === "Home") go(win.min);
    else if (e.key === "End") setViewTime(null);
    else if (e.key === " ") toggle();
    else return;
    if (e.key !== " ") setPlaying(false);
    e.preventDefault();
  };

  const winL = clampPct(pct(win.min));
  const winR = clampPct(pct(win.max));

  return (
    <div className="relative flex h-(--scrubber-h) shrink-0 items-center gap-3 border-t border-border bg-surface px-4" role="group" aria-label="Time">
      <IconButton label={playing ? "Pause" : latest ? (range === "year" ? "Play the year" : `Play from ${day(new Date(playFrom))}`) : "Play"} shortcut="Space" onClick={toggle}>
        {playing ? <Pause className="size-(--icon)" /> : <Play className="size-(--icon)" />}
      </IconButton>
      <MenuSelect
        className="max-desktop:hidden"
        label="Replay speed, hours per second"
        value={speed}
        onChange={setSpeed}
        items={[
          { value: "1", label: "1 h a second" },
          { value: "4", label: "4 h a second" },
          { value: "16", label: "16 h a second" },
          { value: "64", label: "64 h a second" },
        ]}
      />
      <span className="shrink-0 type-label-14 whitespace-nowrap tabular text-text desktop:w-40" aria-live={playing ? "off" : "polite"}>
        {weekday(now)} {day(now)}, {time(now)}
      </span>
      <MenuSelect
        className="max-tablet:hidden"
        label="Range"
        value={range}
        onChange={setRange}
        items={[
          { value: "day", label: "Day view" },
          { value: "week", label: "Week view" },
          { value: "month", label: "Month view" },
          { value: "year", label: "Year view" },
        ]}
      />
      <div className="relative mx-2 min-w-0 flex-1">
        <div
          ref={track}
          className="relative h-11 w-full cursor-pointer touch-none outline-none focus-visible:rounded-(--radius-sm) focus-visible:ring-2 focus-visible:ring-focus-ring"
          role="slider"
          tabIndex={0}
          aria-label="Time"
          aria-valuetext={`${dayTime(now)}${latest ? ", latest data" : ""}`}
          aria-valuenow={tNow}
          aria-valuemin={win.min}
          aria-valuemax={win.max}
          onPointerDown={(e) => {
            hintDone("time");
            setPlaying(false);
            e.currentTarget.setPointerCapture(e.pointerId);
            fromPointer(e);
          }}
          onPointerMove={(e) => {
            if (e.currentTarget.hasPointerCapture(e.pointerId)) fromPointer(e);
          }}
          onKeyDown={key}
        >
          {bands
            .filter((b) => b.b > t0 && b.a < t1)
            .map((b) => (
              <Tooltip key={b.id} label={`${b.name}: ${b.first_day} to ${b.last_day}`}>
                <span
                  className="absolute top-0 h-7"
                  style={{
                    left: `${String(clampPct(pct(b.a)))}%`,
                    width: `${String(clampPct(pct(b.b)) - clampPct(pct(b.a)))}%`,
                    background: `color-mix(in srgb, var(--text) var(${b.kind === "academic_term" ? "--calendar-mix" : "--calendar-mix-strong"}), transparent)`,
                  }}
                  aria-label={KIND_WORD[b.kind] ?? b.kind}
                >
                  {/* The grey bands say what they are where there is room. */}
                  {clampPct(pct(b.b)) - clampPct(pct(b.a)) > 8 ? (
                    <span aria-hidden className="absolute top-0.5 left-1 type-copy-12 whitespace-nowrap text-text-2">
                      {KIND_WORD[b.kind] ?? ""}
                    </span>
                  ) : null}
                </span>
              </Tooltip>
            ))}
          {/* Outside the hourly series the time cannot stand: hatched, with the reason on hover. */}
          {winL > 0 ? (
            <Tooltip label={`The data starts on ${dayYear(new Date(win.min))}.`}>
              <span className="hatch absolute top-4 h-2 opacity-60" style={{ left: 0, width: `${String(winL)}%` }} />
            </Tooltip>
          ) : null}
          {winR < 100 ? <span className="hatch absolute top-4 h-2 opacity-60" style={{ left: `${String(winR)}%`, right: 0 }} /> : null}
          <span
            className="absolute top-5 h-0.5 -translate-y-1/2 rounded-(--radius-full) bg-border"
            style={{ left: `${String(winL)}%`, right: `${String(100 - winR)}%` }}
          />
          <span
            className="absolute top-5 h-0.5 -translate-y-1/2 rounded-(--radius-full) bg-text-3"
            style={{ left: `${String(winL)}%`, width: `${String(Math.max(0, clampPct(pct(tNow)) - winL))}%` }}
          />
          {labels.map((l, i) => (
            <span
              key={l.t}
              className={cn("absolute top-7 type-copy-12 tabular text-text-2", range === "year" && i % 3 !== 0 && "max-desktop:hidden")}
              style={{ left: `${String(pct(l.t))}%` }}
            >
              {l.text}
            </span>
          ))}
          <span
            className="pointer-events-none absolute top-5 size-4 -translate-x-1/2 -translate-y-1/2 rounded-(--radius-full) border-2 border-bg bg-text shadow-e2"
            style={{ left: `${String(clampPct(pct(tNow)))}%` }}
          />
        </div>
        {/* On the time bar's own row, left of the thumb, so it never covers the lanes' cursor tag. */}
        <Hint id="time" className="top-5 mr-4 -translate-y-1/2" style={{ right: `${String(100 - clampPct(pct(tNow)))}%` }}>
          Drag the time bar to replay any hour
        </Hint>
      </div>
      <Tooltip label={`Go to the latest data: ${dayTime(new Date(win.max))}. The data is simulated; there is no live feed.`}>
        <button
          type="button"
          aria-pressed={latest}
          onClick={() => {
            setPlaying(false);
            setViewTime(null);
          }}
          className={cn(
            "inline-flex h-(--control-sm) items-center gap-1.5 rounded-(--radius-md) border px-2.5 type-label-13",
            latest ? "border-border text-text" : "border-accent text-accent hover:bg-accent-subtle",
          )}
        >
          <span className={cn("size-1.5 rounded-(--radius-full)", latest ? "bg-text-3" : "bg-accent")} aria-hidden />
          Latest
        </button>
      </Tooltip>
    </div>
  );
}
