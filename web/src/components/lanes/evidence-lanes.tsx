import * as Plot from "@observablehq/plot";
import { TriangleAlert } from "lucide-react";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";

import type { LaneSet, Segment, StateLane, ValueLane } from "@/components/lanes/build";
import { indexAt } from "@/components/lanes/build";
import { cn } from "@/lib/cn";
import { token, tokenNumber } from "@/lib/tokens";
import { useThemeName } from "@/lib/use-theme";
import { dateFormat } from "@/lib/format";

const HOUR = 3_600_000;
const DAY = 24 * HOUR;
/** Below this width a segment shows no text. */
const MIN_LABEL_PX = 40;
/** A label shows whole or not at all ("Runnin" read as a bug): about 7 px a character at 12 px. */
const LABEL_CHAR_PX = 7;

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [w, setW] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(() => {
      setW(el.clientWidth);
    });
    ro.observe(el);
    setW(el.clientWidth);
    return () => {
      ro.disconnect();
    };
  }, []);
  return [ref, w] as const;
}

/** Up to `count` round tick values inside [lo, hi]. */
function niceTicks(lo: number, hi: number, count: number): number[] {
  const raw = (hi - lo) / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => (hi - lo) / s <= count) ?? 10 * mag;
  const out: number[] = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(Math.round(v * 100) / 100);
  return out;
}

function niceMax(v: number): number {
  const mag = 10 ** Math.floor(Math.log10(v));
  return [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].map((m) => m * mag).find((m) => m >= v) ?? v;
}

const fmtDay = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Qatar", weekday: "short", day: "numeric" });
const fmtDayNum = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Qatar", day: "numeric" });
/** The axis names its month once. */
const fmtMonth = dateFormat({ timeZone: "Asia/Qatar", month: "short" });
const fmtCursor = dateFormat({
  timeZone: "Asia/Qatar",
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

const fmtHour = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Qatar", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
/** The cursor names the hour it reads, so its end matches the top bar's time: "31 Dec, 07:00–08:00". */
const hourRange = (t: number) => `${fmtCursor.format(new Date(t))}–${fmtHour.format(new Date(t + HOUR))}`;
const fmtDate = dateFormat({ timeZone: "Asia/Qatar", weekday: "short", day: "numeric", month: "short" });
/** A day-wide cursor names the day it reads: "Tue 30 Dec". */
const cursorText = (t: number, step: number) => (step >= DAY ? fmtDate.format(new Date(t + 12 * HOUR)) : hourRange(t));

/** The row's values, with a compared place's (Charts), so one scale holds both lines. */
const laneValues = (lane: ValueLane) => [...lane.values, ...(lane.compare?.values ?? [])].filter((v): v is number => v !== null);

function laneDomain(lane: ValueLane, vals: number[]): [number, number] {
  return [lane.domain?.[0] ?? 0, lane.domain?.[1] ?? niceMax(Math.max(...vals, lane.reference?.value ?? 0))];
}

const laneTicks = (lo: number, hi: number) => niceTicks(lo, hi, 2).filter((v) => v > lo);
const tickNf = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 1 });
const tickText = (d: number) => tickNf.format(d);

/**
 * The scale sits in the gutter, beside the row's name, at each grid line's height; nothing
 * is printed over the data. Each tick keeps its unit ("2 kWh", "22 °C").
 */
function GutterTicks({ lane, height }: { lane: ValueLane; height: number }) {
  const [lo, hi] = laneDomain(lane, laneValues(lane));
  const top = tokenNumber("space-unit") * 1.5;
  const bottom = tokenNumber("space-unit");
  return (
    <>
      {laneTicks(lo, hi).map((d) => (
        <span
          key={d}
          aria-hidden
          className="absolute right-2 -translate-y-1/2 type-copy-12 whitespace-nowrap text-text-2 tabular"
          style={{ top: Math.max(top + tokenNumber("space-unit") * 1.5, top + (1 - (d - lo) / (hi - lo)) * (height - top - bottom)) }}
        >
          {tickText(d)}&nbsp;{lane.suffix}
        </span>
      ))}
    </>
  );
}

