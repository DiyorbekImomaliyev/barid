import { ArrowDown, ArrowRight, ChevronDown, CircleAlert, CircleCheck, FlaskConical, TrendingDown } from "lucide-react";
import { Collapsible } from "radix-ui";
import { lazy, Suspense, useMemo, type ReactNode } from "react";
import { Link } from "react-router";

import { EntityLink } from "@/components/entity";
import { QueryInfo } from "@/components/query-info";
import { SampleHint } from "@/components/sample-hint";
import { Stat } from "@/components/stat";
import { Badge } from "@/components/ui/badge";
import { Card, CardBody, CardFooter, CardHeader } from "@/components/ui/card";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/states";
import { VerdictIcon } from "@/components/verdict";
import { ViewHeader } from "@/components/view-header";
import { useCypher, useDataset } from "@/data/hooks";
import { Q } from "@/data/queries";
import { cn } from "@/lib/cn";
import { formatDay, formatNumber, parseDay, pluralise } from "@/lib/format";
import { energyUnit, formatFactor, G14_HOURLY, VERDICT_SURFACE, VERDICT_TEXT, verdictLook } from "@/lib/outcome";
import { num, str, strings, type WireMap } from "@/lib/rows";

import type { MvDay } from "./charts/mv-chart";

const MvChart = lazy(() => import("./charts/mv-chart"));

