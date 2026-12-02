import { ArrowRight, CircleAlert } from "lucide-react";
import { Link } from "react-router";

import { RowsTable, RunFacts } from "@/components/query-chip";
import { Skeleton } from "@/components/ui/states";
import { Disclosure } from "@/components/ui/popover";
import { Tooltip } from "@/components/ui/tooltip";
import { kindWords, type AffectedRead, type People, type Ring } from "@/data/fields/ask-graph";
import type { Read } from "@/data/fields/today";
import { dayYear, isoDay } from "@/lib/format";

const plural = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString("en-GB")} ${n === 1 ? one : many}`;

/** "12 classes · 3 events · 41 stays": who uses the rooms, counted once each. */
function peopleWords(p: People): string | null {
  const parts = [p.classes ? plural(p.classes, "class", "classes") : null, p.bookings ? plural(p.bookings, "event") : null, p.stays ? plural(p.stays, "stay") : null];
  const said = parts.filter(Boolean);
  return said.length ? said.join(" · ") : null;
}

/** Plant and units the store names by id only: their id is their name plate. */
const EQUIPMENT = new Set(["CoolingPlant", "ThermalStorage", "ETS", "Collection", "AHU", "MAU", "FCU"]);

function RingRow({ ring }: { ring: Ring }) {
  const withName = ring.names.flatMap((n) => (n.name ? [{ id: n.id, name: n.name }] : []));
  const named = withName.length || ring.count > 2 ? withName : ring.names.flatMap((n) => (EQUIPMENT.has(n.label) ? [{ id: n.id, name: n.id }] : []));
  const people = peopleWords(ring.people);
  return (
    <li className="grid grid-cols-[1.25rem_1fr] items-baseline gap-x-2 py-1" data-ring={`${ring.direction}-${String(ring.depth)}`}>
      <span aria-label={plural(ring.depth, "step") + " away"} className="type-copy-12 text-text-2 tabular">
        {ring.depth}
      </span>
      <span className="flex min-w-0 flex-col">
        <span className="type-copy-13 text-text">
          {ring.kinds.map((k) => kindWords(k.label, k.count)).join(" · ")}
          {people ? <span className="text-text-2"> · {people}</span> : null}
        </span>
        {named.length ? (
          <span className="truncate type-copy-12 text-text-2">
            {named.map((n, i) => (
              <span key={n.id}>
                {i ? " · " : ""}
                <Tooltip label={n.id}>
                  <span tabIndex={0}>{n.name}</span>
                </Tooltip>
              </span>
            ))}
          </span>
        ) : null}
      </span>
    </li>
  );
}

function Side({ title, rings }: { title: string; rings: readonly Ring[] }) {
  if (!rings.length) return null;
  return (
    <div className="flex flex-col">
      <h5 className="type-label-12 text-text-2">{title}</h5>
      <ol className="flex flex-col">
        {rings.map((r) => (
          <RingRow key={r.depth} ring={r} />
        ))}
      </ol>
    </div>
  );
}

/**
 * "What's affected": the graph around one node by side and distance (`agent_affected`), counts first and the few names
 * worth reading; the full graph is one click away in Connections.
 */
export function WhatsAffected({ read, connections }: { read: Read<AffectedRead>; connections: string | null }) {
  return (
    <section aria-labelledby="ask-affected" className="flex flex-col gap-2" data-section="affected">
      <h4 id="ask-affected" className="type-label-13 text-text">
        What&rsquo;s affected
      </h4>
      {read.phase === "loading" ? (
        <div className="flex flex-col gap-2" role="status" aria-label="Reading the graph around it">
          <Skeleton className="w-2/3" />
          <Skeleton className="w-1/2" />
        </div>
      ) : read.phase === "error" ? (
        <p role="alert" className="flex items-start gap-2 type-copy-13 text-text">
          <CircleAlert aria-hidden className="mt-0.5 size-(--icon) shrink-0 text-text-2" />
          {read.error.message}
        </p>
      ) : !read.value.affected.upstream.length && !read.value.affected.downstream.length ? (
        <p className="type-copy-13 text-text-2">Nothing in the cooling graph serves it or is fed by it.</p>
      ) : (
        <>
          <Side title="Serves it" rings={read.value.affected.upstream} />
          <Side title="Feeds" rings={read.value.affected.downstream} />
          <p className="type-copy-12 text-text-2">
            Who uses the rooms: the week to {dayYear(isoDay(read.value.window.until))}.
            {read.value.affected.reached > read.value.affected.shown ? ` The nearest ${String(read.value.affected.shown)} of ${String(read.value.affected.reached)} shown.` : ""}
          </p>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <Disclosure summary={`Rows · ${String(read.value.run.rows.length)}`} buttonClassName="type-copy-12">
              <div className="mt-1 flex flex-col gap-1">
                {/* `data-agent-text`: the copy's rows, quoted as read. */}
                <div data-agent-text="" role="region" aria-label="Rows from your copy" tabIndex={0} className="max-h-64 overflow-auto rounded-(--radius-sm) border border-border-subtle">
                  <RowsTable columns={read.value.run.columns} rows={read.value.run.rows} />
                </div>
                <p className="flex flex-wrap items-center gap-x-2 type-copy-12 text-text-2">
                  <RunFacts run={read.value.run} />
                </p>
              </div>
            </Disclosure>
            {connections ? (
              <Link to={connections} className="ml-auto inline-flex min-h-7 items-center gap-1 rounded-(--radius-sm) px-1 type-label-13 text-accent hover:bg-hover">
                Open in Connections
                <ArrowRight aria-hidden className="size-(--icon-sm)" />
              </Link>
            ) : null}
          </div>
        </>
      )}
    </section>
  );
}