/** The reference line says what it is on the line itself ("closed day 8", "target 23.5 °C"). */
function RefLabel({ lane, height }: { lane: ValueLane; height: number }) {
  const ref = lane.reference;
  if (!ref) return null;
  const [lo, hi] = laneDomain(lane, laneValues(lane));
  const top = tokenNumber("space-unit") * 1.5;
  const bottom = tokenNumber("space-unit");
  const y = top + (1 - (ref.value - lo) / (hi - lo)) * (height - top - bottom);
  return (
    <span
      className="pointer-events-none absolute right-1.5 z-(--z-labels) -translate-y-full rounded-(--radius-sm) bg-surface px-1 type-copy-12 whitespace-nowrap text-text-2 tabular"
      style={{ top: Math.max(14, y - 1) }}
    >
      {ref.label}
      {ref.bare ? null : (
        <>
          {" "}
          <span data-fact={ref.factKey}>{ref.text ?? lane.format(ref.value)}</span>
          {ref.unit ? `\u00a0${ref.unit}` : ""}
        </>
      )}
    </span>
  );
}

function ValuePlot({ lane, set, width, height }: { lane: ValueLane; set: LaneSet; width: number; height: number }) {
  const ref = useRef<HTMLDivElement>(null);
  const theme = useThemeName();
  useEffect(() => {
    const el = ref.current;
    if (!el || width <= 0) return;
    const actual = token("series-actual");
    const expected = token("series-expected");
    const grid = token("grid");
    const dash = token("dash");
    const pts = set.times.map((t, i) => ({ t: new Date(t), v: lane.values[i] ?? null }));
    const [lo, hi] = laneDomain(lane, laneValues(lane));
    const third = token("series-3");
    const cmp = lane.compare ? set.times.map((t, i) => ({ t: new Date(t), v: lane.compare?.values[i] ?? null })) : [];
    // The two lines are named in the gutter (each with its value at the cursor) and in the chart header, not on the
    // plot: end labels collided with the reference words.
    const ticks = laneTicks(lo, hi);
    const ref0 = lane.reference?.value;
    const x0 = new Date(set.t0);
    const x1 = new Date(set.t1);
    // The extra area between the line and the reference, inside waste bands only.
    const wasteAt = (t: number) => set.waste.some((w) => w.from <= t && w.to > t);
    const extra =
      lane.extraArea && ref0 !== undefined
        ? set.times.map((t, i) => {
            const v = lane.values[i];
            return { t: new Date(t), lo: ref0, hi: v !== null && v !== undefined && wasteAt(t) && v > ref0 ? v : ref0 };
          })
        : [];
    const chart = Plot.plot({
      width,
      height,
      marginTop: 6,
      marginBottom: 4,
      marginLeft: 0,
      marginRight: 0,
      clip: true,
      style: { background: "transparent", font: "var(--type-mono-12)" },
      x: { type: "time", domain: [x0, x1], axis: null },
      y: { domain: [lo, hi], axis: null },
      marks: [
        Plot.ruleY(ticks, { stroke: grid, strokeWidth: 1 }),
        extra.length
          ? Plot.areaY(extra, { x: "t", y1: "lo", y2: "hi", fill: token("waste-fill"), fillOpacity: tokenNumber("area-extra-opacity"), curve: "step-after" })
          : null,
        ref0 !== undefined ? Plot.ruleY([ref0], { stroke: expected, strokeWidth: tokenNumber("line-expected"), strokeDasharray: dash }) : null,
        cmp.length
          ? lane.compare?.dashed
            ? Plot.lineY(cmp, { x: "t", y: "v", stroke: expected, strokeWidth: tokenNumber("line-expected"), strokeDasharray: dash, curve: "step-after" })
            : Plot.lineY(cmp, { x: "t", y: "v", stroke: third, strokeWidth: tokenNumber("line-actual"), curve: "step-after" })
          : null,
        Plot.lineY(pts, { x: "t", y: "v", stroke: actual, strokeWidth: tokenNumber("line-actual"), curve: "step-after" }),
      ],
    });
    el.replaceChildren(chart);
    return () => {
      chart.remove();
    };
  }, [lane, set, width, height, theme]);
  return <div ref={ref} aria-hidden className="absolute inset-0" />;
}

