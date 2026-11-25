import { ArrowRight, ArrowUpRight, Building2, CircleCheck, Snowflake, Zap } from "lucide-react";
import { lazy, Suspense, useMemo, useState, type ReactNode } from "react";
import { Link } from "react-router";

import { QueryInfo } from "@/components/query-info";
import { SeverityBadge } from "@/components/severity";
import { Stat } from "@/components/stat";
import { Card, CardBody, CardFooter, CardHeader } from "@/components/ui/card";
import { Segmented } from "@/components/ui/segmented";
import { Select } from "@/components/ui/select";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/states";
import { ViewHeader } from "@/components/view-header";
import { useCypher, useDataset } from "@/data/hooks";
import { Q } from "@/data/queries";
import { formatCompact, formatDay, formatNumber, parseDay, pluralise } from "@/lib/format";
import { faultHref } from "@/lib/links";
import { num, str, strings } from "@/lib/rows";
import { severityLevel } from "@/lib/severity";
import type { AnnualBuilding, AnnualEnergy, BundleSource } from "@/relate/types";

import { SitePlan, type PlanBuilding, type PlanEnergy, type PlanMode, type PlanPlant } from "./site-plan";

const EnergyChart = lazy(() => import("./charts/energy-chart"));

export default function Overview() {
  const { manifest } = useDataset();
  return (
    <>
      <ViewHeader
        title={manifest?.title ?? "Campus overview"}
        description="A district-cooled campus as a graph: plant, energy transfer stations, air handlers, terminal units, zones and rooms. Counts, faults and the site plan are Cypher queries that Relate just ran in this tab; energy totals were summed by the exporter from every DayProfile in the store."
      />
      <Kpis />
      <div className="mt-4 grid gap-4 xl:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]">
        <SitePlanCard />
        <OpenFaultsCard />
      </div>
      <EnergyCard />
      <AboutCard />
    </>
  );
}

interface Annual {
  entry: AnnualEnergy;
  energy: PlanEnergy;
  byBuilding: Map<string, AnnualBuilding>;
}

/** Kinds the site plan prefers to shade by: the campus is district-cooled. */
const ANNUAL_ORDER = ["chilledwater", "electricity"];

/**
 * The annual energy the site plan shades by: the exporter's year of one meter kind, summed
 * from every DayProfile in the store. The kind with whole-year figures for the most buildings
 * wins; chilled water before electricity on a tie.
 */
function useAnnualEnergy(): Annual | null {
  const { series } = useDataset();
  return useMemo(() => {
    const whole = (a: AnnualEnergy) => a.buildings.filter((b) => b.kwh_per_m2 != null).length;
    const order = (a: AnnualEnergy) => {
      const i = ANNUAL_ORDER.indexOf(kindKey(a.kind));
      return i < 0 ? ANNUAL_ORDER.length : i;
    };
    const entry = [...(series?.annual ?? [])].sort((a, b) => whole(b) - whole(a) || order(a) - order(b))[0];
    if (!entry) return null;
    return {
      entry,
      energy: { label: kindLabel(kindKey(entry.kind)), unit: `${entry.unit}/m²·yr` },
      byBuilding: new Map(entry.buildings.map((b) => [b.id, b])),
    };
  }, [series]);
}

/** Why a building has no annual figure. */
function intensityGap(b: AnnualBuilding | undefined, entry: AnnualEnergy | undefined): string | null {
  if (!b || !entry || b.kwh_per_m2 != null) return null;
  if (b.days < entry.days) return `${formatNumber(b.days)} of ${formatNumber(entry.days)} days metered`;
  return "No floor area";
}

