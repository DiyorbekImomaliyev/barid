import { ChevronDown, ChevronUp, Minus, Plus, ThermometerSnowflake } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { CampusDay } from "@/components/campus-day";
import { StatusIcon } from "@/components/status";
import { IconButton } from "@/components/ui/icon-button";
import { Segmented } from "@/components/ui/segmented";
import type { Finding, Status } from "@/data/model";
import { highest, STATUS_WORD } from "@/data/model";
import { floorWord } from "@/data/names";
import { cn } from "@/lib/cn";
import { SCENE } from "@/scene/constants";
import type { Focus, Insets, PathHop, ZoneValue } from "@/scene/contract";
import type { SiteModel } from "@/scene/layout";
import type { CameraMode, Hover, ScreenPoint, ViewLevel } from "@/scene/twin-scene";
import { TwinControlContext, type TwinControl } from "@/scene/twin-control";
import type { TwinScene } from "@/scene/twin-scene";

// three.js loads with the first scene, not with the page that holds it.
const loadScene = () => import("@/scene/twin-scene");

export type { PathHop } from "@/scene/contract";

interface Props {
  site: SiteModel;
  selection: { building: string | null; floor: string | null };
  onSelect?: (floor: string | null, building: string | null) => void;
  findingsByFloor?: Map<string, Finding[]>;
  /** "auto" (default): perspective at Site and Building, orthographic at Floor and on the path. */
  camera?: CameraMode;
  level: ViewLevel;
  onLevel?: (l: ViewLevel) => void;
  mode?: "explore" | "path";
  /** Zones of the path (legacy; `focus.zones` wins when both are given). */
  pathZones?: string[];
  /** The selected finding: only its zones carry a status fill. */
  focus?: Focus | null;
  /** Text drawn inside a zone on an open floor: chips on focus zones and the selected zone, the rest in the tooltip. */
  zoneValues?: Map<string, ZoneValue>;
  /**
   * Focus zones wasting at the cursor hour: they keep the fill, the other focus zones go quiet (neutral, 1 px edge).
   * `null` (default) fills every focus zone. Cheap to change often: tints only, no rebuild, no refit.
   */
  activeZones?: string[] | null;
  hops?: PathHop[];
  activeHop?: number | null;
  hoverHop?: number | null;
  /** The camera frames the active hop's objects when it changes. */
  followHop?: boolean;
  /** Pixels of the canvas covered by overlays; framing keeps the focus clear of them. */
  insets?: Insets;
  onSelectZone?: (zone: string) => void;
  /** A zone whose name shows as a pill on the open floor. */
  selectedZone?: string | null;
  /**
   * A selected air unit, cooling station, plant or tank (store id, e.g. Explore's `node=`): the model outlines it as
   * it does a selected room group (2 px accent), and `selectedUnitLabel`, when given, shows as its name pill.
   */
  selectedUnit?: string | null;
  selectedUnitLabel?: string | null;
  /** 2D: the open floor (or the level shown) from straight above, north up, turning only; room groups are labelled. */
  plan?: boolean;
  /** Given, the camera bar offers 3D or Plan (the view owns the state, e.g. in its URL). */
  onPlan?: (on: boolean) => void;
  chrome?: boolean;
  compact?: boolean;
  /** Fraction of the canvas to shift the framing by (legacy; prefer `insets`). */
  centerOffset?: [number, number];
  label: string;
  className?: string;
  children?: ReactNode;
  /** False shows the 2D floor strip. */
  webgl?: boolean;
}

type Place = (s: TwinScene) => (ScreenPoint & { hide?: boolean }) | null;

const NO_INSETS: Insets = { top: 0, right: 0, bottom: 0, left: 0 };

/** Without WebGL, a 2D floor strip selects the same things, with a note. */
function FloorStrip({ site, selection, onSelect, findingsByFloor = new Map(), className, children }: Props) {
  const buildings = site.buildings.filter((b) => !selection.building || b.id === selection.building);
  return (
    <div className={cn("relative flex flex-col items-center justify-center gap-4 overflow-auto bg-canvas p-6", className)}>
      <p className="type-copy-13 text-text-2">3D is not available on this device. The floors below select the same things.</p>
      <div className="flex flex-wrap items-end justify-center gap-6">
        {buildings.map((b) => (
          <div key={b.id} className="flex w-(--callout-w) flex-col gap-1">
            {[...b.floors]
              .sort((p, q) => q.level - p.level)
              .map((f) => {
                const n = findingsByFloor.get(f.id)?.length ?? 0;
                const selected = f.id === selection.floor;
                return (
                  <button
                    key={f.id}
                    type="button"
                    onClick={() => onSelect?.(f.id, b.id)}
                    aria-pressed={selected}
                    className={cn(
                      "flex h-(--row-inbox) items-center gap-3 rounded-(--radius-sm) border px-3 text-left",
                      selected ? "border-accent" : "border-border hover:border-border-strong",
                      f.status === "fault" ? "bg-fault-subtle" : f.status === "waste" ? "bg-waste-subtle" : "bg-surface",
                    )}
                  >
                    <span className="w-12 type-copy-12 text-text-2">{floorWord(f.level)}</span>
                    {f.status ? <StatusIcon status={f.status} size="sm" /> : null}
                    <span className="flex-1 type-copy-13 text-text">{f.status ? STATUS_WORD[f.status] : "Normal"}</span>
                    {n ? (
                      <span className="type-copy-12 tabular text-text-2">
                        {n} {n === 1 ? "finding" : "findings"}
                      </span>
                    ) : null}
                  </button>
                );
              })}
            <span className="mt-1 type-label-12 text-text-2">{b.name}</span>
          </div>
        ))}
      </div>
      {children}
    </div>
  );
}

