import { Cable, Crosshair, Plus } from "lucide-react";
import { useMemo, useState } from "react";

import { ConnectionPaths } from "@/components/connection-paths";
import { RunPopover } from "@/components/query-chip";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/states";
import { ZoomPan } from "@/components/zoom-pan";
import { copyLastDay, kindLabel, kindWords, reachedOf, runOnCopy, usePromise, weekTo, type Reached } from "@/data/fields/ask-graph";
import { cn } from "@/lib/cn";
import { int } from "@/lib/format";

/** The most rows `agent_affected` returns; a walk that reaches more says how many it shows. */
export const WALK_LIMIT = 500;
/** Nodes a column shows at first, and how many more each press shows. */
const FIRST = 12;
const STEP = 24;

const COL_W = 200;
const GAP_X = 72;
const NODE_H = 40;
const GAP_Y = 8;
const HEAD = 32;
const PAD = 16;

/** Equipment before the spaces it serves, the plant first: the order of a column. */
const ORDER: Readonly<Record<string, number>> = { CoolingPlant: 0, ThermalStorage: 1, ETS: 2, Collection: 3, AHU: 4, MAU: 4, FCU: 5, VAV: 5, Building: 6, Zone: 7, Room: 8, GuestRoom: 8 };
const rank = (label: string) => ORDER[label] ?? 9;

/** A column: one distance from the start, upstream (negative) or downstream. */
interface Column {
  at: number;
  nodes: Reached[];
}

function columnsOf(rows: readonly Reached[]): Column[] {
  const by = new Map<number, Reached[]>();
  for (const r of rows) {
    const at = r.direction === "upstream" ? -r.depth : r.direction === "downstream" ? r.depth : 0;
    by.set(at, [...(by.get(at) ?? []), r]);
  }
  return [...by.entries()]
    .sort(([a], [b]) => a - b)
    .map(([at, nodes]) => ({ at, nodes: [...nodes].sort((a, b) => rank(a.label) - rank(b.label) || (a.name ?? a.id).localeCompare(b.name ?? b.id, "en", { numeric: true })) }));
}

/** The kinds a column holds, in its order: "Fan coils", "Air units, fan coils +1". */
function columnTitle(col: Column): string {
  const kinds = [...new Set(col.nodes.map((n) => n.label))];
  const words = kinds.slice(0, 2).map((k) => (col.nodes.length === 1 ? kindWords(k, 1) : kindWords(k, 2)).replace(/^\d+ /, ""));
  const title = `${words.join(", ")}${kinds.length > 2 ? ` +${String(kinds.length - 2)}` : ""}`;
  return title.charAt(0).toUpperCase() + title.slice(1);
}

interface Walk {
  rows: Reached[];
  reached: number;
  params: { id: string; since: string; until: string; limit: number };
  run: Awaited<ReturnType<typeof runOnCopy>>;
}

async function walkFrom(site: string, id: string): Promise<Walk> {
  const window = weekTo((await copyLastDay(site)) ?? new Date().toISOString().slice(0, 10));
  const params = { id, ...window, limit: WALK_LIMIT };
  const run = await runOnCopy(site, "agent_affected", params);
  const rows = reachedOf(run);
  const first = run.rows[0]?.reached;
  return { rows, reached: typeof first === "number" ? first : rows.length, params, run };
}

/**
 * Connections on a site's own graph: the cooling graph walked from one node in both directions (`agent_affected` on the
 * visitor's copy), what serves it to the left and what it feeds to the right, one column per hop. A column shows its
 * first nodes and the rest in steps, with a count, so nothing is hidden. A node opens its own walk, or asks how it is
 * connected to another node (`agent_connection`).
 */
