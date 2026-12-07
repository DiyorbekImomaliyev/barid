import { CircleAlert } from "lucide-react";
import { Link } from "react-router";

import { Skeleton } from "@/components/ui/states";
import { Tooltip } from "@/components/ui/tooltip";
import type { DaysRead, SimilarDay } from "@/data/fields/ask-graph";
import type { Read } from "@/data/fields/today";
import { cn } from "@/lib/cn";
import { dayYear, int, isoDay, weekday } from "@/lib/format";

const DAY_TYPE: Readonly<Record<string, string>> = {
  term: "Term day",
  break: "Break day",
  closed: "Closed day",
  saturday: "Saturday",
  ramadan: "Ramadan day",
  weekday: "Weekday",
  weekend: "Weekend",
};

const dayType = (t: string | null) => (t ? (DAY_TYPE[t] ?? t.charAt(0).toUpperCase() + t.slice(1)) : "");

/** The day's hourly shape as 24 small bars, 00:00 at the left. */
export function DayShape({ shape, className }: { shape: readonly number[]; className?: string }) {
  const top = Math.max(...shape, 1e-9);
  const W = 48;
  const H = 16;
  const bar = W / shape.length;
  return (
    <svg aria-hidden viewBox={`0 0 ${String(W)} ${String(H)}`} width={W} height={H} className={cn("shrink-0", className)}>
      {shape.map((v, h) => {
        const height = Math.max(0.75, (v / top) * H);
        return <rect key={h} x={h * bar + 0.25} y={H - height} width={bar - 0.5} height={height} rx={0.5} fill="currentColor" />;
      })}
    </svg>
  );
}

/** Charts on that day, in the building whose meter it is. */
function chartsHref(day: Pick<SimilarDay, "date" | "building">): string {
  const p = new URLSearchParams();
  if (day.building) p.set("building", day.building);
  p.set("day", day.date);
  return `/charts?${p.toString()}`;
}

/** A day: its shape, its date and kind, its electricity for cooling (its cooling where the site states no plant factor), its distance. */
function DayRow({ day, perCooling }: { day: SimilarDay; perCooling: number | null }) {
  const date = isoDay(day.date);
  const label = `${weekday(date)} ${dayYear(date)}`;
  return (
    <li>
      <Link
        to={chartsHref(day)}
        data-day={day.id}
        className="-mx-1 grid min-h-8 grid-cols-[3rem_1fr_auto_3.5rem] items-center gap-x-2 rounded-(--radius-sm) px-1 hover:bg-hover"
      >
        {day.shape ? <DayShape shape={day.shape} className={day.self ? "text-text" : "text-accent"} /> : <span />}
        <span className="flex min-w-0 flex-col">
          <span className="truncate type-copy-13 text-text">{label}</span>
          <span className="truncate type-copy-12 text-text-2">{day.self ? "This day" : dayType(day.dayType)}</span>
        </span>
        <span className="type-copy-12 text-text-2 tabular" data-day-kwh="">
          {day.kwh === null ? "" : `${int(perCooling === null ? day.kwh : day.kwh * perCooling)} kWh`}
        </span>
        <span className="text-right type-copy-12 text-text-2 tabular">
          {day.self ? "" : <span className="sr-only">distance </span>}
          {day.self ? "" : day.distance.toFixed(4)}
          <span className="sr-only">, open in Charts</span>
        </span>
      </Link>
    </li>
  );
}

/**
 * "Days like this": the days of the same building whose hourly load shape is nearest the day searched from
 * (`agent_similar_days`, a vector search in Relate), each with its distance and its shape. A day opens Charts.
 */
export function DaysLikeThis({ read }: { read: Read<DaysRead | null> }) {
  const perCooling = read.phase === "ready" ? (read.value?.perCooling ?? null) : null;
  return (
    <section aria-labelledby="ask-days" className="flex flex-col gap-2" data-section="days">
      <h4 id="ask-days" className="type-label-13 text-text">
        Days like this
      </h4>
      {read.phase === "loading" ? (
        <div className="flex flex-col gap-2" role="status" aria-label="Finding days like this">
          <Skeleton className="w-3/4" />
          <Skeleton className="w-2/3" />
        </div>
      ) : read.phase === "error" ? (
        <p role="alert" className="flex items-start gap-2 type-copy-13 text-text">
          <CircleAlert aria-hidden className="mt-0.5 size-(--icon) shrink-0 text-text-2" />
          {read.error.message}
        </p>
      ) : !read.value ? (
        <p className="type-copy-13 text-text-2">No chilled-water meter measures it, so Barid has no day to compare.</p>
      ) : !read.value.days.length ? (
        <p className="type-copy-13 text-text-2">Your copy has no day profile for {dayYear(isoDay(read.value.day))}.</p>
      ) : (
        <>
          <p className="type-copy-12 text-text-2">
            Nearest by hourly shape, in the same building, from{" "}
            <Tooltip label={`${read.value.meter.id}: chilled water to ${read.value.meter.targets.join(", ")}`}>
              <span tabIndex={0} className="underline decoration-dotted underline-offset-2">
                its meter
              </span>
            </Tooltip>
            . Your copy keeps the last {read.value.kept} days.
          </p>
          <div className="grid grid-cols-[3rem_1fr_auto_3.5rem] gap-x-2 px-0 type-copy-12 text-text-2" aria-hidden>
            <span>Shape</span>
            <span>Day</span>
            <span>{perCooling === null ? "Cooling" : "Electricity"}</span>
            <span className="text-right">Distance</span>
          </div>
          <ol aria-label="Days like this" className="flex flex-col">
            {read.value.days.map((d) => (
              <DayRow key={d.id} day={d} perCooling={perCooling} />
            ))}
          </ol>
        </>
      )}
    </section>
  );
}
