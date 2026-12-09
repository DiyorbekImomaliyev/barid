import { CircleAlert, ShieldCheck } from "lucide-react";
import { Suspense, useMemo, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router";

import { ErrorBoundary } from "@/components/error-boundary";
import { CopyStrip } from "@/components/copy-strip";
import { AuditPackLink } from "@/components/audit-pack";
import { LedgerCheck } from "@/components/ledger-check";
import { TourSlot } from "@/components/tour";
import { LedgerGrades } from "@/components/ledger-grades";
import { LedgerRow } from "@/components/ledger-row";
import { Button } from "@/components/ui/button";
import { Disclosure } from "@/components/ui/popover";
import { EmptyState, Skeleton } from "@/components/ui/states";
import { useYourCopy } from "@/data/commands";
import { useAudit, type Audit as AuditData } from "@/data/fields/audit";
import { SITE } from "@/data/fields/bundle";
import { storeTime, useInbox, useScreenReady, type TodayItem } from "@/data/fields/today";
import { HOTEL_SITE } from "@/data/hotel";
import { useSite } from "@/data/prefs";
import { dayYear, pluralise } from "@/lib/format";
import type { ChainEvent } from "@/lib/ledger-verify";

function Loading() {
  return (
    <div className="flex flex-col gap-3 p-6" role="status" aria-busy="true" aria-label="Loading the log">
      <h1 className="sr-only">Audit</h1>
      <Skeleton className="h-8 w-48" />
      <Skeleton className="h-48 w-full" />
    </div>
  );
}

function Failed({ error, retry }: { error: Error; retry: () => void }) {
  return (
    <EmptyState
      className="flex-1"
      level={1}
      icon={CircleAlert}
      title="Barid could not load the log"
      body={`${error.message} Nothing was changed.`}
      action={
        <Button variant="secondary" onClick={retry}>
          Try again
        </Button>
      }
    />
  );
}

function Page({ children, strip }: { children: ReactNode; strip?: ReactNode }) {
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex max-w-(--content-max) flex-col gap-6 px-6 pt-5 pb-12 max-tablet:px-4">
        <header className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <h1 className="type-heading-24 text-text">Audit</h1>
          {strip}
        </header>
        {children}
      </div>
    </div>
  );
}

function Nothing({ hotel }: { hotel: boolean }) {
  return (
    <div className="rounded-(--radius-md) border border-border bg-surface">
      <EmptyState
        icon={ShieldCheck}
        title="No decisions or notes yet"
        body={hotel ? "What you approve or note on Tonight is recorded here." : "What you approve, dismiss or note on Today is recorded here."}
        action={
          <Link to={hotel ? "/tonight" : "/today"} className="type-label-13 text-accent hover:underline">
            {hotel ? "Open Tonight" : "Open Today"}
          </Link>
        }
      />
    </div>
  );
}

/** A ledger event's kind in a few words. */
const KIND: Readonly<Record<ChainEvent["kind"], string>> = {
  genesis: "Chain started",
  judgment_written: "Judgment written",
  card_created: "Card raised",
  decided: "Decided",
  feedback_added: "Note added",
  feedback_retracted: "Note retracted",
  outcome_recorded: "Outcome recorded",
  graded: "Judgment graded",
};

/** The events that came with the data (not decisions or notes), newest first; each opens on its payload and hash. */
function BuiltEvents({ events }: { events: readonly ChainEvent[] }) {
  return (
    <ul className="mt-1 overflow-hidden rounded-(--radius-md) border border-border bg-surface [&>li+li]:border-t [&>li+li]:border-border-subtle">
      {[...events].reverse().map((e) => {
        const at = storeTime(e.at);
        return (
          <li key={e.id} data-built-event={e.seq} className="px-4 py-2">
            <Disclosure
              summary={
                <span className="flex min-w-0 flex-wrap items-baseline gap-x-2">
                  <span className="type-label-13 text-text">{KIND[e.kind]}</span>
                  <span className="type-mono-12 text-text-2">{e.subject}</span>
                  {at ? <span className="type-copy-12 tabular text-text-3">{dayYear(at)}</span> : null}
                </span>
              }
            >
              <pre className="mt-2 overflow-x-auto rounded-(--radius-md) bg-bg p-3 type-mono-12 text-text-2">
                {`seq   ${String(e.seq)}\nhash  ${e.hash}\nprev  ${e.prev_hash}\n\n${pretty(e.payload_json)}`}
              </pre>
            </Disclosure>
          </li>
        );
      })}
    </ul>
  );
}

