import { ArrowRight, Building2, CircleCheck, Snowflake, Zap } from "lucide-react";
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

import { SitePlan, type PlanBuilding, type PlanMode, type PlanPlant } from "./site-plan";

const EnergyChart = lazy(() => import("./charts/energy-chart"));

export default function Overview() {
  const { manifest } = useDataset();
  return (
    <>
      <ViewHeader
        title={manifest?.title ?? "Campus overview"}
        description="A district-cooled campus as a graph: plant, energy transfer stations, air handlers, terminal units, zones and rooms. Every number on this page is a Cypher query that Relate just ran in this tab."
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

/** The meter kind the site plan shades by: electricity when the bundle has it, else the first kind it has. */
function useEnergyKind(): { kind: string; label: string; params: Record<string, unknown> } {
  const { series } = useDataset();
  return useMemo(() => {
    const kinds = (series?.meters ?? []).map((m) => m.kind).filter((k): k is string => Boolean(k));
    const kind = kinds.find((k) => kindKey(k) === "electricity") ?? kinds[0] ?? "electricity";
    return { kind, label: kindLabel(kindKey(kind)), params: { ...Q.sitePlan.defaults, energy_kind: kind } };
  }, [series]);
}

function Kpis() {
  const overview = useCypher(Q.overview.statement, Q.overview.defaults);
  const savings = useCypher(Q.savings.statement, Q.savings.defaults);
  const faults = useCypher(Q.faults.statement, Q.faults.defaults);
  const energy = useEnergyKind();
  const plan = useCypher(Q.sitePlan.statement, energy.params);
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
  const energy = useEnergyKind();
  const plan = useCypher(Q.sitePlan.statement, energy.params);
  const plants = useCypher(Q.plants.statement, Q.plants.defaults);

  const buildings = useMemo<PlanBuilding[]>(
    () =>
      (plan.result?.rows ?? []).flatMap((r) => {
        const id = str(r.id);
        const lon = num(r.lon);
        const lat = num(r.lat);
        if (!id || lon == null || lat == null) return [];
        const area = num(r.area);
        const kwh = num(r.energy_kwh);
        const days = num(r.energy_days) ?? 0;
        return [
          {
            id,
            name: str(r.name) ?? id,
            use: str(r.use),
            area,
            lon,
            lat,
            eui: area && kwh && days ? (kwh / area / days) * 365 : null,
            energyDays: days,
            openFaults: num(r.open_faults) ?? 0,
          },
        ];
      }),
    [plan.result],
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
  const days = Math.max(0, ...buildings.map((b) => b.energyDays));

  return (
    <Card>
      <CardHeader
        title="Site plan"
        description={
          mode === "faults"
            ? "Buildings sized by floor area, shaded by open faults in their zones. Select one to open it on the topology."
            : `${energy.label} per m², annualised from the ${pluralise(days, "most recent day")} in the bundle.`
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
            <QueryInfo query={Q.sitePlan} params={energy.params} state={plan} />
          </>
        }
      />
      <CardBody>
        {plan.error ? (
          <ErrorState title="The site plan did not load" error={plan.error} />
        ) : plan.loading || plants.loading ? (
          <Skeleton className="aspect-[800/420] w-full rounded-md" />
        ) : buildings.length ? (
          <SitePlan buildings={buildings} plants={plantList} mode={mode} energyLabel={energy.label} />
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
                  {energy.label} use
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
                  <td className="text-right text-fg-2">{b.eui == null ? "–" : `${formatNumber(b.eui)} kWh/m²·yr`}</td>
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

function AboutCard() {
  const { manifest, info } = useDataset();
  if (!manifest) return null;
  const { subset } = manifest;
  return (
    <Card className="mt-4">
      <CardHeader title="About this store" description="What the browser copy holds, and where it came from." as="h2" />
      <CardBody>
        <dl className="grid gap-x-8 gap-y-3 text-sm sm:grid-cols-2 xl:grid-cols-4">
          <About term="Source">
            {manifest.provenance.source}
            {manifest.simulated && !/simulat|not measured/i.test(manifest.provenance.source) ? " (simulated, not measured)" : ""}
          </About>
          <About term="Licence">{manifest.provenance.licence}</About>
          <About term="Versions">
            Barid {manifest.versions.barid} · schema {manifest.versions.schema} · Relate {manifest.versions.relate}
          </About>
          <About term="Engine">
            {info ? (info.mode === "opfs" ? "OPFS store, opened read-only" : "In-memory store, guarded") : "Loading…"}
          </About>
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

function About({ term, children, wide = false }: { term: string; children: React.ReactNode; wide?: boolean }) {
  return (
    <div className={wide ? "sm:col-span-2" : undefined}>
      <dt className="text-xs text-fg-3">{term}</dt>
      <dd className="mt-0.5 text-fg">{children}</dd>
    </div>
  );
}