export function GraphWalk({
  site,
  start,
  onStart,
  nameOf,
}: {
  site: string;
  start: string;
  onStart: (id: string) => void;
  /** The screen's own name for a node the store leaves unnamed; null when it has none. */
  nameOf?: (id: string) => string | null;
}) {
  const read = usePromise(`${site}|${start}`, () => walkFrom(site, start));
  const [shown, setShown] = useState<{ start: string; counts: Record<number, number> }>({ start, counts: {} });
  const [picked, setPicked] = useState<{ start: string; id: string | null; to: string | null; connecting: boolean }>({ start, id: null, to: null, connecting: false });
  const counts = useMemo(() => (shown.start === start ? shown.counts : {}), [shown, start]);
  const pick = picked.start === start ? picked : { start, id: null, to: null, connecting: false };
  const walk = read.phase === "ready" ? read.value : null;
  const columns = useMemo(() => (walk ? columnsOf(walk.rows) : []), [walk]);
  const byId = useMemo(() => new Map((walk?.rows ?? []).map((r) => [r.id, r])), [walk]);
  const name = (id: string) => byId.get(id)?.name ?? nameOf?.(id) ?? id;

  // Where each drawn node sits; a column grows downward only, so expanding never moves what is drawn.
  const layout = useMemo(() => {
    const at = new Map<string, { x: number; y: number }>();
    const cols = columns.map((c, i) => {
      const n = Math.min(c.nodes.length, counts[c.at] ?? FIRST);
      const x = PAD + i * (COL_W + GAP_X);
      c.nodes.slice(0, n).forEach((node, j) => at.set(node.id, { x, y: HEAD + PAD + j * (NODE_H + GAP_Y) }));
      return { ...c, x, visible: c.nodes.slice(0, n) };
    });
    const tallest = Math.max(0, ...cols.map((c) => c.visible.length + 1));
    return { at, cols, width: PAD * 2 + cols.length * COL_W + Math.max(0, cols.length - 1) * GAP_X, height: HEAD + PAD * 2 + tallest * (NODE_H + GAP_Y) };
  }, [columns, counts]);

  // What is lit: the picked node's walk back to the start.
  const lit = useMemo(() => {
    const ids = new Set<string>();
    for (let id = pick.id; id; id = byId.get(id)?.via ?? null) {
      if (ids.has(id)) break;
      ids.add(id);
    }
    return ids;
  }, [pick.id, byId]);

  if (read.phase === "error") return <p className="p-6 type-copy-13 text-text-2">{read.error.message}</p>;
  if (!walk)
    return (
      <div role="status" aria-busy="true" aria-label="Walking the graph" className="flex flex-col gap-3 p-6">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-64 w-full" />
      </div>
    );

  const selected = pick.id ? byId.get(pick.id) : undefined;
  const choose = (id: string) => {
    if (pick.connecting && pick.id && id !== pick.id) setPicked({ start, id: pick.id, to: id, connecting: false });
    else setPicked({ start, id, to: null, connecting: false });
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col" data-walk={start}>
      <div className="flex min-h-(--view-toolbar-h) shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-b border-border-subtle bg-bg px-4 py-1">
        <RunPopover
          run={walk.run}
          params={walk.params}
          label="The walk"
          trigger={
            <button
              type="button"
              data-reached={walk.reached}
              data-rows={walk.rows.length}
              className="rounded-(--radius-sm) type-copy-12 tabular text-text-2 underline decoration-border-strong decoration-dotted underline-offset-2 hover:text-text"
            >
              From {name(start)} · {walk.rows.length < walk.reached ? `${int(walk.rows.length)} of ${int(walk.reached)} drawn, nearest first` : `${int(walk.reached)} reached`}
            </button>
          }
        />
        {selected ? (
          <span className="ml-auto flex min-w-0 items-center gap-2" data-picked={selected.id}>
            <span className="min-w-0 truncate type-label-13 text-text" title={selected.id}>
              {selected.name ?? selected.id}
            </span>
            {selected.id !== start ? (
              <Button
                variant="ghost"
                size="sm"
                icon={<Crosshair aria-hidden className="size-(--icon-sm)" />}
                onClick={() => {
                  onStart(selected.id);
                }}
              >
                Walk from here
              </Button>
            ) : null}
            <Button
              variant={pick.connecting ? "secondary" : "ghost"}
              size="sm"
              aria-pressed={pick.connecting}
              icon={<Cable aria-hidden className="size-(--icon-sm)" />}
              onClick={() => {
                setPicked({ ...pick, to: null, connecting: !pick.connecting });
              }}
            >
              {pick.connecting ? "Pick a second node" : "Connect to…"}
            </Button>
          </span>
        ) : null}
      </div>
      {pick.id && pick.to ? (
        <ConnectionPaths
          site={site}
          nameOf={nameOf}
          from={pick.id}
          to={pick.to}
          onClose={() => {
            setPicked({ ...pick, to: null });
          }}
        />
      ) : null}
      <ZoomPan
        width={layout.width}
        height={layout.height}
        label="The graph"
        anchor={(layout.cols.find((c) => c.at === 0)?.x ?? 0) + COL_W / 2}
        header={{
          height: HEAD,
          node: layout.cols.map((c) => (
            <span key={c.at} className="absolute top-2 truncate type-label-12 text-text-3" style={{ left: c.x, width: COL_W }} data-column-title={c.at}>
              {columnTitle(c)} <span className="tabular">{c.visible.length < c.nodes.length ? `${int(c.visible.length)} of ${int(c.nodes.length)}` : int(c.nodes.length)}</span>
            </span>
          )),
        }}
      >
        <svg aria-hidden className="absolute inset-0 overflow-visible" width={layout.width} height={layout.height}>
          {layout.cols.flatMap((c) =>
            c.visible.map((n) => {
              const from = n.via ? layout.at.get(n.via) : undefined;
              const to = layout.at.get(n.id);
              if (!from || !to) return null;
              // Upstream nodes sit left of what they serve: the edge runs from the node to the one it was reached from.
              const [a, b] = c.at < 0 ? [to, from] : [from, to];
              const x1 = a.x + COL_W;
              const y1 = a.y + NODE_H / 2;
              const x2 = b.x;
              const y2 = b.y + NODE_H / 2;
              const xm = (x1 + x2) / 2;
              const on = lit.has(n.id) && (n.via ? lit.has(n.via) : false);
              return (
                <path
                  key={`${n.via ?? ""}>${n.id}`}
                  d={`M${String(x1)} ${String(y1)} C${String(xm)} ${String(y1)} ${String(xm)} ${String(y2)} ${String(x2)} ${String(y2)}`}
                  fill="none"
                  strokeWidth={on ? 2 : 1}
                  className={on ? "stroke-accent" : "stroke-border-strong"}
                />
              );
            }),
          )}
        </svg>
        {layout.cols.map((c) => {
          const total = c.nodes.length;
          const left = total - c.visible.length;
          return (
            <ul key={c.at} aria-label={`${columnTitle(c)}, ${c.visible.length < total ? `${int(c.visible.length)} of ${int(total)}` : int(total)}`} data-column={c.at} className="contents">
              {c.visible.map((n) => {
                const p = layout.at.get(n.id);
                if (!p) return null;
                const isPicked = n.id === pick.id;
                return (
                  <li key={n.id} className="contents">
                    <button
                      type="button"
                      data-node={n.id}
                      aria-pressed={isPicked}
                      title={`${kindLabel("equipment", n.label)} · ${n.id}`}
                      onClick={() => {
                        choose(n.id);
                      }}
                      className={cn(
                        "absolute flex flex-col justify-center rounded-(--radius-sm) border bg-surface px-2 text-left hover:border-border-strong",
                        isPicked ? "border-accent outline-2 outline-offset-2 outline-accent" : lit.has(n.id) ? "border-accent" : "border-border",
                        n.id === start && "bg-overlay",
                      )}
                      style={{ left: p.x, top: p.y, width: COL_W, height: NODE_H }}
                    >
                      <span className="truncate type-label-13 text-text">{name(n.id)}</span>
                      <span className="truncate type-copy-12 text-text-2">{name(n.id) !== n.id ? `${kindLabel("equipment", n.label)} · ${n.id}` : kindLabel("equipment", n.label)}</span>
                    </button>
                  </li>
                );
              })}
              {left > 0 ? (
                <li className="contents">
                  <button
                    type="button"
                    data-more={c.at}
                    onClick={() => {
                      setShown({ start, counts: { ...counts, [c.at]: c.visible.length + STEP } });
                    }}
                    className="absolute flex items-center gap-1 rounded-(--radius-sm) border border-border-strong bg-overlay px-2 type-label-12 text-text-2 hover:bg-hover hover:text-text"
                    style={{ left: c.x, top: HEAD + PAD + c.visible.length * (NODE_H + GAP_Y), width: COL_W, height: NODE_H - 8 }}
                  >
                    <Plus aria-hidden className="size-(--icon-sm) shrink-0" />
                    {int(Math.min(STEP, left))} more <span className="ml-auto tabular">{int(left)} left</span>
                  </button>
                </li>
              ) : null}
            </ul>
          );
        })}
      </ZoomPan>
    </div>
  );
}
