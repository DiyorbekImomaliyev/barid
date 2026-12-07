import { ArrowLeft, Printer } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { StoreMoney } from "@/components/finding-card";
import { SavingsChart } from "@/components/savings-chart";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/states";
import { KINDS } from "@/content/help";
import { REPORT_QUERY, useReport, type ReportFit } from "@/data/fields/savings-report";
import { READS, wholeNote, type Coverage, type Fix, type FixSeries, type SavingsData } from "@/data/fields/savings";
import { GLOSSARY } from "@/data/glossary";
import { dayYear, int, isoDay, one, signed, tco2, two } from "@/lib/format";
import type { RunResult } from "@/relate/types";

import "./savings-report.css";

/**
 * The measurement report of one fix, as an energy engineer signs it: the fix and where, the boundary and the meter,
 * the periods, the baseline model and its fit, the adjustments, the saving and its range, what the range means, the
 * honest reading on real meters, the building meter beside it and the days. Under each part, the query or the
 * committed file its figures come from. The browser's own print makes the PDF (`savings-report.css`).
 */

const NBSP = "\u00a0";

/** "41,344 to 44,813". */
const range = (low: number, high: number) => `${signed(low)} to ${signed(high)}`;
const span = (s: readonly [string, string] | null) => (s ? `${dayYear(isoDay(s[0]))} to ${dayYear(isoDay(s[1]))}` : "–");
const words = (id: string) => id.replace(/_/g, " ");
const capital = (s: string) => `${s.charAt(0).toUpperCase()}${s.slice(1)}`;
const shortDigest = (digest: string) => (digest.length > 24 ? `${digest.slice(0, 13)}…${digest.slice(-4)}` : digest);

/** A source as the factor sentence words it, with the bracket its own date closes ("(DC workshop, 2014)") restored. */
const closed = (source: string) => source + ")".repeat(Math.max(0, source.split("(").length - source.split(")").length));

/** The meter's own unit in the product's words: a chilled-water meter counts cooling. */
const unitWords = (unit: string | null) => (unit === "kWh_th" ? "kWh of cooling" : (unit ?? "kWh"));

/** IPMVP's name for each option a plan measures by. */
const OPTION: Readonly<Record<string, string>> = { A: "retrofit isolation, key parameter", B: "retrofit isolation", C: "whole facility", D: "calibrated simulation" };

type Source = { query: string; run: RunResult } | { file: string };

/** Under each part: the catalogue query run on the visitor's copy (with its rows' digest) or the committed file. */
function Sources({ items }: { items: readonly Source[] }) {
  return (
    <p data-source className="type-copy-12 text-text-2">
      Source:{" "}
      {items.map((s, i) => (
        <span key={"query" in s ? s.query : s.file}>
          {i > 0 ? " · " : ""}
          {"query" in s ? (
            <>
              query <span className="type-mono-12 text-text">{s.query}</span> on your copy (<span title={s.run.digest}>{shortDigest(s.run.digest)}</span>)
            </>
          ) : (
            <span className="type-mono-12 text-text">{s.file}</span>
          )}
        </span>
      ))}
    </p>
  );
}

function Part({ id, title, sources, children }: { id: string; title: string; sources: readonly Source[]; children: ReactNode }) {
  return (
    <section aria-labelledby={`report-${id}`} data-part={id} className="flex flex-col gap-2 border-t border-border-subtle pt-4">
      <h2 id={`report-${id}`} className="type-label-14 text-text break-after-avoid">
        {title}
      </h2>
      <dl className="grid grid-cols-[minmax(0,15rem)_1fr] gap-x-6 gap-y-1.5 type-copy-13 max-tablet:grid-cols-1 max-tablet:gap-y-0.5">{children}</dl>
      <Sources items={sources} />
    </section>
  );
}

function Row({ term, children, fact }: { term: string; children: ReactNode; fact?: string }) {
  return (
    <>
      <dt className="text-text-2">{term}</dt>
      <dd className="min-w-0 text-text" data-row={fact}>
        {children}
      </dd>
    </>
  );
}