/** While the data loads, the canvas shows the ground grid and a caption, never a grey box. */
export function TwinSkeleton({ className, children }: { className?: string; children?: ReactNode }) {
  const lines = Array.from({ length: 13 }, (_, i) => i - 6);
  return (
    <div className={cn("relative isolate flex items-center justify-center overflow-hidden bg-canvas", className)} role="status" aria-live="polite">
      <svg
        aria-hidden
        className="absolute inset-0 size-full text-border [mask-image:var(--scene-edge-mask)]"
        viewBox="-300 -160 600 320"
        preserveAspectRatio="xMidYMid slice"
      >
        <g stroke="currentColor" strokeWidth="1" fill="none" transform="translate(0 40) scale(1 0.5) rotate(35)">
          {lines.map((i) => (
            <line key={`x${String(i)}`} x1={i * 40} y1={-260} x2={i * 40} y2={260} />
          ))}
          {lines.map((i) => (
            <line key={`z${String(i)}`} x1={-260} y1={i * 40} x2={260} y2={i * 40} />
          ))}
        </g>
      </svg>
      <p className="relative type-copy-13 text-text-2">Loading the campus model</p>
      {children}
    </div>
  );
}

/** The 3D twin, or the floor strip when WebGL is missing. */
export function TwinView(props: Props) {
  return props.webgl === false ? <FloorStrip {...props} /> : <TwinCanvas {...props} />;
}

/** Prototype URL flag: `?twin=edges` holds the loading state for a screenshot. */
function urlParam(name: string): string | null {
  const q = window.location.hash.split("?")[1] ?? window.location.search.slice(1);
  return new URLSearchParams(q).get(name);
}

/**
 * URL flags for screenshots until the views pass the props: `?twin=plan` turns 2D on, `?twin=unit:LH-AHU-2`
 * marks a unit, `?twin=day` puts the day replay (CampusDay) in a card's campus. Comma-separated, with `edges`.
 */
function twinFlags(): { edges: boolean; plan: boolean; unit: string | null; day: boolean } {
  const list = (urlParam("twin") ?? "").split(",");
  const unit = list.find((x) => x.startsWith("unit:"));
  return { edges: list.includes("edges"), plan: list.includes("plan"), unit: unit ? unit.slice(5) : null, day: list.includes("day") };
}

