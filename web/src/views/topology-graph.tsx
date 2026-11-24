import cytoscape from "cytoscape";
import { Maximize, Minus, Plus } from "lucide-react";
import { useEffect, useRef } from "react";

import { Button } from "@/components/ui/button";
import { useColors } from "@/lib/colors";
import type { Layout } from "@/lib/layout";
import { severityLevel, type SeverityLevel } from "@/lib/severity";

export interface FaultMark {
  /** Worst severity of open faults on this equipment. */
  on: number | null;
  /** Worst severity of open faults with symptoms in this zone. */
  symptom: number | null;
}

export interface TopologyGraphProps {
  layout: Layout;
  faults: ReadonlyMap<string, FaultMark>;
  selected: string | null;
  highlight: ReadonlySet<string> | null;
  /** Faulted equipment at the root of a blast radius. */
  source: string | null;
  onSelect: (id: string | null) => void;
  label: string;
}

const TOKENS = {
  surface: "--surface",
  surface2: "--surface-2",
  border: "--border",
  borderStrong: "--border-strong",
  fg: "--fg",
  fg2: "--fg-2",
  fg3: "--fg-3",
  accent: "--accent",
  accentFg: "--accent-fg",
  accentSoft: "--accent-soft",
  accentText: "--accent-text",
  cool1: "--seq-cool-1",
  critical: "--critical",
  criticalSoft: "--critical-soft",
  serious: "--serious",
  seriousSoft: "--serious-soft",
  warning: "--warning",
  warningSoft: "--warning-soft",
} as const;

type Colors = Record<keyof typeof TOKENS, string>;

const SEVERITY_BORDER: Record<SeverityLevel, keyof Colors> = { critical: "critical", high: "serious", medium: "warning", low: "fg3" };
const SEVERITY_FILL: Record<SeverityLevel, keyof Colors> = { critical: "criticalSoft", high: "seriousSoft", medium: "warningSoft", low: "surface2" };
const FONT = '"Geist Variable", ui-sans-serif, system-ui, sans-serif';

function stylesheet(c: Colors): cytoscape.StylesheetJson {
  const severity = (["critical", "high", "medium", "low"] as const).flatMap((level) => [
    { selector: `node.on-${level}`, style: { "border-color": c[SEVERITY_BORDER[level]], "border-width": 2.5 } },
    { selector: `node.symptom-${level}`, style: { "background-color": c[SEVERITY_FILL[level]], "border-color": c[SEVERITY_BORDER[level]] } },
  ]);
  return [
    {
      selector: "node",
      style: {
        label: "data(label)",
        "font-family": FONT,
        "font-size": 11,
        color: c.fg,
        "text-valign": "center",
        "text-halign": "center",
        "text-wrap": "ellipsis",
        "text-max-width": "138px",
        shape: "round-rectangle",
        width: 150,
        height: 26,
        "background-color": c.surface,
        "border-width": 1,
        "border-color": c.borderStrong,
        "transition-property": "opacity, border-color, border-width, background-color",
        "transition-duration": 150,
      },
    },
    { selector: "node.CoolingPlant", style: { "background-color": c.accent, color: c.accentFg, "border-width": 0, "font-weight": 600, height: 32 } },
    { selector: "node.ThermalStorage", style: { "background-color": c.accentSoft, color: c.accentText, "border-width": 0, shape: "barrel" } },
    { selector: "node.ETS", style: { "background-color": c.surface2, "font-weight": 500 } },
    { selector: "node.AHU", style: { "font-weight": 500 } },
    { selector: "node.Zone", style: { "background-color": c.cool1, "border-color": c.cool1 } },
    { selector: "node.Room", style: { width: 126, height: 22, "font-size": 10, color: c.fg2, "text-max-width": "116px" } },
    {
      selector: "node.building",
      style: {
        shape: "round-rectangle",
        "background-color": c.surface2,
        "background-opacity": 0.6,
        "border-width": 1,
        "border-color": c.border,
        padding: "14px",
        label: "data(label)",
        "text-valign": "top",
        "text-halign": "center",
        "text-margin-y": -6,
        // Building names are few and short; never cut them like an equipment label.
        "text-wrap": "none",
        "text-max-width": "600px",
        "font-size": 12,
        "font-weight": 600,
        color: c.fg2,
      },
    },
    ...severity,
    { selector: "node.picked", style: { "underlay-color": c.accent, "underlay-opacity": 0.2, "underlay-padding": 6, "border-color": c.accent, "border-width": 2.5 } },
    { selector: "node.source", style: { "underlay-color": c.critical, "underlay-opacity": 0.22, "underlay-padding": 7 } },
    { selector: "node.hl", style: { "border-color": c.accent, "border-width": 2 } },
    { selector: ".dim", style: { opacity: 0.22 } },
    {
      selector: "edge",
      style: {
        width: 1.25,
        "line-color": c.borderStrong,
        "curve-style": "taxi",
        "taxi-direction": "rightward",
        "taxi-turn": "45%",
        "target-arrow-shape": "none",
      },
    },
    { selector: "edge.BUFFERS", style: { "curve-style": "straight", "line-style": "dashed", "line-color": c.accent } },
    { selector: "edge.hl", style: { "line-color": c.accent, width: 2 } },
  ];
}

