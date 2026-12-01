import { ArrowLeft, CircleAlert } from "lucide-react";
import { ToggleGroup } from "radix-ui";
import { Suspense, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { useFlags } from "@/app/flags";
import { ErrorBoundary } from "@/components/error-boundary";
import { defaultZone } from "@/components/lanes/build";
import {
  chartLanes,
  compareChoices,
  daily,
  hasHourly,
  measuresFor,
  MEASURE_WORD,
  RANGES,
  zonesWithReadings,
  type Measure,
  type Range,
} from "@/components/lanes/chart-set";
import { EvidenceLanes } from "@/components/lanes/evidence-lanes";
import { Button } from "@/components/ui/button";
import { InfoMark, MenuSelect } from "@/components/ui/popover";
import { Segmented } from "@/components/ui/segmented";
import { EmptyState, Skeleton } from "@/components/ui/states";
import { useCampus } from "@/data/campus";
import { setViewTime, useNow } from "@/data/time";
import { cn } from "@/lib/cn";

const HERO = "J-3b8f8a29288e";

/** The chart fills the height it has; no empty lower third. */
function useHeight<T extends HTMLElement>(on: boolean) {
  const ref = useRef<T>(null);
  const [h, setH] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const o = new ResizeObserver(() => {
      setH(el.clientHeight);
    });
    o.observe(el);
    return () => {
      o.disconnect();
    };
  }, [on]);
  return [ref, h] as const;
}

/**
 * Charts is the analysis view. Any place, healthy ones too; every row; a second place on the
 * same rows; long ranges by day. Same engine as Explore's strip (which keeps only the short story), same app time and the
 * same selection in the URL (`finding`, `building`, `zone`), plus `range`, `show`, `vs` and `ref`.
 */
