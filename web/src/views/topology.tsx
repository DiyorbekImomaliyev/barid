import { Crosshair, Highlighter, Network, X } from "lucide-react";
import { lazy, Suspense, useCallback, useMemo } from "react";
import { useSearchParams } from "react-router";

import { QueryInfo } from "@/components/query-info";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Segmented } from "@/components/ui/segmented";
import { Select } from "@/components/ui/select";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { ViewHeader } from "@/components/view-header";
import { useCypher } from "@/data/hooks";
import { Q } from "@/data/queries";
import { formatNumber, pluralise } from "@/lib/format";
import { layoutTopology, type TopoBuilding, type TopoEdge, type TopoNode, KINDS } from "@/lib/layout";
import { num, str, strings } from "@/lib/rows";

import { Inspector } from "./inspector";
import type { FaultMark } from "./topology-graph";

const TopologyGraph = lazy(() => import("./topology-graph"));

type Depth = "3" | "4" | "5";
const DEPTHS = [
  { value: "3", label: "Equipment" },
  { value: "4", label: "Zones" },
  { value: "5", label: "Rooms" },
] as const;
const KIND_SET = new Set(KINDS);
const MAX_DEFAULT_ROOMS = 40;
const KIND_NAMES: Record<string, string> = {
  ThermalStorage: "Storage",
  CoolingPlant: "Plant",
  Chiller: "Chiller",
  ETS: "ETS",
  AHU: "AHU",
  VAV: "VAV",
  FCU: "FCU",
  Zone: "Zone",
  Room: "Room",
};