function pretty(json: string): string {
  try {
    return JSON.stringify(JSON.parse(json), null, 2);
  } catch {
    return json;
  }
}

/**
 * The approved cards on the same copy, by id, for each approval's work order; read once for the whole log, never holding
 * the screen. Empty until the cards are read.
 */
function useApproved(site: string): ReadonlyMap<string, TodayItem> {
  const { inbox } = useInbox(site);
  return useMemo(
    () => new Map(inbox.phase === "ready" ? inbox.value.items.filter((i) => i.card.state === "approved" || i.card.state === "verified").map((i) => [i.card.id, i]) : []),
    [inbox],
  );
}

function Log({ audit, hotel }: { audit: AuditData; hotel: boolean }) {
  const focus = useSearchParams()[0].get("finding");
  const site = hotel ? HOTEL_SITE : SITE;
  const approved = useApproved(site);
  /** The card of an approval still in force: its work order can be saved from the row. */
  const orderOf = (row: AuditData["rows"][number]) => {
    const item = row.verb === "approved" && !row.undoneBy && row.card ? approved.get(row.card.id) : undefined;
    return item?.card.decision?.id === row.subject ? item : undefined;
  };
  const decided = new Set(audit.rows.map((r) => r.seq));
  const built = audit.chain.filter((e) => !decided.has(e.seq));
  return (
    <>
      <section className="flex flex-col gap-2" aria-labelledby="log">
        <h2 id="log" className="flex h-8 items-center gap-2 type-label-14 text-text">
          Decisions and notes <span className="type-label-13 tabular text-text-3">{audit.rows.length}</span>
        </h2>
        {audit.rows.length ? (
          <ul className="overflow-hidden rounded-(--radius-md) border border-border bg-surface [&>li+li]:border-t [&>li+li]:border-border-subtle">
            {audit.rows.map((row) => (
              <LedgerRow key={row.event.id} row={row} focused={focus !== null && row.card?.id.includes(focus) === true} order={orderOf(row)} site={site} />
            ))}
          </ul>
        ) : (
          <Nothing hotel={hotel} />
        )}
      </section>
      <section className="flex flex-col gap-2" aria-labelledby="chain">
        <h2 id="chain" className="flex h-8 items-center gap-2 type-label-14 text-text">
          The record <span className="type-label-13 tabular text-text-3">{pluralise(audit.chain.length, "event")}</span>
        </h2>
        <LedgerCheck audit={audit} />
        <TourSlot name="record" />
        <AuditPackLink site={hotel ? HOTEL_SITE : SITE} />
        {built.length ? (
          <Disclosure summary={`${pluralise(built.length, "event")} came with Barid’s data`} buttonClassName="type-copy-12">
            <BuiltEvents events={built} />
          </Disclosure>
        ) : null}
      </section>
      {/* The grades are a reference: one click away, so the first view is the decisions and the record. */}
      <section aria-label="How the agent's judgments held up">
        <Disclosure summary="How the agent’s judgments held up" buttonClassName="type-label-14 text-text">
          <div className="mt-2">
            <LedgerGrades grades={audit.grades} />
          </div>
        </Disclosure>
      </section>
    </>
  );
}

/** The log of the site on screen, read from its own copy: the campus's or the hotel's ledger chain, with Verify. */
function SiteAudit({ hotel }: { hotel: boolean }) {
  const site = hotel ? HOTEL_SITE : SITE;
  const read = useAudit(site);
  const copy = useYourCopy(site);
  useScreenReady(read.phase !== "loading");
  if (read.phase === "error") return <Failed error={read.error} retry={() => window.location.reload()} />;
  return (
    <Page strip={<CopyStrip copy={copy} />}>
      {read.phase === "loading" ? (
        <div role="status" aria-busy="true" aria-label="Loading the log" className="flex flex-col gap-3">
          <Skeleton className="h-8 w-48" />
          <Skeleton className="h-48 w-full" />
        </div>
      ) : (
        <Log audit={read.value} hotel={hotel} />
      )}
    </Page>
  );
}

export function Audit() {
  const hotel = useSite() === "hotel";
  return (
    <ErrorBoundary fallback={(e, retry) => <Failed error={e} retry={retry} />}>
      <Suspense fallback={<Loading />}>
        <SiteAudit key={hotel ? "hotel" : "campus"} hotel={hotel} />
      </Suspense>
    </ErrorBoundary>
  );
}
