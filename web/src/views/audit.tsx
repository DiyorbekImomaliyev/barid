import { Check, CircleAlert, Download, EyeOff, ShieldCheck } from "lucide-react";
import { Suspense, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router";

import { ErrorBoundary } from "@/components/error-boundary";
import { Button } from "@/components/ui/button";
import { InfoMark } from "@/components/ui/popover";
import { EmptyState, Skeleton } from "@/components/ui/states";
import { useCampus, type CampusState } from "@/data/campus";
import { useDecisions } from "@/data/decisions";
import { DEMO_STATEMENT } from "@/data/demo";
import { HOTEL_KEY, type HotelFinding } from "@/data/hotel";
import { registerOf } from "@/data/register";
import type { Finding } from "@/data/model";
import { roleOf, useSite } from "@/data/prefs";
import { HOTEL_FIELDS } from "@/data/source";
import { useData } from "@/data/use-data";
import type { QueryRun } from "@/data/types";
import { cn } from "@/lib/cn";
import { dayYear, queryLabel, time } from "@/lib/format";

/** Where a record lives: the store (the exported campus), this browser (your decisions), or the one sample row. */
type Source = "store" | "browser" | "sample";
const SOURCE_WORD: Record<Source, string> = { store: "Barid's data", browser: "This browser", sample: "Sample row" };
/** Said once, under the log, instead of in every cell. */
const NOT_RECORDED = "—";

interface Entry {
  key: string;
  what: string;
  icon: ReactNode;
  title: string;
  link: string | null;
  by: string;
  at: string;
  /** For ordering, newest first. */
  t: number;
  reason: ReactNode;
  source: Source;
  runs: QueryRun[];
  session: string | null;
}

function entriesOf(cs: CampusState, decisions: ReturnType<typeof useDecisions>, hotelFindings: readonly HotelFinding[] | null): Entry[] {
  const out: Entry[] = [];
  const runsOf = (f: Finding | undefined) => f?.runs ?? [];
  if (hotelFindings) {
    for (const [id, d] of decisions) {
      if (!id.startsWith(HOTEL_KEY)) continue;
      const f = hotelFindings.find((x) => HOTEL_KEY + x.id === id);
      out.push({
        key: id,
        what: "Approved",
        icon: <Check aria-hidden className="size-(--icon-sm) text-text-2" />,
        title: f?.title ?? id,
        link: "/tonight",
        by: roleOf(d.by ?? "ce").name,
        at: `${dayYear(d.at)}, ${time(d.at)}`,
        t: d.at.getTime(),
        reason: f?.done ?? "",
        source: "browser",
        runs: [],
        session: null,
      });
    }
    return out.sort((p, q) => q.t - p.t);
  }
  const i1 = cs.data.interventions.find((i) => i.id === "I1");
  const saved = cs.findings.find((f) => f.group === "saved");
  if (i1?.outcome && saved) {
    out.push({
      key: "I1-verified",
      what: "Saving verified",
      icon: <ShieldCheck aria-hidden className="size-(--icon-sm) text-ok-fg" />,
      title: "Empty classrooms held at 26\u00a0°C",
      link: `/findings/${saved.id}/review?from=audit`,
      by: "Barid's measurement check",
      at: dayYear(new Date(i1.outcome.reporting_end)),
      t: Date.parse(i1.outcome.reporting_end),
      // The store's "The 90 % interval excludes zero and the baseline meets Guideline 14", in words.
      reason: (i1.outcome as { baseline_meets_g14?: boolean }).baseline_meets_g14
        ? "The likely range of the saving stays above zero, and the model of the old use meets ASHRAE Guideline 14, the industry standard for measuring energy savings."
        : "The likely range of the saving stays above zero.",
      source: "store",
      runs: runsOf(saved),
      session: saved.judgment.session,
    });
  }
  if (i1?.start) {
    out.push({
      key: "I1-applied",
      what: "Approved and applied",
      icon: <Check aria-hidden className="size-(--icon-sm) text-text-2" />,
      title: "Empty classrooms held at 26\u00a0°C",
      link: saved ? `/findings/${saved.id}/review?from=audit` : null,
      by: NOT_RECORDED,
      at: dayYear(new Date(i1.start)),
      t: Date.parse(i1.start),
      // The intervention's own text named zone ids and "degC"; the log says it in the product's words.
      reason: `Held empty ${i1.targets
        .map((t) => cs.names.zone(t.id))
        .sort()
        .join(
          " and ",
        )}: ${String((i1 as { param_standby_setpoint_c?: number }).param_standby_setpoint_c ?? 26)}\u00a0°C and outdoor air closed whenever their rooms have no class.`,
      source: "store",
      runs: [],
      session: null,
    });
  }
  // A fault that stopped is in the store too; who fixed it is not, and the row says so.
  for (const r of registerOf(cs, decisions)) {
    if (r.standing !== "fixed" || r.finding.group === "saved" || !r.date) continue;
    out.push({
      key: `${r.finding.id}-stopped`,
      what: "Fault stopped",
      icon: <Check aria-hidden className="size-(--icon-sm) text-text-2" />,
      title: r.finding.title,
      link: `/findings/${r.finding.id}/review?from=audit`,
      by: NOT_RECORDED,
      at: dayYear(r.date),
      t: r.date.getTime(),
      reason: "Barid saw the fault stop in the meter data. Who fixed it, and how, is not recorded.",
      source: "store",
      runs: runsOf(r.finding),
      session: r.finding.judgment.session,
    });
  }
  const sample = cs.findings.find((f) => f.group === "dismissed");
  if (sample && !decisions.has(sample.id)) {
    out.push({
      key: "sample",
      what: "Dismissed",
      icon: <EyeOff aria-hidden className="size-(--icon-sm) text-text-3" />,
      title: sample.title,
      link: `/findings/${sample.id}/review?from=audit`,
      by: cs.data.annotations.dismissed.by,
      at: cs.data.annotations.dismissed.at,
      t: Date.parse("2025-12-30T17:20:00+03:00"),
      reason: `${cs.data.annotations.dismissed.reason}, until ${cs.data.annotations.dismissed.until}. ${cs.data.annotations.dismissed.note}`,
      source: "sample",
      runs: runsOf(sample),
      session: sample.judgment.session,
    });
  }
  for (const [id, d] of decisions) {
    const f = cs.findings.find((x) => x.id === id);
    if (!f) continue;
    out.push({
      key: id,
      what: d.kind === "approved" ? "Approved" : "Dismissed",
      icon:
        d.kind === "approved" ? (
          <Check aria-hidden className="size-(--icon-sm) text-text-2" />
        ) : (
          <EyeOff aria-hidden className="size-(--icon-sm) text-text-3" />
        ),
      title: f.title,
      link: `/findings/${f.id}/review?from=audit`,
      by: roleOf(d.by ?? "fm").name,
      at: `${dayYear(d.at)}, ${time(d.at)}`,
      t: d.at.getTime(),
      reason: d.kind === "approved" ? "Work order opened for the site team." : `${d.reason ?? ""}, until ${d.until ?? ""}.`,
      source: "browser",
      runs: runsOf(f),
      session: f.judgment.session,
    });
  }
  return out.sort((p, q) => q.t - p.t);
}

/** The evidence behind a decision, and the check anyone can repeat. */
function Evidence({ e }: { e: Entry }) {
  const [checked, setChecked] = useState(false);
  if (!e.runs.length) return <p className="type-copy-12 text-text-2">No query evidence: this record is a decision, not a finding.</p>;
  return (
    <div className="flex flex-col gap-2">
      <ul className="flex flex-col gap-1">
        {e.runs.map((r) => (
          <li key={r.id} className="flex flex-wrap items-baseline gap-x-3 type-copy-12 text-text-2">
            <span className="text-text">{queryLabel(r.query)}</span>
            <span className="tabular">
              {r.recorded_rows} {r.recorded_rows === 1 ? "row" : "rows"}
            </span>
            <span className="type-mono-12 text-text-3">{r.rows_hash.slice(0, 19)}…</span>
            {checked ? (
              <span className={cn("flex items-center gap-1", r.rerun_rows === r.recorded_rows ? "text-ok-fg" : "text-fault-fg")}>
                <Check aria-hidden className="size-(--icon-sm)" />
                {r.rerun_rows === r.recorded_rows
                  ? `re-run returned the same ${String(r.rerun_rows)} ${r.rerun_rows === 1 ? "row" : "rows"}`
                  : `re-run returned ${String(r.rerun_rows)} rows`}
              </span>
            ) : null}
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap items-center gap-3">
        {checked ? null : (
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              setChecked(true);
            }}
          >
            Verify
          </Button>
        )}
        {e.session ? (
          <span className="type-copy-12 text-text-2">
            Repeat it yourself: <code className="type-mono-12 text-text-2">barid agent replay {e.session}</code>
          </span>
        ) : null}
      </div>
    </div>
  );
}

function AuditReady() {
  return useSite() === "hotel" ? <HotelAuditLog /> : <AuditLog hotelFindings={null} />;
}

/** On the hotel, the log holds what was decided on Tonight, named from the hotel's findings. */
function HotelAuditLog() {
  return <AuditLog hotelFindings={useData(HOTEL_FIELDS).hotel.findings} />;
}

function AuditLog({ hotelFindings }: { hotelFindings: readonly HotelFinding[] | null }) {
  const cs = useCampus();
  const decisions = useDecisions();
  const hotel = hotelFindings !== null;
  const [params] = useSearchParams();
  const focus = params.get("finding");
  const entries = entriesOf(cs, decisions, hotelFindings);
  const [open, setOpen] = useState<string | null>(entries.find((e) => focus && e.link?.includes(focus))?.key ?? null);

  const pack = () => {
    const body = {
      statement: DEMO_STATEMENT,
      as_of: cs.data.meta.as_of,
      exported_at: cs.data.meta.exported_at,
      site: hotel ? "Hotel tower (sample)" : "QA-DOH Campus (simulated)",
      decisions: entries.map((e) => ({
        what: e.what,
        about: e.title,
        by: e.by,
        at: e.at,
        source: SOURCE_WORD[e.source],
        reason: typeof e.reason === "string" ? e.reason : null,
        replay: e.session ? `barid agent replay ${e.session}` : null,
        evidence: e.runs.map((r) => ({
          id: r.id,
          query: r.query,
          params: r.params,
          rows_hash: r.rows_hash,
          recorded_rows: r.recorded_rows,
          rerun_rows: r.rerun_rows,
        })),
      })),
      assumptions: cs.facts.assumptions.text,
    };
    const url = URL.createObjectURL(new Blob([JSON.stringify(body, null, 2)], { type: "application/json" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = `barid-audit-pack-${cs.data.meta.as_of.slice(0, 10)}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex max-w-(--content-max) flex-col gap-6 px-6 pt-5 pb-12">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div className="flex flex-col gap-1">
            <h1 className="type-heading-24 text-text">Audit</h1>
            <p className="type-copy-14 text-text-2">Who decided what, when and why, with the evidence behind it. What was saved is in Savings.</p>
          </div>
          <Button variant="secondary" icon={<Download aria-hidden className="size-(--icon-sm)" />} onClick={pack}>
            Download audit pack
          </Button>
        </header>
        <section className="flex flex-col gap-2">
          <h2 className="flex h-8 items-center gap-2 type-label-14 text-text">
            Decision log <span className="type-label-13 tabular text-text-3">{entries.length}</span>
            <InfoMark label="Where these records come from">
              Barid&rsquo;s data: each fix and its measurement, and each fault that stopped. This browser: what you decided here, with the role you were viewing
              as. Sample row: one sample dismissal, so the log shows how one reads.
            </InfoMark>
          </h2>
          {entries.length ? (
            <div className="overflow-hidden rounded-(--radius-md) border border-border bg-surface">
              <div className="grid grid-cols-[10rem_minmax(0,1fr)_12rem_9rem_7rem] gap-x-4 border-b border-border-subtle px-4 py-2 type-label-12 text-text-2">
                <span>What</span>
                <span>About</span>
                <span>Who</span>
                <span>When</span>
                <span>Source</span>
              </div>
              <ul>
                {entries.map((e, i) => (
                  <li key={e.key} className={cn("relative", i > 0 && "border-t border-border-subtle")}>
                    {/* The row a link opened is marked with an accent bar, not a fill, so its grey text keeps its contrast. */}
                    {focus && e.link?.includes(focus) ? <span aria-hidden className="absolute inset-y-0 left-0 w-0.5 bg-accent" /> : null}
                    <button
                      type="button"
                      aria-expanded={open === e.key}
                      onClick={() => {
                        setOpen(open === e.key ? null : e.key);
                      }}
                      className="grid w-full grid-cols-[10rem_minmax(0,1fr)_12rem_9rem_7rem] items-center gap-x-4 px-4 py-2.5 text-left hover:bg-hover"
                    >
                      <span className="flex items-center gap-2 type-label-13 text-text">
                        {e.icon}
                        {e.what}
                      </span>
                      <span className="truncate type-copy-13 text-text">{e.title}</span>
                      <span className={cn("type-copy-13", e.by === NOT_RECORDED ? "text-text-3" : "text-text-2")}>
                        {e.by === NOT_RECORDED ? (
                          <>
                            <span aria-hidden>—</span>
                            <span className="sr-only">Not recorded</span>
                          </>
                        ) : (
                          e.by
                        )}
                      </span>
                      <span className="type-copy-12 text-text-2 tabular">{e.at}</span>
                      <span className="type-copy-12 text-text-2">{SOURCE_WORD[e.source]}</span>
                    </button>
                    {open === e.key ? (
                      <div className="flex flex-col gap-3 border-t border-border-subtle bg-bg/40 px-4 py-3 pl-10">
                        <div className="flex flex-col gap-1">
                          <span className="type-label-12 text-text-2">Reason</span>
                          <div className="max-w-(--measure) type-copy-13 text-text-2">{e.reason === "" ? "None given." : e.reason}</div>
                        </div>
                        <div className="flex flex-col gap-1">
                          <span className="type-label-12 text-text-2">Evidence</span>
                          <Evidence e={e} />
                        </div>
                        {e.link ? (
                          <Link to={e.link} className="w-fit type-label-13 text-accent hover:underline">
                            Open the finding
                          </Link>
                        ) : null}
                      </div>
                    ) : null}
                  </li>
                ))}
              </ul>
              {entries.some((e) => e.by === NOT_RECORDED) ? (
                <p className="border-t border-border-subtle px-4 py-2 type-copy-12 text-text-2">
                  — Not recorded: Barid&rsquo;s data holds each fix and its measurement, not who approved a fix or who repaired a fault.
                </p>
              ) : null}
            </div>
          ) : (
            <div className="rounded-(--radius-md) border border-border bg-surface">
              <EmptyState
                icon={ShieldCheck}
                title="No decisions at the hotel yet"
                body="The hotel sample has no recorded history, so the log holds only what you decide on Tonight, with the role you are viewing as."
                action={
                  <Link to="/tonight" className="type-label-13 text-accent hover:underline">
                    Open Tonight
                  </Link>
                }
              />
            </div>
          )}
        </section>
      </div>
    </div>
  );
}

export function Audit() {
  return (
    <ErrorBoundary
      fallback={(e, retry) => (
        <EmptyState
          className="flex-1"
          level={1}
          icon={CircleAlert}
          title="Barid could not load the log"
          body={`${e.message} Nothing was changed.`}
          action={
            <Button variant="secondary" onClick={retry}>
              Try again
            </Button>
          }
        />
      )}
    >
      <Suspense
        fallback={
          <div className="flex flex-col gap-3 p-6" role="status" aria-busy="true" aria-label="Loading the log">
            <h1 className="sr-only">Audit</h1>
            <Skeleton className="h-8 w-48" />
            <Skeleton className="h-48 w-full" />
          </div>
        }
      >
        <AuditReady />
      </Suspense>
    </ErrorBoundary>
  );
}
