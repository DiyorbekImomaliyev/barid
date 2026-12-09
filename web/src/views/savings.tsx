import { CircleAlert, Clock, Coins } from "lucide-react";
import { lazy, Suspense, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router";

import { CopyStrip } from "@/components/copy-strip";
import { ErrorBoundary } from "@/components/error-boundary";
import { FixCard } from "@/components/savings-fix";
import { TourSlot } from "@/components/tour";
import { StoreQueryChip } from "@/components/query-chip";
import { Button } from "@/components/ui/button";
import { EmptyState, Skeleton } from "@/components/ui/states";
import { RateWords } from "@/components/rate-words";
import { useYourCopy } from "@/data/commands";
import { SITE } from "@/data/fields/bundle";
import { coverageOf, READS, useSavings, type Fix, type SavingsData, type Waiting } from "@/data/fields/savings";
import { useScreenReady } from "@/data/fields/today";
import { HOTEL_SITE } from "@/data/hotel";
import { usePrices, useSite } from "@/data/prefs";
import { dayYear } from "@/lib/format";

/** The measurement report's code loads on the click that opens it. */
const MeasurementReport = lazy(async () => ({ default: (await import("@/views/savings-report")).MeasurementReport }));

const coverageFor = (data: SavingsData, fix: Fix) => coverageOf(data.proofs, fix.id, fix.plan.role, { units: fix.calibrationUnits, pct: fix.calibrationCoveragePct });

/** Approved, not yet measured: what the work is, what it acts on, and what will be measured once a plan is frozen. */
function WaitingRow({ w }: { w: Waiting }) {
  const plan = w.plan;
  return (
    <li data-waiting={w.id} className="flex items-start gap-3 px-4 py-3.5 not-first:border-t not-first:border-border-subtle">
      <Clock aria-hidden className="mt-0.5 size-(--icon) shrink-0 text-text-2" />
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="type-label-14 text-text">{w.title}</span>
        <span className="type-copy-13 text-text-2" data-measuring={plan?.start ? "since" : "waiting"}>
          {plan?.start ? `Measuring since ${dayYear(plan.start)}, plan frozen` : "Waiting: the plan is frozen when it is applied"}
          {plan?.version != null ? ` (version ${String(plan.version)})` : ""}
        </span>
        <span className="type-copy-12 text-text-2">
          {[w.appliedTo.length > 0 ? `on ${w.appliedTo.slice(0, 3).join(", ")}` : null, plan?.meter ? `meter ${plan.meter}` : null, plan?.window ?? null].filter(Boolean).join(" · ")}
        </span>
      </div>
    </li>
  );
}

function Header({ simulated, right }: { simulated: boolean; right?: ReactNode }) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
      <h1 className="type-heading-24 text-text">Savings</h1>
      <div className="flex flex-wrap items-center gap-3">
        {simulated ? (
          <span data-simulated className="inline-flex h-5 items-center rounded-(--radius-full) bg-overlay px-2 type-label-12 whitespace-nowrap text-text-2">
            Simulated
          </span>
        ) : null}
        {right}
      </div>
    </header>
  );
}

/** The rate money is shown at: the viewer's own, or the one the measured fixes carry. */
function Money({ storeRate }: { storeRate: number }) {
  const { tariff } = usePrices();
  return (
    <p className="flex flex-wrap items-center gap-x-2 type-copy-12 text-text-2">
      <Coins aria-hidden className="size-(--icon-sm) text-text-3" />
      <span>
        Money at <RateWords tariff={tariff ?? storeRate} custom={tariff !== null} />.
      </span>
      <Link to="/settings#prices" className="underline decoration-dotted underline-offset-2 hover:text-text">
        Use your own rate
      </Link>
    </p>
  );
}

