import {
  ArrowDown,
  ArrowRight,
  ArrowUpRight,
  BadgeCheck,
  ChevronRight,
  CircleCheck,
  Crosshair,
  FileSearch,
  Gavel,
  Scale,
  Search,
  Wrench,
} from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router";

import { EntityLink } from "@/components/entity";
import { QueryInfo } from "@/components/query-info";
import { SampleHint } from "@/components/sample-hint";
import { FaultStatus, SeverityBadge, SeverityDot } from "@/components/severity";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Segmented } from "@/components/ui/segmented";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/states";
import { VerdictBadge } from "@/components/verdict";
import { ViewHeader } from "@/components/view-header";
import { useCypher } from "@/data/hooks";
import { EXPLORER_QUERIES, Q } from "@/data/queries";
import { cn } from "@/lib/cn";
import { formatDateTime, formatDay, formatNumber, pluralise } from "@/lib/format";
import { consoleHref, faultHref, topologyHref } from "@/lib/links";
import { energyUnit } from "@/lib/outcome";
import { entities, map, maps, num, str, strings, type WireMap } from "@/lib/rows";
import type { Row } from "@/relate/types";

type StatusFilter = "open" | "resolved" | "all";

export default function Faults() {
  const [search, setSearch] = useSearchParams();
  const filterParam = search.get("status");
  const filter: StatusFilter = filterParam === "resolved" || filterParam === "all" ? filterParam : "open";
  const faults = useCypher(Q.faults.statement, Q.faults.defaults);
  const rows = faults.result?.rows ?? [];
  const shown = rows.filter((r) => filter === "all" || r.status === filter);
  const selectedId = search.get("fault") ?? str(shown[0]?.id);
  const selected = rows.find((r) => str(r.id) === selectedId);
  const counts = {
    open: rows.filter((r) => r.status === "open").length,
    resolved: rows.filter((r) => r.status === "resolved").length,
    all: rows.length,
  };

  const set = (patch: Record<string, string | null>) =>
    setSearch(
      (previous) => {
        const next = new URLSearchParams(previous);
        for (const [key, value] of Object.entries(patch)) {
          if (value) next.set(key, value);
          else next.delete(key);
        }
        return next;
      },
      { replace: true },
    );

  return (
    <>
      <ViewHeader
        title="Faults & judgments"
        description="What the rule engine detected, where it shows, and the audit trail from a model's judgment to its evidence, the intervention it recommended and the measured outcome."
      />
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
        <Card className="self-start">
          <CardHeader
            title="Detected faults"
            description="Most severe first."
            actions={
              <>
                <Segmented<StatusFilter>
                  label="Show faults"
                  size="sm"
                  value={filter}
                  onChange={(value) => set({ status: value === "open" ? null : value, fault: null })}
                  options={[
                    { value: "open", label: `Open ${String(counts.open)}` },
                    { value: "resolved", label: `Resolved ${String(counts.resolved)}` },
                    { value: "all", label: `All ${String(counts.all)}` },
                  ]}
                />
                <QueryInfo query={Q.faults} state={faults} />
              </>
            }
          />
          {faults.error ? (
            <ErrorState title="Faults did not load" error={faults.error} />
          ) : faults.loading ? (
            <div className="flex flex-col gap-2 px-4 pb-4">
              {[0, 1, 2, 3].map((i) => (
                <Skeleton key={i} className="h-16 rounded-md" />
              ))}
            </div>
          ) : shown.length ? (
            <FaultList key={filter} rows={shown} selectedId={selectedId} onSelect={(id) => set({ fault: id })} />
          ) : (
            counts.all ? (
              <EmptyState icon={<CircleCheck />} title={filter === "open" ? "No open faults" : "Nothing here"}>
                {filter === "open" ? "Every detected fault has been resolved." : "No faults match this filter."}
              </EmptyState>
            ) : (
              <EmptyState icon={<CircleCheck />} title="No faults in this store yet" action={<SampleHint what="detected faults" />}>
                Faults appear here once the rule engine has run over this store&apos;s telemetry and written what it found.
              </EmptyState>
            )
          )}
        </Card>

        <div className="flex min-w-0 flex-col gap-4">
          {selected ? <FaultDetail row={selected} /> : faults.loading ? <Skeleton className="h-96 rounded-lg" /> : null}
        </div>
      </div>
      <Ledger />
    </>
  );
}