function Segments({
  segments,
  set,
  width,
  onWord,
  blockWord,
  calendar,
  emphasis,
}: {
  segments: Segment[];
  set: LaneSet;
  width: number;
  onWord?: string;
  /** The word on each "on" block ("on", "class"), so the row reads as a state, not a Gantt chart. */
  blockWord?: string;
  calendar?: boolean;
  /** Outline the calendar's break segments in accent (Play, timetable hop). */
  emphasis?: boolean;
}) {
  const span = set.t1 - set.t0;
  const pad = tokenNumber("space-unit");
  const box = (s: Segment) => ({ left: ((s.from - set.t0) / span) * width, w: ((Math.min(s.to, set.t1) - s.from) / span) * width });
  const wordW = (blockWord?.length ?? 0) * LABEL_CHAR_PX;
  const onBlocks = calendar ? [] : segments.filter((s) => s.label === onWord);
  // A block too narrow for its word: the first one writes it just after itself, if the gap to the next block holds it.
  const outside = onBlocks.some((s) => box(s).w >= wordW + 2 * pad)
    ? null
    : onBlocks.find((s, i) => {
        const b = box(s);
        const next = onBlocks[i + 1];
        return (next ? box(next).left : width) > b.left + b.w + wordW + 3 * pad;
      });
  return (
    <>
      {segments.map((s) => {
        const { left, w } = box(s);
        const on = calendar ? true : s.label === onWord;
        const word = calendar ? s.label : (blockWord ?? s.label);
        const fits = calendar ? w >= Math.max(MIN_LABEL_PX, word.length * LABEL_CHAR_PX + 12) : w >= word.length * LABEL_CHAR_PX + 2 * pad;
        return (
          <div
            key={`${String(s.from)}-${s.label}`}
            className={cn(
              "absolute flex items-center overflow-hidden type-label-12 whitespace-nowrap",
              calendar
                ? cn("inset-y-0.5 rounded-(--radius-sm) px-1.5", s.on ? "bg-overlay text-text" : "bg-raised text-text-2", s.on && emphasis && "pulse-once")
                : on
                  ? "inset-y-0.5 justify-center rounded-(--radius-sm) bg-text-2 px-1 text-bg"
                  : "top-1/2 h-px bg-border-strong",
            )}
            style={{ left: left + 0.5, width: Math.max(0, w - 1) }}
          >
            {on && fits ? word : null}
          </div>
        );
      })}
      {outside && blockWord ? (
        <span
          aria-hidden
          className="absolute top-1/2 -translate-y-1/2 bg-bg px-1 type-label-12 whitespace-nowrap text-text-2"
          style={{ left: box(outside).left + box(outside).w + pad / 2 }}
        >
          {blockWord}
        </span>
      ) : null}
    </>
  );
}

/** The compared place's value at the cursor, under the row's own value, with its line's colour as the key. */
function CompareValue({ lane, idx }: { lane: ValueLane; idx: number }) {
  const v = lane.compare?.values[idx];
  return (
    <span className="flex items-baseline gap-1.5">
      <span aria-hidden className={cn("inline-block w-3 -translate-y-0.5 border-t-2", lane.compare?.dashed ? "border-dashed border-text-2" : "border-series-3")} />
      <span className="min-w-0 truncate">{lane.compare?.label}</span>
      <span className="ml-auto text-text-2">
        {v === null || v === undefined ? "–" : lane.format(v)} {lane.suffix}
      </span>
    </span>
  );
}

function Gutter({
  title,
  unit,
  scope,
  value,
  sub,
  h,
  ticks,
}: {
  title: string;
  unit?: string | undefined;
  /** What the reading covers when it is wider than the place in the header ("Whole building"). */
  scope?: string | undefined;
  value?: ReactNode;
  sub?: ReactNode;
  h: string;
  ticks?: ReactNode;
}) {
  const valueEl = value !== undefined ? <span className="shrink-0 type-label-13 tabular text-text">{value}</span> : null;
  // With the scale in the gutter, the row's name, unit and value stack on the left so none is cut short.
  if (ticks)
    return (
      <div className={cn("relative flex w-(--lane-gutter) shrink-0 flex-col justify-center border-r border-border-subtle pr-18 pl-4", h)}>
        {ticks}
        <span className="truncate type-label-13 text-text" title={title}>
          {title}
        </span>
        {unit ? <span className="truncate type-copy-12 text-text-2">{unit}</span> : null}
        {scope ? <span className="truncate type-copy-12 text-text-2">{scope}</span> : null}
        {valueEl}
        {sub ? <span className="truncate type-copy-12 text-text-2 tabular">{sub}</span> : null}
      </div>
    );
  return (
    <div className={cn("flex w-(--lane-gutter) shrink-0 flex-col justify-center border-r border-border-subtle pr-3 pl-4", h)}>
      <div className="flex items-baseline justify-between gap-2">
        <span className="truncate type-label-13 text-text" title={title}>
          {title}
        </span>
        {unit ? null : valueEl}
      </div>
      {unit ? (
        <div className="flex items-baseline justify-between gap-2">
          <span className="truncate type-copy-12 text-text-2">{unit}</span>
          {valueEl}
        </div>
      ) : null}
      {sub ? <span className="truncate type-copy-12 text-text-2 tabular">{sub}</span> : null}
    </div>
  );
}