function ChartsReady() {
  const cs = useCampus();
  const { data, facts, names } = cs;
  const flags = useFlags();
  const [params, setParams] = useSearchParams();
  const now = useNow(data);
  const set = (patch: Record<string, string | null>) => {
    const n = new URLSearchParams(params);
    for (const [k, v] of Object.entries(patch)) {
      if (v === null) n.delete(k);
      else n.set(k, v);
    }
    setParams(n, { replace: true });
  };

  const fp = params.get("finding");
  const finding = fp === "none" ? null : (cs.needs.find((f) => f.id === (fp ?? HERO)) ?? null);
  const building = params.get("building") ?? finding?.building ?? "QA-DOH-LH";
  const zones = zonesWithReadings(data, building);
  const zp = params.get("zone");
  const zone = zp === "all" ? null : zp && zones.some((z) => z.id === zp) ? zp : finding?.building === building ? (defaultZone(finding.id) ?? null) : null;
  const rp = params.get("range") as Range | null;
  const range: Range = rp && RANGES.some((r) => r.value === rp) ? rp : "break";
  const available = measuresFor(data, building, zone, range);
  const shown = params.get("show");
  const measures = shown === null ? available : available.filter((m) => shown.split(",").includes(m));
  const reference = params.get("ref") !== "0";
  const hourly = !daily(range);
  const choices = compareChoices(data, names, building, hourly ? zone : null, range);
  const vp = params.get("vs");
  const vs = vp && choices.some((c) => c.value === vp) ? vp : null;

  const lanes = available.length ? chartLanes(data, facts, names, { building, zone: hourly ? zone : null, range, measures, reference, finding, vs }) : null;
  const [box, boxH] = useHeight<HTMLElement>(Boolean(lanes));
  const back = new URLSearchParams();
  if (fp) back.set("finding", fp);
  if (zp && zp !== "all") back.set("zone", zp);

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-bg">
      <div className="flex h-(--view-toolbar-h) shrink-0 items-center gap-3 border-b border-border-subtle px-4 max-tablet:h-auto max-tablet:flex-wrap max-tablet:py-2">
        <h1 className="type-heading-16 text-text">Charts</h1>
        <MenuSelect
          label="Building"
          value={building}
          onChange={(v) => {
            set({ building: v, zone: null, show: null, vs: null });
          }}
          items={data.campus.buildings.map((b) => ({ value: b.id, label: b.name, ...(hasHourly(data, b.id) ? {} : { hint: "by day" }) }))}
        />
        {zones.length && hourly ? (
          <MenuSelect
            label="Room group"
            value={zone ?? "all"}
            onChange={(v) => {
              set({ zone: v, show: null, vs: null });
            }}
            items={[{ value: "all", label: "Whole building" }, ...zones.map((z) => ({ value: z.id, label: names.zone(z.id) }))]}
          />
        ) : null}
        <Segmented
          label="Range"
          value={range}
          onChange={(v) => {
            set({ range: v === "break" ? null : v, show: null });
          }}
          items={RANGES}
        />
        <Link
          to={`/explore${back.size ? `?${back.toString()}` : ""}`}
          className="ml-auto inline-flex h-(--control-sm) items-center gap-1.5 rounded-(--radius-md) px-2 type-label-13 text-text-2 hover:bg-hover hover:text-text"
        >
          <ArrowLeft aria-hidden className="size-(--icon)" />
          Explore
        </Link>
      </div>

      {available.length ? (
        <div className="flex shrink-0 flex-wrap items-center gap-3 border-b border-border-subtle px-4 py-2">
          <ToggleGroup.Root
            type="multiple"
            aria-label="Rows"
            value={measures}
            onValueChange={(v) => {
              const next = available.filter((m) => v.includes(m));
              // At least one row stays on: clearing the last one keeps the first.
              const kept = next.length ? next : available.slice(0, 1);
              set({ show: kept.length === available.length ? null : kept.join(",") });
            }}
            className="flex flex-wrap items-center gap-1.5"
          >
            {available.map((m: Measure) => (
              <ToggleGroup.Item
                key={m}
                value={m}
                className={cn(
                  "inline-flex h-(--control-sm) items-center rounded-(--radius-full) border px-3 type-label-13",
                  "border-border text-text-2 hover:text-text data-[state=on]:border-accent data-[state=on]:bg-overlay data-[state=on]:text-text",
                )}
              >
                {MEASURE_WORD[m]}
              </ToggleGroup.Item>
            ))}
          </ToggleGroup.Root>
          {choices.length ? (
            <MenuSelect
              label="Compare with"
              className="ml-auto"
              value={vs ?? "none"}
              onChange={(v) => {
                set({ vs: v === "none" ? null : v });
              }}
              trigger={
                vs ? (
                  <span className="flex items-center gap-1.5 text-text">
                    <span aria-hidden className="inline-block w-3 border-t-2 border-series-3" />
                    {choices.find((c) => c.value === vs)?.label}
                  </span>
                ) : (
                  "Compare"
                )
              }
              items={[{ value: "none", label: "No comparison" }, ...choices]}
            />
          ) : null}
          {hourly ? (
            <button
              type="button"
              aria-pressed={reference}
              onClick={() => {
                set({ ref: reference ? "0" : null });
              }}
              className={cn(
                "inline-flex h-(--control-sm) items-center gap-2 rounded-(--radius-md) px-2 type-label-13 text-text-2 hover:bg-hover hover:text-text aria-pressed:text-text",
                !choices.length && "ml-auto",
              )}
            >
              <span aria-hidden className={cn("inline-block w-4 border-t-2 border-dashed", reference ? "border-series-expected" : "border-border-strong")} />
              Targets
            </button>
          ) : (
            <p className={cn("type-copy-12 text-text-2", !choices.length && "ml-auto")}>By day: cooling only. Hourly readings start 7 Dec.</p>
          )}
        </div>
      ) : null}

      {lanes ? (
        <section ref={box} aria-label="Chart" className="flex min-h-0 flex-1 flex-col overflow-y-auto pr-6">
          <div className="flex h-(--lanes-header-h) shrink-0 items-center gap-2 px-4">
            <h2 className="flex items-center gap-1.5 type-label-14 text-text">
              {vs ? <span aria-hidden className="inline-block w-3 border-t-2 border-series-actual" /> : null}
              {lanes.place}
            </h2>
            {vs ? (
              <span className="flex items-center gap-1.5 type-label-14 text-text-2">
                <span aria-hidden className="inline-block w-3 border-t-2 border-series-3" />
                {choices.find((c) => c.value === vs)?.label}
              </span>
            ) : null}
            <span className="type-copy-12 text-text-2">{hourly ? "hourly" : "daily"}</span>
            <InfoMark label="About this chart">
              <span className="type-copy-13 text-text">{lanes.headline}</span> The same readings as Explore; moving the cursor here moves the app time.
            </InfoMark>
          </div>
          <EvidenceLanes
            key={`${building}-${zone ?? ""}-${range}-${vs ?? ""}`}
            set={lanes}
            tall
            fill={boxH || undefined}
            {...(hourly ? { now: now.t.getTime(), onTime: setViewTime } : {})}
            className="shrink-0 border-t border-border-subtle"
            mode={flags.lanes === "nodata" || flags.lanes === "loading" ? flags.lanes : "ready"}
          />
        </section>
      ) : (
        <EmptyState
          className="flex-1"
          level={2}
          alert={false}
          icon={CircleAlert}
          title={`No hourly readings for ${names.building(building)}`}
          body="The exported hourly readings cover Lecture Hall and Engineering Laboratories. This building has its cooling by day."
          action={
            <Button
              variant="secondary"
              onClick={() => {
                set({ range: "year", show: null });
              }}
            >
              Show 2025 by day
            </Button>
          }
        />
      )}
    </div>
  );
}

function ChartsLoading() {
  return (
    <div className="flex flex-col gap-3 p-4" role="status" aria-busy="true" aria-label="Loading charts">
      <h1 className="sr-only">Charts</h1>
      <Skeleton className="h-6 w-80" />
      <Skeleton className="h-64 w-full" />
    </div>
  );
}

export function Charts() {
  return (
    <ErrorBoundary
      fallback={(e, retry) => (
        <EmptyState
          className="flex-1"
          level={1}
          icon={CircleAlert}
          title="Barid could not load the readings"
          body={`${e.message} Nothing was changed.`}
          action={
            <Button variant="secondary" onClick={retry}>
              Try again
            </Button>
          }
        />
      )}
    >
      <Suspense fallback={<ChartsLoading />}>
        <ChartsReady />
      </Suspense>
    </ErrorBoundary>
  );
}