/** The verdict as recorded, in words, and its reason. */
function Verdict({ verdict, reason }: { verdict: string | null; reason: string | null }) {
  return (
    <>
      <span className="type-label-13">{verdict ? capital(words(verdict)) : "No verdict"}</span>
      {reason ? <span className="block text-text-2">{reason}</span> : null}
    </>
  );
}

/** What a range on real meters says: above zero, or not telling on a real building. */
function realReading(includesZero: boolean) {
  return includesZero ? "Includes zero: on a real building a saving this size could not be told from a normal year." : "Stays above zero.";
}

function TheFix({ fix, fit, runs }: { fix: Fix; fit: ReportFit | null; runs: Runs }) {
  const p = fix.plan;
  return (
    <Part id="fix" title="The fix" sources={[{ query: READS.outcomes, run: runs.outcomes }, ...(fit ? [{ query: REPORT_QUERY, run: runs.fit }] : [])]}>
      <Row term="What was done">{fit?.action ?? fix.title}</Row>
      {fit?.appliedTo.length ? <Row term="Applied to">{fit.appliedTo.join(", ")}</Row> : null}
      <Row term="Plan frozen at approval">
        {p.frozenAt ? `${dayYear(p.frozenAt)} · ` : ""}version {p.version === null ? "–" : String(p.version)} · digest <span className="type-mono-12">{p.digest ?? "–"}</span>
      </Row>
    </Part>
  );
}

function Boundary({ fix, fit, runs }: { fix: Fix; fit: ReportFit | null; runs: Runs }) {
  const p = fix.plan;
  const option = p.option ? `Option ${p.option}${OPTION[p.option] ? `: ${OPTION[p.option] ?? ""}` : ""}` : null;
  return (
    <Part id="boundary" title="Measurement boundary and meter" sources={[{ query: READS.outcomes, run: runs.outcomes }]}>
      {option ? <Row term="IPMVP">{option}</Row> : null}
      <Row term="Meter" fact="meter">
        {fix.meter.words} <span className="type-mono-12 text-text-2">{fix.meter.id}</span>
      </Row>
      {fit?.unit ? <Row term="It counts">{unitWords(fit.unit)}</Row> : null}
      {fix.whole ? (
        <Row term="Measured beside it">
          {fix.whole.meter.words} <span className="type-mono-12 text-text-2">{fix.whole.meter.id}</span>
        </Row>
      ) : null}
    </Part>
  );
}

function Periods({ fix, series, runs }: { fix: Fix; series: FixSeries | undefined; runs: Runs }) {
  const p = fix.plan;
  const stretches = (p.window ?? fix.window ?? "").split(", ").filter(Boolean).map(capital);
  return (
    <Part id="periods" title="Periods" sources={[{ query: READS.outcomes, run: runs.outcomes }, ...(series?.origin ? [{ file: series.origin }] : [])]}>
      <Row term="Baseline" fact="baseline">
        {span(p.baseline)}
      </Row>
      <Row term="Reporting" fact="reporting">
        {span(p.reporting ?? [fix.from, fix.to])}
      </Row>
      <Row term="Window, when the fix acts">{stretches.join("; ") || "–"}</Row>
      {series ? <Row term="Days measured">{int(series.days.length)}</Row> : null}
    </Part>
  );
}

/** The catalogue's words for a column, without "percent" where the figure carries its own % sign. */
function term(fitWords: Readonly<Record<string, string>>, key: string, fallback: string) {
  return (fitWords[key] ?? fallback).replace(/ percent\b/, "");
}

