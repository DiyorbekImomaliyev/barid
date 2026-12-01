import { BedDouble, Check, CircleAlert, Clock, Download, FlaskConical, TriangleAlert } from "lucide-react";
import { Suspense, useContext, useLayoutEffect, type ReactNode } from "react";
import { Link, useNavigate } from "react-router";

import { ErrorBoundary } from "@/components/error-boundary";
import { RegisterRowItem } from "@/components/register-row";
import { StoppedLine } from "@/components/slip";
import { Term } from "@/components/term";
import { Button } from "@/components/ui/button";
import { Disclosure, InfoMark } from "@/components/ui/popover";
import { EmptyState, Skeleton } from "@/components/ui/states";
import { Fact } from "@/components/fact";
import { Money, RateWords, ValueFigure } from "@/components/value";
import { firstResultOn, onDay } from "@/data/applies";
import { moneyOf, useCampus, type CampusState } from "@/data/campus";
import { useDecisions } from "@/data/decisions";
import { PEG, setSite, usePrices, useSite } from "@/data/prefs";
import { registerOf } from "@/data/register";
import { STOPPED, stoppedOf } from "@/data/slip";
import { ScreenContext, setReady } from "@/data/use-data";
import { cn } from "@/lib/cn";
import { day, dayYear } from "@/lib/format";

const BREAK_FIX = "J-3b8f8a29288e";

function Section({ title, info, right, children }: { title: string; info?: ReactNode; right?: ReactNode; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-2">
      <h2 className="flex h-8 items-center gap-2 type-label-14 text-text">
        {title}
        {info}
        {right ? <span className="ml-auto">{right}</span> : null}
      </h2>
      {children}
    </section>
  );
}

function Chip({ tone, children }: { tone: "ok" | "neutral" | "accent" | "waste"; children: ReactNode }) {
  return (
    <span
      className={cn(
        "inline-flex h-5 items-center gap-1 rounded-(--radius-full) px-2 type-label-12 whitespace-nowrap",
        tone === "ok"
          ? "bg-ok-subtle text-ok-fg"
          : tone === "accent"
            ? "bg-accent-subtle text-accent"
            : tone === "waste"
              ? "bg-waste-subtle text-waste-fg"
              : "bg-overlay text-text-2",
      )}
    >
      {children}
    </span>
  );
}

