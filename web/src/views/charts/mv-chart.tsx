import * as Plot from "@observablehq/plot";
import { useMemo } from "react";

import { usePlot, useWidth } from "@/components/charts/use-plot";
import { useColors } from "@/lib/colors";
import { formatDay, formatNumber } from "@/lib/format";

export interface MvDay {
  date: Date;
  day: string;
  baseline: number;
  actual: number;
  lower: number | null;
  upper: number | null;
}

const compact = new Intl.NumberFormat("en", { notation: "compact" });

const TOKENS = {
  metered: "--series-metered",
  baseline: "--series-baseline",
  grid: "--chart-grid",
  axis: "--chart-axis",
  text: "--fg-3",
  label: "--fg-2",
  surface: "--surface",
  border: "--border-strong",
} as const;

interface MvChartProps {
  days: MvDay[];
  intervention: Date | null;
  label: string;
}

/**
 * Measured against counterfactual: the metered line, the adjusted baseline (dashed) with its
 * uncertainty band, and the day the intervention went in. One axis, kWh per day.
 */
export default function MvChart({ days, intervention, label }: MvChartProps) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const c = useColors(TOKENS);
  const build = useMemo(() => {
    if (!width || !days.length) return null;
    const narrow = width < 560;
    const banded = days.filter((d) => d.lower != null && d.upper != null);
    const last = days.at(-1);
    return () =>
      Plot.plot({
        width,
        height: narrow ? 260 : 340,
        marginLeft: 44,
        marginRight: narrow ? 12 : 76,
        marginTop: 28,
        marginBottom: 28,
        style: { background: "transparent", color: c.text, fontFamily: "inherit", fontSize: "11px", overflow: "visible" },
        x: { type: "utc", label: null, ticks: narrow ? 4 : 7 },
        y: { label: "kWh per day", labelAnchor: "top", labelArrow: "none", nice: true, ticks: 5, tickFormat: (d: number) => compact.format(d) },
        marks: [
          Plot.gridY({ stroke: c.grid, strokeOpacity: 1, ticks: 5 }),
          Plot.areaY(banded, { x: "date", y1: "lower", y2: "upper", fill: c.baseline, fillOpacity: 0.16, curve: "monotone-x" }),
          Plot.lineY(days, { x: "date", y: "baseline", stroke: c.baseline, strokeWidth: 1.75, strokeDasharray: "5 4", curve: "monotone-x" }),
          Plot.lineY(days, { x: "date", y: "actual", stroke: c.metered, strokeWidth: 2, curve: "monotone-x" }),
          ...(intervention
            ? [
                Plot.ruleX([intervention], { stroke: c.label, strokeWidth: 1.25, strokeDasharray: "2 3" }),
                Plot.text([intervention], { x: (d: Date) => d, frameAnchor: "top", dy: -16, dx: -6, textAnchor: "end", text: () => "Baseline period", fill: c.text }),
                Plot.text([intervention], { x: (d: Date) => d, frameAnchor: "top", dy: -16, dx: 6, textAnchor: "start", text: () => "Reporting period", fill: c.label, fontWeight: 600 }),
              ]
            : []),
          ...(last && !narrow
            ? [
                Plot.text([last], { x: "date", y: "actual", text: () => "Metered", dx: 8, textAnchor: "start", fill: c.label, fontWeight: 600 }),
                Plot.text([last], { x: "date", y: "baseline", text: () => "Baseline", dx: 8, textAnchor: "start", fill: c.label }),
              ]
            : []),
          Plot.ruleX(days, Plot.pointerX({ x: "date", stroke: c.axis })),
          Plot.dot(days, Plot.pointerX({ x: "date", y: "baseline", fill: c.baseline, stroke: c.surface, strokeWidth: 2, r: 3.5 })),
          Plot.dot(days, Plot.pointerX({ x: "date", y: "actual", fill: c.metered, stroke: c.surface, strokeWidth: 2, r: 4 })),
          Plot.tip(
            days,
            Plot.pointerX({
              x: "date",
              y: "actual",
              fill: c.surface,
              stroke: c.border,
              fontSize: 12,
              title: (d: MvDay) =>
                [
                  formatDay(d.day),
                  `Metered   ${formatNumber(d.actual)} kWh`,
                  `Baseline  ${formatNumber(d.baseline)} kWh`,
                  `Avoided   ${formatNumber(d.baseline - d.actual)} kWh`,
                  d.lower != null && d.upper != null ? `Band      ${formatNumber(d.lower)} to ${formatNumber(d.upper)}` : "",
                ]
                  .filter(Boolean)
                  .join("\n"),
            }),
          ),
        ],
      });
  }, [width, days, intervention, c]);
  usePlot(ref, build);
  return <div ref={ref} role="img" aria-label={label} className="min-h-[260px] w-full" />;
}