function Model({ fix, fit, fitWords, runs }: { fix: Fix; fit: ReportFit | null; fitWords: Readonly<Record<string, string>>; runs: Runs }) {
  const p = fix.plan;
  return (
    <Part id="model" title="Baseline model and its fit" sources={[...(fit ? [{ query: REPORT_QUERY, run: runs.fit }] : []), { query: READS.outcomes, run: runs.outcomes }]}>
      {fit?.method ? <Row term={term(fitWords, "method", "Baseline and uncertainty method")}>{fit.method}</Row> : null}
      {p.model ? <Row term="Chosen by the plan">{capital(p.model)}</Row> : null}
      {fit?.cvRmse != null ? (
        <Row term={term(fitWords, "cv_rmse", "Baseline CV(RMSE), n - p")} fact="cv_rmse">
          <span className="tabular">{one(fit.cvRmse)}</span>
          {NBSP}%
        </Row>
      ) : null}
      {fit?.nmbe != null ? (
        <Row term={term(fitWords, "nmbe", "Baseline NMBE, n - p")} fact="nmbe">
          <span className="tabular">{two(fit.nmbe)}</span>
          {NBSP}%
        </Row>
      ) : null}
      {fit?.meetsG14 != null ? (
        <Row term={term(fitWords, "baseline_meets_g14", "Baseline within the Guideline 14 hourly limits")} fact="g14">
          {fit.meetsG14 ? "Yes" : "No"}
        </Row>
      ) : null}
      {fit?.fsu68 != null ? (
        <Row term={term(fitWords, "fsu_68", "Fractional savings uncertainty at 68 %")} fact="fsu">
          <span className="tabular">{two(fit.fsu68)}</span>
        </Row>
      ) : null}
      {p.mdsKwh !== null ? (
        <Row term="Smallest saving the baseline year can detect">
          <span className="tabular">{int(p.mdsKwh)}</span>
          {NBSP}
          {unitWords(fit?.unit ?? null)}
        </Row>
      ) : null}
    </Part>
  );
}

function Adjustments({ fix, runs }: { fix: Fix; runs: Runs }) {
  const p = fix.plan;
  const streams = [p.temperature, p.humidity].filter((s): s is string => s !== null);
  return (
    <Part id="adjustments" title="Adjustments" sources={[{ query: READS.outcomes, run: runs.outcomes }]}>
      <Row term="Routine: the baseline follows">{p.features.length ? capital(p.features.join("; ")) : "–"}</Row>
      {streams.length ? (
        <Row term="Weather read from">
          <span className="type-mono-12">{streams.join(", ")}</span>
        </Row>
      ) : null}
      <Row term="Non-routine">None recorded in the plan</Row>
    </Part>
  );
}

function Saving({ fix, fit, coverage, runs }: { fix: Fix; fit: ReportFit | null; coverage: Coverage; runs: Runs }) {
  const level = fit?.confidence ?? fix.plan.confidence;
  const own = coverage.placebo;
  const factors = fit?.factors ?? null;
  return (
    <Part
      id="saving"
      title="The saving"
      sources={[{ query: READS.outcomes, run: runs.outcomes }, ...(fit ? [{ query: REPORT_QUERY, run: runs.fit }] : []), ...(fix.calibrationReport ? [{ file: fix.calibrationReport }] : [])]}
    >
      <Row term="Electricity saved" fact="kwh">
        <span className="tabular">{int(fix.kwh)}</span>
        {NBSP}kWh
      </Row>
      <Row term={level === null ? "Likely range" : `Likely range (${int(level * 100)}${NBSP}%)`} fact="range">
        <span className="tabular">{range(fix.low, fix.high)}</span>
        {NBSP}kWh
      </Row>
      {fit?.saved != null ? (
        <Row term="On the meter" fact="thermal">
          <span className="tabular">{int(fit.saved)}</span>
          {NBSP}
          {unitWords(fit.unit)}
          {fit.low !== null && fit.high !== null ? (
            <>
              , likely <span className="tabular">{range(fit.low, fit.high)}</span>
            </>
          ) : null}
        </Row>
      ) : null}
      {fix.pct === null ? null : (
        <Row term="Share of the meter's cooling in the window">
          <span className="tabular">{one(fix.pct)}</span>
          {NBSP}%
        </Row>
      )}
      <Row term="Verdict" fact="verdict">
        <Verdict verdict={fix.verdict} reason={fix.reason} />
      </Row>
      <Row term="What the range means">
        {GLOSSARY["likely range"]}
        {own ? (
          <span className="block text-text-2">
            Calibrated on the twin&rsquo;s own no-fix units ({words(fix.plan.intervalMethod ?? "–")}): it held their true saving of zero on{" "}
            <span className="tabular">{int(own.covered)}</span> of <span className="tabular">{int(own.units)}</span> (<span className="tabular">{one(own.pct)}</span>
            {NBSP}%).
          </span>
        ) : null}
      </Row>
      {factors?.plantKwPerTr ? (
        <Row term="Cooling to electricity">
          {String(factors.plantKwPerTr.value)} kW per ton{factors.plantKwPerTr.source ? <span className="block text-text-2">{closed(factors.plantKwPerTr.source)}</span> : null}
        </Row>
      ) : null}
      {fit?.tco2 != null ? (
        <Row term="CO₂ avoided">
          {tco2(fit.tco2)}
          {factors ? <span className="block text-text-2">At {String(factors.grid.value)} kg per kWh{factors.grid.source ? `, ${closed(factors.grid.source)}` : ""}</span> : null}
        </Row>
      ) : null}
      {fix.qar === null ? null : (
        <Row term="Money, at the rate shown on Savings">
          about <StoreMoney kwh={fix.kwh} qar={fix.qar} />
        </Row>
      )}
    </Part>
  );
}

