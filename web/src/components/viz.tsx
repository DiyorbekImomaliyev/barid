import type { ReactNode } from "react";

import { QueryChip } from "@/components/query-chip";
import { Pop } from "@/components/ui/popover";
import type { QueryDef, QueryRun } from "@/data/types";
import { cn } from "@/lib/cn";

export interface DayBar {
  day: string;
  v: number;
  on: boolean;
}

/**
 * The sentence "above a normal closed day" drawn. One bar per day; the days the finding
 * happened in the status fill, the rest neutral; a dashed line for the baseline, labelled on the line.
 */
export function DayBars({
  bars,
  baseline,
  baseLabel,
  label,
  tone = "waste",
  ends,
  className,
}: {
  bars: DayBar[];
  baseline?: number | null | undefined;
  baseLabel?: string | undefined;
  label: string;
  tone?: "waste" | "fault";
  /** The first and last day under the bars, so a reader can tell which bar is which day. */
  ends?: [string, string] | undefined;
  className?: string;
}) {
  const flat = baseline === null || baseline === undefined ? bars.every((b) => b.v === bars[0]?.v) : false;
  const top = Math.max(1, ...bars.map((b) => b.v), baseline ?? 0) * 1.08;
  const n = bars.length;
  // Days with no measure (the days a fault held) are a strip of short ticks, not bars of equal height.
  const y = (v: number) => (flat ? 18 : 28 - (v / top) * 28);
  return (
    <span className={cn("relative inline-flex items-end gap-1", ends && "pb-4", className)}>
      {ends ? (
        <span aria-hidden className="absolute bottom-0 left-0 flex w-(--spark-w) justify-between type-copy-12 text-text-2 tabular">
          <span>{ends[0]}</span>
          <span>{ends[1]}</span>
        </span>
      ) : null}
      <svg
        role="img"
        aria-label={label}
        viewBox={`0 0 ${String(n * 4)} 28`}
        preserveAspectRatio="none"
        className="h-(--spark-h) w-(--spark-w) shrink-0 overflow-visible"
      >
        {bars.map((b, i) => (
          <rect
            key={b.day}
            x={i * 4 + 0.5}
            width={3}
            y={y(b.v)}
            height={28 - y(b.v)}
            rx={0.6}
            className={b.on ? (tone === "fault" ? "fill-fault-fill" : "fill-waste-fill") : "fill-text-3"}
          />
        ))}
        {baseline ? (
          <line
            x1={0}
            x2={n * 4 + 4}
            y1={y(baseline)}
            y2={y(baseline)}
            strokeDasharray="2 2"
            vectorEffect="non-scaling-stroke"
            className="stroke-text-2"
            strokeWidth={1}
          />
        ) : null}
      </svg>
      {baseline && baseLabel ? (
        <span
          aria-hidden
          className="relative ml-1 translate-y-1/2 type-copy-12 whitespace-nowrap text-text-2"
          style={{ bottom: `${String(((28 - y(baseline)) / 28) * 100)}%` }}
        >
          {baseLabel}
        </span>
      ) : null}
    </span>
  );
}

/** The fix drawn as a move on a temperature scale, "23.5 → 28 °C". */
export function SetpointShift({ from, to, where, className }: { from: number; to: number; where: string; className?: string }) {
  const lo = Math.floor(Math.min(from, to)) - 1;
  const hi = Math.ceil(Math.max(from, to)) + 1;
  const pct = (v: number) => `${String(((v - lo) / (hi - lo)) * 100)}%`;
  const t = (v: number) => (Number.isInteger(v) ? String(v) : v.toFixed(1));
  return (
    <figure className={cn("flex flex-col gap-1.5", className)} aria-label={`${where}: from ${t(from)} °C now to ${t(to)} °C after`}>
      <figcaption className="type-label-13 text-text">{where}</figcaption>
      <div aria-hidden className="relative h-5 w-(--setpoint-w)">
        <span className="absolute inset-x-0 top-1/2 h-1 -translate-y-1/2 rounded-(--radius-full) bg-overlay" />
        <span
          className="absolute top-1/2 h-1 -translate-y-1/2 bg-accent"
          style={{ left: pct(Math.min(from, to)), width: `calc(${pct(Math.max(from, to))} - ${pct(Math.min(from, to))})` }}
        />
        <span
          className="absolute top-1/2 size-3 -translate-x-1/2 -translate-y-1/2 rounded-(--radius-full) border-2 border-surface bg-text-3"
          style={{ left: pct(from) }}
        />
        <span
          className="absolute top-1/2 size-3.5 -translate-x-1/2 -translate-y-1/2 rounded-(--radius-full) border-2 border-surface bg-accent"
          style={{ left: pct(to) }}
        />
      </div>
      <div aria-hidden className="relative h-4 w-(--setpoint-w) type-copy-12 tabular">
        <span className="absolute -translate-x-1/2 whitespace-nowrap text-text-2" style={{ left: pct(from) }}>
          {t(from)}&nbsp;°C now
        </span>
        <span className="absolute -translate-x-1/2 whitespace-nowrap text-text" style={{ left: pct(to) }}>
          {t(to)}&nbsp;°C after
        </span>
      </div>
    </figure>
  );
}

/** The checks behind a finding as one "Evidence" control; each opens its Cypher query. */
export function EvidenceButton({
  runs,
  defs,
  openFirst = false,
  className,
}: {
  runs: QueryRun[];
  defs: Record<string, QueryDef>;
  openFirst?: boolean;
  className?: string;
}) {
  if (!runs.length) return null;
  const n = runs.length;
  return (
    <Pop
      label="Evidence"
      defaultOpen={openFirst}
      trigger={
        <button
          type="button"
          className={cn(
            "inline-flex h-6 shrink-0 items-center rounded-(--radius-sm) border border-border px-2 type-copy-12 text-text-2 hover:border-border-strong hover:bg-hover hover:text-text data-[state=open]:border-accent data-[state=open]:bg-accent-subtle data-[state=open]:text-text",
            className,
          )}
          aria-label={`Evidence: ${String(n)} checked ${n === 1 ? "query" : "queries"}`}
        >
          Evidence
        </button>
      }
    >
      <span className="type-copy-12 text-text-2">{n} checks Barid ran on the data to 31 Dec 2025. Open one for its Cypher query and the rows it returned.</span>
      <div className="flex flex-col items-start gap-1.5">
        {runs.map((r, i) => (
          <QueryChip key={r.id} run={r} def={defs[r.query]} defaultOpen={openFirst && i === 0} />
        ))}
      </div>
    </Pop>
  );
}

/** A header count: icon, number, one or two words. */
export function Stat({ icon, value, word, more, className }: { icon?: ReactNode; value: ReactNode; word: string; more?: string; className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-1.5 whitespace-nowrap", className)}>
      {icon}
      <span className="type-label-14 font-semibold text-text tabular">{value}</span>
      <span className="type-copy-13 text-text-2">
        {word}
        {more ? <span className="sr-only"> ({more})</span> : null}
      </span>
    </span>
  );
}