/** The 3D twin: render on demand, HTML labels, one pin per finding. */
function TwinCanvas({
  site,
  selection,
  onSelect,
  findingsByFloor = new Map(),
  camera = "auto",
  level,
  onLevel,
  mode = "explore",
  pathZones = [],
  focus = null,
  zoneValues,
  activeZones = null,
  hops = [],
  activeHop = null,
  hoverHop = null,
  followHop = false,
  insets = NO_INSETS,
  onSelectZone,
  selectedZone = null,
  selectedUnit: unitProp,
  selectedUnitLabel = null,
  plan: planProp,
  onPlan,
  chrome = true,
  compact = false,
  centerOffset = [0, 0],
  label,
  className,
  children,
}: Props) {
  const flags = useMemo(() => twinFlags(), []);
  const selectedUnit = unitProp ?? flags.unit;
  // 2D only where the explore view shows it; the reasoning walk keeps its own camera.
  const plan = (planProp ?? flags.plan) && mode === "explore" && hops.length === 0;
  const host = useRef<HTMLDivElement>(null);
  const sceneRef = useRef<TwinScene | null>(null);
  const overlays = useRef(new Map<string, { el: HTMLElement; place: Place }>());
  const blockers = useRef(new Set<HTMLElement>());
  const childBox = useRef<HTMLDivElement>(null);
  const northRef = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<Hover | null>(null);
  // A new scene (new site, or a hot reload) gets a new generation: it is styled and framed again, without animation.
  const [gen, setGen] = useState(0);
  const [sceneError, setSceneError] = useState<Error | null>(null);
  if (sceneError) throw sceneError;
  const first = useRef(true);
  const firstHop = useRef(true);
  const onSelectRef = useRef(onSelect);
  const onSelectZoneRef = useRef(onSelectZone);
  useEffect(() => {
    onSelectRef.current = onSelect;
    onSelectZoneRef.current = onSelectZone;
  }, [onSelect, onSelectZone]);

  const position = useCallback(() => {
    const s = sceneRef.current;
    const root = host.current;
    if (!s || !root) return;
    const origin = root.getBoundingClientRect();
    const pad = SCENE.labelBlockPad;
    // The twin's own controls, and the overlays a view puts on the canvas (the finding banner, a caption card).
    const extra = childBox.current ? [...childBox.current.children].filter((c): c is HTMLElement => c instanceof HTMLElement) : [];
    const blocked = [...blockers.current, ...extra].map((el) => {
      const r = el.getBoundingClientRect();
      return { l: r.left - origin.left - pad, r: r.right - origin.left + pad, t: r.top - origin.top - pad, b: r.bottom - origin.top + pad };
    });
    const column: { el: HTMLElement; y: number }[] = [];
    for (const [key, { el, place }] of overlays.current) {
      const p = place(s);
      const under = p ? blocked.some((r) => p.x >= r.l && p.x <= r.r && p.y >= r.t && p.y <= r.b) : false;
      const out = p ? p.x < 0 || p.y < 0 || p.x > origin.width || p.y > origin.height : true;
      if (!p || !p.visible || p.hide || under || out) {
        el.style.visibility = "hidden";
        continue;
      }
      el.style.visibility = "visible";
      el.style.left = `${String(Math.round(p.x))}px`;
      el.style.top = `${String(Math.round(p.y))}px`;
      // A pill above its anchor that an edge of the canvas or an overlay would cut hides instead.
      if (key.startsWith("bp-") || key === "plant") {
        const w = el.offsetWidth;
        const box = { l: p.x - w / 2, r: p.x + w / 2, t: p.y - el.offsetHeight, b: p.y };
        const cut = box.t < 0 || box.l < 0 || box.r > origin.width;
        if (cut || blocked.some((r) => box.l < r.r && box.r > r.l && box.t < r.b && box.b > r.t)) el.style.visibility = "hidden";
      }
      if (key.startsWith("fl-")) {
        // A right-aligned label that would run off the left edge hides instead of being cut.
        if (p.x - el.offsetWidth < 0) el.style.visibility = "hidden";
        else column.push({ el, y: p.y });
      }
    }
    // Zone chips: selected first, then focus zones, then the rest; a chip that would overlap one already placed
    // becomes a dot that shows the chip on hover.
    const chips = [...overlays.current.entries()]
      .filter(([k, o]) => (k.startsWith("zv-") || k.startsWith("zs-")) && o.el.style.visibility !== "hidden")
      .map(([, o]) => ({ el: o.el, rank: Number(o.el.dataset.rank ?? 2), r: o.el.getBoundingClientRect() }))
      .sort((a, b) => a.rank - b.rank);
    const kept: DOMRect[] = [];
    const gap = SCENE.chipGap;
    for (const c of chips) {
      const hit = kept.some((k) => c.r.left < k.right + gap && c.r.right > k.left - gap && c.r.top < k.bottom + gap && c.r.bottom > k.top - gap);
      const canDot = c.el.dataset.rank !== "0";
      c.el.toggleAttribute("data-dot", hit && canDot);
      if (!hit || !canDot) kept.push(c.r);
    }
    // Floor labels keep a minimum spacing, top-down, so close floors never overlap.
    column.sort((a, b) => a.y - b.y);
    let last = -Infinity;
    for (const c of column) {
      const y = Math.max(c.y, last + SCENE.labelMinSpacing);
      c.el.style.top = `${String(Math.round(y))}px`;
      last = y;
    }
    if (northRef.current) northRef.current.style.transform = `rotate(${String(Math.round(s.northAngle()))}deg)`;
  }, []);

  // Create the scene once per site.
  useEffect(() => {
    const el = host.current;
    if (!el) return;
    let dispose: (() => void) | null = null;
    let gone = false;
    loadScene().then(
      ({ TwinScene: Scene }) => {
        if (gone) return;
        const s = new Scene(el, site, camera, { introHold: twinFlags().edges });
        s.renderer.domElement.setAttribute("role", "img");
        s.renderer.domElement.setAttribute("aria-label", label);
        sceneRef.current = s;
        s.onRender = position;
        s.onHover = setHover;
        s.onPick = (floor, building) => onSelectRef.current?.(floor, building);
        s.onPickZone = (zone) => {
          const fn = onSelectZoneRef.current;
          if (!fn) return false;
          fn(zone);
          return true;
        };
        const observer = new MutationObserver(() => {
          s.setTheme();
        });
        observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
        first.current = true;
        firstHop.current = true;
        setGen((g) => g + 1);
        dispose = () => {
          observer.disconnect();
          s.dispose();
          sceneRef.current = null;
        };
      },
      (error: unknown) => {
        if (!gone) setSceneError(error instanceof Error ? error : new Error("The 3D view could not load."));
      },
    );
    return () => {
      gone = true;
      dispose?.();
    };
    // The aria label and camera are updated below; the scene is rebuilt only for a new site.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [site]);

  useEffect(() => {
    sceneRef.current?.renderer.domElement.setAttribute("aria-label", label);
  }, [label]);

  // Legend and toolbar share the bottom edge; when they do not fit side by side the legend sits above the toolbar.
  // Only right and bottom insets (a dock sheet) move the controls; top and left ones (a banner, a caption card) only move the framing.
  const legendRef = useRef<HTMLDivElement | null>(null);
  const toolbarRef = useRef<HTMLDivElement | null>(null);
  const [bar, setBar] = useState<{ left: number; stacked: boolean } | null>(null);
  const insetsKey0 = `${String(insets.top)},${String(insets.right)},${String(insets.bottom)},${String(insets.left)}`;
  useEffect(() => {
    const root = host.current;
    const lg = legendRef.current;
    const tb = toolbarRef.current;
    if (!root || !lg || !tb) return;
    const g = SCENE.chromeGap;
    const run = () => {
      const l0 = g;
      const r0 = root.clientWidth - insets.right - g;
      const after = l0 + lg.offsetWidth + g;
      const centre = (l0 + r0 - tb.offsetWidth) / 2;
      const fits = after + tb.offsetWidth <= r0;
      setBar({ left: Math.round(fits ? Math.max(centre, after) : Math.max(l0, centre)), stacked: !fits });
    };
    const ro = new ResizeObserver(run);
    ro.observe(root);
    ro.observe(lg);
    ro.observe(tb);
    return () => {
      ro.disconnect();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [insetsKey0, chrome]);
  const stacked = Boolean(chrome && bar?.stacked);
  // A child (the day replay) may cover the bottom of the canvas and change the floors' status (TwinControl).
  const [childInset, setChildInset] = useState(0);
  const floorStatus = useRef<ReadonlyMap<string, Status> | null>(null);
  const control = useMemo<TwinControl>(
    () => ({
      setFloorStatus: (m) => {
        floorStatus.current = m;
        sceneRef.current?.setFloorStatus(m);
      },
      setBottomInset: (px) => {
        setChildInset(Math.max(0, Math.round(px)));
      },
    }),
    [],
  );
  const frameInsets: Insets = { ...insets, bottom: insets.bottom + childInset + (stacked ? SCENE.legendLift : 0) };

  const pathKey = pathZones.join(",");
  const focusKey = focus ? `${focus.id}|${focus.status}|${focus.zones.join(",")}|${focus.ahus.join(",")}` : "";
  const insetKey = `${insetsKey0},${String(stacked)},${String(chrome)},${String(centerOffset[0])},${String(centerOffset[1])},${String(childInset)}`;
  const frameKind = followHop && activeHop !== null ? "hop" : mode === "path" ? "path" : level;

  useEffect(() => {
    const s = sceneRef.current;
    if (!s) return;
    s.setCameraMode(camera);
    s.setInsets(frameInsets, chrome, centerOffset);
    s.inputs = {
      selection: { ...selection },
      mode,
      level,
      focus,
      pathZones,
      ghostOthers: mode === "explore" && level === "floor" && Boolean(selection.floor),
      selectedZone,
      selectedUnit,
      plan,
    };
    if (first.current) s.setFloorStatus(floorStatus.current);
    s.applyStyles(!first.current);
    s.frame(frameKind, !first.current);
    first.current = false;
    // Keys stand for the arrays and objects, which are new on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [gen, camera, selection.building, selection.floor, mode, pathKey, focusKey, level, selectedZone, selectedUnit, plan]);

  // Refit when overlays change what is visible (dock sheet, caption card).
  const firstInsets = useRef(true);
  useEffect(() => {
    const s = sceneRef.current;
    if (!s) return;
    if (firstInsets.current) {
      firstInsets.current = false;
      return;
    }
    s.setInsets(frameInsets, chrome, centerOffset);
    s.refit(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [insetKey]);

  // Hops that point at the same objects share one leader and one chip ("4 5"); a timetable shares its air units' anchor.
  const hopGroups = useMemo(() => {
    const key = (h: PathHop) => (h.at.kind === "schedule" ? JSON.stringify({ kind: "ahu", ahus: h.at.ahus }) : JSON.stringify(h.at));
    const groups = new Map<string, PathHop[]>();
    for (const h of hops) groups.set(key(h), [...(groups.get(key(h)) ?? []), h]);
    return [...groups.values()];
  }, [hops]);
  const hopKey = hops.map((h) => `${String(h.n)}:${JSON.stringify(h.at)}`).join("|");
  useEffect(() => {
    const s = sceneRef.current;
    if (!s) return;
    s.setHops(hops, activeHop, hoverHop, followHop, !firstHop.current);
    firstHop.current = false;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [gen, hopKey, activeHop, hoverHop, followHop]);

  // Time scrubbing: only tints change.
  const activeKey = activeZones ? `[${activeZones.join(",")}]` : "";
  useEffect(() => {
    sceneRef.current?.setActiveZones(activeZones);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [gen, activeKey]);

  // New zone values change chip widths: run the collision pass again.
  const valuesKey = zoneValues ? [...zoneValues].map(([k, v]) => `${k}=${v.text}`).join("|") : "";
  useEffect(() => {
    sceneRef.current?.requestRender();
  }, [valuesKey]);

  const register = useCallback(
    (key: string, place: Place) => (el: HTMLElement | null) => {
      if (el) overlays.current.set(key, { el, place });
      else overlays.current.delete(key);
      sceneRef.current?.requestRender();
    },
    [],
  );
  const blocker = useCallback((el: HTMLElement | null) => {
    if (el) blockers.current.add(el);
    else
      for (const x of blockers.current) {
        if (!x.isConnected) blockers.current.delete(x);
      }
  }, []);

  const building = site.buildings.find((b) => b.id === selection.building) ?? null;
  // While the reasoning plays, the hop markers name the plant and the path building; their pills would sit under the markers.
  const playing = activeHop !== null && hops.length > 0;
  const pathBuilding = focus?.building ?? selection.building;
  const floorsTopDown = useMemo(() => (building ? [...building.floors].sort((a, b) => b.level - a.level) : []), [building]);
  const selectedFloor = building?.floors.find((f) => f.id === selection.floor) ?? null;
  const openFloor = mode === "explore" && level === "floor" ? selectedFloor : null;
  const focusSet = useMemo(() => new Set(focus?.zones ?? []), [focus]);

  const statusCounts = useMemo(() => {
    const counts = new Map<Status, number>();
    for (const b of site.buildings) for (const f of b.floors) if (f.status) counts.set(f.status, (counts.get(f.status) ?? 0) + 1);
    return counts;
  }, [site]);
  // The highest status among zones outside the focus (the outlined legend swatch), or null.
  const otherFindings = useMemo(
    () => (focus ? highest(site.buildings.flatMap((b) => b.floors.flatMap((f) => f.tiles.filter((t) => !focusSet.has(t.zone)).map((t) => t.status)))) : null),
    [site, focus, focusSet],
  );

  const pinGroups = useMemo(() => {
    const out: { key: string; anchorFloor: string; floor: string | null; building: string; label: string; count: number; status: Status }[] = [];
    for (const b of site.buildings) {
      const open = level === "floor" && Boolean(selection.floor);
      if (open) continue;
      const perFloor = level !== "site" && b.id === selection.building;
      const floors = [...b.floors].sort((p, q) => q.level - p.level);
      if (perFloor) {
        for (const f of floors) {
          const list = findingsByFloor.get(f.id) ?? [];
          if (!list.length) continue;
          out.push({
            key: `pin-${f.id}`,
            anchorFloor: f.id,
            floor: f.id,
            building: b.id,
            label: `${b.name} L${String(f.level)}`,
            count: list.length,
            status: highest([f.status, ...list.map((x) => x.status)]) ?? "waste",
          });
        }
      } else {
        const list = [...new Map(floors.flatMap((f) => findingsByFloor.get(f.id) ?? []).map((x) => [x.id, x])).values()];
        const top = floors[0];
        if (!list.length || !top) continue;
        out.push({
          key: `pin-${b.id}`,
          anchorFloor: top.id,
          floor: null,
          building: b.id,
          label: b.name,
          count: list.length,
          status: highest([b.status, ...list.map((x) => x.status)]) ?? "waste",
        });
      }
    }
    return out;
  }, [site, level, selection.building, selection.floor, findingsByFloor]);

  const step = (dir: 1 | -1) => {
    if (!building) return;
    const sorted = [...building.floors].sort((a, b) => a.level - b.level);
    const i = sorted.findIndex((f) => f.id === selection.floor);
    const next = sorted[Math.min(sorted.length - 1, Math.max(0, (i < 0 ? 0 : i) + dir))];
    if (next) onSelect?.(next.id, building.id);
  };

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowUp") {
      e.preventDefault();
      step(1);
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      step(-1);
    } else if (e.key === "Escape") onSelect?.(null, selection.building);
    else if (e.key === "+" || e.key === "=") sceneRef.current?.zoomBy(1.25);
    else if (e.key === "-") sceneRef.current?.zoomBy(0.8);
    else if (e.key === "0") sceneRef.current?.refit(true);
  };

  const hoverFloor = hover?.floor ? site.buildings.flatMap((b) => b.floors.map((f) => ({ b, f }))).find((x) => x.f.id === hover.floor) : null;
  const hoverTile = hover?.zone && hoverFloor ? hoverFloor.f.tiles.find((t) => t.zone === hover.zone) : null;
  const tileStatus = (zone: string, st: Status | null): Status | null => (focus ? (focusSet.has(zone) ? focus.status : st) : st);
  const hoverStatus = hoverTile ? tileStatus(hoverTile.zone, hoverTile.status) : null;
  const selectedTile = openFloor && selectedZone ? openFloor.tiles.find((t) => t.zone === selectedZone) : null;
  const legendFill = focus?.status ?? null;

  return (
    <div className={cn("relative isolate overflow-hidden bg-canvas", className)} onKeyDown={onKey}>
      <div ref={host} className="absolute inset-0" tabIndex={0} aria-describedby="twin-help" />
      <p id="twin-help" className="sr-only">
        Arrow keys: floors. Escape: all floors. Plus, minus: zoom.
      </p>

      {/* Overlay layer: labels never take pointer events except pins and buttons. */}
      <div className="pointer-events-none absolute inset-0 z-(--z-labels)">
        {/* Floor label column (Codrops column, Tandem level pill). */}
        {building &&
          mode === "explore" &&
          !plan &&
          floorsTopDown.map((f) => {
            const selected = f.id === selection.floor;
            return (
              <div
                key={`fl-${f.id}`}
                ref={register(`fl-${f.id}`, (s) => {
                  const box = s.buildingScreenBox(building.id);
                  const a = s.floorAnchor(f.id, "left");
                  if (!box || !a) return null;
                  const p = s.toScreen(a);
                  return { x: box.minX - SCENE.labelGap, y: p.y, visible: p.visible };
                })}
                aria-hidden
                className="absolute flex -translate-x-full -translate-y-1/2 items-center gap-1.5 whitespace-nowrap"
              >
                {f.status ? <StatusIcon status={f.status} size="sm" /> : null}
                <span className={cn("type-copy-12", selected ? "text-text" : "text-text-3")}>{floorWord(f.level)}</span>
                <span className={cn("h-0.5 w-3 rounded-(--radius-full)", selected ? "bg-accent" : "bg-transparent")} />
              </div>
            );
          })}

        {/* Building name pills at site level and for neighbours. In a card (no chrome), only buildings with a finding. */}
        {site.buildings
          .filter((b) => mode === "explore" && level !== "floor" && (b.id !== selection.building || level === "site") && !(playing && b.id === pathBuilding))
          .filter((b) => chrome || b.status !== null)
          .map((b) => (
            <div
              key={`bp-${b.id}`}
              ref={register(`bp-${b.id}`, (s) => {
                const top = s.buildingTop(b.id);
                if (!top) return null;
                const p = s.toScreen(top);
                return { ...p, y: p.y - 6 };
              })}
              aria-hidden
              className="absolute flex -translate-x-1/2 -translate-y-full items-center gap-1.5 rounded-(--radius-full) border border-border bg-raised/90 px-2 py-0.5 type-label-12 whitespace-nowrap text-text-2"
            >
              {b.status ? <StatusIcon status={b.status} size="sm" /> : null}
              {b.name}
            </div>
          ))}

        {/* Plant label (schematic position). */}
        {mode === "explore" && level === "site" && !playing && chrome ? (
          <div
            ref={register("plant", (s) => {
              const p = s.toScreen(s.plantTop());
              return { ...p, y: p.y - 6 };
            })}
            aria-hidden
            className="absolute -translate-x-1/2 -translate-y-full rounded-(--radius-full) border border-border bg-raised/90 px-2 py-0.5 type-label-12 whitespace-nowrap text-text-2"
          >
            Cooling plant
          </div>
        ) : null}

        {/* Pins (Willow): per floor inside the selected building, per building elsewhere; none on an open floor. */}
        {mode === "explore" && !compact
          ? pinGroups.map((g) => (
              <button
                key={g.key}
                type="button"
                ref={register(g.key, (s) => {
                  const a = s.floorAnchor(g.anchorFloor, "right");
                  if (!a) return null;
                  const p = s.toScreen(a);
                  return { ...p, x: p.x + SCENE.pinOffset };
                })}
                onClick={() => onSelect?.(g.floor, g.building)}
                aria-label={`${g.label}: ${String(g.count)} ${g.count === 1 ? "finding" : "findings"}, ${STATUS_WORD[g.status]}`}
                className={cn(
                  "pointer-events-auto absolute flex size-(--pin) -translate-y-1/2 items-center justify-center rounded-(--radius-full) shadow-e2",
                  // 1 px -fg edge keeps light Wasting (1.63:1 fill) at 3:1 on the canvas.
                  "border",
                  g.status === "fault"
                    ? "border-fault-fg bg-fault-fill"
                    : g.status === "waste"
                      ? "border-waste-fg bg-waste-fill"
                      : "border-verify-fg bg-verify-fill",
                )}
              >
                <StatusIcon status={g.status} size="sm" onFill />
                {g.count > 1 ? (
                  <span className="absolute -top-2 -right-2.5 inline-flex h-(--badge) min-w-(--badge) items-center justify-center rounded-(--radius-full) border border-bg bg-text px-1 type-label-12 text-bg tabular">
                    {g.count}
                  </span>
                ) : null}
              </button>
            ))
          : null}

        {/* 2D: every room group is named, as on a floor plan; its value joins the name where the 3D view would show it. */}
        {plan && openFloor
          ? openFloor.tiles.map((t) => {
              const v = zoneValues?.get(t.zone);
              const selected = t.zone === selectedZone;
              const budget = selected || (focus ? focusSet.has(t.zone) : t.status !== null);
              const st = tileStatus(t.zone, t.status);
              return (
                <div
                  key={`zp-${t.zone}`}
                  ref={register(`zv-${t.zone}`, (s) => {
                    const top = s.tileTop(t.zone);
                    return top ? s.toScreen(top) : null;
                  })}
                  data-rank={selected ? 0 : focusSet.has(t.zone) ? 1 : 2}
                  aria-hidden
                  className="group absolute -translate-x-1/2 -translate-y-1/2 hover:z-10"
                >
                  <span
                    className={cn(
                      "flex items-center gap-1 rounded-(--radius-full) border bg-raised/90 px-2 py-0.5 type-label-12 whitespace-nowrap text-text shadow-e2 group-data-dot:invisible group-data-dot:group-hover:visible",
                      selected ? "border-accent" : "border-border",
                    )}
                  >
                    {st ? <StatusIcon status={st} size="sm" /> : null}
                    {t.label}
                    {v && budget ? <span className={cn("tabular", v.cold ? "text-cold-fg" : "text-text-2")}>{v.text}</span> : null}
                  </span>
                  <span className="pointer-events-auto absolute top-1/2 left-1/2 hidden size-1.5 -translate-1/2 rounded-(--radius-full) bg-text-2 ring-1 ring-raised group-data-dot:block group-data-dot:group-hover:hidden" />
                </div>
              );
            })
          : null}

        {/* Zone values on an open floor (Siemens Space Manager): only the focus zones and the selected zone. */}
        {openFloor && zoneValues && !plan
          ? openFloor.tiles.map((t) => {
              const v = zoneValues.get(t.zone);
              const selected = t.zone === selectedZone;
              const budget = selected || (focus ? focusSet.has(t.zone) : t.status !== null);
              if (!v || !budget) return null;
              return (
                <div
                  key={`zv-${t.zone}`}
                  ref={register(`zv-${t.zone}`, (s) => {
                    const top = s.tileTop(t.zone);
                    return top ? s.toScreen(top) : null;
                  })}
                  data-rank={selected ? 0 : focusSet.has(t.zone) ? 1 : 2}
                  aria-hidden
                  className={cn("group absolute -translate-x-1/2 -translate-y-1/2 hover:z-10", v.cold ? "text-cold-fg" : "text-text")}
                >
                  <span className="flex items-center gap-1 rounded-(--radius-sm) bg-raised/90 px-1.5 py-0.5 type-label-12 whitespace-nowrap tabular shadow-e2 group-data-dot:invisible group-data-dot:group-hover:visible">
                    {v.cold ? <ThermometerSnowflake aria-hidden className="size-(--icon-sm)" /> : null}
                    {v.text}
                  </span>
                  <span className="pointer-events-auto absolute top-1/2 left-1/2 hidden size-1.5 -translate-1/2 rounded-(--radius-full) bg-current ring-1 ring-raised group-data-dot:block group-data-dot:group-hover:hidden" />
                </div>
              );
            })
          : null}

        {/* The selected zone's name (names otherwise only on hover). */}
        {/* The selected unit's name, as a selected room group's. */}
        {selectedUnit && selectedUnitLabel ? (
          <div
            ref={register(`us-${selectedUnit}`, (s) => {
              const top = s.unitTop();
              if (!top) return null;
              const p = s.toScreen(top);
              return { ...p, y: p.y - 10 };
            })}
            aria-hidden
            className="absolute flex -translate-x-1/2 -translate-y-full items-center gap-1 rounded-(--radius-full) border border-accent bg-raised px-2 py-0.5 type-label-12 whitespace-nowrap text-text shadow-e2"
          >
            {selectedUnitLabel}
          </div>
        ) : null}

        {selectedTile && !plan ? (
          <div
            ref={register(`zs-${selectedTile.zone}`, (s) => {
              const top = s.tileTop(selectedTile.zone);
              if (!top) return null;
              const p = s.toScreen(top);
              return { ...p, y: p.y - 14 };
            })}
            data-rank={0}
            aria-hidden
            className="absolute flex -translate-x-1/2 -translate-y-full items-center gap-1 rounded-(--radius-full) border border-accent bg-raised px-2 py-0.5 type-label-12 whitespace-nowrap text-text shadow-e2"
          >
            {selectedTile.label}
          </div>
        ) : null}

        {/* Numbered hops of the why path: a chip on a 1 px leader that ends in a dot on the object. */}
        {hopGroups.map((group) => {
          const first = group[0];
          if (!first) return null;
          const key = `hop-${group.map((h) => String(h.n)).join("-")}`;
          return (
            <div
              key={key}
              ref={register(key, (s) => {
                const v = s.hopAnchor(first.at);
                return v ? s.toScreen(v) : null;
              })}
              aria-hidden
              className="absolute size-0"
            >
              <span className="absolute bottom-0 left-0 w-px -translate-x-1/2 bg-accent" style={{ height: SCENE.markerLift }} />
              <span className="absolute top-0 left-0 size-1 -translate-1/2 rounded-(--radius-full) bg-accent" />
              <span
                className="absolute left-0 flex h-(--hop) -translate-x-1/2 items-center gap-0.5 rounded-(--radius-full) border-2 border-accent bg-bg p-px shadow-e2"
                style={{ bottom: SCENE.markerLift }}
              >
                {group.map((h, i) => (
                  <span key={h.n} className="flex h-full items-center gap-0.5">
                    {/* "3 · 6", never "36". */}
                    {i > 0 ? <span className="type-mono-12 text-text-3">·</span> : null}
                  <span
                    className={cn(
                      "flex h-full min-w-(--badge) items-center justify-center rounded-(--radius-full) px-0.5 type-mono-12 tabular",
                      activeHop === h.n || hoverHop === h.n ? "bg-accent text-bg" : "text-text",
                    )}
                  >
                    {h.n}
                  </span>
                  </span>
                ))}
              </span>
            </div>
          );
        })}
      </div>

      {/* Hover tooltip (120 ms on 3D objects). */}
      {hover ? (
        <div
          className="pointer-events-none absolute z-(--z-tooltip) rounded-(--radius-sm) border border-border bg-raised px-2 py-1.5 type-copy-12 whitespace-nowrap text-text shadow-e2"
          style={{ left: hover.x + SCENE.tooltipOffset, top: hover.y + SCENE.tooltipOffset }}
        >
          {hover.equipment ? (
            <span>
              {hover.equipment.kind === "ahu" ? `Air unit ${hover.equipment.id} · ${hover.equipment.name}` : `${hover.equipment.name} · ${hover.equipment.id}`}
            </span>
          ) : hoverTile ? (
            <span className="flex items-center gap-1.5">
              {hoverStatus ? <StatusIcon status={hoverStatus} size="sm" /> : null}
              {hover.room && hover.room !== hoverTile.label ? `${hover.room} · ` : ""}
              {hoverTile.label} · {hoverStatus ? STATUS_WORD[hoverStatus] : "Normal"}
              {zoneValues?.get(hoverTile.zone) ? ` · ${zoneValues.get(hoverTile.zone)?.text ?? ""}` : ""}
            </span>
          ) : hoverFloor ? (
            <span className="flex items-center gap-1.5">
              {hoverFloor.f.status ? <StatusIcon status={hoverFloor.f.status} size="sm" /> : null}
              {hoverFloor.b.name} · {floorWord(hoverFloor.f.level)} floor · {hoverFloor.f.status ? STATUS_WORD[hoverFloor.f.status] : "Normal"}
            </span>
          ) : null}
        </div>
      ) : null}

      {chrome ? (
        <>
          {/* Floor stepper, top right (Esri Building Explorer). */}
          {building && mode === "explore" ? (
            <div
              ref={blocker}
              style={{ top: SCENE.chromeGap, right: insets.right + SCENE.chromeGap }}
              className="absolute z-(--z-labels) flex w-16 flex-col items-center gap-1 rounded-(--radius-md) border border-border bg-raised py-1 shadow-e2"
            >
              <IconButton
                label="Floor up"
                shortcut="↑"
                size="sm"
                tooltipSide="left"
                onClick={() => {
                  step(1);
                }}
              >
                <ChevronUp className="size-(--icon)" />
              </IconButton>
              <span className="type-label-13 text-text">{selectedFloor ? floorWord(selectedFloor.level) : "All"}</span>
              <IconButton
                label="Floor down"
                shortcut="↓"
                size="sm"
                tooltipSide="left"
                onClick={() => {
                  step(-1);
                }}
              >
                <ChevronDown className="size-(--icon)" />
              </IconButton>
              <div className="my-1 flex w-6 flex-col gap-0.5" aria-hidden>
                {floorsTopDown.map((f) => (
                  <span
                    key={f.id}
                    className={cn(
                      "h-0.5 rounded-(--radius-full)",
                      f.id === selection.floor
                        ? "bg-accent"
                        : f.status === "fault"
                          ? "bg-fault-fill"
                          : f.status === "waste"
                            ? "bg-waste-fill"
                            : "bg-border-strong",
                    )}
                  />
                ))}
              </div>
              {selectedFloor ? (
                <button
                  type="button"
                  onClick={() => onSelect?.(null, building.id)}
                  className="h-6 w-10 rounded-(--radius-sm) type-label-12 text-text-2 hover:bg-hover hover:text-text"
                >
                  All
                </button>
              ) : null}
            </div>
          ) : null}

          {/* Camera toolbar, bottom centre (Azure, Twinview, Tandem). */}
          <div
            ref={(el) => {
              blocker(el);
              toolbarRef.current = el;
            }}
            style={{ bottom: insets.bottom + SCENE.chromeGap, left: bar?.left ?? SCENE.chromeGap, visibility: bar ? "visible" : "hidden" }}
            className="absolute z-(--z-labels) flex items-center gap-1 rounded-(--radius-md) border border-border bg-raised p-1 shadow-e2"
          >
            <Segmented<ViewLevel>
              label="Level of detail"
              value={level}
              onChange={(v) => onLevel?.(v)}
              items={[
                { value: "site", label: "Site" },
                { value: "building", label: "Building" },
                { value: "floor", label: "Floor" },
              ]}
            />
            {onPlan && mode === "explore" && hops.length === 0 ? (
              <>
                <span className="mx-1 h-4 w-px bg-border" aria-hidden />
                {/* The plan is the same model from straight above; a closed building has only its roof to show. */}
                <Segmented<"3d" | "plan">
                  label="3D or plan"
                  value={plan ? "plan" : "3d"}
                  onChange={(v) => {
                    onPlan(v === "plan");
                  }}
                  items={[
                    { value: "3d", label: "3D" },
                    { value: "plan", label: "Plan", disabled: level === "building", hint: "Open a floor, or the site, to see its plan" },
                  ]}
                />
              </>
            ) : null}
            <span className="mx-1 h-4 w-px bg-border" aria-hidden />
            {/* The north arrow turns with the view and resets it (Esri compass). */}
            <IconButton label="Reset view" shortcut="0" size="sm" onClick={() => sceneRef.current?.refit(true)}>
              {/* A compass needle: the accent tip points north. */}
              <span ref={northRef} aria-hidden className="flex flex-col items-center">
                <span className="h-0 w-0 border-x-4 border-b-[7px] border-x-transparent border-b-accent" />
                <span className="h-0 w-0 border-x-4 border-t-[7px] border-x-transparent border-t-text-3" />
              </span>
            </IconButton>
            <IconButton label="Zoom out" shortcut="−" size="sm" onClick={() => sceneRef.current?.zoomBy(0.8)}>
              <Minus className="size-(--icon)" />
            </IconButton>
            <IconButton label="Zoom in" shortcut="+" size="sm" onClick={() => sceneRef.current?.zoomBy(1.25)}>
              <Plus className="size-(--icon)" />
            </IconButton>
          </div>

          {/* Legend, bottom left. */}
          <div
            ref={(el) => {
              blocker(el);
              legendRef.current = el;
            }}
            style={{ left: SCENE.chromeGap, bottom: insets.bottom + SCENE.chromeGap + (stacked ? SCENE.legendLift : 0) }}
            className="absolute z-(--z-labels) flex h-(--control) items-center gap-3 rounded-(--radius-md) border border-border bg-raised px-3 type-copy-12 whitespace-nowrap text-text-2 shadow-e2"
          >
            {legendFill ? (
              <>
                <span className="flex items-center gap-1.5">
                  <span
                    aria-hidden
                    className={cn(
                      "size-3 rounded-(--radius-sm) border",
                      legendFill === "fault"
                        ? "border-fault-fg bg-fault-fill"
                        : legendFill === "waste"
                          ? "border-waste-fg bg-waste-fill"
                          : legendFill === "ok"
                            ? "border-ok-fg bg-ok-fill"
                            : "border-verify-fg bg-verify-fill",
                    )}
                  />
                  {legendFill === "waste" ? "Cooled while empty" : "This finding"}
                </span>
                {otherFindings ? (
                  <span className="flex items-center gap-1.5">
                    <span
                      aria-hidden
                      className={cn(
                        "size-3 rounded-(--radius-sm) border-2",
                        otherFindings === "fault"
                          ? "border-fault-fg"
                          : otherFindings === "waste"
                            ? "border-waste-fg"
                            : otherFindings === "ok"
                              ? "border-ok-fg"
                              : "border-verify-fg",
                      )}
                    />
                    Other findings
                  </span>
                ) : null}
                <span className="flex items-center gap-1.5">
                  <span aria-hidden className="h-0.5 w-4 rounded-(--radius-full) bg-accent" />
                  Cooling path
                </span>
              </>
            ) : (
              <>
                <span className="text-text-3">Floors with problems</span>
                {statusCounts.size === 0 ? <span>none</span> : null}
                {(["fault", "waste", "verify"] as const).map((st) =>
                  statusCounts.get(st) ? (
                    <span key={st} className="flex items-center gap-1.5">
                      <StatusIcon status={st} size="sm" />
                      <span className="tabular text-text">{statusCounts.get(st)}</span> {STATUS_WORD[st].toLowerCase()}
                    </span>
                  ) : null,
                )}
                <span className="flex items-center gap-1.5">
                  <span aria-hidden className="h-0.5 w-4 rounded-(--radius-full) bg-(color:--scene-pipe)" />
                  Chilled water
                </span>
              </>
            )}
          </div>
        </>
      ) : null}
      <div ref={childBox} className="contents">
        <TwinControlContext.Provider value={control}>
          {flags.day && !chrome && mode === "explore" && level === "site" ? <CampusDay /> : children}
        </TwinControlContext.Provider>
      </div>
    </div>
  );
}