const PAGE = 40;

/** A long campus history stays usable: one scroll region on desktop, revealed a page at a time. */
function FaultList({ rows, selectedId, onSelect }: { rows: Row[]; selectedId: string | null; onSelect: (id: string) => void }) {
  const at = rows.findIndex((r) => str(r.id) === selectedId);
  const [limit, setLimit] = useState(() => Math.max(PAGE, at + 1));
  const visible = rows.slice(0, limit);
  return (
    <>
      <ul className="scrollbar-thin border-t border-border lg:max-h-[calc(100dvh-13rem)] lg:overflow-y-auto" aria-label="Faults">
        {visible.map((r) => (
          <FaultRow key={str(r.id)} row={r} selected={str(r.id) === selectedId} onSelect={onSelect} />
        ))}
      </ul>
      {rows.length > visible.length ? (
        <div className="flex items-center justify-between gap-3 border-t border-border px-4 py-2.5 text-xs text-fg-3">
          <span className="tabular">
            Showing {formatNumber(visible.length)} of {formatNumber(rows.length)}
          </span>
          <Button size="sm" variant="ghost" onClick={() => setLimit((n) => n + PAGE)}>
            Show {formatNumber(Math.min(PAGE, rows.length - visible.length))} more
          </Button>
        </div>
      ) : null}
    </>
  );
}

function FaultRow({ row, selected, onSelect }: { row: Row; selected: boolean; onSelect: (id: string) => void }) {
  const id = str(row.id) ?? "";
  const zones = entities(row.zones);
  return (
    <li className="border-b border-border last:border-b-0">
      <button
        type="button"
        aria-current={selected ? "true" : undefined}
        onClick={() => onSelect(id)}
        className={cn(
          "relative flex w-full cursor-pointer flex-col gap-1.5 px-4 py-3 text-left transition-colors hover:bg-surface-2",
          selected && "bg-surface-2 before:absolute before:inset-y-0 before:left-0 before:w-0.5 before:bg-accent",
        )}
      >
        <span className="flex flex-wrap items-center gap-1.5">
          <SeverityBadge score={num(row.severity)} />
          <FaultStatus status={str(row.status)} />
          <span className="ml-auto text-xs text-fg-3 tabular">{formatDateTime(num(row.detected_ms))}</span>
        </span>
        <span className="text-sm font-medium text-fg">{str(row.rule) ?? str(row.code)}</span>
        <span className="truncate text-xs text-fg-3">
          {str(row.equipment_name) ?? str(row.equipment)}
          {zones.length ? ` · ${pluralise(zones.length, "zone")}` : ""}
          {num(row.judgments) ? ` · ${pluralise(num(row.judgments) ?? 0, "judgment")}` : ""}
        </span>
      </button>
    </li>
  );
}