function RealMeters({ fix, coverage, proofs, runs }: { fix: Fix; coverage: Coverage; proofs: SavingsData["proofsFigures"]; runs: Runs }) {
  if (fix.realLow === null || fix.realHigh === null) return null;
  return (
    <Part id="real" title={`On real meters: ${fix.meter.words}`} sources={[{ query: READS.outcomes, run: runs.outcomes }, ...(proofs.source ? [{ file: proofs.source }] : [])]}>
      <Row term="Range" fact="real-range">
        <span className="tabular">{range(fix.realLow, fix.realHigh)}</span>
        {NBSP}kWh
      </Row>
      <Row term="Reading" fact="real-reading">
        {realReading(fix.realIncludesZero)}
      </Row>
      <Row term="Calibrated on">
        {coverage.realRangeUnits === null ? "Real meters" : `${int(coverage.realRangeUnits)} real meters`} whose baseline meets Guideline 14
        {proofs.data ? <span className="block text-text-2">{proofs.data}</span> : null}
      </Row>
    </Part>
  );
}

function BuildingMeter({ fix, runs }: { fix: Fix; runs: Runs }) {
  const { whole } = fix;
  if (!whole) return null;
  return (
    <Part id="building" title="At the building meter" sources={[{ query: READS.outcomes, run: runs.outcomes }]}>
      <Row term="Meter">
        {whole.meter.words} <span className="type-mono-12 text-text-2">{whole.meter.id}</span>
      </Row>
      <Row term="Electricity saved" fact="whole-kwh">
        <span className="tabular">{signed(whole.kwh)}</span>
        {NBSP}kWh
        {whole.low !== null && whole.high !== null ? (
          <>
            , likely <span className="tabular">{range(whole.low, whole.high)}</span>
          </>
        ) : (
          ", no calibrated range"
        )}
      </Row>
      <Row term="Verdict">
        <Verdict verdict={whole.verdict} reason={whole.reason} />
      </Row>
      {whole.realLow !== null && whole.realHigh !== null ? (
        <Row term={`On real meters: ${whole.meter.words}`} fact="whole-real">
          <span className="tabular">{range(whole.realLow, whole.realHigh)}</span>
          {NBSP}kWh. {realReading(whole.realIncludesZero)}
        </Row>
      ) : null}
      <Row term="Why the numbers differ">{wholeNote(fix, whole)}</Row>
    </Part>
  );
}

interface Runs {
  outcomes: RunResult;
  fit: RunResult;
}

