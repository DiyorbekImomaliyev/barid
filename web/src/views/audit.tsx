import { CircleAlert, ShieldCheck } from "lucide-react";
import { Suspense, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router";

import { ErrorBoundary } from "@/components/error-boundary";
import { CopyStrip } from "@/components/copy-strip";
import { LedgerCheck } from "@/components/ledger-check";
import { LedgerGrades } from "@/components/ledger-grades";
import { LedgerRow } from "@/components/ledger-row";
import { Button } from "@/components/ui/button";
import { EmptyState, Skeleton } from "@/components/ui/states";
import { useYourCopy } from "@/data/commands";
import { useAudit, type Audit as AuditData } from "@/data/fields/audit";
import { SITE } from "@/data/fields/bundle";
import { useScreenReady } from "@/data/fields/today";
import { HOTEL_SITE } from "@/data/hotel";
import { useSite } from "@/data/prefs";
import { pluralise } from "@/lib/format";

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
        title="No decisions yet"
        body={hotel ? "What you approve on Tonight is recorded here." : "What you approve or dismiss on Today is recorded here."}
        action={
          <Link to={hotel ? "/tonight" : "/today"} className="type-label-13 text-accent hover:underline">
            {hotel ? "Open Tonight" : "Open Today"}
          </Link>
        }
      />
    </div>
  );
}

function Log({ audit, hotel }: { audit: AuditData; hotel: boolean }) {
  const focus = useSearchParams()[0].get("finding");
  const built = audit.chain.length - audit.rows.length;
  return (
    <>
      <section className="flex flex-col gap-2" aria-labelledby="log">
        <h2 id="log" className="flex h-8 items-center gap-2 type-label-14 text-text">
          Decisions <span className="type-label-13 tabular text-text-3">{audit.rows.length}</span>
        </h2>
        {audit.rows.length ? (
          <ul className="overflow-hidden rounded-(--radius-md) border border-border bg-surface [&>li+li]:border-t [&>li+li]:border-border-subtle">
            {audit.rows.map((row) => (
              <LedgerRow key={row.event.id} row={row} focused={focus !== null && row.card?.id.includes(focus) === true} />
            ))}
          </ul>
        ) : (
          <Nothing hotel={hotel} />
        )}
      </section>
      <section className="flex flex-col gap-2" aria-labelledby="chain">
        <h2 id="chain" className="flex h-8 items-center type-label-14 text-text">
          The record
        </h2>
        <p className="max-w-(--measure) type-copy-13 text-text-2">
          Every decision is chained to the one before it. {pluralise(built, "event")} came with Barid&rsquo;s data.
        </p>
        <LedgerCheck audit={audit} />
      </section>
      <section className="flex flex-col gap-2" aria-labelledby="grades">
        <h2 id="grades" className="flex h-8 items-center type-label-14 text-text">
          How the agent&rsquo;s judgments held up
        </h2>
        <LedgerGrades grades={audit.grades} />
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