export default function Savings() {
  const { series } = useDataset();
  const outcomes = useCypher(Q.outcomes.statement, Q.outcomes.defaults);
  const outcome = outcomes.result?.rows[0];
  const days = useMemo<MvDay[]>(() => (series?.mv ?? []).map((p) => ({ ...p, date: parseDay(p.day) })), [series]);

  const unit = energyUnit(str(outcome?.unit));
  const reportingStart = str(outcome?.reporting_start) ?? str(outcome?.applied_on);
  const reportingEnd = str(outcome?.reporting_end);
  const split = reportingStart ? parseDay(reportingStart) : null;
  const lo = num(outcome?.ci_low);
  const hi = num(outcome?.ci_high);
  const confidence = num(outcome?.confidence);
  const level = confidence == null ? "the stated" : `${formatNumber(confidence * 100)} %`;
  const thermal = num(outcome?.plant_kw_per_tr) != null;
  const info = <QueryInfo query={Q.outcomes} state={outcomes} />;

  return (
    <>
      <ViewHeader
        title="Savings"
        description="Measurement and verification: what the meter recorded after an intervention, against a baseline model of what it would have recorded without one."
      />
      {outcomes.error ? (
        <Card>
          <ErrorState title="Outcomes did not load" error={outcomes.error} />
        </Card>
      ) : !outcomes.loading && !outcome ? (
        <Card>
          <EmptyState icon={<TrendingDown />} title="No verified outcomes in this store" action={<SampleHint what="a verified outcome" />}>
            An outcome appears once an approved intervention has been measured against its baseline.
          </EmptyState>
        </Card>
      ) : (
        <>
          {outcome ? <VerdictPanel outcome={outcome} info={info} /> : <Skeleton className="mb-4 h-28 w-full rounded-lg" />}

          <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
            <Stat
              label="Energy avoided"
              value={formatNumber(num(outcome?.saved_kwh))}
              unit={unit}
              tone="good"
              loading={outcomes.loading}
              detail={lo != null && hi != null ? `${formatNumber(lo)} to ${formatNumber(hi)} ${unit} at ${level}` : " "}
              info={info}
            />
            <Stat
              label={thermal ? "Plant electricity avoided" : "Electricity avoided"}
              value={formatNumber(num(outcome?.saved_kwh_elec))}
              unit="kWh"
              loading={outcomes.loading}
              detail={thermal ? `At ${formatFactor(num(outcome?.plant_kw_per_tr))} kW/TR of cooling` : "Metered electricity, no thermal step"}
              info={info}
            />
            <Stat
              label="Emissions avoided"
              value={formatNumber(num(outcome?.saved_tco2), 2)}
              unit="tCO₂"
              loading={outcomes.loading}
              detail={`At ${formatFactor(num(outcome?.grid_kgco2_per_kwh))} kgCO₂ per kWh of grid electricity`}
              info={info}
            />
            <Stat
              label="Value, illustrative"
              value={formatNumber(num(outcome?.saved_qar))}
              unit="QAR"
              loading={outcomes.loading}
              detail={`At an illustrative ${formatFactor(num(outcome?.tariff_qar_per_kwh))} QAR/kWh`}
              info={info}
            />
          </div>

          {outcome ? <ImpactChain outcome={outcome} /> : null}

          <Card className="mt-4">
            <CardHeader
              title="Metered energy against the adjusted baseline"
              description={
                str(outcome?.meter)
                  ? `Daily ${thermal ? "chilled-water (thermal) energy" : "electricity"} on meter ${str(outcome?.meter) ?? ""}, in ${unit}, ${formatDay(days[0]?.day)} to ${formatDay(days.at(-1)?.day)}. Where the metered line runs below the baseline, energy was avoided.`
                  : "Daily metered energy against the baseline model."
              }
            />
            <CardBody>
              {days.length ? (
                <>
                  <Legend
                    band={days.some((d) => d.lower != null && d.upper != null)}
                    split={split != null && days[0] != null && split > days[0].date}
                  />
                  <Suspense fallback={<Skeleton className="h-[340px] w-full rounded-md" />}>
                    <MvChart
                      days={days}
                      intervention={split}
                      unit={unit}
                      label={`Metered and baseline ${unit} per day, ${formatDay(days[0]?.day)} to ${formatDay(days.at(-1)?.day)}; the reporting period starts ${formatDay(reportingStart)}. The data table below lists every day.`}
                    />
                  </Suspense>
                </>
              ) : (
                <EmptyState icon={<TrendingDown />} title="No M&V series in this bundle">
                  The outcome is in the store, but the bundle has no daily baseline series to chart. Export it with{" "}
                  <code className="font-mono text-xs">barid export --mv-series</code>.
                </EmptyState>
              )}
            </CardBody>
            {days.length ? <DataTable days={days} split={split} unit={unit} /> : null}
          </Card>

          {outcome ? (
            <div className="mt-4 grid gap-4 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
              <Method outcome={outcome} days={days} reporting={[reportingStart, reportingEnd]} unit={unit} />
              <Card>
                <CardHeader title="What was done" description="The intervention this outcome verifies." />
                <CardBody>
                  {str(outcome.title) ? <p className="text-sm font-medium text-fg">{str(outcome.title)}</p> : null}
                  <p className={cn("text-sm", str(outcome.title) ? "mt-1 text-fg-2" : "text-fg")}>{str(outcome.action)}</p>
                  <dl className="mt-4 grid gap-y-3 text-sm">
                    <Field term="Applied">{formatDay(str(outcome.applied_on))}</Field>
                    <Field term="To">{strings(outcome.applied_to).join(", ") || "–"}</Field>
                    <Field term="Metered on">{str(outcome.meter) ? <EntityLink id={str(outcome.meter) ?? ""} /> : "–"}</Field>
                  </dl>
                </CardBody>
                <CardFooter>
                  <Link to="/faults" className="ml-auto inline-flex items-center gap-1 font-medium text-accent-text hover:underline">
                    The judgment and evidence behind it <ArrowRight className="size-3.5" />
                  </Link>
                </CardFooter>
              </Card>
            </div>
          ) : null}
        </>
      )}
    </>
  );
}