/** Faults are drawn three ways: a ⚠ before the name, the border colour and its width. */
function elements(layout: Layout, faults: ReadonlyMap<string, FaultMark>): cytoscape.ElementDefinition[] {
  return [
    ...layout.groups.map((g) => ({ data: { id: g.id, label: g.name }, classes: "building", selectable: false })),
    ...layout.nodes.map((n) => {
      const mark = faults.get(n.id);
      const classes = [n.kind];
      if (mark?.on != null) classes.push(`on-${severityLevel(mark.on)}`);
      if (mark?.symptom != null) classes.push(`symptom-${severityLevel(mark.symptom)}`);
      return {
        data: { id: n.id, label: mark?.on != null ? `⚠ ${n.label}` : n.label, ...(n.group ? { parent: n.group } : {}) },
        position: { x: n.x, y: n.y },
        classes: classes.join(" "),
      };
    }),
    ...layout.edges.map((e) => ({ data: { id: `${e.s}|${e.type}|${e.t}`, source: e.s, target: e.t }, classes: e.type })),
  ];
}

/** The topology on a canvas: preset positions from `layoutTopology`, right-angled edges. */
const PADDING = 28;
/** Comfortable reading zoom, and the least one at which labels are still legible. */
const READABLE_ZOOM = 0.75;
const LEGIBLE_ZOOM = 0.6;

/**
 * Fit the whole graph when it stays legible; otherwise open at a readable zoom on the top of
 * the tree (the plant end), so a large campus starts as something you can read and then pan.
 */
function openingView(instance: cytoscape.Core) {
  instance.fit(undefined, PADDING);
  if (instance.zoom() >= READABLE_ZOOM) return;
  const box = instance.elements().boundingBox();
  const width = instance.width();
  // Fit the width (every column visible) when that stays legible; scroll the height instead.
  const zoom = Math.min(READABLE_ZOOM, Math.max(LEGIBLE_ZOOM, (width - 2 * PADDING) / box.w));
  const scaled = box.w * zoom;
  instance.zoom(zoom);
  instance.pan({
    x: scaled + 2 * PADDING <= width ? (width - scaled) / 2 - box.x1 * zoom : PADDING - box.x1 * zoom,
    y: PADDING - box.y1 * zoom,
  });
}