function Body({ site, fix, data, coverage }: { site: string; fix: Fix; data: SavingsData; coverage: Coverage }) {
  const read = useReport(site, fix.id);
  const series = data.series.get(fix.id);
  if (read.phase === "loading")
    return (
      <div role="status" aria-busy="true" aria-label="Reading the report" className="flex flex-col gap-3">
        <Skeleton className="h-24 w-full" />
        <Skeleton className="h-40 w-full" />
      </div>
    );
  if (read.phase === "error")
    return (
      <p role="alert" className="type-copy-13 text-text">
        {read.error.message}
      </p>
    );
  const { fit, words: fitWords, run } = read.value;
  const runs: Runs = { outcomes: data.runs.outcomes, fit: run };
  return (
    <>
      <TheFix fix={fix} fit={fit} runs={runs} />
      <Boundary fix={fix} fit={fit} runs={runs} />
      <Periods fix={fix} series={series} runs={runs} />
      <Model fix={fix} fit={fit} fitWords={fitWords} runs={runs} />
      <Adjustments fix={fix} runs={runs} />
      <Saving fix={fix} fit={fit} coverage={coverage} runs={runs} />
      <RealMeters fix={fix} coverage={coverage} proofs={data.proofsFigures} runs={runs} />
      <BuildingMeter fix={fix} runs={runs} />
      {series ? (
        <section aria-label="Day by day" data-part="days" className="flex flex-col gap-2 border-t border-border-subtle pt-4 break-inside-avoid">
          <SavingsChart fix={fix} series={series} />
          <Sources items={series.origin ? [{ file: series.origin }] : []} />
        </section>
      ) : null}
    </>
  );
}

const SIMULATED = KINDS.find((k) => k.kind === "Measured in the simulation");

/** The report page: a back link and Print above a light sheet that prints alone. */
export function MeasurementReport({ site, fix, data, coverage, back }: { site: string; fix: Fix; data: SavingsData; coverage: Coverage; back: string }) {
  const p = fix.plan;
  return (
    <div className="min-h-0 flex-1 overflow-y-auto" data-report-page>
      <div className="mx-auto flex max-w-(--content-max) flex-col gap-4 px-6 pt-5 pb-12 max-tablet:px-4">
        <div className="flex flex-wrap items-center justify-between gap-3 print:hidden">
          <Link to={back} className="-ml-1 inline-flex h-7 items-center gap-1 rounded-(--radius-sm) px-1 type-label-13 text-text-2 hover:bg-hover hover:text-text">
            <ArrowLeft aria-hidden className="size-(--icon-sm)" />
            Savings
          </Link>
          <Button
            variant="primary"
            icon={<Printer aria-hidden className="size-(--icon)" />}
            onClick={() => {
              window.print();
            }}
          >
            Print or save as PDF
          </Button>
        </div>
        <article data-report={fix.id} data-theme="light" className="mx-auto flex w-full flex-col gap-5 rounded-(--radius-md) border border-border bg-surface p-8 text-text shadow-e2 max-tablet:p-4">
          <header className="flex flex-col gap-1">
            <p className="type-label-12 text-text-2">
              Measurement and verification report{p.option ? ` · IPMVP Option ${p.option}` : ""}
              {fix.simulated ? " · Simulated" : ""}
            </p>
            <h1 className="type-heading-24 text-balance text-text">{fix.title}</h1>
            <p className="type-copy-13 text-text-2">
              {fix.meter.words} · {span([fix.from, fix.to])}
            </p>
          </header>
          <p data-report-headline className="flex flex-wrap items-baseline gap-x-2">
            <span className="type-heading-24 text-text tabular">
              {int(fix.kwh)}
              {NBSP}kWh
            </span>
            <span className="type-copy-14 text-text-2">
              of electricity saved, likely <span className="tabular text-text">{range(fix.low, fix.high)}</span>
              {NBSP}kWh · {fix.verdict ? capital(words(fix.verdict)) : "No verdict"}
            </span>
          </p>
          <Body site={site} fix={fix} data={data} coverage={coverage} />
          <footer className="flex flex-col gap-1 border-t border-border-subtle pt-4 type-copy-12 text-text-2">
            {fix.simulated && SIMULATED ? <p>Simulated. {SIMULATED.how}</p> : null}
            <p>Made in your browser from your copy of the building graph, {dayYear(new Date())}.</p>
          </footer>
        </article>
      </div>
    </div>
  );
}
