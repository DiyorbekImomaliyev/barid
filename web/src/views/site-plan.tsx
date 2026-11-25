import { ArrowUpRight } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router";

import { cn } from "@/lib/cn";
import { formatNumber, pluralise } from "@/lib/format";
import { binIndex, equalBins, fitPoints, scaleBar } from "@/lib/geo";
import { topologyHref } from "@/lib/links";
import { useWidth } from "@/components/charts/use-plot";

export interface PlanBuilding {
  id: string;
  name: string;
  use: string | null;
  area: number | null;
  lon: number;
  lat: number;
  /** Metered energy per m² of floor area over the bundle's annual window; null without a whole year. */
  intensity: number | null;
  /** Why there is no intensity, e.g. "120 of 365 days metered". */
  intensityGap: string | null;
  openFaults: number;
}

export interface PlanPlant {
  id: string;
  name: string;
  capacityTr: number | null;
  lon: number;
  lat: number;
  buildings: string[];
}

export type PlanMode = "faults" | "energy";

const STEPS = 5;
const FAULT_STEPS = ["0", "1", "2", "3", "4+"];

function faultStep(count: number) {
  return Math.min(count, STEPS - 1);
}

function describeUse(use: string | null) {
  return use ? use.replaceAll("_", " ") : "building";
}

/** What the energy mode measures, e.g. chilled water in kWh_th/m²·yr. */
export interface PlanEnergy {
  label: string;
  unit: string;
}

interface SitePlanProps {
  buildings: PlanBuilding[];
  plants: PlanPlant[];
  energy: PlanEnergy | null;
  mode: PlanMode;
}

/**
 * The campus drawn from building and plant locations in the store: no basemap, so no tile
 * licence or API key. Buildings are sized by floor area and coloured on a one-hue ramp.
 */
