/**
 * Layered tidy-tree layout for the cooling topology, left to right: plant, energy transfer
 * stations, air handlers, terminal units, zones, rooms. Each node sits in its kind's column;
 * leaves take consecutive rows and parents centre on their children, so every building's
 * equipment forms one contiguous band. Written here because the usual layered layouts
 * (ELK, dagre bindings) carry licences this project cannot ship.
 */

/** Column of each node kind. Terminal units (VAV, FCU) share a column. */
export const LAYERS: Readonly<Record<string, number>> = {
  ThermalStorage: 0,
  CoolingPlant: 0,
  Chiller: 0,
  ETS: 1,
  AHU: 2,
  VAV: 3,
  FCU: 3,
  Zone: 4,
  Room: 5,
};

export const KINDS = Object.keys(LAYERS);

/** Relationships that form the supply tree; others (BUFFERS) are drawn but not laid out. */
export const TREE_TYPES = new Set(["SUPPLIES_ETS", "CHW_SUPPLIES", "FEEDS", "SERVES", "HAS_ROOM"]);

export interface TopoNode {
  id: string;
  kind: string;
  name: string;
}

export interface TopoEdge {
  s: string;
  t: string;
  type: string;
}

export interface TopoBuilding {
  id: string;
  name: string;
  zones: readonly string[];
  ets: readonly string[];
}

export interface PlacedNode extends TopoNode {
  x: number;
  y: number;
  layer: number;
  parent: string | null;
  /** Building the node belongs to, when it belongs to one. */
  group: string | null;
  /** Name without the building prefix ("Library AHU-1" in Library is "AHU-1"). */
  label: string;
}

export interface Layout {
  nodes: PlacedNode[];
  edges: TopoEdge[];
  groups: { id: string; name: string }[];
}

export interface Spacing {
  column: number;
  row: number;
  /** Extra rows between buildings. */
  groupGap: number;
}

const DEFAULT_SPACING: Spacing = { column: 210, row: 38, groupGap: 0.9 };
const collator = new Intl.Collator("en", { numeric: true, sensitivity: "base" });

export function layerOf(kind: string): number {
  return LAYERS[kind] ?? 99;
}

function shortLabel(name: string, groupName: string | undefined): string {
  if (!groupName || !name.toLowerCase().startsWith(`${groupName.toLowerCase()} `)) return name;
  const rest = name.slice(groupName.length + 1);
  return rest.charAt(0).toUpperCase() + rest.slice(1);
}

/** Place every node up to column `depth` (4 = zones, 5 = rooms). Deterministic. */
export function layoutTopology(
  input: { nodes: readonly TopoNode[]; edges: readonly TopoEdge[]; buildings: readonly TopoBuilding[] },
  depth = 5,
  spacing: Spacing = DEFAULT_SPACING,
): Layout {
  const shown = input.nodes.filter((n) => layerOf(n.kind) <= depth);
  const byId = new Map(shown.map((n) => [n.id, n]));
  const groupOf = new Map<string, string>();
  const groupName = new Map(input.buildings.map((b) => [b.id, b.name]));
  for (const b of input.buildings) for (const id of [...b.zones, ...b.ets]) groupOf.set(id, b.id);

  const parentOf = new Map<string, string>();
  const children = new Map<string, string[]>();
  const edges = input.edges
    .filter((e) => byId.has(e.s) && byId.has(e.t))
    .sort((a, b) => collator.compare(a.s, b.s) || collator.compare(a.t, b.t) || a.type.localeCompare(b.type));
  for (const e of edges) {
    const s = byId.get(e.s);
    const t = byId.get(e.t);
    if (!s || !t || !TREE_TYPES.has(e.type) || layerOf(t.kind) <= layerOf(s.kind) || parentOf.has(e.t)) continue;
    parentOf.set(e.t, e.s);
    children.set(e.s, [...(children.get(e.s) ?? []), e.t]);
  }

  const rowOf = new Map<string, number>();
  const placed = new Set<string>();
  let slot = 0;
  let lastGroup: string | null | undefined;

  const visit = (id: string) => {
    if (placed.has(id)) return;
    placed.add(id);
    const parent = parentOf.get(id);
    if (!groupOf.has(id) && parent && groupOf.has(parent)) groupOf.set(id, groupOf.get(parent) ?? "");
    const group = groupOf.get(id) ?? null;
    const kids = (children.get(id) ?? [])
      .filter((k) => !placed.has(k))
      .sort((a, b) => {
        const ga = groupOf.get(a) ?? groupOf.get(id) ?? "";
        const gb = groupOf.get(b) ?? groupOf.get(id) ?? "";
        return collator.compare(ga, gb) || collator.compare(byId.get(a)?.name ?? a, byId.get(b)?.name ?? b);
      });
    if (!kids.length) {
      if (lastGroup !== undefined && group !== lastGroup) slot += spacing.groupGap;
      rowOf.set(id, slot);
      slot += 1;
      lastGroup = group;
      return;
    }
    for (const kid of kids) visit(kid);
    const rows = kids.map((k) => rowOf.get(k) ?? 0);
    rowOf.set(id, (Math.min(...rows) + Math.max(...rows)) / 2);
  };

  const roots = shown
    .filter((n) => !parentOf.has(n.id))
    .sort((a, b) => layerOf(a.kind) - layerOf(b.kind) || collator.compare(a.kind, b.kind) || collator.compare(a.id, b.id));
  for (const root of roots) visit(root.id);

  // A childless root tied by a non-tree edge (storage BUFFERS a plant) sits just above its
  // partner instead of at the bottom, when its column is free there.
  for (const node of roots) {
    if (children.get(node.id)?.length) continue;
    const tie = edges.find((e) => !TREE_TYPES.has(e.type) && (e.s === node.id || e.t === node.id));
    const partnerRow = tie ? rowOf.get(tie.s === node.id ? tie.t : tie.s) : undefined;
    if (partnerRow === undefined) continue;
    const layer = layerOf(node.kind);
    const target = partnerRow - 1;
    const clash = shown.some(
      (m) => m.id !== node.id && layerOf(m.kind) === layer && Math.abs((rowOf.get(m.id) ?? Number.NaN) - target) < 1,
    );
    if (!clash) rowOf.set(node.id, target);
  }

  const nodes = shown.map<PlacedNode>((n) => {
    const layer = layerOf(n.kind);
    const group = groupOf.get(n.id) ?? null;
    return {
      ...n,
      layer,
      x: layer * spacing.column,
      y: (rowOf.get(n.id) ?? 0) * spacing.row,
      parent: parentOf.get(n.id) ?? null,
      group,
      label: shortLabel(n.name, group ? groupName.get(group) : undefined),
    };
  });
  const used = new Set(nodes.flatMap((n) => (n.group ? [n.group] : [])));
  return {
    nodes,
    edges,
    groups: input.buildings.filter((b) => used.has(b.id)).map((b) => ({ id: b.id, name: b.name })),
  };
}