export default function Topology() {
  const [search, setSearch] = useSearchParams();
  const focus = search.get("focus");
  const fault = search.get("fault");
  const highlightParam = search.get("highlight");
  const depthParam = search.get("depth");

  const update = useCallback(
    (patch: Record<string, string | null>) => {
      setSearch(
        (previous) => {
          const next = new URLSearchParams(previous);
          for (const [key, value] of Object.entries(patch)) {
            if (value) next.set(key, value);
            else next.delete(key);
          }
          return next;
        },
        { replace: true },
      );
    },
    [setSearch],
  );

  const nodesQ = useCypher(Q.topologyNodes.statement, Q.topologyNodes.defaults);
  const edgesQ = useCypher(Q.topologyEdges.statement, Q.topologyEdges.defaults);
  const buildingsQ = useCypher(Q.topologyBuildings.statement, Q.topologyBuildings.defaults);
  const faultsQ = useCypher(Q.topologyFaults.statement, Q.topologyFaults.defaults);
  const allFaults = useCypher(Q.faults.statement, Q.faults.defaults);
  const blastParams = useMemo(() => ({ fault: fault ?? "" }), [fault]);
  const blast = useCypher(fault ? Q.blastRadius.statement : null, blastParams);

  const input = useMemo(() => {
    const nodes: TopoNode[] = (nodesQ.result?.rows ?? []).flatMap((r) => {
      const id = str(r.id);
      const kind = strings(r.labels).find((l) => KIND_SET.has(l));
      return id && kind ? [{ id, kind, name: str(r.name) ?? id }] : [];
    });
    const edges: TopoEdge[] = (edgesQ.result?.rows ?? []).flatMap((r) => {
      const s = str(r.s);
      const t = str(r.t);
      const type = str(r.type);
      return s && t && type ? [{ s, t, type }] : [];
    });
    const buildings: TopoBuilding[] = (buildingsQ.result?.rows ?? []).flatMap((r) => {
      const id = str(r.building);
      return id ? [{ id, name: str(r.name) ?? id, zones: strings(r.zones), ets: strings(r.ets) }] : [];
    });
    return { nodes, edges, buildings };
  }, [nodesQ.result, edgesQ.result, buildingsQ.result]);
  /** Rooms by default only while they stay readable; a large campus opens at zones. */
  const defaultDepth: Depth = input.nodes.filter((n) => n.kind === "Room").length > MAX_DEFAULT_ROOMS ? "4" : "5";
  const depth: Depth = depthParam === "3" || depthParam === "4" || depthParam === "5" ? depthParam : defaultDepth;
  const layout = useMemo(() => layoutTopology(input, Number(depth)), [input, depth]);

  const faultMarks = useMemo(() => {
    const marks = new Map<string, FaultMark>();
    for (const r of faultsQ.result?.rows ?? []) {
      const id = str(r.id);
      if (!id) continue;
      const mark = marks.get(id) ?? { on: null, symptom: null };
      const severity = num(r.severity);
      if (str(r.role) === "ON") mark.on = Math.max(mark.on ?? 0, severity ?? 0);
      else mark.symptom = Math.max(mark.symptom ?? 0, severity ?? 0);
      marks.set(id, mark);
    }
    return marks;
  }, [faultsQ.result]);

  const blastRow = blast.result?.rows[0];
  const highlight = useMemo(() => {
    if (fault && blastRow) {
      return new Set([str(blastRow.source) ?? "", ...strings(blastRow.downstream), ...strings(blastRow.symptoms)].filter(Boolean));
    }
    if (highlightParam) return new Set(highlightParam.split(",").filter(Boolean));
    return null;
  }, [fault, blastRow, highlightParam]);
  const faultInfo = (allFaults.result?.rows ?? []).find((r) => str(r.id) === fault);
  const shownIds = useMemo(() => new Set(layout.nodes.map((n) => n.id)), [layout]);
  const hiddenHighlights = highlight ? [...highlight].filter((id) => !shownIds.has(id)).length : 0;

  const groupName = new Map(layout.groups.map((g) => [g.id, g.name]));
  const findOptions = [
    ...layout.groups.map((g) => ({ value: g.id, label: g.name, hint: "Building" })),
    ...[...layout.nodes]
      .sort((a, b) => a.y - b.y || a.x - b.x)
      .map((n) => ({
        value: n.id,
        label: n.group ? `${groupName.get(n.group) ?? ""} · ${n.label}` : n.label,
        hint: KIND_NAMES[n.kind] ?? n.kind,
      })),
  ];

  const loading = nodesQ.loading || edgesQ.loading || buildingsQ.loading || faultsQ.loading;
  const error = nodesQ.error ?? edgesQ.error ?? buildingsQ.error ?? faultsQ.error;
  const onSelect = useCallback((id: string | null) => update({ focus: id }), [update]);

  return (
    <>
      <ViewHeader
        title="Topology"
        description="The chilled-water and air path from the district plant to every room, left to right. Select anything to inspect it; equipment with open faults is marked ⚠ and outlined by severity, and zones with symptoms are tinted."
        actions={
          <>
            <Segmented<Depth> label="Show down to" size="sm" value={depth} onChange={(d) => update({ depth: d === defaultDepth ? null : d })} options={DEPTHS} />
            <Select
              label="Find equipment or space"
              placeholder="Find…"
              size="sm"
              className="w-56"
              value={focus && findOptions.some((o) => o.value === focus) ? focus : ""}
              onChange={(id) => update({ focus: id })}
              options={findOptions}
            />
          </>
        }
      />

      {fault ? (
        <Banner tone="critical" icon={<Crosshair />} onClear={() => update({ fault: null })} info={<QueryInfo query={Q.blastRadius} params={blastParams} state={blast} />}>
          {blastRow ? (
            <>
              Blast radius of <strong className="font-medium">{str(faultInfo?.rule) ?? str(faultInfo?.code) ?? fault}</strong>: the faulted equipment,{" "}
              {pluralise(strings(blastRow.downstream).length, "entity", "entities")} downstream and {pluralise(strings(blastRow.symptoms).length, "zone")} with
              symptoms.
            </>
          ) : blast.loading ? (
            "Tracing the blast radius…"
          ) : (
            <>No fault {fault} on any equipment in this store.</>
          )}
        </Banner>
      ) : highlight ? (
        <Banner tone="accent" icon={<Highlighter />} onClear={() => update({ highlight: null })}>
          Highlighting {pluralise(highlight.size, "entity", "entities")} from a console result
          {hiddenHighlights ? ` (${formatNumber(hiddenHighlights)} not on this graph or below the depth shown)` : ""}.
        </Banner>
      ) : null}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_360px]">
        <Card className="overflow-hidden">
          <div className="relative h-[440px] bg-surface lg:h-[min(calc(100dvh-230px),820px)] lg:min-h-[520px]">
            {error ? (
              <ErrorState title="The topology did not load" error={error} />
            ) : loading ? (
              <LoadingState label="Laying out the topology" className="h-full" />
            ) : layout.nodes.length ? (
              <Suspense fallback={<LoadingState label="Loading the graph renderer" className="h-full" />}>
                <TopologyGraph
                  layout={layout}
                  faults={faultMarks}
                  selected={focus}
                  highlight={highlight}
                  source={fault && blastRow ? str(blastRow.source) : null}
                  onSelect={onSelect}
                  label={`Topology graph: ${pluralise(layout.nodes.length, "node")} in ${pluralise(layout.groups.length, "building")}. Use Find to select one with the keyboard.`}
                />
              </Suspense>
            ) : (
              <EmptyState icon={<Network />} title="No topology in this store" className="h-full">
                The store has no plants, transfer stations, air handlers, zones or rooms to draw.
              </EmptyState>
            )}
          </div>
          <Legend />
        </Card>
        <Card className="self-start lg:sticky lg:top-6 lg:max-h-[calc(100dvh-48px)] lg:overflow-y-auto">
          <Inspector id={focus} fault={fault} onFocus={(id) => update({ focus: id })} onBlast={(f) => update({ fault: f, highlight: null })} />
        </Card>
      </div>
    </>
  );
}

