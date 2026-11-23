import * as Plot from "@observablehq/plot";
import { useMemo } from "react";

import { useColors } from "@/lib/colors";
import { formatDay, formatNumber } from "@/lib/format";
import { usePlot, useWidth } from "@/components/charts/use-plot";

export interface EnergyDay {
  date: Date;
  day: string;
  kwh: number;
}

const compact = new Intl.NumberFormat("en", { notation: "compact" });

const TOKENS = {
  line: "--series-metered",
  grid: "--chart-grid",
  axis: "--chart-axis",
  text: "--fg-3",
  surface: "--surface",
  border: "--border-strong",
} as const;

/** One metered series per day: area for volume, line for the reading, a tip on hover. */
export default function EnergyChart({ days, unit, label }: { days: EnergyDay[]; unit: string; label: string }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const c = useColors(TOKENS);
  const build = useMemo(() => {
    if (!width || !days.length) return null;
    return () =>
      Plot.plot({
        width,
        height: width < 520 ? 200 : 240,
        marginLeft: 44,
        marginRight: 12,
        marginTop: 18,
        marginBottom: 28,
        style: { background: "transparent", color: c.text, fontFamily: "inherit", fontSize: "11px", overflow: "visible" },
        x: { type: "utc", label: null, ticks: width < 520 ? 4 : 7 },
        y: { label: `${unit} per day`, labelAnchor: "top", labelArrow: "none", nice: true, zero: true, tickFormat: (d: number) => compact.format(d), ticks: 4 },
        marks: [
          Plot.gridY({ stroke: c.grid, strokeOpacity: 1, ticks: 4 }),
          Plot.areaY(days, { x: "date", y: "kwh", fill: c.line, fillOpacity: 0.12, curve: "monotone-x" }),
          Plot.lineY(days, { x: "date", y: "kwh", stroke: c.line, strokeWidth: 1.75, curve: "monotone-x" }),
          Plot.ruleY([0], { stroke: c.axis }),
          Plot.ruleX(days, Plot.pointerX({ x: "date", stroke: c.axis, strokeDasharray: "2 3" })),
          Plot.dot(days, Plot.pointerX({ x: "date", y: "kwh", fill: c.line, stroke: c.surface, strokeWidth: 2, r: 4 })),
          Plot.tip(
            days,
            Plot.pointerX({
              x: "date",
              y: "kwh",
              title: (d: EnergyDay) => `${formatDay(d.day)}\n${formatNumber(d.kwh)} ${unit}`,
              fill: c.surface,
              stroke: c.border,
              fontSize: 12,
            }),
          ),
        ],
      });
  }, [width, days, unit, c]);
  usePlot(ref, build);
  return <div ref={ref} role="img" aria-label={label} className="min-h-[200px] w-full" />;
}
