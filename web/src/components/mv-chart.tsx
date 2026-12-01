import * as Plot from "@observablehq/plot";
import { useEffect, useLayoutEffect, useRef, useState } from "react";

import { InfoMark } from "@/components/ui/popover";
import type { CampusState } from "@/data/campus";
import { impactOf } from "@/data/model";
import type { MvDaily } from "@/data/types";
import { token, tokenNumber } from "@/lib/tokens";
import { useThemeName } from "@/lib/use-theme";
import { dateFormat } from "@/lib/format";

const DAY = 86_400_000;
const at = (iso: string) => new Date(`${iso}T12:00:00+03:00`);
const fmtMonth = dateFormat({ month: "short", timeZone: "Asia/Qatar" });
const nf = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 });
const signed = (n: number) => (n < 0 ? `−${nf.format(-n)}` : nf.format(n));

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

/** The break days on the building's meter inside [from, to], as runs of consecutive days: the only days a break-day change acts on. */
function breakRuns(cs: CampusState, from: string, to: string) {
  const days = cs.data.daily
    .filter((d) => d.meter === "LH-M-CHW" && d.day >= from && d.day <= to && d.day_type === "break")
    .map((d) => d.day)
    .sort();
  const out: { from: Date; to: Date }[] = [];
  for (const d of days) {
    const t = at(d);
    const last = out[out.length - 1];
    if (last && t.getTime() - last.to.getTime() <= DAY) last.to = new Date(t.getTime() + DAY);
    else out.push({ from: t, to: new Date(t.getTime() + DAY) });
  }
  return { runs: out, count: days.length };
}

/** The first of each month inside [x0, x1], for the time axis. */
function monthsIn(x0: Date, x1: Date) {
  const out: Date[] = [];
  for (let d = new Date(Date.UTC(x0.getUTCFullYear(), x0.getUTCMonth() + 1, 1)); d <= x1; d = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1)))
    out.push(d);
  return out;
}

/**
 * A measured result, before and after, from reports/mv/campus_I*_daily.csv,
 * in kWh of electricity like every other figure a person reads (the meters measure cooling; the plant efficiency converts it).
 * Top: weekly use, the model of use without the change (dashed) against the meter (solid). For a break-day change, its
 * break days are shaded and named. Bottom: the running total of the difference, ending at one label: the best guess and its
 * likely range.
 */
