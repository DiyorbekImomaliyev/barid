import { ArrowRight, Check, ChevronRight, Copy, Crosshair, Gauge, MousePointerClick } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link } from "react-router";

import { QueryInfo } from "@/components/query-info";
import { FaultStatus, SeverityBadge } from "@/components/severity";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/states";
import { Tip } from "@/components/ui/tooltip";
import { useCypher, type CypherState } from "@/data/hooks";
import { Q, type AppQuery } from "@/data/queries";
import { cn } from "@/lib/cn";
import { formatNumber, pluralise } from "@/lib/format";
import { faultHref } from "@/lib/links";
import { entities, map, num, str, strings } from "@/lib/rows";
import { formatValue } from "@/lib/values";
import type { WireValue } from "@/relate/types";

interface InspectorProps {
  id: string | null;
  fault: string | null;
  onFocus: (id: string) => void;
  onBlast: (fault: string | null) => void;
}

const HIDDEN = new Set(["id", "name"]);

function brickClass(value: WireValue | undefined) {
  const text = str(value);
  return text ? text.slice(text.lastIndexOf("#") + 1).replaceAll("_", " ") : null;
}

/** Everything the store knows about one entity: properties, faults, supply chain, points. */
export function Inspector({ id, fault, onFocus, onBlast }: InspectorProps) {
  if (!id) {
    return (
      <EmptyState icon={<MousePointerClick />} title="Select something on the graph">
        Its properties, open faults, upstream supply chain and telemetry points appear here. Use Find to pick by name with the
        keyboard.
      </EmptyState>
    );
  }
  return <Details key={id} id={id} fault={fault} onFocus={onFocus} onBlast={onBlast} />;
}