function Kpis() {
  const overview = useCypher(Q.overview.statement, Q.overview.defaults);
  const savings = useCypher(Q.savings.statement, Q.savings.defaults);
  const faults = useCypher(Q.faults.statement, Q.faults.defaults);
  const plan = useCypher(Q.sitePlan.statement, Q.sitePlan.defaults);
  const { manifest } = useDataset();
  const row = overview.result?.rows[0];
  const saved = savings.result?.rows[0];
  const verified = (num(saved?.outcomes) ?? 0) > 0;
  const compliant = verified && num(saved?.compliant) === num(saved?.outcomes);
  const open = (faults.result?.rows ?? []).filter((r) => r.status === "open");
  const levels = ["critical", "high", "medium", "low"]
    .map((level) => [level, open.filter((r) => severityLevel(num(r.severity)) === level).length] as const)
    .filter(([, n]) => n > 0);
  const area = (plan.result?.rows ?? []).reduce((sum, r) => sum + (num(r.area) ?? 0), 0);
  const labels = manifest?.counts.labels ?? {};
  const equipment = ["AHU", "VAV", "FCU", "ETS", "Chiller"].filter((l) => labels[l]).map((l) => `${String(labels[l])} ${l}`);

  if (overview.error) return <ErrorState title="The campus counts did not load" error={overview.error} />;
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
      <Stat
        label="Buildings"
        value={formatNumber(num(row?.buildings))}
        detail={area ? `${formatNumber(area)} m² floor area` : " "}
        loading={overview.loading}
        info={<QueryInfo query={Q.overview} state={overview} />}
      />
      <Stat
        label="Zones"
        value={formatNumber(num(row?.zones))}
        detail={pluralise(num(row?.rooms) ?? 0, "room")}
        loading={overview.loading}
        info={<QueryInfo query={Q.overview} state={overview} />}
      />
      <Stat
        label="Cooling equipment"
        value={formatNumber(num(row?.equipment))}
        detail={equipment.join(" · ") || " "}
        loading={overview.loading}
        info={<QueryInfo query={Q.overview} state={overview} />}
      />
      <Stat
        label="Open faults"
        value={formatNumber(num(row?.open_faults))}
        tone={(num(row?.open_faults) ?? 0) > 0 ? "critical" : "default"}
        detail={levels.length ? levels.map(([level, n]) => `${String(n)} ${level}`).join(" · ") : "None open"}
        loading={overview.loading}
        info={<QueryInfo query={Q.overview} state={overview} />}
      />
      <Stat
        className="col-span-2 md:col-span-1"
        label="Verified savings"
        value={verified ? formatCompact(num(saved?.kwh_elec)) : "–"}
        unit={verified ? "kWh elec." : undefined}
        tone={compliant ? "good" : "default"}
        detail={
          verified
            ? `${formatNumber(num(saved?.tco2), 1)} tCO₂ · ${compliant ? `${formatNumber(num(saved?.qar))} QAR, illustrative` : "not G14-compliant"}`
            : "No verified outcome yet"
        }
        loading={savings.loading}
        info={<QueryInfo query={Q.savings} state={savings} />}
      />
    </div>
  );
}