export function SitePlan({ buildings, plants, mode, energy }: SitePlanProps) {
  const navigate = useNavigate();
  const [active, setActive] = useState<string | null>(null);
  // One SVG unit per CSS pixel, so labels keep their size on a phone.
  const [box, measured] = useWidth<HTMLDivElement>();
  const W = Math.max(measured || 800, 320);
  const narrow = W < 560;
  const H = narrow ? Math.round(W * 0.92) : 420;
  const fit = useMemo(() => {
    // The scale bar and north arrow own a band along the top; buildings are fitted below it.
    const band = narrow ? 24 : 0;
    const inner = fitPoints([...buildings, ...plants], W, H - band, narrow ? 58 : 78);
    const project = (lon: number, lat: number) => {
      const [x, y] = inner.project(lon, lat);
      return [x, y + band] as const;
    };
    return { ...inner, project };
  }, [buildings, plants, W, H, narrow]);
  const bar = scaleBar(fit.metresPerUnit);
  const maxArea = Math.max(...buildings.map((b) => b.area ?? 0), 1);
  const intensities = buildings.flatMap((b) => (b.intensity == null ? [] : [b.intensity]));
  const edges = equalBins(intensities, STEPS);
  const ramp = mode === "faults" ? "heat" : "cool";

  const step = (b: PlanBuilding): number | null =>
    mode === "faults" ? (b.openFaults ? faultStep(b.openFaults) : null) : b.intensity == null ? null : binIndex(b.intensity, edges);
  const metric = (b: PlanBuilding) =>
    mode === "faults"
      ? b.openFaults
        ? pluralise(b.openFaults, "open fault")
        : "No open faults"
      : energyText(b, energy);
  const open = (id: string) => void navigate(topologyHref({ focus: id }));
  const shown = buildings.find((b) => b.id === active);
  const at = (b: PlanBuilding) => fit.project(b.lon, b.lat);
  /** Labels near an edge grow inward from the shape's edge instead of spilling off. */
  const anchor = (x: number, half: number): { textAnchor: "start" | "middle" | "end"; x: number } =>
    x > W - 110 ? { textAnchor: "end", x: half } : x < 110 ? { textAnchor: "start", x: -half } : { textAnchor: "middle", x: 0 };

  return (
    <div ref={box}>
      <div className="relative">
        <svg
          viewBox={`0 0 ${String(W)} ${String(H)}`}
          className="block h-auto w-full"
          role="group"
          aria-label={`Site plan: ${pluralise(buildings.length, "building")} and ${pluralise(plants.length, "cooling plant")}`}
        >
          <defs>
            <pattern id="plan-grid" width="20" height="20" patternUnits="userSpaceOnUse">
              <circle cx="1" cy="1" r="1" fill="var(--border)" />
            </pattern>
          </defs>
          <rect width={W} height={H} fill="url(#plan-grid)" />

          {plants.flatMap((p) => {
            const [px, py] = fit.project(p.lon, p.lat);
            return p.buildings.flatMap((id) => {
              const b = buildings.find((x) => x.id === id);
              if (!b) return [];
              const [bx, by] = at(b);
              const mx = (px + bx) / 2;
              const d = `M${String(px)},${String(py)} C${String(mx)},${String(py)} ${String(mx)},${String(by)} ${String(bx)},${String(by)}`;
              return [
                <g key={`${p.id}-${id}`} aria-hidden>
                  <path d={d} fill="none" stroke="var(--seq-cool-2)" strokeWidth="5" strokeLinecap="round" opacity="0.6" />
                  <path d={d} fill="none" stroke="var(--seq-cool-4)" strokeWidth="1.5" strokeDasharray="5 7" className="chw-flow" />
                </g>,
              ];
            });
          })}

          {plants.map((p) => {
            const [x, y] = fit.project(p.lon, p.lat);
            return (
              <g key={p.id} transform={`translate(${String(x)} ${String(y)})`}>
                <title>{`${p.name}${p.capacityTr ? `, ${formatNumber(p.capacityTr)} TR` : ""}`}</title>
                <circle r="21" fill="var(--accent)" />
                <circle r="21" fill="none" stroke="var(--surface)" strokeWidth="3" />
                <g stroke="var(--accent-fg)" strokeWidth="2" strokeLinecap="round" aria-hidden>
                  <path d="M0 -10V10M-8.7 -5L8.7 5M-8.7 5L8.7 -5" />
                </g>
                <text y="38" {...anchor(x, 21)} className="fill-fg text-[12px] font-medium">
                  {p.name}
                </text>
                {p.capacityTr ? (
                  <text y="53" {...anchor(x, 21)} className="fill-fg-3 text-[11px]">
                    {formatNumber(p.capacityTr)} TR
                  </text>
                ) : null}
              </g>
            );
          })}

          {buildings.map((b) => {
            const [x, y] = at(b);
            const side = 34 + 46 * Math.sqrt((b.area ?? maxArea * 0.3) / maxArea);
            const s = step(b);
            const isActive = active === b.id;
            return (
              <g
                key={b.id}
                transform={`translate(${String(x)} ${String(y)})`}
                role="link"
                tabIndex={0}
                aria-label={`${b.name}, ${describeUse(b.use)}: ${metric(b)}. Open on the topology.`}
                className="cursor-pointer outline-none"
                onClick={() => open(b.id)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    open(b.id);
                  }
                }}
                onPointerEnter={() => setActive(b.id)}
                onPointerLeave={() => setActive(null)}
                onFocus={() => setActive(b.id)}
                onBlur={() => setActive(null)}
              >
                <rect
                  x={-side / 2}
                  y={-side / 2}
                  width={side}
                  height={side}
                  rx="6"
                  fill={s == null ? "var(--surface-2)" : `var(--seq-${ramp}-${String(s + 1)})`}
                  stroke={isActive ? "var(--fg)" : s == null ? "var(--border-strong)" : "var(--surface)"}
                  strokeWidth={isActive ? 2 : 1.5}
                  className="transition-[stroke]"
                />
                <text y={side / 2 + 17} {...anchor(x, side / 2)} className="fill-fg text-[12px] font-medium">
                  {b.name}
                </text>
                <text y={side / 2 + 32} {...anchor(x, side / 2)} className="fill-fg-3 text-[11px]">
                  {metric(b)}
                </text>
              </g>
            );
          })}

          <g transform="translate(16 20)" aria-hidden>
            <path d={`M0 0V6H${String(bar.units)}V0`} fill="none" stroke="var(--fg-3)" strokeWidth="1.25" />
            <text x={bar.units + 8} y="7" className="fill-fg-3 text-[11px]">
              {formatNumber(bar.metres)} m
            </text>
          </g>
          <g transform={`translate(${String(W - 28)} 30)`} aria-hidden>
            <path d="M0 -12L5 4L0 1L-5 4Z" fill="var(--fg-3)" />
            <text y="18" textAnchor="middle" className="fill-fg-3 text-[10px] font-medium">
              N
            </text>
          </g>
        </svg>

        {shown ? (
          <div
            className="pointer-events-none absolute z-10 w-56 -translate-x-1/2 animate-fade-in rounded-md border border-border bg-surface p-3 text-xs shadow-md"
            style={{
              left: `${String(Math.min(Math.max((at(shown)[0] / W) * 100, 18), 82))}%`,
              top: `${String((at(shown)[1] / H) * 100)}%`,
              transform: at(shown)[1] > H * 0.55 ? "translate(-50%, calc(-100% - 48px))" : "translate(-50%, 56px)",
            }}
          >
            <p className="text-sm font-medium text-fg">{shown.name}</p>
            <p className="text-fg-3 capitalize">{describeUse(shown.use)}</p>
            <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 tabular">
              <dt className="text-fg-3">Floor area</dt>
              <dd className="text-right text-fg">{shown.area ? `${formatNumber(shown.area)} m²` : "–"}</dd>
              <dt className="text-fg-3">{energy?.label ?? "Energy use"}</dt>
              <dd className={cn("text-right", shown.intensity == null ? "text-fg-3" : "text-fg")}>{energyText(shown, energy)}</dd>
              <dt className="text-fg-3">Open faults</dt>
              <dd className="text-right text-fg">{formatNumber(shown.openFaults)}</dd>
            </dl>
            <p className="mt-2 inline-flex items-center gap-1 text-accent-text">
              Open on the topology <ArrowUpRight className="size-3" />
            </p>
          </div>
        ) : null}
      </div>

      <Legend mode={mode} edges={edges} energy={energy} supply={plants.length > 0} />
    </div>
  );
}

