import * as Plot from "@observablehq/plot";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import type { Fix, FixSeries, Shade } from "@/data/fields/savings";
import { int, isoDay, one } from "@/lib/format";
import { token, tokenNumber } from "@/lib/tokens";
import { useThemeName } from "@/lib/use-theme";

const DAY = 86_400_000;
const fmtMonth = new Intl.DateTimeFormat("en-GB", { month: "short", timeZone: "Asia/Qatar" });

/** Days further apart than this are not joined by a line: the series holds only the days the window covers. */
const GAP_DAYS = 3;

function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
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

/** The first of each month inside [x0, x1], for the time axis. */
function monthsIn(x0: Date, x1: Date) {
  const out: Date[] = [];
  for (let d = new Date(Date.UTC(x0.getUTCFullYear(), x0.getUTCMonth() + 1, 1)); d < x1; d = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1)))
    out.push(d);
  return out;
}

/** The measured days with a run number, so a line never crosses the days the window skips. */
function runsOf(series: FixSeries) {
  let run = 0;
  let last: Date | null = null;
  return series.days.map((d) => {
    const t = isoDay(d.day);
    if (last && (t.getTime() - last.getTime()) / DAY > GAP_DAYS) run += 1;
    last = t;
    return { t, run, baseline: d.baseline, actual: d.actual };
  });
}

const kinds: Record<Shade["kind"], string> = { break: "Break", ramadan: "Ramadan" };

/**
 * One fix over its reporting period, in kWh of electricity a day: what the meter would have used without the fix
 * (dashed, the adjusted baseline) against what it used (solid), on the days the plan's window covers, marked at
 * the foot. Ramadan and breaks are shaded and named in the key. One axis; the lines are labelled where they end.
 */
export function SavingsChart({ fix, series }: { fix: Fix; series: FixSeries }) {
  const [box, width] = useWidth();
  const host = useRef<HTMLDivElement>(null);
  const theme = useThemeName();
  const days = useMemo(() => runsOf(series), [series]);
  const shown = new Set(series.shades.map((s) => s.kind));
  const below = fix.pct === null ? null : one(fix.pct);

  useEffect(() => {
    if (!host.current || width <= 0 || days.length === 0) return;
    const [from, to] = series.reporting;
    const x0 = isoDay(from);
    const x1 = new Date(isoDay(to).getTime() + DAY);
    const yMax = Math.max(...days.map((d) => Math.max(d.baseline, d.actual))) * 1.1;
    const band = token("text-3");
    const mix = { break: tokenNumber("calendar-mix-strong") / 100, ramadan: tokenNumber("calendar-mix") / 100 };
    const halo = token("surface");
    const shades = series.shades.map((s) => ({ ...s, x1: isoDay(s.from), x2: new Date(isoDay(s.to).getTime() + DAY) }));
    const label = { textAnchor: "start" as const, dx: 8, stroke: halo, strokeWidth: 3, paintOrder: "stroke" };
    const last = days.slice(-1);
    const plot = Plot.plot({
      width,
      height: 220,
      marginTop: 8,
      marginBottom: 24,
      marginLeft: 52,
      marginRight: width < 520 ? 72 : 132,
      style: { background: "transparent", font: "var(--type-copy-12)" },
      x: { type: "time", domain: [x0, x1], ticks: monthsIn(x0, x1), tickFormat: (d: Date) => fmtMonth.format(d), tickSize: 0, label: null },
      y: { domain: [0, yMax], ticks: 4, tickSize: 0, tickFormat: (d: number) => int(d), label: null },
      marks: [
        Plot.rectX(
          shades.filter((s) => s.kind === "ramadan"),
          { x1: "x1", x2: "x2", y1: 0, y2: yMax, fill: band, fillOpacity: mix.ramadan },
        ),
        Plot.rectX(
          shades.filter((s) => s.kind === "break"),
          { x1: "x1", x2: "x2", y1: 0, y2: yMax, fill: band, fillOpacity: mix.break },
        ),
        Plot.gridY({ ticks: 4, stroke: token("grid"), strokeOpacity: 1 }),
        // Each kind of shading is named once, on its first stretch.
        Plot.text(
          (["ramadan", "break"] as const).flatMap((k) => shades.filter((s) => s.kind === k).slice(0, 1)),
          { x: "x1", y: yMax, text: (s: { kind: Shade["kind"] }) => kinds[s.kind], textAnchor: "start", dx: 3, dy: 9, fill: token("text-3"), stroke: halo, strokeWidth: 3, paintOrder: "stroke" },
        ),
        Plot.lineY(days, { x: "t", y: "baseline", z: "run", stroke: token("series-expected"), strokeWidth: tokenNumber("line-expected"), strokeDasharray: token("dash") }),
        Plot.lineY(days, { x: "t", y: "actual", z: "run", stroke: token("series-actual"), strokeWidth: tokenNumber("line-actual") }),
        Plot.dot(days, { x: "t", y: "actual", r: 1.5, fill: token("series-actual") }),
        // The days the window covers, marked at the foot.
        Plot.ruleX(days, { x: "t", y1: 0, y2: yMax * 0.03, stroke: token("accent"), strokeWidth: 1 }),
        Plot.text(last, { x: "t", y: "baseline", text: () => "Without the fix", ...label, dy: -6, fill: token("text-3") }),
        Plot.text(last, { x: "t", y: "actual", text: () => "Metered", ...label, dy: 8, fill: token("text") }),
      ],
    });
    host.current.replaceChildren(plot);
    return () => {
      plot.remove();
    };
  }, [days, series, width, theme]);

  const title = below
    ? `On the ${String(days.length)} days it acts, the meter ran ${below} % under what it would have used`
    : `The meter against what it would have used, on the ${String(days.length)} days the fix acts`;
  return (
    <figure ref={box} className="flex flex-col gap-1" data-chart={fix.id}>
      <figcaption className="type-label-13 text-text">{title}</figcaption>
      <p className="type-copy-12 text-text-2">Electricity for cooling a day, kWh</p>
      <div
        role="img"
        data-days={days.length}
        aria-label={`Daily electricity for cooling on ${series.meter}, ${series.reporting[0]} to ${series.reporting[1]}: the meter against what it would have used without the fix, on the ${String(days.length)} days the window covers.`}
      >
        <div ref={host} aria-hidden />
      </div>
      <ul className="flex flex-wrap items-center gap-x-4 gap-y-1 type-copy-12 text-text-2" aria-label="Key">
        <li className="flex items-center gap-1.5">
          <span aria-hidden className="h-0 w-4 border-t border-dashed border-text-2" />
          Without the fix
        </li>
        <li className="flex items-center gap-1.5">
          <span aria-hidden className="h-0 w-4 border-t-2 border-text" />
          Metered
        </li>
        <li className="flex items-center gap-1.5">
          <span aria-hidden className="h-2 w-px bg-accent" />
          Days in the window
        </li>
        {(["ramadan", "break"] as const)
          .filter((k) => shown.has(k))
          .map((k) => (
            <li key={k} data-shade={k} className="flex items-center gap-1.5">
              <span aria-hidden className={k === "break" ? "h-3 w-4 rounded-(--radius-sm) bg-text-3/(--calendar-mix-strong)" : "h-3 w-4 rounded-(--radius-sm) bg-text-3/(--calendar-mix)"} />
              {kinds[k]}
            </li>
          ))}
      </ul>
    </figure>
  );
}