function SitePlanCard() {
  const [mode, setMode] = useState<PlanMode>("faults");
  const annual = useAnnualEnergy();
  const plan = useCypher(Q.sitePlan.statement, Q.sitePlan.defaults);
  const plants = useCypher(Q.plants.statement, Q.plants.defaults);

  const buildings = useMemo<PlanBuilding[]>(
    () =>
      (plan.result?.rows ?? []).flatMap((r) => {
        const id = str(r.id);
        const lon = num(r.lon);
        const lat = num(r.lat);
        if (!id || lon == null || lat == null) return [];
        const year = annual?.byBuilding.get(id);
        return [
          {
            id,
            name: str(r.name) ?? id,
            use: str(r.use),
            area: num(r.area),
            lon,
            lat,
            intensity: year?.kwh_per_m2 ?? null,
            intensityGap: intensityGap(year, annual?.entry),
            openFaults: num(r.open_faults) ?? 0,
          },
        ];
      }),
    [plan.result, annual],
  );
  const plantList = useMemo<PlanPlant[]>(
    () =>
      (plants.result?.rows ?? []).flatMap((r) => {
        const id = str(r.id);
        const lon = num(r.lon);
        const lat = num(r.lat);
        if (!id || lon == null || lat == null) return [];
        return [{ id, name: str(r.name) ?? id, capacityTr: num(r.capacity_tr), lon, lat, buildings: strings(r.buildings) }];
      }),
    [plants.result],
  );
  const unplaced = (plan.result?.rows.length ?? 0) - buildings.length;
  const window = annual
    ? `${formatDay(annual.entry.start)} to ${formatDay(annual.entry.end)} (${formatNumber(annual.entry.days)} days)`
    : null;

  return (
    <Card>
      <CardHeader
        title="Site plan"
        description={
          mode === "faults"
            ? "Buildings sized by floor area, shaded by open faults in their zones. Select one to open it on the topology."
            : annual && window
              ? `${annual.energy.label} per m² of floor area, ${window}: every DayProfile in the store, summed by the exporter. A building is shaded only when its meters cover the whole window.`
              : "No meter in this bundle has daily data for a building."
        }
        actions={
          <>
            <Segmented<PlanMode>
              label="Colour buildings by"
              size="sm"
              value={mode}
              onChange={setMode}
              options={[
                { value: "faults", label: "Open faults" },
                { value: "energy", label: "Energy use" },
              ]}
            />
            <QueryInfo query={Q.sitePlan} state={plan} />
          </>
        }
      />
      <CardBody>
        {plan.error ? (
          <ErrorState title="The site plan did not load" error={plan.error} />
        ) : plan.loading || plants.loading ? (
          <Skeleton className="aspect-[800/420] w-full rounded-md" />
        ) : buildings.length ? (
          <SitePlan buildings={buildings} plants={plantList} mode={mode} energy={annual?.energy ?? null} />
        ) : (
          <EmptyState icon={<Building2 />} title="No building locations in this store">
            The site plan needs a <code className="font-mono text-xs">loc</code> point on each Building.
          </EmptyState>
        )}
        {unplaced > 0 ? (
          <p className="mt-2 text-xs text-fg-3">{pluralise(unplaced, "building")} without a location are not drawn.</p>
        ) : null}
      </CardBody>
      {buildings.length ? (
        <div className="scrollbar-thin overflow-x-auto border-t border-border">
          <table className="w-full min-w-[480px] text-sm">
            <caption className="sr-only">Buildings on the site plan</caption>
            <thead className="text-xs text-fg-3">
              <tr className="[&>th]:px-4 [&>th]:py-2 [&>th]:text-left [&>th]:font-medium [&>th]:whitespace-nowrap">
                <th scope="col">Building</th>
                <th scope="col">Use</th>
                <th scope="col" className="!text-right">
                  Floor area
                </th>
                <th scope="col" className="!text-right">
                  {annual ? (
                    <>
                      {annual.energy.label}, {annual.energy.unit}
                      <span className="block font-normal">{window}</span>
                    </>
                  ) : (
                    "Energy use"
                  )}
                </th>
                <th scope="col" className="!text-right">
                  Open faults
                </th>
              </tr>
            </thead>
            <tbody className="tabular [&_td]:whitespace-nowrap">
              {buildings.map((b) => (
                <tr key={b.id} className="border-t border-border [&>td]:px-4 [&>td]:py-2">
                  <td className="font-medium text-fg">{b.name}</td>
                  <td className="text-fg-2 capitalize">{b.use?.replaceAll("_", " ") ?? "–"}</td>
                  <td className="text-right text-fg-2">{b.area ? `${formatNumber(b.area)} m²` : "–"}</td>
                  <td className="text-right text-fg-2">
                    {b.intensity != null ? formatNumber(b.intensity) : <span className="text-xs text-fg-3">{b.intensityGap ?? "–"}</span>}
                  </td>
                  <td className="text-right text-fg">{formatNumber(b.openFaults)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </Card>
  );
}

function OpenFaultsCard() {
  const faults = useCypher(Q.faults.statement, Q.faults.defaults);
  const open = (faults.result?.rows ?? []).filter((r) => r.status === "open");
  return (
    <Card className="flex flex-col">
      <CardHeader
        title="Open faults"
        description="Most severe first, from the portable rule engine."
        actions={<QueryInfo query={Q.faults} state={faults} />}
      />
      <div className="flex-1">
        {faults.error ? (
          <ErrorState title="Faults did not load" error={faults.error} />
        ) : faults.loading ? (
          <div className="flex flex-col gap-3 px-4 pb-4">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-14 w-full rounded-md" />
            ))}
          </div>
        ) : open.length ? (
          <ul className="divide-y divide-border border-t border-border">
            {open.slice(0, 6).map((r) => {
              const id = str(r.id) ?? "";
              const zones = Array.isArray(r.zones) ? r.zones.length : 0;
              return (
                <li key={id}>
                  <Link to={faultHref(id)} className="flex flex-col gap-1.5 px-4 py-3 transition-colors hover:bg-surface-2">
                    <span className="flex items-center justify-between gap-3">
                      <SeverityBadge score={num(r.severity)} />
                      <span className="text-xs text-fg-3 tabular">
                        {formatDay(num(r.detected_ms) != null ? new Date(num(r.detected_ms) ?? 0).toISOString() : null)}
                      </span>
                    </span>
                    <span className="text-sm font-medium text-fg">{str(r.rule) ?? str(r.code)}</span>
                    <span className="truncate text-xs text-fg-3">
                      {str(r.equipment_name) ?? str(r.equipment)}
                      {zones ? ` · symptoms in ${pluralise(zones, "zone")}` : ""}
                    </span>
                  </Link>
                </li>
              );
            })}
          </ul>
        ) : (
          <EmptyState icon={<CircleCheck />} title="No open faults">
            {faults.result?.rows.length ? "Every detected fault in this store has been resolved." : "The rule engine has not written any faults into this store yet."}
          </EmptyState>
        )}
      </div>
      <CardFooter>
        <Link to="/faults" className="ml-auto inline-flex items-center gap-1 font-medium text-accent-text hover:underline">
          All faults and judgments <ArrowRight className="size-3.5" />
        </Link>
      </CardFooter>
    </Card>
  );
}

/** "chilled_water", "chilledwater" and "Chilled water" are one kind. */
const kindKey = (kind: string | null) => (kind ?? "other").toLowerCase().replace(/[^a-z]/g, "");
const KIND_LOOK: Record<string, { label: string; icon: ReactNode }> = {
  electricity: { label: "Electricity", icon: <Zap aria-hidden /> },
  chilledwater: { label: "Chilled water", icon: <Snowflake aria-hidden /> },
};
const kindLabel = (key: string) => KIND_LOOK[key]?.label ?? key.charAt(0).toUpperCase() + key.slice(1);
/** kWh_th is thermal energy; say so rather than show the raw unit code. */
const unitLabel = (unit: string | null) => (unit && /_?th$/i.test(unit) ? "kWh (thermal)" : (unit ?? "kWh"));

function EnergyCard() {
  const { series } = useDataset();
  const groups = useCypher(Q.topologyBuildings.statement, Q.topologyBuildings.defaults);
  const kinds = useMemo(() => {
    const keys = [...new Set((series?.meters ?? []).map((m) => kindKey(m.kind)))];
    return keys.sort((a, b) => (KIND_LOOK[a] ? 0 : 1) - (KIND_LOOK[b] ? 0 : 1) || a.localeCompare(b));
  }, [series]);
  const [picked, setKind] = useState<string | null>(null);
  const kind = picked && kinds.includes(picked) ? picked : (kinds[0] ?? "electricity");
  const [building, setBuilding] = useState("all");

  /** Meter target (a building or its transfer station) to building. */
  const owner = useMemo(() => {
    const map = new Map<string, string>();
    for (const r of groups.result?.rows ?? []) {
      const id = str(r.building);
      if (!id) continue;
      map.set(id, id);
      for (const ets of strings(r.ets)) map.set(ets, id);
    }
    return map;
  }, [groups.result]);
  const names = useMemo(
    () => (groups.result?.rows ?? []).flatMap((r) => (str(r.building) ? [{ id: str(r.building) ?? "", name: str(r.name) ?? "" }] : [])),
    [groups.result],
  );

  const { days, unit } = useMemo(() => {
    const totals = new Map<string, number>();
    let found: string | null = null;
    for (const meter of series?.meters ?? []) {
      if (kindKey(meter.kind) !== kind) continue;
      // Building meters only: a plant's own meter would count the same energy twice.
      const buildings = meter.targets.map((t) => owner.get(t)).filter(Boolean);
      if (!buildings.length || (building !== "all" && !buildings.includes(building))) continue;
      found ??= meter.unit;
      for (const [day, kwh] of meter.days) totals.set(day, (totals.get(day) ?? 0) + kwh);
    }
    const list = [...totals.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([day, kwh]) => ({ day, kwh, date: parseDay(day) }));
    return { days: list, unit: unitLabel(found) };
  }, [series, kind, building, owner]);

  const total = days.reduce((sum, d) => sum + d.kwh, 0);
  const first = days[0]?.day;
  const last = days.at(-1)?.day;
  const scope = building === "all" ? "all buildings" : (names.find((n) => n.id === building)?.name ?? building);

  return (
    <Card className="mt-4">
      <CardHeader
        title="Daily metered energy"
        description={
          first && last
            ? `${kindLabel(kind)} for ${scope}, ${formatDay(first)} to ${formatDay(last)}. Pre-aggregated by the exporter from every DayProfile in the store.`
            : "Daily totals per meter."
        }
        actions={
          <>
            {kinds.length > 1 ? (
              <Segmented<string>
                label="Meter"
                size="sm"
                value={kind}
                onChange={setKind}
                options={kinds.map((k) => ({
                  value: k,
                  label: (
                    <>
                      {KIND_LOOK[k]?.icon}
                      {kindLabel(k)}
                    </>
                  ),
                }))}
              />
            ) : null}
            <Select
              label="Building"
              size="sm"
              value={building}
              onChange={setBuilding}
              options={[{ value: "all", label: "All buildings" }, ...names.map((n) => ({ value: n.id, label: n.name }))]}
            />
          </>
        }
      />
      <CardBody>
        {days.length ? (
          <>
            <p className="mb-2 text-xs text-fg-3">
              <span className="text-lg font-semibold text-fg tabular">{formatCompact(total)}</span> {unit} in {pluralise(days.length, "day")}
              {" · "}
              {formatNumber(total / days.length)} {unit} per day on average
            </p>
            <Suspense fallback={<Skeleton className="h-[240px] w-full rounded-md" />}>
              <EnergyChart days={days} unit={unit} label={`${kindLabel(kind)} per day for ${scope}, ${pluralise(days.length, "day")}`} />
            </Suspense>
          </>
        ) : (
          <EmptyState icon={<Zap />} title={`No ${kindLabel(kind).toLowerCase()} meters here`}>
            The bundle has no daily series for this meter type and building.
          </EmptyState>
        )}
      </CardBody>
    </Card>
  );
}

const LICENCE_FROM: Record<string, string> = {
  bundle: "Stated by the store's Bundle node.",
  site: "From the store's Site node; the store has no Bundle node.",
  "export option": "Given when the bundle was exported; the store states none.",
};

function AboutCard() {
  const { manifest, info } = useDataset();
  if (!manifest) return null;
  const { subset, provenance } = manifest;
  const attributions = provenance.attributions ?? [];
  const sources = provenance.sources ?? [];
  return (
    <Card className="mt-4">
      <CardHeader title="About this store" description="What the browser copy holds, where it came from, and how it may be used." as="h2" />
      <CardBody>
        <dl className="grid gap-x-8 gap-y-3 text-sm sm:grid-cols-2 xl:grid-cols-4">
          <About term="Source">
            {provenance.source}
            {manifest.simulated && !/simulat|not measured/i.test(provenance.source) ? " (simulated, not measured)" : ""}
          </About>
          <About term="Licence">
            {provenance.licence}
            {provenance.licence_from ? <span className="mt-0.5 block text-xs text-fg-3">{LICENCE_FROM[provenance.licence_from]}</span> : null}
          </About>
          <About term="Versions">
            Barid {manifest.versions.barid} · schema {manifest.versions.schema} · Relate {manifest.versions.relate}
          </About>
          <About term="Engine">
            {info ? (info.mode === "opfs" ? "OPFS store, opened read-only" : "In-memory store, guarded") : "Loading…"}
          </About>
          {attributions.length ? (
            <About term="Attribution" full>
              <ul className="flex flex-col gap-1 border-l-2 border-border-strong pl-3">
                {attributions.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
              <span className="mt-1 block text-xs text-fg-3">Required by the licences of the datasets below.</span>
            </About>
          ) : null}
          {sources.length ? (
            <About term="Built from" full>
              <ul className="flex flex-col gap-2">
                {sources.map((s) => (
                  <SourceItem key={s.id} source={s} />
                ))}
              </ul>
            </About>
          ) : null}
          <About term="Exported subset" wide>
            All {formatNumber(subset.core.exported)} topology, fault and ledger entities; {formatNumber(subset.points.exported)} of{" "}
            {formatNumber(subset.points.total)} telemetry points; {formatNumber(subset.day_profiles.exported)} of{" "}
            {formatNumber(subset.day_profiles.total)} day profiles (the {subset.day_profiles.days_per_meter} most recent per meter), to keep the
            browser load fast.
          </About>
          <About term="Bundle digest" wide>
            <span className="font-mono text-xs break-all text-fg-2">{manifest.digest}</span>
          </About>
        </dl>
      </CardBody>
    </Card>
  );
}

function SourceItem({ source }: { source: BundleSource }) {
  if (source.kind === "file") {
    return (
      <li>
        <span className="font-mono text-xs break-all text-fg-2">{source.id}</span>
        <span className="ml-2 text-xs text-fg-3">authored by Barid</span>
      </li>
    );
  }
  return (
    <li>
      <span className="font-medium">
        {source.homepage ? (
          <a href={source.homepage} target="_blank" rel="noreferrer" className="inline-flex items-center gap-0.5 text-accent-text hover:underline">
            {source.title ?? source.id}
            <ArrowUpRight className="size-3" aria-hidden />
          </a>
        ) : (
          (source.title ?? source.id)
        )}
      </span>
      <span className="ml-2 text-xs text-fg-3">
        {source.id}
        {source.licence ? ` · ${source.licence}` : ""}
      </span>
      {source.citation ? <span className="mt-0.5 block text-xs text-fg-2">{source.citation}</span> : null}
    </li>
  );
}

function About({ term, children, wide = false, full = false }: { term: string; children: React.ReactNode; wide?: boolean; full?: boolean }) {
  return (
    <div className={full ? "sm:col-span-2 xl:col-span-4" : wide ? "sm:col-span-2" : undefined}>
      <dt className="text-xs text-fg-3">{term}</dt>
      <dd className="mt-0.5 text-fg">{children}</dd>
    </div>
  );
}