/** The report: one row per fix and per stopped fault, the same figures as the page, in the viewer's currency. */
function download(cs: CampusState, rows: string[][]) {
  const csv = rows.map((r) => r.map((c) => (/[",\n]/.test(c) ? `"${c.replace(/"/g, '""')}"` : c)).join(",")).join("\n");
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `barid-savings-${cs.data.meta.as_of.slice(0, 10)}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

/**
 * Savings holds what the fixes saved and how sure Barid is: each fix with its state and range, the
 * faults that stopped (not counted as savings), the assumptions where the numbers are, and the report. Audit holds who
 * decided what; the two do not overlap.
 */
function SavingsReady() {
  const cs = useCampus();
  const { facts } = cs;
  const decisions = useDecisions();
  const { currency, tariff } = usePrices();
  const i1 = facts.i1;
  const saved = cs.findings.find((f) => f.group === "saved");
  const breakFix = cs.findings.find((f) => f.id === BREAK_FIX);
  const stoppedFix = stoppedOf(cs);
  const holdZones = new Set(cs.findings.find((f) => f.id === STOPPED)?.zones ?? []);
  const holdRooms = cs.data.campus.rooms.filter((r) => holdZones.has(r.zone)).length;
  const approved = decisions.get(BREAK_FIX)?.kind === "approved";
  const first = breakFix ? firstResultOn(cs, breakFix) : null;
  const stopped = registerOf(cs, decisions).filter((r) => r.standing === "fixed" && r.finding.group !== "saved");
  const a = facts.assumptions;
  const cur = (q: number) => (currency === "USD" ? `USD ${String(Math.round(q / PEG))}` : `QAR ${String(q)}`);

  const report = () => {
    const rows = [["item", "building", "state", "from", "to", "electricity_kwh", "low_kwh", "high_kwh", `money_${currency}`, "share_of_cooling_pct", "basis"]];
    if (i1)
      rows.push([
        "Empty classrooms held at 26 °C",
        "Lecture Hall",
        stoppedFix ? `verified; stopped working ${stoppedFix.since}` : "verified",
        i1.start.text,
        i1.end.text,
        String(i1.elec.value),
        String(i1.elecLow.value),
        String(i1.elecHigh.value),
        cur(i1.qar.value).split(" ")[1] ?? "",
        i1.share.text,
        "measured",
      ]);
    for (const r of stopped) {
      const w = facts.windows.get(r.finding.id);
      rows.push([
        r.finding.title,
        cs.names.building(r.finding.building),
        "fault stopped",
        w?.from ?? "",
        w?.to ?? "",
        w ? String(w.elec.value) : "",
        "",
        "",
        w ? (cur(w.qar.value).split(" ")[1] ?? "") : "",
        w?.share?.text ?? "",
        w ? "estimate of waste while it ran, not a saving" : "no figure",
      ]);
    }
    download(cs, rows);
  };

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex max-w-(--content-max) flex-col gap-6 px-6 pt-5 pb-12 max-tablet:px-4">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div className="flex flex-col gap-1">
            <h1 className="type-heading-24 text-text">Savings</h1>
            <p className="type-copy-14 text-text-2">What the fixes saved. Who decided each is in Audit.</p>
          </div>
          <Button variant="secondary" icon={<Download aria-hidden className="size-(--icon-sm)" />} onClick={report}>
            Download report
          </Button>
        </header>

        {/* One band, two cells; a fix that slipped has one state, and "being measured" is a line, not a tile. */}
        {saved && i1 ? (
          <div className="flex flex-col gap-2">
            <section aria-label="This year" className="grid grid-cols-3 rounded-(--radius-md) border border-border bg-surface max-tablet:grid-cols-1">
              <div className="col-span-2 flex flex-col gap-2 border-r border-border-subtle p-5 max-tablet:col-span-full max-tablet:border-r-0 max-tablet:border-b">
                {/* "verified" is the fix's state; the stop is said once, on the fix's row below. */}
                <span className="flex items-center gap-1.5 type-label-12 text-ok-fg">
                  <Check aria-hidden className="size-(--icon-sm)" />
                  Verified
                </span>
                <ValueFigure m={moneyOf(saved, facts)} id={saved.id} size="lg" money />
                <span className="type-copy-13 text-text-2 tabular">
                  likely <Fact f={i1.elecLow} /> to <Fact f={i1.elecHigh} />
                  &nbsp;kWh of electricity · <Fact f={i1.shareLow} /> to <Fact f={i1.shareHigh} />
                  &nbsp;% of the Lecture Hall&rsquo;s cooling
                </span>
              </div>
              <div className="flex flex-col gap-2 p-5">
                <span className="flex items-center gap-1.5 type-label-12 text-text-2">
                  <Check aria-hidden className="size-(--icon-sm)" />
                  Faults stopped
                </span>
                <span className="type-heading-20 text-text tabular">{stopped.length}</span>
                <span className="type-copy-13 text-text-2">Waste that ended; no saving claimed.</span>
              </div>
            </section>
            <p className="flex items-center gap-1.5 type-copy-13 text-text-2">
              <Clock aria-hidden className="size-(--icon-sm) text-text-3" />
              {approved ? (
                <span data-planned="">
                  Being measured: empty rooms at 28&nbsp;°C on break days, first result {first ? onDay(first) : "after the next break"}.
                </span>
              ) : (
                "Being measured: nothing yet."
              )}
            </p>
          </div>
        ) : null}

        <Section
          title="Fixes"
          info={
            <InfoMark label="How a fix is measured">
              Barid compares each day after a fix with what the building would have used on the same kind of day, in the same weather. A saving counts once its{" "}
              <Term k="likely range">likely range</Term> stays above zero.
            </InfoMark>
          }
        >
          <ul className="overflow-hidden rounded-(--radius-md) border border-border bg-surface">
            {saved && i1 ? (
              <li className="flex flex-col gap-2 px-4 py-3.5">
                <div className="flex items-start gap-3">
                  {stoppedFix ? (
                    <TriangleAlert aria-hidden className="mt-0.5 size-(--icon) shrink-0 text-waste-fg" />
                  ) : (
                    <Check aria-hidden className="mt-0.5 size-(--icon) shrink-0 text-ok-fg" />
                  )}
                  <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                    <Link to={`/findings/${saved.id}/review?from=savings`} className="type-label-14 text-text hover:underline">
                      {saved.title}
                    </Link>
                    <span className="type-copy-12 text-text-2">
                      Lecture Hall · {holdRooms} first-floor rooms · measured {day(new Date(i1.start.text))} to {dayYear(new Date(i1.end.text))}
                    </span>
                  </div>
                  <Chip tone="ok">Verified</Chip>
                </div>
                <div className="pl-7">
                  <ValueFigure m={moneyOf(saved, facts)} id={saved.id} size="sm" />
                </div>
                {stoppedFix ? <StoppedLine cs={cs} from="savings" className="pl-7 type-copy-13 text-text-2" /> : null}
              </li>
            ) : null}
            {breakFix ? (
              <li className="flex flex-col gap-2 border-t border-border-subtle px-4 py-3.5">
                <div className="flex items-start gap-3">
                  <Clock aria-hidden className="mt-0.5 size-(--icon) shrink-0 text-text-2" />
                  <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                    <Link to={`/findings/${breakFix.id}/review`} className="type-label-14 text-text hover:underline">
                      Empty rooms at 28&nbsp;°C on break days
                    </Link>
                    <span className="type-copy-12 text-text-2">Lecture Hall · {approved ? "approved" : "waiting for your decision"}</span>
                  </div>
                  {approved ? <Chip tone="accent">Measuring</Chip> : <Chip tone="neutral">Proposed</Chip>}
                </div>
                <div className="flex flex-wrap items-baseline gap-x-6 gap-y-1 pl-7">
                  <ValueFigure m={moneyOf(breakFix, facts)} id={breakFix.id} size="sm" />
                </div>
              </li>
            ) : null}
          </ul>
        </Section>

        <Section
          title="Faults that stopped"
          info={
            <InfoMark label="Why these are not savings">
              Each figure is the agent&rsquo;s estimate of what the fault wasted while it ran, not measured against days without it.
            </InfoMark>
          }
        >
          <ul className="overflow-hidden rounded-(--radius-md) border border-border bg-surface">
            {stopped.map((r, i) => (
              <RegisterRowItem key={r.finding.id} row={r} first={i === 0} from="savings" />
            ))}
          </ul>
        </Section>

        <Section
          title="How the figures are worked out"
          right={
            <Link to="/settings#prices" className="type-label-13 text-text-2 hover:text-text">
              Change the rate or currency
            </Link>
          }
        >
          <dl
            id="assumptions"
            className="grid grid-cols-[minmax(0,14rem)_1fr] gap-x-6 gap-y-3 rounded-(--radius-md) border border-border bg-surface p-5 type-copy-13 max-tablet:grid-cols-1 max-tablet:gap-y-1"
          >
            <dt className="text-text-2">Energy</dt>
            <dd className="text-text">
              The meters measure cooling. Barid shows it as the electricity the cooling plant used to make it, at {a.plantKwPerTr} kW per ton of cooling.
            </dd>
            <dt className="text-text-2">Carbon</dt>
            <dd className="text-text">{a.grid} kg CO₂ per kWh of electricity.</dd>
            <dt className="text-text-2">Money</dt>
            <dd className="flex flex-col gap-1 text-text">
              <span>
                At <RateWords tariff={a.tariff} custom={tariff !== null} />.{" "}
                <Link to="/settings#prices" className="text-text-2 underline decoration-dotted underline-offset-2 hover:text-text">
                  Use your own rate
                </Link>
              </span>
              {i1 ? (
                <span className="type-copy-12 text-text-2">
                  Sensitivity, not a quote: at half the rate the saving is <Money f={i1.qarHalf} />; at double, <Money f={i1.qarDouble} />.
                </span>
              ) : null}
            </dd>
            <dt className="text-text-2">Data</dt>
            <dd className="flex items-center gap-1.5 text-text">
              <FlaskConical aria-hidden className="size-(--icon-sm) text-text-3" />
              Demo data: a simulated campus.{" "}
              <Link to="/help#data" className="text-text-2 underline decoration-dotted underline-offset-2 hover:text-text">
                About the data
              </Link>
            </dd>
          </dl>
          <Disclosure summary="Sources, as Barid's data records them">
            <p className="mt-2 max-w-(--measure) type-copy-12 text-text-2">{a.text}</p>
          </Disclosure>
        </Section>
      </div>
    </div>
  );
}

/** The hotel has no meter history: nothing is measured there, and the page says so. */
function HotelSavings() {
  const navigate = useNavigate();
  // An empty page is a finished one: it reads no figures, so it marks itself ready.
  const onScreen = useContext(ScreenContext);
  useLayoutEffect(() => {
    if (onScreen) setReady(true);
  }, [onScreen]);
  return (
    <EmptyState
      className="flex-1"
      level={1}
      alert={false}
      icon={BedDouble}
      title="Nothing measured at the hotel yet"
      body="The hotel is a hand-made sample with no meter history. Barid needs readings from before and after a change to measure a saving, so this page stays empty until it has them. Tonight's actions say what each one targets."
      action={
        <div className="flex gap-2">
          <Button
            variant="secondary"
            onClick={() => {
              void navigate("/tonight");
            }}
          >
            Open Tonight
          </Button>
          <Button
            variant="ghost"
            onClick={() => {
              setSite("campus");
            }}
          >
            See the campus
          </Button>
        </div>
      }
    />
  );
}

export function Savings() {
  const site = useSite();
  if (site === "hotel") return <HotelSavings />;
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
      <Suspense
        fallback={
          <div className="flex flex-col gap-3 p-6" role="status" aria-busy="true" aria-label="Loading savings">
            <h1 className="sr-only">Savings</h1>
            <Skeleton className="h-8 w-48" />
            <Skeleton className="h-32 w-full" />
          </div>
        }
      >
        <SavingsReady />
      </Suspense>
    </ErrorBoundary>
  );
}