export default function TopologyGraph({ layout, faults, selected, highlight, source, onSelect, label }: TopologyGraphProps) {
  const host = useRef<HTMLDivElement>(null);
  const cy = useRef<cytoscape.Core | null>(null);
  const select = useRef(onSelect);
  const colors = useColors(TOKENS);

  useEffect(() => {
    select.current = onSelect;
  }, [onSelect]);

  useEffect(() => {
    const container = host.current;
    if (!container) return;
    const instance = cytoscape({
      container,
      elements: elements(layout, faults),
      style: stylesheet(colors),
      layout: { name: "preset", fit: false },
      minZoom: 0.15,
      maxZoom: 2.5,
      boxSelectionEnabled: false,
      autoungrabify: true,
      autounselectify: true,
    });
    instance.on("tap", "node", (event) => {
      const node = event.target as cytoscape.NodeSingular;
      select.current(node.id());
    });
    instance.on("tap", (event) => {
      if (event.target === instance) select.current(null);
    });
    openingView(instance);
    cy.current = instance;
    return () => {
      cy.current = null;
      instance.destroy();
    };
    // Colours are applied by the next effect; rebuilding on a theme change would reset the view.
  }, [layout, faults]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    cy.current?.style(stylesheet(colors));
  }, [colors]);

  useEffect(() => {
    const instance = cy.current;
    if (!instance) return;
    instance.batch(() => {
      instance.elements().removeClass("picked hl dim source");
      if (selected) instance.getElementById(selected).addClass("picked");
      if (highlight) {
        const lit = instance.nodes().filter((n) => highlight.has(n.id()));
        instance.nodes().not(lit).not(".building").addClass("dim");
        instance.edges().forEach((e) => {
          if (highlight.has(e.source().id()) && highlight.has(e.target().id())) e.addClass("hl");
          else e.addClass("dim");
        });
        lit.addClass("hl");
        if (source) instance.getElementById(source).addClass("source");
      }
    });
    if (highlight?.size) {
      const lit = instance.nodes().filter((n) => highlight.has(n.id()));
      if (lit.length) {
        const box = lit.boundingBox();
        const fits = Math.min((instance.width() - 96) / box.w, (instance.height() - 96) / box.h) >= LEGIBLE_ZOOM;
        const sourceNode = source ? lit.filter((n) => n.id() === source) : instance.collection();
        const anchor = (sourceNode.nonempty() ? sourceNode : lit).boundingBox();
        if (fits) instance.animate({ fit: { eles: lit, padding: 48 } }, { duration: 300 });
        else {
          // Too wide to read whole (a phone): start at the source, downstream running off to the right.
          instance.animate(
            { zoom: LEGIBLE_ZOOM, pan: { x: PADDING - anchor.x1 * LEGIBLE_ZOOM, y: instance.height() / 2 - ((anchor.y1 + anchor.y2) / 2) * LEGIBLE_ZOOM } },
            { duration: 300 },
          );
        }
      }
    } else if (selected) {
      const node = instance.getElementById(selected);
      if (node.nonempty()) {
        const box = node.renderedBoundingBox();
        const visible = box.x1 >= 0 && box.y1 >= 0 && box.x2 <= instance.width() && box.y2 <= instance.height();
        if (!visible) instance.animate({ center: { eles: node }, zoom: Math.max(instance.zoom(), 0.9) }, { duration: 300 });
      }
    }
  }, [selected, highlight, source, layout, faults]);

  const zoom = (factor: number) => {
    const instance = cy.current;
    if (!instance) return;
    instance.animate(
      { zoom: { level: instance.zoom() * factor, renderedPosition: { x: instance.width() / 2, y: instance.height() / 2 } } },
      { duration: 150 },
    );
  };

  return (
    <div className="relative h-full w-full">
      <div ref={host} role="img" aria-label={label} className="h-full w-full" />
      <div className="absolute top-3 right-3 flex flex-col gap-1 rounded-md border border-border bg-surface p-0.5 shadow-sm">
        <Button variant="ghost" size="icon-sm" onClick={() => zoom(1.25)} aria-label="Zoom in">
          <Plus />
        </Button>
        <Button variant="ghost" size="icon-sm" onClick={() => zoom(0.8)} aria-label="Zoom out">
          <Minus />
        </Button>
        <Button variant="ghost" size="icon-sm" onClick={() => cy.current?.animate({ fit: { eles: cy.current.elements(), padding: PADDING } }, { duration: 250 })} aria-label="Fit to view">
          <Maximize />
        </Button>
      </div>
    </div>
  );
}