/** The machine verdict and its reason, first, because every number below is read in its light. */
function VerdictPanel({ outcome, info }: { outcome: WireMap; info: ReactNode }) {
  const look = verdictLook(str(outcome.verdict));
  if (!look) return null;
  return (
    <Card className="mb-4" aria-labelledby="verdict-title">
      <div className="flex items-start gap-3 p-4">
        <span className={cn("flex size-9 shrink-0 items-center justify-center rounded-lg [&_svg]:size-5", VERDICT_SURFACE[look.tone])}>
          <VerdictIcon verdict={str(outcome.verdict)} />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <p className="text-xs text-fg-3">Verdict</p>
            {outcome.simulated === true ? (
              <Badge tone="info">
                <FlaskConical aria-hidden />
                Simulated data
              </Badge>
            ) : null}
          </div>
          <h2 id="verdict-title" className={cn("mt-0.5 text-lg font-semibold", VERDICT_TEXT[look.tone])}>
            {look.label}
          </h2>
          {str(outcome.verdict_reason) ? <p className="mt-1 text-sm text-fg">{str(outcome.verdict_reason)}</p> : null}
          {look.meaning ? <p className="mt-1 text-xs text-fg-3">{look.meaning}</p> : null}
        </div>
        <div className="shrink-0">{info}</div>
      </div>
    </Card>
  );
}

/** Metered saving to plant electricity to CO2 and money: every factor as the Outcome records it. */
function ImpactChain({ outcome }: { outcome: WireMap }) {
  const unit = energyUnit(str(outcome.unit));
  const plant = num(outcome.plant_kw_per_tr);
  return (
    <Card className="mt-4">
      <CardHeader
        title="From the metered saving to CO₂ and money"
        description={
          plant != null
            ? "A chilled-water meter measures thermal energy. It becomes the electricity the cooling plant no longer draws before any CO₂ or money is attached to it."
            : "An electricity saving needs no thermal step: CO₂ and money follow from the metered kWh."
        }
      />
      <CardBody>
        <div className="flex flex-col gap-2 lg:flex-row lg:items-center">
          <ChainNode label="Metered saving" value={formatNumber(num(outcome.saved_kwh))} unit={unit} />
          <ChainEdge>{plant != null ? `at ${formatFactor(plant)} kW/TR` : "no thermal step"}</ChainEdge>
          <ChainNode label={plant != null ? "Plant electricity" : "Electricity"} value={formatNumber(num(outcome.saved_kwh_elec))} unit="kWh" />
          <div className="flex flex-col gap-2 lg:flex-[2]">
            <div className="flex flex-col gap-2 lg:flex-row lg:items-center">
              <ChainEdge>× {formatFactor(num(outcome.grid_kgco2_per_kwh))} kgCO₂/kWh</ChainEdge>
              <ChainNode label="CO₂ avoided" value={formatNumber(num(outcome.saved_tco2), 2)} unit="tCO₂" />
            </div>
            <div className="flex flex-col gap-2 lg:flex-row lg:items-center">
              <ChainEdge>× {formatFactor(num(outcome.tariff_qar_per_kwh))} QAR/kWh</ChainEdge>
              <ChainNode label="Value, illustrative" value={formatNumber(num(outcome.saved_qar))} unit="QAR" />
            </div>
          </div>
        </div>
        {str(outcome.impact_assumptions) ? (
          <div className="mt-4 border-t border-border pt-3">
            <p className="text-xs font-medium text-fg-2">Assumptions and sources</p>
            <p className="mt-1 text-xs leading-relaxed text-fg-3">{str(outcome.impact_assumptions)}</p>
          </div>
        ) : null}
      </CardBody>
    </Card>
  );
}

function ChainNode({ label, value, unit }: { label: string; value: string; unit: string }) {
  return (
    <div className="min-w-0 rounded-md border border-border bg-surface-2/60 px-3 py-2 lg:flex-1">
      <p className="text-xs text-fg-3">{label}</p>
      <p className="mt-0.5 truncate text-lg font-semibold text-fg tabular">
        {value} <span className="text-xs font-normal text-fg-2">{unit}</span>
      </p>
    </div>
  );
}

function ChainEdge({ children }: { children: ReactNode }) {
  return (
    <div className="flex shrink-0 items-center gap-1.5 pl-3 text-xs text-fg-2 tabular lg:flex-col lg:gap-0.5 lg:pl-0">
      <ArrowDown className="size-3.5 text-fg-3 lg:hidden" aria-hidden />
      <span className="whitespace-nowrap">{children}</span>
      <ArrowRight className="hidden size-3.5 text-fg-3 lg:block" aria-hidden />
    </div>
  );
}

