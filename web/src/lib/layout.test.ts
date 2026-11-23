import { describe, expect, it } from "vitest";

import { sampleBundle } from "@/test/relate";

import { KINDS, layoutTopology, type PlacedNode, type TopoBuilding, type TopoEdge, type TopoNode } from "./layout";

function sampleTopology() {
  const { graph } = sampleBundle();
  const kinds = new Set(KINDS);
  const nodes: TopoNode[] = graph.nodes.flatMap((n) => {
    const kind = n.labels.find((l) => kinds.has(l));
    return kind ? [{ id: n.id, kind, name: typeof n.props.name === "string" ? n.props.name : n.id }] : [];
  });
  const ids = new Set(nodes.map((n) => n.id));
  const edges: TopoEdge[] = graph.rels.filter((r) => ids.has(r.s) && ids.has(r.t)).map((r) => ({ s: r.s, t: r.t, type: r.type }));
  const name = (id: string) => {
    const props = graph.nodes.find((n) => n.id === id)?.props;
    return typeof props?.name === "string" ? props.name : id;
  };
  const buildings: TopoBuilding[] = graph.nodes
    .filter((n) => n.labels.includes("Building"))
    .map((b) => ({
      id: b.id,
      name: name(b.id),
      zones: nodes.filter((n) => n.kind === "Zone" && n.id.startsWith(`${b.id}-`)).map((n) => n.id),
      ets: graph.rels.filter((r) => r.type === "SERVES_BUILDING" && r.t === b.id).map((r) => r.s),
    }));
  return { nodes, edges, buildings };
}

const byId = (nodes: PlacedNode[]) => new Map(nodes.map((n) => [n.id, n]));

describe("layoutTopology", () => {
  const input = sampleTopology();

  it("places every topology node once, in its kind's column", () => {
    const layout = layoutTopology(input);
    expect(layout.nodes).toHaveLength(input.nodes.length);
    const columns = new Map(layout.nodes.map((n) => [n.kind, n.x]));
    expect(columns.get("CoolingPlant")).toBeLessThan(columns.get("ETS") ?? 0);
    expect(columns.get("ETS")).toBeLessThan(columns.get("AHU") ?? 0);
    expect(columns.get("VAV")).toBe(columns.get("FCU"));
    expect(columns.get("Zone")).toBeLessThan(columns.get("Room") ?? 0);
  });

  it("never stacks two nodes on the same spot", () => {
    const layout = layoutTopology(input);
    for (const a of layout.nodes) {
      for (const b of layout.nodes) {
        if (a !== b && a.x === b.x) expect(Math.abs(a.y - b.y)).toBeGreaterThanOrEqual(38 - 1e-9);
      }
    }
  });

  it("centres parents on their children, which sit to the right", () => {
    const layout = layoutTopology(input);
    const nodes = byId(layout.nodes);
    for (const node of layout.nodes) {
      const kids = layout.nodes.filter((n) => n.parent === node.id);
      if (!kids.length) continue;
      for (const kid of kids) expect(kid.x).toBeGreaterThan(node.x);
      const ys = kids.map((k) => k.y);
      expect(node.y).toBeCloseTo((Math.min(...ys) + Math.max(...ys)) / 2);
      expect(nodes.get(node.id)).toBeDefined();
    }
  });

  it("keeps each building in one contiguous band", () => {
    const layout = layoutTopology(input);
    const bands = layout.groups.map((g) => {
      const ys = layout.nodes.filter((n) => n.group === g.id).map((n) => n.y);
      return { id: g.id, min: Math.min(...ys), max: Math.max(...ys) };
    });
    expect(bands).toHaveLength(3);
    for (const a of bands) for (const b of bands) if (a !== b) expect(a.max < b.min || b.max < a.min).toBe(true);
  });

  it("assigns equipment to buildings through the supply chain", () => {
    const nodes = byId(layoutTopology(input).nodes);
    expect(nodes.get("SMP-B2-AHU-1")?.group).toBe("SMP-B2");
    expect(nodes.get("SMP-B2-AHU-1-VAV-1")?.group).toBe("SMP-B2");
    expect(nodes.get("SMP-B3-FCU-1")?.group).toBe("SMP-B3");
    expect(nodes.get("SMP-DCP")?.group).toBeNull();
    expect(nodes.get("SMP-B1-AHU-1")?.label).toBe("AHU-1");
    expect(nodes.get("SMP-B1-ETS")?.label).toBe("Energy transfer station");
  });

  it("puts thermal storage just above the plant it buffers", () => {
    const nodes = byId(layoutTopology(input).nodes);
    const plant = nodes.get("SMP-DCP");
    const tank = nodes.get("SMP-TES");
    expect(tank?.x).toBe(plant?.x);
    expect((plant?.y ?? 0) - (tank?.y ?? 0)).toBe(38);
  });

  it("stops at the requested depth and is deterministic", () => {
    const zones = layoutTopology(input, 4);
    expect(zones.nodes.some((n) => n.kind === "Room")).toBe(false);
    expect(zones.nodes.filter((n) => n.kind === "Zone")).toHaveLength(11);
    const shuffled = { ...input, nodes: [...input.nodes].reverse(), edges: [...input.edges].reverse() };
    expect(layoutTopology(shuffled).nodes.sort((a, b) => a.id.localeCompare(b.id))).toEqual(
      layoutTopology(input).nodes.sort((a, b) => a.id.localeCompare(b.id)),
    );
  });
});
