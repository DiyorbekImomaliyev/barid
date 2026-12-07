import { ArrowLeft, ArrowRight, X } from "lucide-react";
import { useState } from "react";

import { RunPopover } from "@/components/query-chip";
import { kindLabel, runOnCopy, usePromise } from "@/data/fields/ask-graph";
import { cn } from "@/lib/cn";
import { pluralise } from "@/lib/format";
import type { RunResult } from "@/relate/types";

/** Paths with up to two lengths: the shortest, and with two groups the next. */
const GROUPS = 2;
const LIMIT = 24;

interface Path {
  group: number;
  hops: number;
  nodes: { id: string; label: string; name: string | null }[];
  rels: { type: string; direction: string }[];
}

const str = (v: unknown) => (typeof v === "string" ? v : null);

function pathsOf(run: RunResult): Path[] {
  return run.rows.map((r) => ({
    group: Number(r.group),
    hops: Number(r.hops),
    nodes: (Array.isArray(r.nodes) ? r.nodes : []).map((n) => {
      const v = n as Record<string, unknown>;
      return { id: str(v.id) ?? "", label: str(v.label) ?? "", name: str(v.name) };
    }),
    rels: (Array.isArray(r.relationships) ? r.relationships : []).map((x) => {
      const v = x as Record<string, unknown>;
      return { type: str(v.type) ?? "", direction: str(v.direction) ?? "->" };
    }),
  }));
}

/** Each relationship in a few words, read in the direction its arrow points. */
const REL_WORD: Readonly<Record<string, string>> = {
  LOCATED_AT: "on site",
  HAS_FLOOR: "has floor",
  HAS_ZONE: "has room group",
  HAS_ROOM: "has room",
  SUPPLIES_ETS: "supplies",
  SERVES_BUILDING: "serves",
  CHW_SUPPLIES: "chilled water",
  BUFFERS: "stores for",
  HAS_PART: "has part",
  FEEDS: "feeds",
  SERVES: "serves",
  POINT_OF: "point of",
  METERS: "meters",
  FOLLOWS_SCHEDULE: "follows",
  SCHEDULED_IN: "taught in",
  BOOKS: "books",
  IN_ROOM: "stays in",
  ON: "on",
  SYMPTOM_IN: "seen in",
  RAISED_FOR: "raised for",
  COVERS: "covers",
};

/** Kinds the panel's own words do not name. */
const KIND_WORD: Readonly<Record<string, string>> = {
  Site: "Site",
  Floor: "Floor",
  Fault: "Finding",
  DataGap: "Finding",
  InboxItem: "Card",
  Point: "Point",
  Meter: "Meter",
  OperatingSchedule: "Timetable",
  Course: "Class",
  Event: "Booking",
  RoomStay: "Stay",
};

/**
 * "How is X connected to Y": the shortest groups of paths between two nodes, as `agent_connection` finds them on the
 * site's copy (`SHORTEST 2 GROUPS`), through the building's own relationships, or with the findings and their cards
 * when asked. Each path is a chain of named nodes and the relationships between them; ids are in the tooltips.
 */
export function ConnectionPaths({
  site,
  from,
  to,
  onClose,
  nameOf,
}: {
  site: string;
  from: string;
  to: string;
  onClose: () => void;
  /** The screen's own name for a node the store leaves unnamed (a room group, a station); null when it has none. */
  nameOf?: ((id: string) => string | null) | undefined;
}) {
  const [findings, setFindings] = useState(false);
  const params = { from, to, through: findings ? "findings" : "building", groups: GROUPS, limit: LIMIT };
  const read = usePromise(`${site}|${from}|${to}|${params.through}`, () => runOnCopy(site, "agent_connection", params));
  const paths = read.phase === "ready" ? pathsOf(read.value) : [];
  const shortest = paths[0]?.hops ?? 0;
  const name = (n: { id: string; label: string; name: string | null }) => nameOf?.(n.id) ?? n.name ?? KIND_WORD[n.label] ?? kindLabel("equipment", n.label);
  const end = (id: string) => {
    const n = paths[0]?.nodes.find((x) => x.id === id);
    return n ? name(n) : (nameOf?.(id) ?? "this node");
  };
  return (
    <section aria-label="How they are connected" data-connection={`${from}>${to}`} className="flex max-h-72 flex-col border-b border-border-subtle bg-surface">
      <header className="flex flex-wrap items-center gap-x-2 gap-y-1 px-4 py-2">
        <h2 className="min-w-0 truncate type-label-13 text-text">
          {end(from)} <span className="text-text-3">to</span> {end(to)}
        </h2>
        {read.phase === "ready" ? (
          <RunPopover
            run={read.value}
            params={params}
            label="How they are connected"
            trigger={
              <button
                type="button"
                data-paths={paths.length}
                data-hops={shortest}
                className="shrink-0 rounded-(--radius-sm) type-copy-12 tabular text-text-2 underline decoration-border-strong decoration-dotted underline-offset-2 hover:text-text"
              >
                {paths.length ? `${pluralise(paths.length, "path")} · shortest ${pluralise(shortest, "hop")}` : "Not connected within 8 hops"}
              </button>
            }
          />
        ) : read.phase === "error" ? (
          <span className="type-copy-12 text-text-2">{read.error.message}</span>
        ) : (
          <span className="type-copy-12 text-text-3">Finding paths…</span>
        )}
        <label className="ml-auto flex shrink-0 items-center gap-1.5 type-copy-12 text-text-2">
          <input
            type="checkbox"
            checked={findings}
            onChange={(e) => {
              setFindings(e.target.checked);
            }}
            className="accent-accent"
          />
          Through findings
        </label>
        <button type="button" aria-label="Close the paths" onClick={onClose} className="inline-flex size-(--control-sm) items-center justify-center rounded-(--radius-md) text-text-2 hover:bg-hover hover:text-text">
          <X aria-hidden className="size-(--icon-sm)" />
        </button>
      </header>
      <ol className="flex flex-col gap-1 overflow-y-auto px-4 pb-3">
        {paths.map((p, i) => (
          <li key={i} data-path-hops={p.hops} className={cn("flex flex-wrap items-center gap-x-1 gap-y-0.5 type-copy-12", p.group > 1 && "opacity-70")}>
            {p.nodes.map((n, j) => (
              <span key={`${n.id}-${String(j)}`} className="flex items-center gap-1">
                {j > 0 ? (
                  <span className="flex items-center gap-0.5 text-text-3" title={p.rels[j - 1]?.type} data-rel={p.rels[j - 1]?.type}>
                    {p.rels[j - 1]?.direction === "<-" ? <ArrowLeft aria-hidden className="size-3" /> : null}
                    {REL_WORD[p.rels[j - 1]?.type ?? ""] ?? (p.rels[j - 1]?.type ?? "").toLowerCase().replace(/_/g, " ")}
                    {p.rels[j - 1]?.direction === "<-" ? null : <ArrowRight aria-hidden className="size-3" />}
                  </span>
                ) : null}
                <span title={`${KIND_WORD[n.label] ?? kindLabel("equipment", n.label)} · ${n.id}`} data-node-id={n.id} className="rounded-(--radius-sm) border border-border bg-bg px-1.5 text-text">
                  {name(n)}
                </span>
              </span>
            ))}
          </li>
        ))}
      </ol>
    </section>
  );
}