function Details({ id, fault, onFocus, onBlast }: InspectorProps & { id: string }) {
  const params = { id };
  const node = useCypher(Q.node.statement, params);
  const faults = useCypher(Q.nodeFaults.statement, params);
  const context = useCypher(Q.nodeContext.statement, params);
  const points = useCypher(Q.nodePoints.statement, params);
  const [copied, setCopied] = useState(false);

  const row = node.result?.rows[0];
  const props = map(row?.props) ?? {};
  const labels = strings(row?.labels);
  const name = str(props.name) ?? id;
  const brick = brickClass(props.brick_class);
  const entries = Object.entries(props)
    .filter(([key]) => !HIDDEN.has(key) && key !== "brick_class")
    .sort(([a], [b]) => a.localeCompare(b));

  if (node.error) return <ErrorState title="This entity did not load" error={node.error} />;
  if (!node.loading && !row) {
    return <EmptyState title="Nothing with this id">No entity in this store has the id {id}.</EmptyState>;
  }
  const ctx = context.result?.rows[0];
  const upstream = entities(ctx?.upstream);
  const zones = num(ctx?.zones) ?? 0;
  const rooms = num(ctx?.rooms) ?? 0;
  const meters = strings(ctx?.meters);

  return (
    <div className="flex flex-col">
      <div className="border-b border-border px-4 pt-4 pb-3">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-1.5">
              {labels.map((label) => (
                <Badge key={label} tone="accent">
                  {label}
                </Badge>
              ))}
              {brick ? <span className="text-xs text-fg-3">Brick: {brick}</span> : null}
            </div>
            {node.loading ? (
              <Skeleton className="mt-2 h-5 w-40" />
            ) : (
              <h2 className="mt-1.5 text-base font-semibold text-fg">{name}</h2>
            )}
            <div className="mt-0.5 flex items-center gap-1">
              <span className="truncate font-mono text-xs text-fg-3">{id}</span>
              <Tip content={copied ? "Copied" : "Copy id"}>
                <button
                  type="button"
                  aria-label="Copy id"
                  className="inline-flex size-5 cursor-pointer items-center justify-center rounded-sm text-fg-3 hover:bg-surface-2 hover:text-fg"
                  onClick={() =>
                    void navigator.clipboard.writeText(id).then(() => {
                      setCopied(true);
                      setTimeout(() => setCopied(false), 1500);
                    })
                  }
                >
                  {copied ? <Check className="size-3 text-good-text" /> : <Copy className="size-3" />}
                </button>
              </Tip>
            </div>
          </div>
          <QueryInfo query={Q.node} params={params} state={node} />
        </div>
      </div>

      <Section title="Open and past faults" query={Q.nodeFaults} params={params} state={faults}>
        {faults.result?.rows.length ? (
          <ul className="flex flex-col gap-2">
            {faults.result.rows.map((f) => {
              const fid = str(f.id) ?? "";
              const active = fault === fid;
              return (
                <li key={fid} className={cn("rounded-md border border-border p-2.5", active && "border-critical/60 bg-critical-soft/40")}>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <SeverityBadge score={num(f.severity)} />
                    <FaultStatus status={str(f.status)} />
                    <span className="text-xs text-fg-3">{str(f.role) === "ON" ? "on this equipment" : "symptoms here"}</span>
                  </div>
                  <p className="mt-1.5 text-sm text-fg">{str(f.rule) ?? str(f.code)}</p>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    <Button size="sm" variant={active ? "primary" : "secondary"} onClick={() => onBlast(active ? null : fid)}>
                      <Crosshair />
                      {active ? "Hide blast radius" : "Blast radius"}
                    </Button>
                    <Button size="sm" variant="ghost" asChild>
                      <Link to={faultHref(fid)}>
                        Details <ArrowRight />
                      </Link>
                    </Button>
                  </div>
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="text-sm text-fg-3">No faults on or around this entity.</p>
        )}
      </Section>

      <Section title="Supply chain" query={Q.nodeContext} params={params} state={context}>
        {upstream.length > 1 ? (
          <ol className="flex flex-wrap items-center gap-1 text-xs" aria-label="Upstream supply chain">
            {upstream.map((u, i) => (
              <li key={u.id} className="flex items-center gap-1">
                {i ? <ChevronRight className="size-3 text-fg-3" aria-hidden /> : null}
                {u.id === id ? (
                  <span className="rounded-sm bg-accent-soft px-1.5 py-0.5 font-medium text-accent-text">{u.name}</span>
                ) : (
                  <button
                    type="button"
                    onClick={() => onFocus(u.id)}
                    className="cursor-pointer rounded-sm bg-surface-2 px-1.5 py-0.5 text-fg-2 hover:bg-surface-3 hover:text-fg"
                  >
                    {u.name}
                  </button>
                )}
              </li>
            ))}
          </ol>
        ) : (
          <p className="text-sm text-fg-3">Nothing upstream: this is where the supply starts, or it is not on the supply path.</p>
        )}
        {zones || rooms ? (
          <p className="mt-2 text-sm text-fg-2">
            Reaches {pluralise(zones, "zone")} and {pluralise(rooms, "room")} downstream.
          </p>
        ) : null}
        {meters.length ? (
          <p className="mt-1 flex items-center gap-1.5 text-sm text-fg-2">
            <Gauge className="size-3.5 text-fg-3" aria-hidden />
            Metered by <span className="font-mono text-xs">{meters.join(", ")}</span>
          </p>
        ) : null}
      </Section>

      <Section title="Properties" query={Q.node} params={params} state={node}>
        {entries.length ? (
          <dl className="grid grid-cols-[minmax(0,auto)_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-sm">
            {entries.map(([key, value]) => (
              <div key={key} className="contents">
                <dt className="truncate font-mono text-xs leading-5 text-fg-3">{key}</dt>
                <dd className="tabular min-w-0 break-words text-fg">{formatValue(value)}</dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="text-sm text-fg-3">No other properties.</p>
        )}
      </Section>

      <Section title="Telemetry points" query={Q.nodePoints} params={params} state={points} last>
        {points.result?.rows.length ? (
          <ul className="flex flex-col divide-y divide-border text-sm">
            {points.result.rows.map((p) => (
              <li key={str(p.id) ?? ""} className="flex items-baseline justify-between gap-3 py-1.5">
                <span className="min-w-0">
                  <span className="block truncate text-fg">{str(p.name)}</span>
                  <span className="block truncate text-xs text-fg-3">{brickClass(p.brick_class)}</span>
                </span>
                <span className="tabular shrink-0 text-fg">
                  {num(p.value) == null ? "–" : formatNumber(num(p.value), 1)}
                  {str(p.unit) ? <span className="ml-1 text-xs text-fg-3">{str(p.unit)}</span> : null}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-fg-3">No telemetry points attached.</p>
        )}
      </Section>
    </div>
  );
}

interface SectionProps {
  title: string;
  query: AppQuery;
  params: Record<string, unknown>;
  state: CypherState;
  children: ReactNode;
  last?: boolean;
}

function Section({ title, query, params, state, children, last = false }: SectionProps) {
  return (
    <section className={cn("px-4 py-3", !last && "border-b border-border")}>
      <div className="mb-2 flex items-center justify-between gap-2">
        <h3 className="text-xs font-medium tracking-wide text-fg-3 uppercase">{title}</h3>
        <QueryInfo query={query} params={params} state={state} />
      </div>
      {state.error ? (
        <p className="font-mono text-xs text-critical-text">{state.error.message}</p>
      ) : state.loading ? (
        <div className="flex flex-col gap-1.5">
          <Skeleton className="h-4 w-3/4" />
          <Skeleton className="h-4 w-1/2" />
        </div>
      ) : (
        children
      )}
    </section>
  );
}