function Method({
  outcome,
  days,
  reporting: [from, to],
  unit,
}: {
  outcome: WireMap;
  days: MvDay[];
  reporting: [string | null, string | null];
  unit: string;
}) {
  const inPeriod = days.filter((d) => (!from || d.day >= from) && (!to || d.day <= to));
  const crossCheck = inPeriod.reduce((sum, d) => sum + d.baseline - d.actual, 0);
  const cv = num(outcome.cv_rmse);
  const nmbe = num(outcome.nmbe);
  const fsu68 = num(outcome.fsu_68);
  const truth = num(outcome.true_saved_kwh);
  return (
    <Card>
      <CardHeader title="Method" description="How the avoided energy was measured, and how far to trust it." />
      <CardBody>
        <dl className="grid gap-x-6 gap-y-4 text-sm sm:grid-cols-2">
          <Field term="Method" wide>
            {str(outcome.method) ?? "–"}
          </Field>
          <Field term="Baseline model">{str(outcome.selected_baseline) ?? "–"}</Field>
          <Field term="Saving">
            <span className="tabular">
              {formatNumber(num(outcome.saved_pct), 1)} % of the adjusted baseline ({formatNumber(num(outcome.actual_kwh))} metered against{" "}
              {formatNumber(num(outcome.baseline_kwh))} {unit})
            </span>
          </Field>
          <Field term="Baseline period">
            {formatDay(str(outcome.baseline_start))} to {formatDay(str(outcome.baseline_end))}
          </Field>
          <Field term="Reporting period">
            {formatDay(from)} to {formatDay(to)}
          </Field>
          <Field term="Baseline fit">
            <span className="tabular">
              CV(RMSE) {formatNumber(cv, 1)} % · NMBE {formatNumber(nmbe, 2)} % · R² {formatNumber(num(outcome.r2), 2)}
            </span>
            <Check ok={outcome.baseline_meets_g14 === true}>
              {outcome.baseline_meets_g14 === true ? "Within" : "Outside"} the Guideline 14 hourly limits (CV(RMSE) ≤ {G14_HOURLY.cvRmsePct} %, |NMBE| ≤{" "}
              {G14_HOURLY.nmbePct} %)
            </Check>
          </Field>
          <Field term="Savings uncertainty">
            <span className="tabular">FSU {fsu68 == null ? "–" : `${formatNumber(fsu68 * 100)} %`} at 68 % confidence</span>
            <Check ok={outcome.meets_g14_fsu === true}>
              {outcome.meets_g14_fsu === true ? "Below" : "Not below"} the {G14_HOURLY.fsu68Pct} % Guideline 14 asks for
            </Check>
          </Field>
          <Field term="Cross-check against the series">
            <span className="tabular">
              {inPeriod.length
                ? `${formatNumber(crossCheck)} ${unit}: baseline minus metered, summed over ${pluralise(inPeriod.length, "reporting day")} in the bundle`
                : "No reporting days in the bundle"}
            </span>
          </Field>
          {truth != null ? (
            <Field term="Against the truth (simulation only)">
              <span className="tabular">
                The twin&apos;s counterfactual run saved {formatNumber(truth)} {unit}
              </span>
              <Check ok={outcome.true_in_interval === true}>{outcome.true_in_interval === true ? "Inside" : "Outside"} the measured interval</Check>
            </Field>
          ) : null}
        </dl>
      </CardBody>
    </Card>
  );
}

function Check({ ok, children }: { ok: boolean; children: ReactNode }) {
  return (
    <span className="mt-1 flex items-start gap-1 text-xs text-fg-2">
      {ok ? <CircleCheck className="mt-px size-3.5 shrink-0 text-good-text" aria-hidden /> : <CircleAlert className="mt-px size-3.5 shrink-0 text-warning-text" aria-hidden />}
      <span>{children}</span>
    </span>
  );
}

