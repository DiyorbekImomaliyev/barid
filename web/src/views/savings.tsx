import { ArrowRight, ChevronDown, CircleAlert, CircleCheck, TrendingDown } from "lucide-react";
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
import { ViewHeader } from "@/components/view-header";
import { useCypher, useDataset } from "@/data/hooks";
import { Q } from "@/data/queries";
import { formatDay, formatNumber, parseDay, pluralise } from "@/lib/format";
import { num, str, strings } from "@/lib/rows";

import type { MvDay } from "./charts/mv-chart";

const MvChart = lazy(() => import("./charts/mv-chart"));

/** ASHRAE Guideline 14 daily calibration limits, as `barid.mv` applies them. */
const DAILY_LIMITS = { cvRmse: 25, nmbe: 10 };

export default function Savings() {
  const { series } = useDataset();
  const outcomes = useCypher(Q.outcomes.statement, Q.outcomes.defaults);
  const outcome = outcomes.result?.rows[0];
  const days = useMemo<MvDay[]>(
    () => (series?.mv ?? []).map((p) => ({ ...p, date: parseDay(p.day) })),
    [series],
  );
  const appliedOn = str(outcome?.applied_on) ?? str(outcome?.reporting_start);
  const intervention = appliedOn ? parseDay(appliedOn) : null;
  const reporting = intervention ? days.filter((d) => d.date >= intervention) : [];
  const avoided = reporting.reduce((sum, d) => sum + d.baseline - d.actual, 0);
  const cv = num(outcome?.cv_rmse_pct);
  const nmbe = num(outcome?.nmbe_pct);
  const withinLimits = cv != null && nmbe != null && cv <= DAILY_LIMITS.cvRmse && Math.abs(nmbe) <= DAILY_LIMITS.nmbe;
  const lo = num(outcome?.saved_kwh_lo);
  const hi = num(outcome?.saved_kwh_hi);
  const confidence = num(outcome?.confidence);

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
          <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
            <Stat
              label="Energy avoided"
              value={formatNumber(num(outcome?.saved_kwh))}
              unit="kWh"
              tone="good"
              loading={outcomes.loading}
              detail={lo != null && hi != null ? `${formatNumber(lo)} to ${formatNumber(hi)} at ${formatNumber((confidence ?? 0) * 100)} %` : " "}
              info={<QueryInfo query={Q.outcomes} state={outcomes} />}
            />
            <Stat
              label="Cost avoided"
              value={formatNumber(num(outcome?.saved_qar))}
              unit="QAR"
              loading={outcomes.loading}
              detail={num(outcome?.tariff) != null ? `At ${formatNumber(num(outcome?.tariff), 2)} QAR/kWh, illustrative` : " "}
              info={<QueryInfo query={Q.outcomes} state={outcomes} />}
            />
            <Stat
              label="Emissions avoided"
              value={formatNumber(num(outcome?.saved_tco2), 1)}
              unit="tCO₂"
              loading={outcomes.loading}
              detail={num(outcome?.emission_factor) != null ? `At ${formatNumber(num(outcome?.emission_factor), 2)} kgCO₂/kWh, illustrative` : " "}
              info={<QueryInfo query={Q.outcomes} state={outcomes} />}
            />
            <Stat
              label="Baseline fit"
              value={cv == null ? "–" : `${formatNumber(cv, 1)} %`}
              unit="CV(RMSE)"
              loading={outcomes.loading}
              detail={
                cv == null ? (
                  " "
                ) : (
                  <span className="inline-flex items-center gap-1">
                    {withinLimits ? <CircleCheck className="size-3 text-good-text" aria-hidden /> : <CircleAlert className="size-3 text-serious-text" aria-hidden />}
                    NMBE {formatNumber(nmbe, 2)} %, {withinLimits ? "within" : "outside"} daily limits
                  </span>
                )
              }
              info={<QueryInfo query={Q.outcomes} state={outcomes} />}
            />
          </div>

          <Card className="mt-4">
            <CardHeader
              title="Metered energy against the adjusted baseline"
              description={
                str(outcome?.meter)
                  ? `Daily electricity on meter ${str(outcome?.meter) ?? ""}. Where the metered line runs below the baseline, energy was avoided.`
                  : "Daily metered energy against the baseline model."
              }
            />
            <CardBody>
              {days.length ? (
                <>
                  <Legend />
                  <Suspense fallback={<Skeleton className="h-[340px] w-full rounded-md" />}>
                    <MvChart
                      days={days}
                      intervention={intervention}
                      label={`Metered and baseline energy per day, ${formatDay(days[0]?.day)} to ${formatDay(days.at(-1)?.day)}, intervention on ${formatDay(appliedOn)}. The data table below lists every day.`}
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
            {days.length ? <DataTable days={days} intervention={intervention} /> : null}
          </Card>

          {outcome ? (
            <div className="mt-4 grid gap-4 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
              <Card>
                <CardHeader title="Method" description="How the avoided energy was measured." />
                <CardBody>
                  <dl className="grid gap-x-6 gap-y-4 text-sm sm:grid-cols-2">
                    <Field term="Method" wide>
                      {str(outcome.method) ?? "–"}
                    </Field>
                    <Field term="Baseline period">
                      {formatDay(str(outcome.baseline_start))} to {formatDay(str(outcome.baseline_end))}
                    </Field>
                    <Field term="Reporting period">
                      {formatDay(str(outcome.reporting_start))} to {formatDay(str(outcome.reporting_end))}
                    </Field>
                    <Field term="Fit on the baseline period">
                      <span className="tabular">
                        CV(RMSE) {formatNumber(cv, 1)} % (limit {DAILY_LIMITS.cvRmse} %) · NMBE {formatNumber(nmbe, 2)} % (limit ±{DAILY_LIMITS.nmbe} %)
                      </span>
                    </Field>
                    <Field term="Check against the series">
                      <span className="tabular">
                        {reporting.length
                          ? `${formatNumber(avoided)} kWh: baseline minus metered, summed over ${pluralise(reporting.length, "reporting day")} in the bundle`
                          : "No reporting days in the bundle"}
                      </span>
                    </Field>
                    <Field term="Verdict">
                      <Badge tone={str(outcome.verdict) === "confirmed" ? "good" : "warning"}>{str(outcome.verdict) ?? "–"}</Badge>
                      {confidence != null ? <span className="ml-2 text-fg-2">{formatNumber(confidence * 100)} % confidence</span> : null}
                    </Field>
                    <Field term="Tariff and emission factor">
                      {formatNumber(num(outcome.tariff), 2)} QAR/kWh · {formatNumber(num(outcome.emission_factor), 2)} kgCO₂/kWh
                      <span className="block text-xs text-fg-3">Illustrative values for the sample, not a published tariff.</span>
                    </Field>
                  </dl>
                </CardBody>
              </Card>
              <Card>
                <CardHeader title="What was done" description="The intervention this outcome verifies." />
                <CardBody>
                  <p className="text-sm text-fg">{str(outcome.action)}</p>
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

function Field({ term, children, wide = false }: { term: string; children: ReactNode; wide?: boolean }) {
  return (
    <div className={wide ? "sm:col-span-2" : undefined}>
      <dt className="text-xs text-fg-3">{term}</dt>
      <dd className="mt-1 text-fg">{children}</dd>
    </div>
  );
}

function Legend() {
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
      <li className="flex items-center gap-2">
        <span className="h-2.5 w-5 rounded-[2px]" style={{ background: "color-mix(in oklab, var(--series-baseline) 22%, transparent)" }} />
        Baseline uncertainty band
      </li>
      <li className="flex items-center gap-2">
        <svg width="10" height="14" aria-hidden>
          <line x1="5" y1="0" x2="5" y2="14" stroke="var(--fg-2)" strokeWidth="1.25" strokeDasharray="2 3" />
        </svg>
        Intervention
      </li>
    </ul>
  );
}

function DataTable({ days, intervention }: { days: MvDay[]; intervention: Date | null }) {
  return (
    <Collapsible.Root className="border-t border-border">
      <Collapsible.Trigger className="group flex w-full cursor-pointer items-center justify-between gap-2 px-4 py-2.5 text-xs font-medium text-fg-2 hover:text-fg">
        Daily values as a table ({pluralise(days.length, "day")})
        <ChevronDown className="size-3.5 transition-transform group-data-[state=open]:rotate-180" aria-hidden />
      </Collapsible.Trigger>
      <Collapsible.Content>
        <div className="scrollbar-thin max-h-96 overflow-auto border-t border-border">
          <table className="w-full min-w-[560px] text-sm">
            <caption className="sr-only">Metered and baseline energy per day</caption>
            <thead className="sticky top-0 bg-surface text-xs text-fg-3 shadow-[0_1px_0_var(--border)]">
              <tr className="[&>th]:px-4 [&>th]:py-2 [&>th]:text-right [&>th]:font-medium [&>th]:whitespace-nowrap">
                <th scope="col" className="!text-left">
                  Day
                </th>
                <th scope="col">Metered, kWh</th>
                <th scope="col">Baseline, kWh</th>
                <th scope="col">Avoided, kWh</th>
                <th scope="col">Band, kWh</th>
              </tr>
            </thead>
            <tbody className="tabular">
              {days.map((d) => (
                <tr
                  key={d.day}
                  className={`border-t border-border [&>td]:px-4 [&>td]:py-1.5 [&>td]:text-right [&>td]:whitespace-nowrap ${intervention && d.date >= intervention ? "" : "text-fg-3"}`}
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