function FaultDetail({ row }: { row: Row }) {
  const id = str(row.id) ?? "";
  const params = useMemo(() => ({ fault: id }), [id]);
  const path = useCypher(Q.faultPath.statement, params);
  const chain = entities(path.result?.rows[0]?.path);
  const zones = entities(row.zones);
  const equipment = str(row.equipment);
  const detected = num(row.detected_ms);
  const resolved = num(row.resolved_ms);
  const valid = num(row.valid_ms);
  const lastSeen = num(row.last_seen_ms);

  return (
    <Card>
      <div className="border-b border-border px-4 pt-4 pb-4">
        <div className="flex flex-wrap items-center gap-1.5">
          <SeverityBadge score={num(row.severity)} />
          <FaultStatus status={str(row.status)} />
          <span className="font-mono text-xs text-fg-3">{str(row.code)}</span>
          <span className="ml-auto font-mono text-xs text-fg-3">{id}</span>
        </div>
        <h2 className="mt-2 text-lg font-semibold tracking-tight-display text-fg">{str(row.rule) ?? str(row.code)}</h2>
        {str(row.note) ? <p className="mt-1.5 text-sm text-fg-2">{str(row.note)}</p> : null}
        <div className="mt-3 flex flex-wrap gap-2">
          {equipment ? (
            <Button size="sm" variant="primary" asChild>
              <Link to={topologyHref({ focus: equipment, fault: id })}>
                <Crosshair />
                Blast radius on the topology
              </Link>
            </Button>
          ) : null}
          <Button size="sm" asChild>
            <Link to={consoleHref(Q.blastRadius, params)}>
              <Search />
              Trace it in the console
            </Link>
          </Button>
        </div>
      </div>

      <dl className="grid gap-x-6 gap-y-4 px-4 py-4 text-sm sm:grid-cols-2">
        <Field term="Rule">
          {str(row.rule) ?? "–"}
          {str(row.rule_source) ? <span className="mt-0.5 block text-xs text-fg-3">{str(row.rule_source)}</span> : null}
        </Field>
        <Field term="On equipment">
          {equipment ? <EntityLink id={equipment} name={str(row.equipment_name)} label={str(row.equipment_label)} /> : "–"}
        </Field>
        <Field term={`Symptoms in ${pluralise(zones.length, "zone")}`}>
          {zones.length ? (
            <span className="flex flex-wrap gap-x-3 gap-y-1">
              {zones.map((z) => (
                <EntityLink key={z.id} id={z.id} name={z.name} />
              ))}
            </span>
          ) : (
            "None recorded"
          )}
        </Field>
        <Field term="Timeline">
          <span className="block tabular">From {formatDateTime(valid)}</span>
          <span className="block tabular text-fg-2">Detected {formatDateTime(detected)}</span>
          {lastSeen != null ? <span className="block tabular text-fg-2">Last seen {formatDateTime(lastSeen)}</span> : null}
          <span className="block tabular text-fg-2">
            {resolved ? `Resolved ${formatDateTime(resolved)}` : str(row.status) === "resolved" ? "Resolved" : "Still open"}
          </span>
        </Field>
      </dl>

      <div className="border-t border-border px-4 py-4">
        <div className="mb-2 flex items-center justify-between gap-2">
          <h3 className="text-xs font-medium tracking-wide text-fg-3 uppercase">Evidence path</h3>
          <QueryInfo query={Q.faultPath} params={params} state={path} />
        </div>
        {path.loading ? (
          <Skeleton className="h-7 w-3/4" />
        ) : chain.length ? (
          <ol className="flex flex-wrap items-center gap-1.5 text-sm" aria-label="Supply chain from the source to the faulted equipment">
            {chain.map((n, i) => (
              <li key={n.id} className="flex items-center gap-1.5">
                {i ? <ChevronRight className="size-3.5 text-fg-3" aria-hidden /> : null}
                <Link
                  to={topologyHref({ focus: n.id })}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-md border px-2 py-1 transition-colors hover:border-border-strong",
                    n.id === equipment ? "border-critical/40 bg-critical-soft text-fg" : "border-border bg-surface-2 text-fg-2",
                  )}
                >
                  <span className="font-mono text-[11px] text-fg-3">{n.label}</span>
                  {n.name}
                </Link>
              </li>
            ))}
          </ol>
        ) : (
          <p className="text-sm text-fg-3">The faulted equipment is not on a supply path.</p>
        )}
        <p className="mt-2 text-xs text-fg-3">
          Chilled water reaches the faulted equipment along this path; everything downstream of it is in the blast radius.
        </p>
      </div>
    </Card>
  );
}

function Field({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-fg-3">{term}</dt>
      <dd className="mt-1 text-fg">{children}</dd>
    </div>
  );
}

const QUERY_BY_ID = new Map(EXPLORER_QUERIES.map((q) => [q.id, q]));

function Ledger() {
  const judgments = useCypher(Q.judgments.statement, Q.judgments.defaults);
  const rows = judgments.result?.rows ?? [];
  return (
    <section className="mt-8" aria-labelledby="ledger-title">
      <div className="mb-3 flex flex-wrap items-end justify-between gap-2">
        <div>
          <h2 id="ledger-title" className="text-lg font-semibold tracking-tight-display text-fg">
            Judgment ledger
          </h2>
          <p className="mt-0.5 text-sm text-fg-2">
            Every claim a model makes is stored with the queries that back it, the intervention it led to and what the meter said
            afterwards.
          </p>
        </div>
        <QueryInfo query={Q.judgments} state={judgments} />
      </div>
      {judgments.error ? (
        <Card>
          <ErrorState title="The ledger did not load" error={judgments.error} />
        </Card>
      ) : judgments.loading ? (
        <Skeleton className="h-64 rounded-lg" />
      ) : rows.length ? (
        <div className="flex flex-col gap-4">
          {rows.map((r) => (
            <LedgerEntry key={str(r.id)} row={r} />
          ))}
        </div>
      ) : (
        <Card>
          <EmptyState icon={<Gavel />} title="No judgments recorded yet" action={<SampleHint what="a full ledger" />}>
            Judgments appear here once an agent writes one, with its evidence.
          </EmptyState>
        </Card>
      )}
    </section>
  );
}

