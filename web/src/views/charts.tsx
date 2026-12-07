import { ArrowLeft, CircleAlert } from "lucide-react";
import { ToggleGroup } from "radix-ui";
import { Suspense, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { useFlags } from "@/app/flags";
import { ErrorBoundary } from "@/components/error-boundary";
import { daily, MEASURE_WORD, type Measure } from "@/components/lanes/chart-set";
import { EvidenceLanes } from "@/components/lanes/evidence-lanes";
import { Button } from "@/components/ui/button";
import { InfoMark, MenuSelect } from "@/components/ui/popover";
import { Segmented } from "@/components/ui/segmented";
import { EmptyState, Skeleton } from "@/components/ui/states";
import { useScreenReady } from "@/data/fields/today";
import { selectionOf, useCampusCharts, useHotelCharts, type ChartsModel } from "@/data/fields/charts";
import { useSite } from "@/data/prefs";
import { setViewTime, useNow } from "@/data/time";
import { cn } from "@/lib/cn";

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
 * Charts is the analysis view. Any place, healthy ones too; every row; a second place on the same rows; the whole year by
 * day. Same engine as Explore's strip (which keeps only the short story), same app time and the same selection in the
 * URL (`finding`, `building`, `zone`), plus `range`, `show`, `vs` and `ref`. It opens on a finding that is running now.
 */
function ChartsFrame({ model }: { model: ChartsModel }) {
  const flags = useFlags();
  const [params, setParams] = useSearchParams();
  const now = useNow(model.clock);
  const set = (patch: Record<string, string | null>) => {
    const n = new URLSearchParams(params);
    for (const [k, v] of Object.entries(patch)) {
      if (v === null) n.delete(k);
      else n.set(k, v);
    }
    setParams(n, { replace: true });
  };

  const sel = selectionOf(model, params);
  const { finding, building, zone, range, available, measures, reference, vs, choices, day } = sel;
  // A link that names a day puts the shared time on that day; from there the cursor moves as usual.
  useEffect(() => {
    if (day !== null) setViewTime(day);
  }, [day]);
  const hourly = !daily(range);
  const zones = model.zones(building, finding);
  const hotel = model.site === "hotel";
  const lanes = available.length ? model.lanes({ building, zone: hourly ? zone : null, range, measures, reference, finding, vs }) : null;
  const [box, boxH] = useHeight<HTMLElement>(Boolean(lanes));
  const back = new URLSearchParams();
  if (finding) back.set("finding", finding.id);
  if (zone) back.set("zone", zone);
  back.set("site", hotel ? "hotel" : "campus");
  const findings = finding && !model.findings.some((f) => f.id === finding.id) ? [finding, ...model.findings] : model.findings;
  const yearOffered = model.ranges.some((r) => r.value === "year");
  const compared = choices.find((c) => c.value === vs)?.label;

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-bg">
      <div className="flex h-(--view-toolbar-h) shrink-0 items-center gap-3 border-b border-border-subtle px-4 max-tablet:h-auto max-tablet:flex-wrap max-tablet:py-2">
        <h1 className="type-heading-16 text-text">Charts</h1>
        {findings.length ? (
          <MenuSelect
            label="Finding"
            value={finding?.id ?? "none"}
            onChange={(v) => {
              set({ finding: v, building: null, zone: null, range: null, show: null, vs: null, day: null });
            }}
            trigger={<span className="block max-w-56 truncate">{finding?.title ?? "No finding"}</span>}
            items={[{ value: "none", label: "No finding" }, ...findings.map((f) => ({ value: f.id, label: f.title, ...(f.running ? {} : { hint: "ended" }) }))]}
          />
        ) : null}
        {model.buildings.length > 1 ? (
          <MenuSelect
            label="Building"
            value={building}
            onChange={(v) => {
              set({ building: v, zone: null, show: null, vs: null });
            }}
            items={model.buildings.map((b) => ({ value: b.id, label: b.name, ...(b.hourly ? {} : { hint: "by day" }) }))}
          />
        ) : null}
        {zones.length && hourly ? (
          <MenuSelect
            label={hotel ? "Room" : "Room group"}
            value={zone ?? "all"}
            onChange={(v) => {
              set({ zone: v, show: null, vs: null });
            }}
            items={[{ value: "all", label: hotel ? "Whole hotel" : "Whole building" }, ...zones.map((z) => ({ value: z.id, label: z.label }))]}
          />
        ) : null}
        <Segmented
          label="Range"
          value={range}
          onChange={(v) => {
            set({ range: v === model.rangeFor(finding) ? null : v, show: null, day: null });
          }}
          items={model.ranges}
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
                    {compared}
                  </span>
                ) : (
                  "Compare"
                )
              }
              items={[{ value: "none", label: "No comparison" }, ...choices]}
            />
          ) : null}
          {model.hasTargets({ range, measures }) ? (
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
          ) : !hourly ? (
            <p className={cn("type-copy-12 text-text-2", !choices.length && "ml-auto")}>{model.dayNote}</p>
          ) : null}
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
                {compared}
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
          title={`No hourly readings for ${model.placeName(building, zone)}`}
          body={model.emptyBody(building)}
          action={
            yearOffered && range !== "year" ? (
              <Button
                variant="secondary"
                onClick={() => {
                  set({ range: "year", show: null });
                }}
              >
                Show the year by day
              </Button>
            ) : undefined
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

/** Waits for the site's readings and cards, since the page opens on a finding. */
function ChartsOf({ read }: { read: ReturnType<typeof useCampusCharts> }) {
  if (read.phase === "error") throw read.error;
  if (read.phase === "loading") return <ChartsLoading />;
  return <ChartsFrame model={read.value} />;
}

// Ready once the figures are drawn: set after the reads above, so it is the last word on the page's readiness.
function CampusCharts() {
  const read = useCampusCharts();
  useScreenReady(read.phase === "ready");
  return <ChartsOf read={read} />;
}

function HotelCharts() {
  const read = useHotelCharts();
  useScreenReady(read.phase === "ready");
  return <ChartsOf read={read} />;
}

export function Charts() {
  const site = useSite();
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
      <Suspense fallback={<ChartsLoading />}>{site === "hotel" ? <HotelCharts /> : <CampusCharts />}</Suspense>
    </ErrorBoundary>
  );
}