export function MvChart({ cs, mv, breakDays = false, expected }: { cs: CampusState; mv: MvDaily["I2"]; breakDays?: boolean; expected: string }) {
  const [box, width] = useWidth();
  const top = useRef<HTMLDivElement>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const theme = useThemeName();
  const r = mv.report;
  useEffect(() => {
    if (!top.current || !bottom.current || width <= 0) return;
    const k = impactOf(1, cs.facts.assumptions).kwhElec;
    const days = mv.days.map((d) => ({ day: d.day, baseline: d.baseline * k, actual: d.actual * k }));
    const first = days[0]?.day ?? "";
    const last = days[days.length - 1]?.day ?? "";
    const weeks: { t: Date; baseline: number; actual: number }[] = [];
    days.forEach((d, i) => {
      const w = Math.floor(i / 7);
      const row = weeks[w] ?? { t: at(d.day), baseline: 0, actual: 0 };
      row.baseline += d.baseline;
      row.actual += d.actual;
      weeks[w] = row;
    });
    const full = weeks.filter((_, i) => i < Math.floor(days.length / 7));
    let run = 0;
    const cum = days.map((d) => {
      run += d.baseline - d.actual;
      return { t: at(d.day), v: run };
    });
    const x0 = at(first);
    const x1 = at(last);
    const grey = breakDays ? breakRuns(cs, first, last).runs : [];
    const best = r.saved_kwh * k;
    const lowE = r.ci_low * k;
    const highE = r.ci_high * k;
    const style = { background: "transparent", font: "var(--type-copy-12)" };
    const actual = token("series-actual");
    const expectedStroke = token("series-expected");
    const text3 = token("text-3");
    const grid = token("grid");
    const halo = token("surface");
    const band = token("text-3");
    const bandOpacity = tokenNumber("calendar-mix-strong") / 100;
    const months = monthsIn(x0, x1);
    const marginRight = 176;

    const yMax = Math.max(...full.map((w) => Math.max(w.baseline, w.actual)));
    const a = Plot.plot({
      width,
      height: 168,
      marginTop: 8,
      marginBottom: 22,
      marginLeft: 56,
      marginRight,
      style,
      x: { type: "time", domain: [x0, x1], ticks: months, tickFormat: (d: Date) => fmtMonth.format(d), tickSize: 0, label: null },
      y: { domain: [0, yMax * 1.08], ticks: 3, tickSize: 0, tickFormat: (d: number) => nf.format(d), label: null },
      marks: [
        Plot.rectX(grey, { x1: "from", x2: "to", y1: 0, y2: yMax * 1.08, fill: band, fillOpacity: bandOpacity }),
        Plot.gridY({ ticks: 3, stroke: grid, strokeOpacity: 1 }),
        Plot.lineY(full, {
          x: "t",
          y: "baseline",
          stroke: expectedStroke,
          strokeWidth: tokenNumber("line-expected"),
          strokeDasharray: token("dash"),
          curve: "step-after",
        }),
        Plot.lineY(full, { x: "t", y: "actual", stroke: actual, strokeWidth: tokenNumber("line-actual"), curve: "step-after" }),
        Plot.ruleX([x0], { stroke: token("accent"), strokeWidth: tokenNumber("stroke-select") }),
        Plot.text([x0], { x: (d: Date) => d, y: yMax * 1.08, text: () => "Change applied", textAnchor: "start", dx: 6, dy: 6, fill: token("text-2") }),
        Plot.text(full.slice(-1), {
          x: "t",
          y: "baseline",
          text: () => expected,
          textAnchor: "start",
          dx: 10,
          dy: -8,
          fill: text3,
          stroke: halo,
          strokeWidth: 3,
          paintOrder: "stroke",
        }),
        Plot.text(full.slice(-1), {
          x: "t",
          y: "actual",
          text: () => "Metered",
          textAnchor: "start",
          dx: 10,
          dy: 8,
          fill: token("text"),
          stroke: halo,
          strokeWidth: 3,
          paintOrder: "stroke",
        }),
      ],
    });
    top.current.replaceChildren(a);

    const lo = Math.min(0, lowE, ...cum.map((c) => c.v));
    const hi = Math.max(highE, ...cum.map((c) => c.v));
    const b = Plot.plot({
      width,
      height: 132,
      marginTop: 8,
      marginBottom: 22,
      marginLeft: 56,
      marginRight,
      style,
      x: { type: "time", domain: [x0, x1], ticks: months, tickFormat: (d: Date) => fmtMonth.format(d), tickSize: 0, label: null },
      y: { domain: [lo * 1.1, hi * 1.08], ticks: 3, tickSize: 0, tickFormat: (d: number) => signed(d), label: null },
      marks: [
        Plot.rectX(grey, { x1: "from", x2: "to", y1: lo * 1.1, y2: hi * 1.08, fill: band, fillOpacity: bandOpacity }),
        Plot.gridY({ ticks: 3, stroke: grid, strokeOpacity: 1 }),
        Plot.areaY(cum, { x: "t", y1: 0, y2: "v", fill: token("text-3"), fillOpacity: tokenNumber("area-extra-opacity") / 2 }),
        Plot.ruleY([0], { stroke: token("border-strong") }),
        Plot.lineY(cum, { x: "t", y: "v", stroke: actual, strokeWidth: tokenNumber("line-actual") }),
        Plot.ruleX([x1], { y1: lowE, y2: highE, stroke: token("text-2"), strokeWidth: 6, strokeOpacity: 0.5 }),
        Plot.dot([{ t: x1, v: best }], { x: "t", y: "v", r: 4, fill: actual, stroke: halo, strokeWidth: 2 }),
        // One label at the end: the best guess, and under it the likely range.
        Plot.text([{ t: x1, v: best }], {
          x: "t",
          y: "v",
          text: () => `${nf.format(best)} kWh\nlikely ${signed(lowE)} to ${nf.format(highE)}`,
          textAnchor: "start",
          lineAnchor: "middle",
          dx: 12,
          fill: token("text"),
          stroke: halo,
          strokeWidth: 3,
          paintOrder: "stroke",
        }),
      ],
    });
    bottom.current.replaceChildren(b);
    return () => {
      a.remove();
      b.remove();
    };
  }, [cs, mv, r, width, theme, breakDays, expected]);
  const k = impactOf(1, cs.facts.assumptions).kwhElec;
  const nBreak = breakDays ? breakRuns(cs, mv.days[0]?.day ?? "", mv.days[mv.days.length - 1]?.day ?? "").count : 0;
  return (
    <div ref={box} className="flex flex-col gap-3">
      <figure className="flex flex-col gap-1">
        <figcaption className="type-label-13 text-text">Electricity for cooling per week, kWh</figcaption>
        <div
          role="img"
          aria-label={`Weekly electricity for cooling from ${mv.days[0]?.day ?? ""} to ${mv.days[mv.days.length - 1]?.day ?? ""}: the meter against ${expected.toLowerCase()}.${breakDays ? ` The change acts only on the ${String(nBreak)} break days, shaded.` : ""}`}
        >
          <div ref={top} aria-hidden />
        </div>
      </figure>
      <figure className="flex flex-col gap-1">
        <figcaption className="type-label-13 text-text">Saving so far, kWh of electricity</figcaption>
        <div
          role="img"
          aria-label={`The running total ends at ${nf.format(r.saved_kwh * k)}\u00a0kWh of electricity. The likely range at the end runs from ${signed(r.ci_low * k)} to ${nf.format(r.ci_high * k)}, which ${r.ci_low > 0 ? "stays above" : "includes"} zero.`}
        >
          <div ref={bottom} aria-hidden />
        </div>
      </figure>
      {/* The key is drawn; the method is one click away. The shading says what it is. */}
      <p className="flex items-center gap-1.5 type-copy-12 text-text-2">
        {breakDays ? (
          <>
            <span aria-hidden className="h-3 w-4 rounded-(--radius-sm) bg-text-3/(--calendar-mix-strong)" />
            The {nBreak} break days, the only days the change acts on
          </>
        ) : (
          "The meters measure cooling; Barid shows it as the electricity the cooling plant used to make it."
        )}
        <InfoMark label="How to read this chart">
          The running total adds up each day&rsquo;s expected minus metered use. The bar at its end is the likely range: Barid is 90&nbsp;% sure the true saving
          is inside it. Cooling becomes electricity at {cs.facts.assumptions.plantKwPerTr}&nbsp;kW per ton of cooling.
        </InfoMark>
      </p>
    </div>
  );
}
