import type { CampusState } from "@/data/campus";
import { dayWordOf } from "@/data/campus";
import { impactOf } from "@/data/model";
import { cn } from "@/lib/cn";
import { dayYear, isoDay } from "@/lib/format";

/**
 * A fixed fault's picture on its record compares like with like. Only the kind of day
 * the fault ran on is drawn (a weekend fault shows weekends), from a week before it started to two weeks after it stopped:
 * the days it ran in the status colour, the same days without it in grey, and a dashed line at their mean, "a normal
 * weekend". Each bar is the building's daily cooling meter reading, as electricity at the stated plant efficiency.
 */
export function WindowChart({
  cs,
  code,
  from,
  to,
  dayTypes,
  dayWord,
  tone,
}: {
  cs: CampusState;
  code: string;
  from: string;
  to: string;
  dayTypes: string[];
  /** The store's word for the fault's days ("closed", "Ramadan working"). */
  dayWord: string;
  tone: "waste" | "fault";
}) {
  const shift = (iso: string, days: number) => new Date(Date.parse(`${iso}T12:00:00Z`) + days * 86_400_000).toISOString().slice(0, 10);
  const a = cs.facts.assumptions;
  const rows = cs.data.daily
    .filter((d) => d.meter === `${code}-M-CHW` && d.day >= shift(from, -7) && d.day <= shift(to, 14) && dayTypes.includes(d.day_type))
    .sort((p, q) => p.day.localeCompare(q.day))
    .map((d) => ({ day: d.day, v: impactOf(d.kwh, a).kwhElec, on: d.day >= from && d.day <= to }));
  if (!rows.length) return null;
  const off = rows.filter((r) => !r.on);
  const normal = off.length ? off.reduce((s, r) => s + r.v, 0) / off.length : null;
  const word = dayWordOf(dayWord);
  const top = Math.max(...rows.map((r) => r.v)) * 1.08;
  const step = Math.pow(10, Math.floor(Math.log10(top)));
  const tick = step * (top / step > 5 ? 2 : 1);
  const ticks = [0, tick, 2 * tick, 3 * tick, 4 * tick, 5 * tick].filter((t) => t < top);
  const n = rows.length;
  const onCount = rows.filter((r) => r.on).length;
  const x = (i: number) => (i / n) * 100;
  const firstOn = rows.findIndex((r) => r.on);
  const lastOn = rows.length - 1 - [...rows].reverse().findIndex((r) => r.on);
  const nf = new Intl.NumberFormat("en-GB");
  return (
    <figure className="flex flex-col gap-2">
      <figcaption className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="type-label-14 text-text">Electricity for cooling, {word} days only</span>
        <span className="flex items-center gap-1.5 type-copy-12 text-text-2">
          <span aria-hidden className={cn("size-2.5 rounded-(--radius-sm)", tone === "fault" ? "bg-fault-fill" : "bg-waste-fill")} />
          the {onCount} {word} days the fault ran
        </span>
        <span className="flex items-center gap-1.5 type-copy-12 text-text-2">
          <span aria-hidden className="size-2.5 rounded-(--radius-sm) bg-text-3" />
          {word} days without it
        </span>
      </figcaption>
      <div className="grid grid-cols-[auto_1fr_auto] gap-x-2">
        <div className="relative h-(--record-chart-h) w-12 type-copy-12 text-text-2 tabular">
          {ticks.map((t) => (
            <span key={t} className="absolute right-0 translate-y-1/2" style={{ bottom: `${String((t / top) * 100)}%` }}>
              {nf.format(t)}
            </span>
          ))}
        </div>
        <div className="relative">
          <svg
            role="img"
            aria-label={`Daily electricity for cooling on ${word} days only, ${dayYear(isoDay(rows[0]?.day ?? from))} to ${dayYear(isoDay(rows[n - 1]?.day ?? to))}. The fault ran on ${String(onCount)} of them, ${dayYear(isoDay(from))} to ${dayYear(isoDay(to))}${normal !== null ? `; without it a ${word} day used about ${nf.format(Math.round(normal))} kWh` : ""}.`}
            viewBox="0 0 100 100"
            preserveAspectRatio="none"
            className="h-(--record-chart-h) w-full overflow-visible"
          >
            {ticks.map((t) => (
              <line
                key={t}
                x1={0}
                x2={100}
                y1={100 - (t / top) * 100}
                y2={100 - (t / top) * 100}
                vectorEffect="non-scaling-stroke"
                className="stroke-border-subtle"
                strokeWidth={1}
              />
            ))}
            {rows.map((r, i) => (
              <rect
                key={r.day}
                x={x(i) + 0.3}
                width={Math.max(0.4, 100 / n - 0.6)}
                y={100 - (r.v / top) * 100}
                height={(r.v / top) * 100}
                className={r.on ? (tone === "fault" ? "fill-fault-fill" : "fill-waste-fill") : "fill-text-3"}
              />
            ))}
            {normal !== null ? (
              <line
                x1={0}
                x2={100}
                y1={100 - (normal / top) * 100}
                y2={100 - (normal / top) * 100}
                vectorEffect="non-scaling-stroke"
                strokeDasharray="4 3"
                className="stroke-text"
                strokeWidth={1}
              />
            ) : null}
          </svg>
        </div>
        {/* The line is named in its own gutter, at its height, so it never sits over a bar. */}
        <div className="relative h-(--record-chart-h) w-32">
          {normal !== null ? (
            <span className="absolute left-0 flex flex-col type-copy-12 whitespace-nowrap text-text" style={{ bottom: `${String((normal / top) * 100)}%` }}>
              <span>a normal {word} day</span>
              <span className="text-text-2 tabular">{nf.format(Math.round(normal))} kWh</span>
            </span>
          ) : null}
        </div>
        <span />
        <div className="relative h-4 type-copy-12 text-text-2 tabular">
          {firstOn >= 0 ? (
            <span className="absolute whitespace-nowrap" style={{ left: `${String(x(firstOn))}%` }}>
              {dayYear(isoDay(from))}
            </span>
          ) : null}
          {lastOn > firstOn ? (
            <span className="absolute -translate-x-full whitespace-nowrap" style={{ left: `${String(x(lastOn + 1))}%` }}>
              {dayYear(isoDay(to))}
            </span>
          ) : null}
        </div>
        <span />
      </div>
      <p className="type-copy-12 text-text-2">
        kWh of electricity a day, from the building&rsquo;s cooling meter: {word} days from a week before the fault started to two weeks after it stopped.
      </p>
    </figure>
  );
}