/**
 * One shared time axis, state lanes between value lanes, waste bands across every lane,
 * a cursor that reads every lane at once, a sentence headline (screen-reader copy here; shown by the host).
 */
export function EvidenceLanes({
  set,
  header,
  className,
  mode = "ready",
  now,
  onTime,
  highlight = null,
  rows = null,
  tall = false,
  fill,
}: {
  set: LaneSet;
  /** Charts: the height the lanes may fill; value lanes share what the fixed rows leave, never below "tall". */
  fill?: number | undefined;
  /** Charts: the full-screen state draws value lanes taller; the engine is the same. */
  tall?: boolean;
  /** Show only these lanes (the story rows) and no calendar band; null shows every row. */
  rows?: string[] | null;
  header?: ReactNode;
  className?: string;
  /** "nodata" hatches every lane, "loading" shows flat skeleton bars. */
  mode?: "ready" | "nodata" | "loading";
  /** The one app time. The cursor reads the hour that ends at it. */
  now?: number;
  /** Click, drag or arrow keys set the app time; hover only previews in the lanes. */
  onTime?: (t: number) => void;
  /** Play the reasoning (4.14): "waste" draws the waste bands in, "calendar" pulses the calendar lane and the break band. */
  highlight?: "waste" | "calendar" | null;
}) {
  const ready = mode === "ready";
  const STEP = set.step ?? HOUR;
  const snap = (t: number) => set.t0 + Math.floor((t - set.t0) / STEP) * STEP;
  const [plotRef, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const [drag, setDrag] = useState(false);
  const fixed = now === undefined ? set.cursor : Math.max(set.t0, Math.min(set.t1 - STEP, snap(now - STEP)));
  const cursor = hover ?? fixed;
  const idx = indexAt(set, cursor);
  const span = set.t1 - set.t0;
  const x = (t: number) => ((t - set.t0) / span) * width;
  const lanes = rows ? set.lanes.filter((l) => rows.includes(l.id)) : set.lanes;
  const nValue = lanes.filter((l) => l.kind === "value").length;
  const fixedPx =
    (lanes.length - nValue + 1) * tokenNumber("lane-state-h") + tokenNumber("lane-band-h") + tokenNumber("lane-axis-h") + tokenNumber("lanes-header-h");
  const fillPx = fill && nValue ? Math.max(tokenNumber("lane-value-h-tall"), Math.floor((fill - fixedPx) / nValue)) : null;
  const valueH = fillPx ? "h-(--lane-value-h-fill)" : tall ? "h-(--lane-value-h-tall)" : "h-(--lane-value-h)";
  const valuePx = fillPx ?? tokenNumber(tall ? "lane-value-h-tall" : "lane-value-h");
  const band = rows === null;
  // Without the calendar band the overlay starts at the top of the first lane.
  const below = band ? "top-(--lane-band-h)" : "top-0";
  const stateH = "h-(--lane-state-h)";

  const days = useMemo(() => {
    if (set.ticks) return set.ticks.map((k) => k.t);
    const out: number[] = [];
    for (let t = set.t0; t <= set.t1; t += DAY) out.push(t);
    return out;
  }, [set]);
  const tickLabel = (d: number) => set.ticks?.find((k) => k.t === d)?.label ?? (narrow ? fmtDayNum : fmtDay).format(new Date(d + 12 * HOUR));

  const hourAt = (e: PointerEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const t = set.t0 + ((e.clientX - r.left) / r.width) * span;
    return Math.max(set.t0, Math.min(set.t1 - STEP, snap(t)));
  };
  // The cursor marks the hour [c, c + 1 h); the app time is the end of that hour.
  const commit = (c: number) => {
    if (onTime) onTime(c + STEP);
  };
  const move = (e: PointerEvent<HTMLDivElement>) => {
    const c = hourAt(e);
    if (drag && onTime) commit(c);
    else setHover(c);
  };
  const key = (e: KeyboardEvent) => {
    const step = e.shiftKey ? (STEP >= DAY ? 7 * DAY : DAY) : STEP;
    if (e.key === "ArrowLeft") commit(Math.max(set.t0, fixed - step));
    else if (e.key === "ArrowRight") commit(Math.min(set.t1 - STEP, fixed + step));
    else if (e.key === "Home") commit(set.t0);
    else if (e.key === "End") commit(set.t1 - STEP);
    else return;
    e.preventDefault();
  };

  const stateAt = (lane: StateLane) => lane.segments.find((s) => s.from <= cursor && s.to > cursor)?.label ?? "";
  const valueAt = (lane: ValueLane): ReactNode => {
    const v = lane.values[idx];
    if (v === null || v === undefined) return "–";
    // Tagged only at the app time, not while hovering, so a figure check compares like with like.
    return (
      <>
        <span data-fact={lane.factKey && hover === null ? lane.factKey : undefined}>{lane.format(v)}</span> {lane.suffix}
      </>
    );
  };
  const inWaste = set.waste.some((w) => w.from <= cursor && w.to > cursor);
  const cx = x(cursor);
  const tagHalf = inWaste ? 124 : 96;
  const narrow = width < 900;

  return (
    <section
      className={cn("flex min-h-0 flex-col", className)}
      aria-label="Evidence lanes"
      style={fillPx ? ({ "--lane-value-h-fill": `${String(fillPx)}px` } as CSSProperties) : undefined}
    >
      {header}
      <p className="sr-only">{set.headline}</p>
      <div className="relative flex min-h-0 flex-1 flex-col">
        {band ? (
          <div className="flex">
            <Gutter title="Calendar" h="h-(--lane-band-h)" />
            <div className="relative flex-1">
              <Segments segments={set.calendar} set={set} width={width} calendar emphasis={highlight === "calendar"} />
            </div>
          </div>
        ) : null}
        {lanes.map((lane, i) => (
          <div key={lane.id} className={cn("flex", (band || i > 0) && "border-t border-border-subtle")}>
            {lane.kind === "value" ? (
              <Gutter
                title={lane.title}
                unit={lane.gutterUnit}
                scope={lane.scope}
                value={ready ? valueAt(lane) : "\u2013"}
                h={valueH}
                sub={lane.compare && ready ? <CompareValue lane={lane} idx={idx} /> : undefined}
                ticks={ready ? <GutterTicks lane={lane} height={valuePx} /> : undefined}
              />
            ) : (
              <Gutter title={lane.title} value={ready ? stateAt(lane) : "\u2013"} h={stateH} />
            )}
            <div className={cn("relative flex-1", lane.kind === "value" ? valueH : stateH)}>
              {ready && lane.kind === "value" && lane.point ? (
                <p className="pointer-events-none absolute top-0.5 left-2 z-(--z-labels) max-w-[calc(100%-1rem)] rounded-(--radius-sm) bg-surface px-1 type-label-13 text-text">
                  {lane.point}
                </p>
              ) : null}
              {ready && lane.kind === "value" && (lane.clipNote ?? (lane.extraArea && set.extraLabel)) ? (
                <div className="pointer-events-none absolute top-0.5 right-2 left-10 z-(--z-labels) flex justify-between gap-3 type-copy-12">
                  {lane.clipNote ? <span className="rounded-(--radius-sm) bg-surface px-1 text-text-3">{lane.clipNote}</span> : <span />}
                  {lane.extraArea && set.extraLabel ? <span className="rounded-(--radius-sm) bg-surface px-1 text-waste-fg">{set.extraLabel}</span> : null}
                </div>
              ) : null}
              {mode === "nodata" ? (
                <div className="hatch absolute inset-0.5 flex items-center justify-center rounded-(--radius-sm) type-copy-12 text-text-2">
                  No data for {lane.title} in this period
                </div>
              ) : mode === "loading" ? (
                <div className="absolute inset-x-2 top-1/2 h-2 -translate-y-1/2 skeleton" />
              ) : lane.kind === "value" ? (
                <>
                  {(set.shade ?? []).map((w) => (
                    <span
                      key={w.from}
                      aria-hidden
                      className="absolute inset-y-0"
                      style={{ left: x(w.from), width: Math.max(1, x(w.to) - x(w.from)), background: "color-mix(in srgb, var(--text) var(--calendar-mix-strong), transparent)" }}
                    />
                  ))}
                  {set.waste.map((w) => (
                    <span
                      key={w.from}
                      aria-hidden
                      className={cn("absolute inset-y-0", highlight === "waste" && "draw-in")}
                      style={{
                        left: x(w.from),
                        width: Math.max(1, x(w.to) - x(w.from)),
                        background: "color-mix(in srgb, var(--waste-fill) var(--band-mix), transparent)",
                      }}
                    />
                  ))}
                  <ValuePlot lane={lane} set={set} width={width} height={valuePx} />
                  <RefLabel lane={lane} height={valuePx} />
                </>
              ) : (
                <Segments segments={lane.segments} set={set} width={width} onWord={lane.onWord} blockWord={lane.blockWord} />
              )}
            </div>
          </div>
        ))}
        <div className="flex h-(--lane-axis-h) border-t border-border-subtle">
          <div className="flex w-(--lane-gutter) shrink-0 items-center border-r border-border-subtle pl-4 type-copy-12 text-text-2">
            {set.axisLabel ?? fmtMonth.format(new Date(set.t0 + 12 * HOUR))}
          </div>
          <div className="relative flex-1">
            {days.map((d) => {
              const dx = x(d);
              const labelW = narrow ? 20 : 52;
              const hidden = dx + labelW > width || Math.abs(dx + labelW / 2 - Math.min(Math.max(cx, tagHalf), width - tagHalf)) < tagHalf + labelW / 2;
              return hidden ? null : (
                <span key={d} className="absolute top-1 type-copy-12 whitespace-nowrap tabular text-text-2" style={{ left: dx + 4 }}>
                  {tickLabel(d)}
                </span>
              );
            })}
          </div>
        </div>

        {/* Shared overlay: day lines, waste bands, cursor. */}
        <div className={cn("pointer-events-none absolute inset-y-0 right-0 left-(--lane-gutter)", !ready && "[&>div>*:not(.day)]:hidden")}>
          <div ref={plotRef} className="absolute inset-0">
            {/* A window of whole days ends on a day line: it is drawn inside the plot, not a pixel past the page's edge. */}
            {days.map((d) => (
              <span key={d} className={cn("day absolute bottom-0 w-px bg-border-subtle", below)} style={{ left: Math.min(x(d), Math.max(0, width - 1)) }} />
            ))}
            {/* The band's 2 px top rule runs over every lane; the 10 % fill sits on value lanes only. */}
            {set.waste.map((w) => (
              <span
                key={w.from}
                className={cn("absolute h-0.5 bg-waste-fill", below, highlight === "waste" && "draw-in")}
                style={{ left: x(w.from), width: Math.max(1, x(w.to) - x(w.from)) }}
              />
            ))}
            {set.waste[0] ? (
              <TriangleAlert
                aria-hidden
                className="absolute size-(--icon-sm) text-waste-fg"
                style={{ left: x(set.waste[0].from) + 2, top: band ? "calc(var(--lane-band-h) + var(--space-unit))" : "var(--space-unit)" }}
              />
            ) : null}
            <span className={cn("absolute bottom-0 w-px bg-text-2", below)} style={{ left: cx }} />
            <span
              className="absolute bottom-0.5 -translate-x-1/2 rounded-(--radius-sm) border border-border bg-raised px-1.5 type-copy-12 whitespace-nowrap tabular text-text shadow-e2"
              style={{ left: Math.min(Math.max(cx, tagHalf), width - tagHalf) }}
            >
              {cursorText(cursor, STEP)}
              {inWaste ? <span className="text-waste-fg"> · {set.flagWord ?? "wasted"}</span> : null}
            </span>
          </div>
        </div>
        <div
          role="slider"
          tabIndex={0}
          aria-label="Time cursor"
          aria-valuemin={set.t0}
          aria-valuemax={set.t1}
          aria-valuenow={cursor}
          aria-valuetext={cursorText(cursor, STEP)}
          onPointerMove={move}
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId);
            setDrag(true);
            setHover(null);
            commit(hourAt(e));
          }}
          onPointerUp={() => {
            setDrag(false);
          }}
          onPointerLeave={() => {
            setHover(null);
          }}
          onKeyDown={key}
          className="absolute inset-y-0 right-0 left-(--lane-gutter) cursor-crosshair"
        />
      </div>
    </section>
  );
}