function LedgerEntry({ row }: { row: Row }) {
  const about = entities(row.about);
  const faultAbout = about.find((a) => a.label === "Fault");
  const otherAbout = about.find((a) => a.label !== "Fault");
  const evidence = maps(row.evidence);
  const intervention = map(row.intervention);
  const outcome = map(row.outcome);
  const appliedTo = strings(row.applied_to);
  const confidence = num(row.confidence);

  return (
    <Card>
      <div className="grid gap-px overflow-hidden rounded-lg bg-border lg:grid-cols-4">
        <Step n={1} icon={<Scale />} title="Judgment" badge={<StatusBadge status={str(row.status)} />}>
          <p className="text-sm text-fg">{str(row.claim)}</p>
          <dl className="mt-3 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-xs">
            <dt className="text-fg-3">Model</dt>
            <dd className="font-mono text-fg-2">{str(row.model) ?? "–"}</dd>
            <dt className="text-fg-3">Confidence</dt>
            <dd className="tabular text-fg-2">{confidence == null ? "–" : `${formatNumber(confidence * 100)} %`}</dd>
            <dt className="text-fg-3">About</dt>
            <dd className="flex flex-wrap gap-x-2 gap-y-0.5">
              {about.map((a) =>
                a.label === "Fault" ? (
                  <Link key={a.id} to={faultHref(a.id)} className="text-fg underline decoration-border-strong underline-offset-2 hover:decoration-accent">
                    {a.name}
                  </Link>
                ) : (
                  <EntityLink key={a.id} id={a.id} name={a.name} />
                ),
              )}
            </dd>
          </dl>
        </Step>
        <Step n={2} icon={<FileSearch />} title="Evidence" badge={<Badge tone="neutral">{pluralise(evidence.length, "query", "queries")}</Badge>}>
          {evidence.length ? (
            <ul className="flex flex-col gap-2">
              {evidence.map((e) => (
                <EvidenceItem key={str(e.id)} run={e} fault={faultAbout?.id} entity={otherAbout?.id} />
              ))}
            </ul>
          ) : (
            <p className="text-sm text-fg-3">No query runs recorded.</p>
          )}
        </Step>
        <Step
          n={3}
          icon={<Wrench />}
          title="Intervention"
          badge={intervention ? <StatusBadge status={str(intervention.status)} /> : null}
          muted={!intervention}
        >
          {intervention ? (
            <>
              <p className="text-sm text-fg">{str(intervention.action)}</p>
              <dl className="mt-3 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-xs">
                <dt className="text-fg-3">Approved by</dt>
                <dd className="text-fg-2">{str(intervention.approved_by) ?? "–"}</dd>
                <dt className="text-fg-3">Applied</dt>
                <dd className="tabular text-fg-2">{formatDay(str(intervention.applied_on))}</dd>
                <dt className="text-fg-3">To</dt>
                <dd className="text-fg-2">{appliedTo.join(", ") || "–"}</dd>
              </dl>
            </>
          ) : (
            <p className="text-sm text-fg-3">No intervention recommended yet.</p>
          )}
        </Step>
        <Step
          n={4}
          icon={<BadgeCheck />}
          title="Outcome"
          badge={outcome ? <VerdictBadge verdict={str(outcome.verdict)} /> : null}
          muted={!outcome}
          last
        >
          {outcome ? <OutcomeSummary outcome={outcome} /> : <p className="text-sm text-fg-3">Not measured yet.</p>}
        </Step>
      </div>
    </Card>
  );
}

