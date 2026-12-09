import { Popover } from "radix-ui";
import { forwardRef, type ComponentProps, type ReactNode } from "react";

import { RunPopover } from "@/components/query-chip";
import { openYourCopy } from "@/data/commands";
import {
  AFFECTED_LIMIT,
  copyLastDay,
  dayFor,
  keptDays,
  meterFor,
  reachedOf,
  SEARCHED_DAYS,
  SIMILAR_DAYS,
  siteMeters,
  usePromise,
  weekTo,
} from "@/data/fields/ask-graph";
import { whenQuiet, type TodayItem } from "@/data/fields/today";
import { cn } from "@/lib/cn";
import { formatMs, int, pluralise } from "@/lib/format";
import { tokenNumber } from "@/lib/tokens";
import type { QueryId, QueryParams } from "@/relate/catalogue";
import { featuresOf, RELATE_FEATURES } from "@/relate/features";
import type { RunResult } from "@/relate/types";

/** A run with the parameters it ran with, so its popover prints them. */
interface Ran {
  run: RunResult;
  params: Record<string, unknown>;
}

interface Helped {
  path: Ran;
  measured: Ran;
  affected: Ran;
  /** The vector search for days shaped like the finding's last day on its meter; null when no meter sees it. */
  similar: Ran | null;
  /** Days of the same meter the search found, the day searched from left out. */
  days: number;
}

/**
 * The queries behind one card, run again on the visitor's copy under PROFILE: its path from the plant to the rooms, what
 * was measured for it, what its finding reaches, and the days shaped like its last day. Each run keeps its rows, digest
 * and time; PROFILE adds Relate's own count of db hits and relationships walked. They only add to the screen, so each
 * waits for a quiet moment: a person's Approve never queues behind them.
 */
async function profileCard(site: string, item: TodayItem): Promise<Helped> {
  await whenQuiet();
  const copy = await openYourCopy(site);
  const card = item.card.id;
  const ran = async <Id extends QueryId>(id: Id, params: QueryParams<Id>): Promise<Ran> => {
    await whenQuiet();
    return { run: await copy.profile(id, params), params };
  };
  const path = await ran("web_today_path", { card });
  const measured = await ran("web_today_outcome", { card });
  await whenQuiet();
  const window = weekTo((await copyLastDay(site)) ?? new Date().toISOString().slice(0, 10));
  const affected = await ran("agent_affected", {
    id: item.card.finding.id,
    ...window,
    limit: AFFECTED_LIMIT,
  });
  await whenQuiet();
  const [meters, kept] = await Promise.all([siteMeters(site), keptDays(site)]);
  const meter = meterFor(reachedOf(affected.run), meters);
  const day = meter ? dayFor(meter, item.card.finding.last_seen?.slice(0, 10) ?? null, kept) : null;
  if (!meter || !day) return { path, measured, affected, similar: null, days: 0 };
  const from = `${meter.id}:${day}`;
  const similar = await ran("agent_similar_days", {
    day: from,
    k: SEARCHED_DAYS,
  });
  const days = similar.run.rows.filter((r) => typeof r.day === "string" && r.day.startsWith(`${meter.id}:`) && r.day !== from).length;
  return {
    path,
    measured,
    affected,
    similar,
    days: Math.min(days, SIMILAR_DAYS - 1),
  };
}

const LINK = "rounded-(--radius-sm) tabular text-text-2 underline decoration-border-strong decoration-dotted underline-offset-2 hover:text-text";

/** A figure that opens the query behind it. */
const Figure = forwardRef<HTMLButtonElement, ComponentProps<"button">>(function Figure({ className, ...props }, ref) {
  return <button ref={ref} type="button" className={cn(LINK, className)} {...props} />;
});