function Field({ term, children, wide = false }: { term: string; children: ReactNode; wide?: boolean }) {
  return (
    <div className={wide ? "sm:col-span-2" : undefined}>
      <dt className="text-xs text-fg-3">{term}</dt>
      <dd className="mt-1 text-fg">{children}</dd>
    </div>
  );
}

function Legend({ band, split }: { band: boolean; split: boolean }) {
  return (
    <ul className="mb-3 flex flex-wrap items-center gap-x-5 gap-y-1.5 text-xs text-fg-2" aria-label="Legend">
      <li className="flex items-center gap-2">
        <svg width="22" height="8" aria-hidden>
          <line x1="0" y1="4" x2="22" y2="4" stroke="var(--series-metered)" strokeWidth="2.5" />
        </svg>
        Metered
      </li>
      <li className="flex items-center gap-2">
        <svg width="22" height="8" aria-hidden>
          <line x1="0" y1="4" x2="22" y2="4" stroke="var(--series-baseline)" strokeWidth="2" strokeDasharray="5 4" />
        </svg>
        Adjusted baseline
      </li>
      {band ? (
        <li className="flex items-center gap-2">
          <span className="h-2.5 w-5 rounded-[2px]" style={{ background: "color-mix(in oklab, var(--series-baseline) 22%, transparent)" }} />
          Baseline uncertainty band
        </li>
      ) : null}
      {split ? (
        <li className="flex items-center gap-2">
          <svg width="10" height="14" aria-hidden>
            <line x1="5" y1="0" x2="5" y2="14" stroke="var(--fg-2)" strokeWidth="1.25" strokeDasharray="2 3" />
          </svg>
          Reporting period starts
        </li>
      ) : null}
    </ul>
  );
}

function DataTable({ days, split, unit }: { days: MvDay[]; split: Date | null; unit: string }) {
  return (
    <Collapsible.Root className="border-t border-border">
      <Collapsible.Trigger className="group flex w-full cursor-pointer items-center justify-between gap-2 px-4 py-2.5 text-xs font-medium text-fg-2 hover:text-fg">
        Daily values as a table ({pluralise(days.length, "day")}, {unit})
        <ChevronDown className="size-3.5 transition-transform group-data-[state=open]:rotate-180" aria-hidden />
      </Collapsible.Trigger>
      <Collapsible.Content>
        <div className="scrollbar-thin max-h-96 overflow-auto border-t border-border">
          <table className="w-full min-w-[560px] text-sm">
            <caption className="sr-only">Metered and baseline energy per day, in {unit}</caption>
            <thead className="sticky top-0 bg-surface text-xs text-fg-3 shadow-[0_1px_0_var(--border)]">
              <tr className="[&>th]:px-4 [&>th]:py-2 [&>th]:text-right [&>th]:font-medium [&>th]:whitespace-nowrap">
                <th scope="col" className="!text-left">
                  Day
                </th>
                <th scope="col">Metered, {unit}</th>
                <th scope="col">Baseline, {unit}</th>
                <th scope="col">Avoided, {unit}</th>
                <th scope="col">Band, {unit}</th>
              </tr>
            </thead>
            <tbody className="tabular">
              {days.map((d) => (
                <tr
                  key={d.day}
                  className={`border-t border-border [&>td]:px-4 [&>td]:py-1.5 [&>td]:text-right [&>td]:whitespace-nowrap ${split && d.date >= split ? "" : "text-fg-3"}`}
                >
                  <td className="!text-left">{formatDay(d.day)}</td>
                  <td>{formatNumber(d.actual)}</td>
                  <td>{formatNumber(d.baseline)}</td>
                  <td>{formatNumber(d.baseline - d.actual)}</td>
                  <td>{d.lower != null && d.upper != null ? `${formatNumber(d.lower)} to ${formatNumber(d.upper)}` : "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Collapsible.Content>
    </Collapsible.Root>
  );
}