function Banner({
  tone,
  icon,
  children,
  onClear,
  info,
}: {
  tone: "critical" | "accent";
  icon: React.ReactNode;
  children: React.ReactNode;
  onClear: () => void;
  info?: React.ReactNode;
}) {
  return (
    <div
      role="status"
      className={
        tone === "critical"
          ? "mb-3 flex items-center gap-3 rounded-md border border-critical/30 bg-critical-soft px-3 py-2 text-sm text-fg [&>svg]:size-4 [&>svg]:shrink-0 [&>svg]:text-critical-text"
          : "mb-3 flex items-center gap-3 rounded-md border border-accent/30 bg-accent-soft px-3 py-2 text-sm text-fg [&>svg]:size-4 [&>svg]:shrink-0 [&>svg]:text-accent-text"
      }
    >
      {icon}
      <p className="min-w-0 flex-1">{children}</p>
      {info}
      <Button variant="ghost" size="sm" onClick={onClear}>
        <X />
        Clear
      </Button>
    </div>
  );
}

function Legend() {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-border px-4 py-2.5 text-xs text-fg-3">
      <span className="flex items-center gap-1.5">
        <span className="h-3 w-5 rounded-[3px] bg-accent" /> Plant
      </span>
      <span className="flex items-center gap-1.5">
        <span className="h-3 w-5 rounded-[3px] border border-border-strong bg-surface-2" /> Equipment
      </span>
      <span className="flex items-center gap-1.5">
        <span className="h-3 w-5 rounded-[3px]" style={{ background: "var(--seq-cool-1)" }} /> Zone
      </span>
      <span className="flex items-center gap-1.5">
        <span className="h-3 w-5 rounded-[3px] border-2 border-serious bg-surface" /> ⚠ Open fault on equipment, outlined by severity
      </span>
      <span className="flex items-center gap-1.5">
        <span className="h-3 w-5 rounded-[3px] border border-serious bg-serious-soft" /> Symptoms in a zone
      </span>
      <span className="ml-auto hidden sm:inline">Scroll to zoom · drag to pan</span>
    </div>
  );
}