function EvidenceItem({ run, fault, entity }: { run: WireMap; fault: string | undefined; entity: string | undefined }) {
  const queryId = str(run.query_id) ?? "";
  const query = QUERY_BY_ID.get(queryId);
  const params = query
    ? Object.fromEntries(
        Object.keys(query.params).map((key) => [key, key === "fault" ? (fault ?? "") : key === "id" ? (entity ?? "") : query.defaults[key]]),
      )
    : {};
  return (
    <li className="rounded-md border border-border bg-surface px-2.5 py-2">
      <div className="flex items-center justify-between gap-2">
        <span className="truncate font-mono text-xs text-fg">{queryId}</span>
        <span className="shrink-0 text-xs text-fg-3 tabular">{pluralise(num(run.rows) ?? 0, "row")}</span>
      </div>
      {query ? <p className="mt-0.5 text-xs text-fg-2">{query.title}</p> : null}
      <div className="mt-1 flex items-center justify-between gap-2 text-xs">
        <span className="text-fg-3 tabular">{formatDay(str(run.ran_at))}</span>
        {query ? (
          <Link to={consoleHref(query, params)} className="inline-flex items-center gap-0.5 font-medium text-accent-text hover:underline">
            Re-run <ArrowUpRight className="size-3" />
          </Link>
        ) : null}
      </div>
    </li>
  );
}

function OutcomeSummary({ outcome }: { outcome: WireMap }) {
  const unit = energyUnit(str(outcome.unit));
  const lo = num(outcome.ci_low);
  const hi = num(outcome.ci_high);
  const confidence = num(outcome.confidence);
  const elec = num(outcome.saved_kwh_elec);
  return (
    <>
      <p className="text-sm text-fg">
        <span className="text-xl font-semibold text-fg tabular">{formatNumber(num(outcome.saved_kwh))}</span> {unit} avoided
      </p>
      {lo != null && hi != null ? (
        <p className="mt-0.5 text-xs text-fg-3 tabular">
          {formatNumber(lo)} to {formatNumber(hi)} {unit} at {confidence == null ? "the stated" : `${formatNumber(confidence * 100)} %`} confidence
        </p>
      ) : null}
      {elec != null && unit !== "kWh" ? (
        <p className="mt-0.5 text-xs text-fg-3 tabular">{formatNumber(elec)} kWh of plant electricity</p>
      ) : null}
      {str(outcome.verdict_reason) ? <p className="mt-2 text-xs text-fg-2">{str(outcome.verdict_reason)}</p> : null}
      <Link to="/savings" className="mt-3 inline-flex items-center gap-1 text-xs font-medium text-accent-text hover:underline">
        Baseline, method and the metered data <ArrowRight className="size-3" />
      </Link>
    </>
  );
}

function Step({
  n,
  icon,
  title,
  badge,
  children,
  muted = false,
  last = false,
}: {
  n: number;
  icon: ReactNode;
  title: string;
  badge?: ReactNode;
  children: ReactNode;
  muted?: boolean;
  last?: boolean;
}) {
  return (
    <div className={cn("relative min-w-0 bg-surface p-4", muted && "bg-surface-2/60")}>
      <div className="mb-3 flex items-center justify-between gap-2">
        <span className="flex items-center gap-2 text-xs font-medium text-fg-2 [&_svg]:size-3.5 [&_svg]:text-fg-3">
          <span className="flex size-5 items-center justify-center rounded-full bg-surface-3 text-[11px] text-fg-2 tabular">{n}</span>
          {icon}
          {title}
        </span>
        {badge}
      </div>
      {children}
      {last ? null : (
        <span
          aria-hidden
          className="absolute z-10 flex size-5 items-center justify-center rounded-full border border-border bg-surface text-fg-3 max-lg:-bottom-2.5 max-lg:left-1/2 max-lg:-translate-x-1/2 lg:top-1/2 lg:-right-2.5 lg:-translate-y-1/2 [&_svg]:size-3"
        >
          <ArrowRight className="hidden lg:block" />
          <ArrowDown className="lg:hidden" />
        </span>
      )}
    </div>
  );
}

function StatusBadge({ status }: { status: string | null }) {
  if (!status) return null;
  return (
    <Badge tone={status === "verified" ? "good" : status === "rejected" ? "critical" : "neutral"}>
      {status === "verified" ? <CircleCheck aria-hidden /> : <SeverityDot score={0} />}
      {status.charAt(0).toUpperCase() + status.slice(1)}
    </Badge>
  );
}