/** Every run behind the line, one row each, with the line's totals beneath. */
function Runs({ runs }: { runs: readonly Ran[] }) {
  return (
    <Popover.Root>
      <Popover.Trigger asChild>
        <Figure data-graph-queries={runs.length}>{pluralise(runs.length, "query", "queries")}</Figure>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          aria-label="The queries behind this card"
          align="start"
          sideOffset={tokenNumber("space-unit") * 2}
          collisionPadding={16}
          className="z-(--z-popover) flex w-(--popover-w) max-w-[calc(100vw-2rem)] flex-col overflow-hidden rounded-(--radius-md) border border-border bg-raised shadow-e2"
        >
          <h3 className="border-b border-border-subtle p-4 pb-3 type-heading-16 text-text">Run on your copy, under PROFILE</h3>
          <table className="w-full border-collapse type-copy-12">
            <thead>
              <tr>
                {["Query", "Rows", "db hits", "Time"].map((c, i) => (
                  <th key={c} scope="col" className={cn("h-8 border-b border-border-subtle px-3 type-label-12 text-text-2", i ? "text-right" : "text-left")}>
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {runs.map(({ run }) => (
                <tr key={run.id} data-run={run.id}>
                  <td className="h-8 border-b border-border-subtle px-3 py-1.5 type-mono-12 text-text-2">
                    {run.id}
                    {featuresOf([run.id]).length ? (
                      <span className="block type-copy-12 text-text-3" data-run-features="">
                        {featuresOf([run.id])
                          .map((f) => RELATE_FEATURES[f])
                          .join(", ")}
                      </span>
                    ) : null}
                  </td>
                  <td className="h-8 border-b border-border-subtle px-3 text-right type-mono-12 tabular text-text">{int(run.rows.length)}</td>
                  <td className="h-8 border-b border-border-subtle px-3 text-right type-mono-12 tabular text-text" data-db-hits={run.profile?.dbHits ?? 0}>
                    {int(run.profile?.dbHits ?? 0)}
                  </td>
                  <td className="h-8 border-b border-border-subtle px-3 text-right type-mono-12 tabular text-text">{formatMs(run.ms)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="px-4 py-2.5 type-copy-12 text-text-2" data-graph-totals="">
            In all{" "}
            {pluralise(
              runs.reduce((s, r) => s + (r.run.profile?.dbHits ?? 0), 0),
              "db hit",
            )}{" "}
            · {formatMs(runs.reduce((s, r) => s + r.run.ms, 0))}. Relate counts no db hits for a shortest-path walk or an index search.
          </p>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

/**
 * "How the graph helped": one quiet line beside a card's path, every figure read from the runs behind it on the
 * visitor's copy, each opening the query it comes from, and under it the Relate features those queries used. Until the
 * runs are back it shows `fallback`.
 */
export function GraphHelped({ site, item, fallback = null }: { site: string; item: TodayItem; fallback?: ReactNode }) {
  const read = usePromise(`${site}|${item.card.id}|${item.card.state}`, () => profileCard(site, item));
  if (read.phase !== "ready") return fallback;
  const { path, measured, affected, similar, days } = read.value;
  // The measured read has no figure on the line; it is one of the runs the totals count.
  const runs = [path, measured, affected, ...(similar ? [similar] : [])];
  const walks = path.run.profile?.walks ?? 0;
  const first = affected.run.rows[0]?.reached;
  const reached = typeof first === "number" ? first : affected.run.rows.length;
  const features = featuresOf(runs.map((r) => r.run.id));
  return (
    <div className="flex flex-col items-end gap-1 max-tablet:items-start">
      <p aria-label="How the graph helped" data-graph-helped="" className="flex flex-wrap items-center gap-x-1.5 gap-y-1 type-copy-12 text-text-2">
        <RunPopover run={path.run} params={path.params} label="The path" trigger={<Figure data-graph-walks={walks}>{pluralise(walks, "link")} walked</Figure>} />
        <span aria-hidden>·</span>
        <RunPopover
          run={affected.run}
          params={affected.params}
          label="What it reaches"
          trigger={<Figure data-graph-reached={reached}>{int(reached)} reached</Figure>}
        />
        {similar ? (
          <>
            <span aria-hidden>·</span>
            <RunPopover
              run={similar.run}
              params={similar.params}
              label="Days like this"
              trigger={<Figure data-graph-days={days}>{pluralise(days, "similar day")}</Figure>}
            />
          </>
        ) : null}
        <span aria-hidden>·</span>
        <Runs runs={runs} />
      </p>
      {/* What Relate did for these runs, read from the queries' own text (`relate/features.ts`). */}
      {features.length ? (
        <ul aria-label="Relate features these queries used" className="flex flex-wrap items-center gap-1" data-graph-features="">
          {features.map((f) => (
            <li key={f} data-feature={f} className="inline-flex h-5 items-center rounded-(--radius-full) border border-border px-2 type-label-12 whitespace-nowrap text-text-2">
              {RELATE_FEATURES[f]}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