function Body({ data }: { data: SavingsData }) {
  const hotel = useSite() === "hotel";
  const site = hotel ? HOTEL_SITE : SITE;
  const copy = useYourCopy(site);
  const home = hotel ? { to: "/tonight", label: "Open Tonight" } : { to: "/today", label: "Open Today" };
  const { fixes, waiting } = data;
  const rate = fixes.find((f) => f.tariff !== null)?.tariff ?? null;
  const [params] = useSearchParams();
  const asked = params.get("report");
  const report = asked === null ? undefined : fixes.find((f) => f.id === asked);
  if (report) {
    return (
      <Suspense fallback={<Loading />}>
        <MeasurementReport site={site} fix={report} data={data} coverage={coverageFor(data, report)} back="/savings" />
      </Suspense>
    );
  }
  if (fixes.length === 0 && waiting.length === 0) {
    return (
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex max-w-(--content-max) flex-col gap-6 px-6 pt-5 pb-12 max-tablet:px-4">
          <Header simulated={false} />
          <EmptyState
            level={2}
            icon={Coins}
            title="Nothing has been measured yet"
            body="A saving is measured on the meter after a fix is applied, against what the meter would have used without it. None is recorded here yet."
            action={
              <Link to={home.to} className="type-label-13 text-text underline decoration-dotted underline-offset-2">
                {home.label}
              </Link>
            }
          />
        </div>
      </div>
    );
  }
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex max-w-(--content-max) flex-col gap-6 px-6 pt-5 pb-12 max-tablet:px-4">
        <Header simulated={fixes.some((f) => f.simulated)} right={<CopyStrip copy={copy} />} />

        {fixes.length > 0 ? (
          <section aria-label="Measured fixes" className="flex flex-col gap-2">
            <h2 className="flex h-8 items-center type-label-14 text-text">Measured</h2>
            <TourSlot name="saving" />
            <ul className="flex flex-col gap-4">
              {fixes.map((fix) => (
                <FixCard key={fix.id} fix={fix} series={data.series.get(fix.id)} coverage={coverageFor(data, fix)} data={data} />
              ))}
            </ul>
          </section>
        ) : null}

        {waiting.length > 0 ? (
          <section aria-label="Waiting for measurement" className="flex flex-col gap-2">
            <h2 className="flex h-8 items-center type-label-14 text-text">Approved, not measured yet</h2>
            <ul className="overflow-hidden rounded-(--radius-md) border border-border bg-surface">
              {waiting.map((w) => (
                <WaitingRow key={w.id} w={w} />
              ))}
            </ul>
            <StoreQueryChip query={READS.waiting} params={{ limit: 50 }} label="Waiting" run={data.runs.waiting} className="w-fit" />
          </section>
        ) : null}

        {rate === null ? null : <Money storeRate={rate} />}
      </div>
    </div>
  );
}

function SavingsReady() {
  const read = useSavings();
  useScreenReady(read.phase === "ready");
  if (read.phase === "error") throw read.error;
  if (read.phase === "loading") return <Loading />;
  return <Body data={read.value} />;
}

function Loading() {
  return (
    <div className="flex flex-col gap-3 p-6" role="status" aria-busy="true" aria-label="Loading savings">
      <h1 className="sr-only">Savings</h1>
      <Skeleton className="h-8 w-48" />
      <Skeleton className="h-32 w-full" />
      <Skeleton className="h-56 w-full" />
    </div>
  );
}

/** Savings on either site: the same measured-fix cards, read from that site's own copy and bundle. */
export function Savings() {
  return (
    <ErrorBoundary
      fallback={(e, retry) => (
        <EmptyState
          className="flex-1"
          level={1}
          icon={CircleAlert}
          title="Barid could not load the savings"
          body={`${e.message} Nothing was changed.`}
          action={
            <Button variant="secondary" onClick={retry}>
              Try again
            </Button>
          }
        />
      )}
    >
      <Suspense fallback={<Loading />}>
        <SavingsReady />
      </Suspense>
    </ErrorBoundary>
  );
}