/** "161 kWh_th/m²·yr", or why a building has no annual figure. */
function energyText(b: PlanBuilding, energy: PlanEnergy | null): string {
  if (b.intensity != null && energy) return `${formatNumber(b.intensity)} ${energy.unit}`;
  return b.intensityGap ?? "No meter data";
}

function Legend({ mode, edges, energy, supply }: { mode: PlanMode; edges: number[]; energy: PlanEnergy | null; supply: boolean }) {
  const ramp = mode === "faults" ? "heat" : "cool";
  const labels = mode === "faults" ? FAULT_STEPS : edges.map((e) => formatNumber(e));
  return (
    <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-fg-3">
      <span className="font-medium text-fg-2">
        {mode === "faults" ? "Open faults in the building" : energy ? `${energy.label}, ${energy.unit}` : "Energy use"}
      </span>
      {labels.length ? (
        <span className="flex items-center gap-0.5" aria-label={`Scale from ${labels[0] ?? ""} to ${labels.at(-1) ?? ""}`}>
          {labels.map((label, i) => (
            <span key={label + String(i)} className="flex flex-col items-start gap-1">
              <span
                className={cn("h-2.5 w-9 first:rounded-l-sm last:rounded-r-sm", i === 0 && mode === "faults" && "border border-border-strong")}
                style={{ background: i === 0 && mode === "faults" ? "var(--surface-2)" : `var(--seq-${ramp}-${String(i + 1)})` }}
              />
              <span className="tabular">{label}</span>
            </span>
          ))}
        </span>
      ) : (
        <span>No building has a whole year of meter data in this bundle</span>
      )}
      {supply ? (
        <span className="flex items-center gap-1.5">
          <span className="h-0.5 w-5" style={{ background: "var(--seq-cool-4)" }} />
          Chilled-water supply
        </span>
      ) : null}
    </div>
  );
}
