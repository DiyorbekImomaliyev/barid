import type { Status, Twin } from "@/data/model";
import type { Campus, Room, Zone } from "@/data/types";
import { SCENE } from "@/scene/constants";
import { partArea, recipeFor, type BayDef, type Rect, type Vec2 } from "@/scene/massing";

export type { Rect, Vec2 } from "@/scene/massing";

/** A schematic, deterministic layout built only from graph rows. All building parts are building-local. */
export interface Seg {
  a: Vec2;
  b: Vec2;
}

export interface RoomPiece {
  room: string;
  name: string;
  rect: Rect;
}

export interface TileModel {
  zone: string;
  label: string;
  rooms: number;
  status: Status | null;
  /** Bounding box centre and size on the floor plate, building-local. */
  x: number;
  z: number;
  w: number;
  d: number;
  pieces: RoomPiece[];
  /** Where the zone's value sits. */
  anchor: Vec2;
  ahu: string | null;
  ets: string | null;
  /** Duct or pipe run on the floor: from under the AHU (or from the ETS riser) along the corridor to the anchor. */
  route: Vec2[];
}

export interface FloorModel {
  id: string;
  level: number;
  status: Status | null;
  tiles: TileModel[];
  walls: Seg[];
  /** Corridor centre line, for duct runs. */
  spine: Vec2[];
}

export interface PartModel {
  id: string;
  outer: Vec2[];
  holes: Vec2[][];
  base: number;
  top: number;
  main: boolean;
}

export interface AhuModel {
  id: string;
  name: string;
  x: number;
  z: number;
  /** Long side along x? */
  alongX: boolean;
}

export interface EtsModel {
  id: string;
  /** Box centre at the foot of the facade, and the riser line just outside it. */
  x: number;
  z: number;
  riser: Vec2;
  /** Outward normal of the facade it sits on. */
  normal: Vec2;
  /** The part whose facade the riser climbs. */
  part: string;
}

export interface BuildingModel {
  id: string;
  code: string;
  name: string;
  /** Centre of the footprint box on the site, metres (x east, z south). */
  x: number;
  z: number;
  w: number;
  d: number;
  floors: FloorModel[];
  status: Status | null;
  parts: PartModel[];
  ahus: AhuModel[];
  ets: EtsModel | null;
  /** Door and the first metres of its path, building-local. */
  door: Vec2[];
}

export interface PlantModel {
  id: string;
  name: string;
  /** Yard centre and size (compat: x, z, w, d), hall height. */
  x: number;
  z: number;
  w: number;
  d: number;
  h: number;
  yard: Rect;
  hall: Rect;
  towers: Vec2[];
  tank: { id: string; x: number; z: number } | null;
  outlet: Vec2;
}

export interface PipeRoute {
  building: string;
  ets: string;
  /** World x/z from the plant outlet to the ETS riser. */
  points: Vec2[];
}

export interface SiteModel {
  buildings: BuildingModel[];
  pad: { x: number; z: number; w: number; d: number };
  plant: PlantModel;
  boundary: Rect;
  roads: Rect[];
  quad: Rect;
  paths: Rect[];
  carPark: { rect: Rect; stalls: Seg[] };
  palms: { x: number; z: number; s: number; r: number }[];
  pipes: PipeRoute[];
}

const M_PER_DEG_LAT = 110_574;
const EPS = 1e-6;

// ---------------------------------------------------------------- small geometry

const rectW = (r: Rect) => r.x1 - r.x0;
const rectD = (r: Rect) => r.z1 - r.z0;
const grow = (r: Rect, m: number): Rect => ({ x0: r.x0 - m, z0: r.z0 - m, x1: r.x1 + m, z1: r.z1 + m });
const shift = (r: Rect, x: number, z: number): Rect => ({ x0: r.x0 + x, z0: r.z0 + z, x1: r.x1 + x, z1: r.z1 + z });
const overlaps = (a: Rect, b: Rect) => a.x0 < b.x1 && a.x1 > b.x0 && a.z0 < b.z1 && a.z1 > b.z0;
const inside = (r: Rect, x: number, z: number) => x >= r.x0 && x <= r.x1 && z >= r.z0 && z <= r.z1;
const centre = (r: Rect): Vec2 => [(r.x0 + r.x1) / 2, (r.z0 + r.z1) / 2];

function bboxOf(points: Vec2[]): Rect {
  const xs = points.map((p) => p[0]);
  const zs = points.map((p) => p[1]);
  return { x0: Math.min(...xs), z0: Math.min(...zs), x1: Math.max(...xs), z1: Math.max(...zs) };
}

function segRect(a: Vec2, b: Vec2, w: number): Rect {
  return grow({ x0: Math.min(a[0], b[0]), z0: Math.min(a[1], b[1]), x1: Math.max(a[0], b[0]), z1: Math.max(a[1], b[1]) }, w / 2);
}

/** Bay coordinates: u along the walking direction, v across. */
function bayLen(b: BayDef) {
  return b.axis === "x" ? rectW(b.rect) : rectD(b.rect);
}
function bayDepth(b: BayDef) {
  return b.axis === "x" ? rectD(b.rect) : rectW(b.rect);
}
function bayPoint(b: BayDef, u: number, v: number): Vec2 {
  const r = b.rect;
  if (b.axis === "x") return [b.dir === 1 ? r.x0 + u : r.x1 - u, r.z0 + v];
  return [r.x0 + v, b.dir === 1 ? r.z0 + u : r.z1 - u];
}
function bayRect(b: BayDef, u0: number, u1: number, v0: number, v1: number): Rect {
  const p = bayPoint(b, u0, v0);
  const q = bayPoint(b, u1, v1);
  return { x0: Math.min(p[0], q[0]), z0: Math.min(p[1], q[1]), x1: Math.max(p[0], q[0]), z1: Math.max(p[1], q[1]) };
}
function baySeg(b: BayDef, u0: number, v0: number, u1: number, v1: number): Seg {
  return { a: bayPoint(b, u0, v0), b: bayPoint(b, u1, v1) };
}

/** Polyline helpers for the corridor spine. */
function lengths(pl: Vec2[]): number[] {
  const out = [0];
  for (let i = 1; i < pl.length; i++) {
    const a = pl[i - 1] ?? [0, 0];
    const b = pl[i] ?? [0, 0];
    out.push((out[i - 1] ?? 0) + Math.hypot(b[0] - a[0], b[1] - a[1]));
  }
  return out;
}

function nearestOn(pl: Vec2[], p: Vec2): { s: number; point: Vec2 } {
  const cum = lengths(pl);
  let best = { s: 0, point: pl[0] ?? p, d: Infinity };
  for (let i = 1; i < pl.length; i++) {
    const a = pl[i - 1] ?? [0, 0];
    const b = pl[i] ?? [0, 0];
    const dx = b[0] - a[0];
    const dz = b[1] - a[1];
    const len2 = dx * dx + dz * dz;
    const t = len2 < EPS ? 0 : Math.min(1, Math.max(0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dz) / len2));
    const q: Vec2 = [a[0] + dx * t, a[1] + dz * t];
    const d = Math.hypot(q[0] - p[0], q[1] - p[1]);
    if (d < best.d) best = { s: (cum[i - 1] ?? 0) + Math.sqrt(len2) * t, point: q, d };
  }
  return { s: best.s, point: best.point };
}

function pointAt(pl: Vec2[], cum: number[], s: number): Vec2 {
  for (let i = 1; i < pl.length; i++) {
    const c0 = cum[i - 1] ?? 0;
    const c1 = cum[i] ?? 0;
    if (s <= c1 + EPS) {
      const a = pl[i - 1] ?? [0, 0];
      const b = pl[i] ?? [0, 0];
      const t = c1 - c0 < EPS ? 0 : (s - c0) / (c1 - c0);
      return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
    }
  }
  return pl[pl.length - 1] ?? [0, 0];
}

function subPolyline(pl: Vec2[], s0: number, s1: number): Vec2[] {
  const cum = lengths(pl);
  const lo = Math.min(s0, s1);
  const hi = Math.max(s0, s1);
  const out: Vec2[] = [pointAt(pl, cum, lo)];
  cum.forEach((c, i) => {
    const p = pl[i];
    if (p && c > lo + EPS && c < hi - EPS) out.push(p);
  });
  out.push(pointAt(pl, cum, hi));
  return s0 <= s1 ? out : out.reverse();
}

/** Deterministic pseudo-random numbers, so the layout is the same on every load. */
function rng(seed: number) {
  let s = seed >>> 0;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 2 ** 32;
  };
}

// ---------------------------------------------------------------- zone names

/** Short zone names from their rooms: "Auditorium A", "Classrooms 101–103", "Offices 113–116". */
export function zoneName(id: string, rooms: string[]): string {
  if (rooms.length === 1) return rooms[0] ?? id;
  const nums = rooms.map((r) => /(\d+)$/.exec(r)?.[1]).filter((n): n is string => Boolean(n));
  const first = rooms[0] ?? "";
  const kind = first.startsWith("Classroom")
    ? "Classrooms"
    : first.startsWith("Faculty office") || first.startsWith("Office")
      ? "Offices"
      : first.startsWith("Group study")
        ? "Group study"
        : "Rooms";
  if (nums.length === rooms.length && nums.length > 1) return `${kind} ${nums[0] ?? ""}–${nums[nums.length - 1] ?? ""}`;
  return `${kind} (${String(rooms.length)})`;
}

// ---------------------------------------------------------------- floors

interface Piece {
  bay: BayDef;
  u0: number;
  u1: number;
}

/**
 * Zones laid along the floor's bays in id order, lengths by area; auditorium rooms go to the
 * auditorium blocks. A zone with several rooms gets a corridor spine with rooms on both sides
 * when the bay is deep enough.
 */
function layoutFloor(
  zones: Zone[],
  roomsOf: (zone: string) => Room[],
  bays: BayDef[],
  zoneStatus: Map<string, Status>,
): { tiles: TileModel[]; walls: Seg[]; spine: Vec2[] } {
  const isAud = (z: Zone) => {
    const r = roomsOf(z.id);
    return r.length > 0 && r.every((x) => x.use === "auditorium");
  };
  const audBays = bays.filter((b) => b.tag === "auditorium");
  const strip = bays.filter((b) => b.tag !== "auditorium");
  const sorted = [...zones].sort((a, b) => a.id.localeCompare(b.id));
  const audZones = sorted.filter(isAud).slice(0, audBays.length);
  const stripZones = sorted.filter((z) => !audZones.includes(z));

  const walls: Seg[] = [];
  const tiles: TileModel[] = [];
  const corridor = SCENE.corridor;
  const door = SCENE.door;

  const tile = (z: Zone, pieces: RoomPiece[], anchor: Vec2): TileModel => {
    const box = bboxOf(pieces.flatMap((p) => [[p.rect.x0, p.rect.z0] as Vec2, [p.rect.x1, p.rect.z1] as Vec2]));
    const rooms = roomsOf(z.id);
    return {
      zone: z.id,
      label: zoneName(
        z.id,
        rooms.map((r) => r.name),
      ),
      rooms: rooms.length,
      status: zoneStatus.get(z.id) ?? null,
      x: (box.x0 + box.x1) / 2,
      z: (box.z0 + box.z1) / 2,
      w: rectW(box),
      d: rectD(box),
      pieces,
      anchor,
      ahu: z.ahu,
      ets: z.ets,
      route: [],
    };
  };

  // Auditorium blocks: one room each, the whole block.
  audZones.forEach((z, i) => {
    const b = audBays[i];
    if (!b) return;
    const room = roomsOf(z.id)[0];
    tiles.push(tile(z, [{ room: room?.id ?? z.id, name: room?.name ?? z.id, rect: b.rect }], centre(b.rect)));
  });

  // The strip: zones along the bays, lengths by area.
  const total = strip.reduce((s, b) => s + bayLen(b), 0);
  const area = stripZones.reduce((s, z) => s + z.area_m2, 0);
  const cuts: number[] = [0];
  for (const z of stripZones) cuts.push((cuts[cuts.length - 1] ?? 0) + (total * z.area_m2) / Math.max(EPS, area));
  // Snap cuts that land within a metre of a bay end, so no sliver pieces appear.
  const bayEnds: number[] = [];
  strip.reduce((s, b) => {
    bayEnds.push(s + bayLen(b));
    return s + bayLen(b);
  }, 0);
  for (let i = 1; i < cuts.length - 1; i++) {
    const c = cuts[i] ?? 0;
    const near = bayEnds.find((e) => Math.abs(e - c) < 1);
    if (near !== undefined) cuts[i] = near;
  }

  /** Splits a strip interval [s0, s1] into per-bay pieces. */
  const piecesOf = (s0: number, s1: number): Piece[] => {
    const out: Piece[] = [];
    let start = 0;
    for (const b of strip) {
      const len = bayLen(b);
      const a = Math.max(s0, start);
      const e = Math.min(s1, start + len);
      if (e - a > EPS) out.push({ bay: b, u0: a - start, u1: e - start });
      start += len;
    }
    return out;
  };

  stripZones.forEach((z, i) => {
    const s0 = cuts[i] ?? 0;
    const s1 = cuts[i + 1] ?? total;
    const pieces = piecesOf(s0, s1);
    const rooms = roomsOf(z.id);
    const len = s1 - s0;

    // Zone boundary walls across the bay, with a door gap in the middle (corridor line).
    for (const p of pieces) {
      const d = bayDepth(p.bay);
      if (s0 > EPS && p === pieces[0] && p.u0 > EPS) {
        walls.push(baySeg(p.bay, p.u0, 0, p.u0, (d - door) / 2), baySeg(p.bay, p.u0, (d + door) / 2, p.u0, d));
      }
    }

    const doubleLoaded = rooms.length > 1 && pieces.every((p) => bayDepth(p.bay) >= SCENE.corridorMinDepth);
    const rows: Room[][] = doubleLoaded ? [rooms.slice(0, Math.ceil(rooms.length / 2)), rooms.slice(Math.ceil(rooms.length / 2))] : [rooms];
    const roomPieces: RoomPiece[] = [];
    const rowAPieces: RoomPiece[] = [];

    rows.forEach((row, r) => {
      const rowArea = row.reduce((s, x) => s + x.area_m2, 0);
      let t = 0;
      const items = row.length ? row : [{ id: z.id, name: zoneName(z.id, []), area_m2: 1 } as Room];
      items.forEach((room, k) => {
        const t0 = t;
        const t1 = k === items.length - 1 ? len : t + (len * room.area_m2) / Math.max(EPS, rowArea || 1);
        t = t1;
        piecesOf(s0 + t0, s0 + t1).forEach((sp, j) => {
          const d = bayDepth(sp.bay);
          const [v0, v1] = doubleLoaded ? (r === 0 ? [0, (d - corridor) / 2] : [(d + corridor) / 2, d]) : [0, d];
          const rp = { room: room.id, name: room.name, rect: bayRect(sp.bay, sp.u0, sp.u1, v0, v1) };
          roomPieces.push(rp);
          if (r === 0) rowAPieces.push(rp);
          // Cross wall where a room starts inside its zone (not on a bay junction).
          if (k > 0 && j === 0 && sp.u0 > EPS) walls.push(baySeg(sp.bay, sp.u0, v0, sp.u0, v1));
          // Corridor wall with a door gap in the middle of the room.
          if (doubleLoaded) {
            const v = r === 0 ? v1 : v0;
            const mid = (sp.u0 + sp.u1) / 2;
            if (sp.u1 - sp.u0 > door + 1) {
              walls.push(baySeg(sp.bay, sp.u0, v, mid - door / 2, v), baySeg(sp.bay, mid + door / 2, v, sp.u1, v));
            } else walls.push(baySeg(sp.bay, sp.u0, v, sp.u1, v));
          }
        });
      });
    });

    const anchorFrom = (ps: RoomPiece[]): Vec2 => {
      const big = [...ps].sort((a, b) => rectW(b.rect) * rectD(b.rect) - rectW(a.rect) * rectD(a.rect))[0];
      if (!doubleLoaded || !ps.length) return big ? centre(big.rect) : [0, 0];
      const box = bboxOf(ps.flatMap((p) => [[p.rect.x0, p.rect.z0] as Vec2, [p.rect.x1, p.rect.z1] as Vec2]));
      return centre(box);
    };
    tiles.push(tile(z, roomPieces, anchorFrom(doubleLoaded ? rowAPieces : roomPieces)));
  });

  // Corridor spine: centre lines of the strip bays, joined at their corners.
  const spine: Vec2[] = [];
  strip.forEach((b, i) => {
    const d = bayDepth(b);
    const a = bayPoint(b, 0, d / 2);
    const e = bayPoint(b, bayLen(b), d / 2);
    const prev = strip[i - 1];
    if (prev && prev.axis !== b.axis) {
      const pa = bayPoint(prev, 0, bayDepth(prev) / 2);
      const corner: Vec2 = prev.axis === "x" ? [a[0], pa[1]] : [pa[0], a[1]];
      spine.pop();
      spine.push(corner);
    } else spine.push(a);
    spine.push(e);
  });

  return { tiles, walls, spine };
}

// ---------------------------------------------------------------- site

/** An L-shaped route that avoids the given boxes when it can (x first or z first). */
function routeL(a: Vec2, b: Vec2, avoid: Rect[]): Vec2[] {
  const clear = (pts: Vec2[]) =>
    pts.every((p, i) => {
      const q = pts[i + 1];
      if (!q) return true;
      const r = segRect(p, q, 0.5);
      return !avoid.some((o) => overlaps(r, o));
    });
  const xFirst: Vec2[] = [a, [b[0], a[1]], b];
  const zFirst: Vec2[] = [a, [a[0], b[1]], b];
  if (clear(xFirst)) return xFirst;
  if (clear(zFirst)) return zFirst;
  return xFirst;
}

/** Grows an empty rectangle from a seed until each side meets an obstacle or the limit. */
function growRect(seed: Vec2, avoid: Rect[], limit: Rect, step = 1): Rect {
  let r: Rect = { x0: seed[0] - 1, z0: seed[1] - 1, x1: seed[0] + 1, z1: seed[1] + 1 };
  const free = (q: Rect) => q.x0 >= limit.x0 && q.x1 <= limit.x1 && q.z0 >= limit.z0 && q.z1 <= limit.z1 && !avoid.some((o) => overlaps(q, o));
  if (!free(r)) return r;
  let moved = true;
  while (moved) {
    moved = false;
    for (const k of ["x0", "x1", "z0", "z1"] as const) {
      const q = { ...r, [k]: r[k] + (k.endsWith("0") ? -step : step) };
      if (free(q)) {
        r = q;
        moved = true;
      }
    }
  }
  return r;
}

function equalBesidesStatus(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (typeof a !== "object" || typeof b !== "object" || a === null || b === null) return false;
  if (Array.isArray(a) || Array.isArray(b)) {
    if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
    return a.every((x, i) => equalBesidesStatus(x, b[i]));
  }
  const ra = a as Record<string, unknown>;
  const rb = b as Record<string, unknown>;
  const keys = Object.keys(ra).filter((k) => k !== "status");
  if (keys.length !== Object.keys(rb).filter((k) => k !== "status").length) return false;
  return keys.every((k) => k in rb && equalBesidesStatus(ra[k], rb[k]));
}

/**
 * Whether two site models differ only in their statuses: the same buildings, floors, room groups and geometry. The
 * layout never depends on a status, so a new hour or a new set of cards gives the same shape; the 3D view then restyles
 * the scene it has instead of building another (a new WebGL context costs a second or more where WebGL runs on the processor).
 */
export function sameShape(a: SiteModel, b: SiteModel): boolean {
  return equalBesidesStatus(a, b);
}

export function buildSite(campus: Campus, twin: Twin): SiteModel {
  const lat0 = campus.buildings.reduce((s, b) => s + b.lat, 0) / campus.buildings.length;
  const lon0 = campus.buildings.reduce((s, b) => s + b.lon, 0) / campus.buildings.length;
  const mPerDegLon = M_PER_DEG_LAT * Math.cos((lat0 * Math.PI) / 180) * 1.0067;
  const roomsByZone = new Map<string, Room[]>();
  for (const r of campus.rooms) roomsByZone.set(r.zone, [...(roomsByZone.get(r.zone) ?? []), r]);
  const roomsOf = (z: string) => roomsByZone.get(z) ?? [];

  const buildings: BuildingModel[] = campus.buildings.map((b) => {
    const floors = campus.floors.filter((f) => f.building === b.id).sort((a, c) => a.level - c.level);
    const ground = floors[0];
    const auditoria = ground ? campus.zones.filter((z) => z.floor === ground.id && roomsOf(z.id).some((r) => r.use === "auditorium")).length : 0;
    const recipe = recipeFor(b.use_type, Math.max(1, floors.length), auditoria);
    // Scale so the total floor area matches the store.
    const nominal = floors.reduce((s, f) => s + recipe.parts.filter((p) => f.level >= p.base && f.level <= p.top).reduce((t, p) => t + partArea(p), 0), 0);
    const k = Math.sqrt(b.floor_area_m2 / Math.max(EPS, nominal));
    const allPts = recipe.parts.flatMap((p) => p.outer);
    const nb = bboxOf(allPts);
    const cx = ((nb.x0 + nb.x1) / 2) * k;
    const cz = ((nb.z0 + nb.z1) / 2) * k;
    const tp = (p: Vec2): Vec2 => [p[0] * k - cx, p[1] * k - cz];
    const tr = (r: Rect): Rect => ({ x0: r.x0 * k - cx, z0: r.z0 * k - cz, x1: r.x1 * k - cx, z1: r.z1 * k - cz });
    const parts: PartModel[] = recipe.parts.map((p) => ({ ...p, outer: p.outer.map(tp), holes: p.holes.map((h) => h.map(tp)) }));
    const box = bboxOf(parts.flatMap((p) => p.outer));

    const floorModels: FloorModel[] = floors.map((f) => {
      const bays = recipe.bays(f.level).map((bay) => ({ ...bay, rect: tr(bay.rect) }));
      const zones = campus.zones.filter((z) => z.floor === f.id);
      const { tiles, walls, spine } = layoutFloor(zones, roomsOf, bays, twin.zoneStatus);
      // Exterior walls: the outline of every part on this level (the dollhouse cut).
      for (const p of parts.filter((q) => f.level >= q.base && f.level <= q.top)) {
        for (const ring of [p.outer, ...p.holes]) ring.forEach((a, i) => walls.push({ a, b: ring[(i + 1) % ring.length] ?? a }));
      }
      return { id: f.id, level: f.level, status: twin.floorStatus.get(f.id) ?? null, tiles, walls, spine };
    });

    // AHU boxes in a row along the longest bay of the main roof.
    const main = parts.find((p) => p.main) ?? parts[0];
    const topBays = main ? recipe.bays(main.top).filter((bay) => !bay.tag) : [];
    const longest = [...topBays].sort((p, q) => bayLen(q) - bayLen(p))[0];
    const etsRow = campus.ets.find((e) => e.building === b.id);
    const ahuRows = campus.ahus.filter((a) => a.ets !== null && a.ets === etsRow?.id).sort((p, q) => p.id.localeCompare(q.id));
    const ahus: AhuModel[] = [];
    if (longest) {
      const bay = { ...longest, rect: tr(longest.rect) };
      const step = SCENE.ahuBox.w + SCENE.ahuBox.gap;
      const span = step * ahuRows.length - SCENE.ahuBox.gap;
      ahuRows.forEach((a, i) => {
        const u = bayLen(bay) / 2 - span / 2 + SCENE.ahuBox.w / 2 + i * step;
        const [x, z] = bayPoint(bay, u, bayDepth(bay) / 2);
        ahus.push({ id: a.id, name: a.name, x, z, alongX: bay.axis === "x" });
      });
    }

    return {
      id: b.id,
      code: b.code,
      name: b.name,
      x: (b.lon - lon0) * mPerDegLon * SCENE.siteSpacing,
      z: -(b.lat - lat0) * M_PER_DEG_LAT * SCENE.siteSpacing,
      w: rectW(box),
      d: rectD(box),
      floors: floorModels,
      status: twin.buildingStatus.get(b.id) ?? null,
      parts,
      ahus,
      ets: etsRow ? { id: etsRow.id, x: 0, z: 0, riser: [0, 0], normal: [1, 0], part: main?.id ?? "" } : null,
      door: recipe.door.map(tp),
    };
  });

  const worldBox = (b: BuildingModel): Rect => shift(bboxOf(b.parts.flatMap((p) => p.outer)), b.x, b.z);
  const boxes = buildings.map(worldBox);
  const all = boxes.reduce((a, r) => ({ x0: Math.min(a.x0, r.x0), z0: Math.min(a.z0, r.z0), x1: Math.max(a.x1, r.x1), z1: Math.max(a.z1, r.z1) }));

  // Trunk main: the widest north-south gap near the middle of the campus.
  const byX = buildings.map((b, i) => ({ b, r: boxes[i] ?? all })).sort((p, q) => p.r.x0 + p.r.x1 - (q.r.x0 + q.r.x1));
  const midX = (all.x0 + all.x1) / 2;
  let trunkX = midX;
  let bestGap = -Infinity;
  for (let i = 0; i < byX.length - 1; i++) {
    const l = byX[i]?.r;
    const r = byX[i + 1]?.r;
    if (!l || !r) continue;
    const gap = r.x0 - l.x1;
    const mid = (l.x1 + r.x0) / 2;
    const score = gap - Math.abs(mid - midX) * 0.2;
    if (gap > 6 && score > bestGap) {
      bestGap = score;
      trunkX = mid;
    }
  }

  // Plant yard at the south edge, west of the trunk; pushed south until it clears every building.
  const P = SCENE.plant;
  let yard: Rect = { x0: trunkX - P.gapToTrunk - P.yard.w, z0: all.z1 - P.yard.d, x1: trunkX - P.gapToTrunk, z1: all.z1 };
  while (boxes.some((r) => overlaps(grow(r, 8), yard))) yard = shift(yard, 0, 4);
  const hall: Rect = { x0: yard.x0 + 4, z0: (yard.z0 + yard.z1) / 2 - P.hall.d / 2, x1: yard.x0 + 4 + P.hall.w, z1: (yard.z0 + yard.z1) / 2 + P.hall.d / 2 };
  const towers: Vec2[] = Array.from({ length: P.towers }, (_, i) => [hall.x1 + 4 + P.tower.r + i * (2 * P.tower.r + P.tower.gap), yard.z0 + 3 + P.tower.r]);
  // The chilled-water tank is in the export but not yet in the Campus type.
  const tankRow = (campus as Campus & { storage?: { id?: string } }).storage;
  const plant: PlantModel = {
    id: campus.plant.id,
    name: campus.plant.name,
    x: (yard.x0 + yard.x1) / 2,
    z: (yard.z0 + yard.z1) / 2,
    w: rectW(yard),
    d: rectD(yard),
    h: P.hall.h,
    yard,
    hall,
    towers,
    tank: tankRow?.id ? { id: tankRow.id, x: yard.x1 - 4 - P.tank.r, z: yard.z1 - 4 - P.tank.r } : null,
    outlet: [yard.x1, (yard.z0 + yard.z1) / 2],
  };

  // ETS on the facade that faces the trunk, on a ground-floor part (the main one when it reaches the ground).
  buildings.forEach((b, i) => {
    if (!b.ets) return;
    const box = boxes[i] ?? all;
    const east = (box.x0 + box.x1) / 2 < trunkX;
    const faceX = east ? box.x1 - b.x : box.x0 - b.x;
    // Main part first, then the tallest: the riser should climb a facade that reaches the roof.
    const groundParts = b.parts.filter((p) => p.base === 0).sort((p, q) => Number(q.main) - Number(p.main) || q.top - p.top);
    let found: { part: string; z: number; len: number } | null = null;
    for (const p of groundParts) {
      for (let j = 0; j < p.outer.length; j++) {
        const a = p.outer[j] ?? [0, 0];
        const c = p.outer[(j + 1) % p.outer.length] ?? a;
        const len = Math.abs(c[1] - a[1]);
        if (Math.abs(a[0] - faceX) < 0.01 && Math.abs(c[0] - faceX) < 0.01 && (!found || len > found.len)) found = { part: p.id, z: (a[1] + c[1]) / 2, len };
      }
      if (found) break;
    }
    const nx = east ? 1 : -1;
    const z = found?.z ?? 0;
    b.ets = {
      ...b.ets,
      x: faceX + (nx * SCENE.etsBox.d) / 2,
      z,
      riser: [faceX + nx * SCENE.riserOffset, z + SCENE.etsBox.w / 2 + 0.6],
      normal: [nx, 0],
      part: found?.part ?? b.ets.part,
    };
  });

  // Pipes: plant outlet -> trunk -> along the trunk -> the ETS.
  const pipes: PipeRoute[] = buildings.flatMap((b) => {
    if (!b.ets) return [];
    const ets: Vec2 = [b.x + b.ets.x + (b.ets.normal[0] * SCENE.etsBox.d) / 2, b.z + b.ets.z];
    return [{ building: b.id, ets: b.ets.id, points: [plant.outlet, [trunkX, plant.outlet[1]], [trunkX, ets[1]], ets] as Vec2[] }];
  });

  const boundary = grow(
    { x0: Math.min(all.x0, yard.x0), z0: Math.min(all.z0, yard.z0), x1: Math.max(all.x1, yard.x1), z1: Math.max(all.z1, yard.z1) },
    SCENE.siteMargin,
  );
  const far = 400;
  const roads: Rect[] = [
    { x0: boundary.x0 - SCENE.roadGap - SCENE.road, z0: boundary.z0 - far, x1: boundary.x0 - SCENE.roadGap, z1: boundary.z1 + SCENE.roadGap + SCENE.road },
    { x0: boundary.x0 - SCENE.roadGap - SCENE.road, z0: boundary.z1 + SCENE.roadGap, x1: boundary.x1 + far, z1: boundary.z1 + SCENE.roadGap + SCENE.road },
  ];

  // Quad: the emptiest point among the buildings, grown into a rectangle.
  const obstacles = [...boxes.map((r) => grow(r, SCENE.quadInset)), grow(yard, SCENE.quadInset)];
  const cxs = boxes.map(centre);
  const hull = bboxOf(cxs);
  let seed: Vec2 = centre(hull);
  let bestD = -Infinity;
  for (let x = hull.x0; x <= hull.x1; x += 4) {
    for (let z = hull.z0; z <= hull.z1; z += 4) {
      if (obstacles.some((o) => inside(o, x, z))) continue;
      const d = Math.min(...obstacles.map((o) => Math.max(o.x0 - x, x - o.x1, o.z0 - z, z - o.z1)));
      const pull = Math.hypot(x - (all.x0 + all.x1) / 2, z - (all.z0 + all.z1) / 2) * 0.05;
      if (d - pull > bestD) {
        bestD = d - pull;
        seed = [x, z];
      }
    }
  }
  const quad = growRect(seed, obstacles, grow(boundary, -SCENE.quadInset));

  // Car park by the west road, clear of buildings, the plant and the quad.
  const C = SCENE.carPark;
  const parkAvoid = [...boxes.map((r) => grow(r, 8)), grow(yard, 8), grow(quad, 8)];
  let park: Rect = { x0: boundary.x0 + 4, z0: boundary.z0 + 4, x1: boundary.x0 + 4 + C.w, z1: boundary.z0 + 4 + C.d };
  let bestPark = Infinity;
  for (let z = boundary.z0 + 4; z + C.d <= boundary.z1 - 4; z += 2) {
    const r: Rect = { x0: boundary.x0 + 4, z0: z, x1: boundary.x0 + 4 + C.w, z1: z + C.d };
    if (parkAvoid.some((o) => overlaps(r, o))) continue;
    const d = Math.abs(z + C.d / 2 - (boundary.z0 + boundary.z1) / 2);
    if (d < bestPark) {
      bestPark = d;
      park = r;
    }
  }
  const stalls: Seg[] = [];
  const rowDepth = C.stallDepth;
  for (const zEdge of [park.z0, park.z1]) {
    const inward = zEdge === park.z0 ? 1 : -1;
    for (let x = park.x0 + 2; x <= park.x1 - 2 + EPS; x += C.stall) stalls.push({ a: [x, zEdge], b: [x, zEdge + inward * rowDepth] });
  }

  // Paths: each building's door to the quad; the car park to the quad.
  const pathAvoid = boxes.map((r) => grow(r, 1));
  const toQuad = (p: Vec2): Vec2 => [Math.min(quad.x1, Math.max(quad.x0, p[0])), Math.min(quad.z1, Math.max(quad.z0, p[1]))];
  const paths: Rect[] = [];
  const addPolyline = (pts: Vec2[]) =>
    pts.forEach((p, i) => {
      const q = pts[i + 1];
      if (q && Math.hypot(q[0] - p[0], q[1] - p[1]) > EPS) paths.push(segRect(p, q, SCENE.path));
    });
  buildings.forEach((b) => {
    const door = b.door.map((p): Vec2 => [p[0] + b.x, p[1] + b.z]);
    const last = door[door.length - 1];
    if (!last) return;
    addPolyline(door);
    if (!inside(quad, last[0], last[1])) addPolyline(routeL(last, toQuad(last), pathAvoid));
  });
  const parkOut: Vec2 = [park.x1, (park.z0 + park.z1) / 2];
  addPolyline(routeL(parkOut, toQuad(parkOut), pathAvoid));
  addPolyline([
    [park.x0 - SCENE.roadGap, (park.z0 + park.z1) / 2],
    [park.x0, (park.z0 + park.z1) / 2],
  ]);

  // Palms: along the quad edges, the south and west boundary, and by the doors; never on a path or a building.
  const rand = rng(7);
  const keepOut = [...boxes.map((r) => grow(r, SCENE.palms.minClear)), grow(yard, 3), grow(park, 2), ...paths.map((r) => grow(r, 1.5))];
  const candidates: Vec2[] = [];
  const along = (a: Vec2, b: Vec2, step: number) => {
    const n = Math.max(1, Math.floor(Math.hypot(b[0] - a[0], b[1] - a[1]) / step));
    for (let i = 0; i <= n; i++) candidates.push([a[0] + ((b[0] - a[0]) * i) / n, a[1] + ((b[1] - a[1]) * i) / n]);
  };
  const qi = grow(quad, -3);
  along([qi.x0, qi.z0], [qi.x1, qi.z0], 11);
  along([qi.x0, qi.z1], [qi.x1, qi.z1], 11);
  along([qi.x0, qi.z0], [qi.x0, qi.z1], 11);
  along([qi.x1, qi.z0], [qi.x1, qi.z1], 11);
  const bi = grow(boundary, -4);
  along([bi.x0, bi.z1], [bi.x1, bi.z1], 16);
  along([bi.x0, bi.z0], [bi.x0, bi.z1], 16);
  const free = candidates.filter((p) => !keepOut.some((o) => inside(o, p[0], p[1])));
  const pickEvery = Math.max(1, free.length / SCENE.palms.count);
  const palms = Array.from({ length: Math.min(SCENE.palms.count, free.length) }, (_, i): Vec2 => free[Math.floor(i * pickEvery)] ?? [0, 0]).map(([x, z]) => ({
    x: x + (rand() - 0.5) * 2,
    z: z + (rand() - 0.5) * 2,
    s: SCENE.palms.scaleMin + rand() * (SCENE.palms.scaleMax - SCENE.palms.scaleMin),
    r: rand() * Math.PI * 2,
  }));

  // Duct and pipe runs on each floor: from under the AHU (or the ETS riser) along the corridor to the zone.
  for (const b of buildings) {
    const ahuAt = new Map(b.ahus.map((a) => [a.id, [a.x, a.z] as Vec2]));
    for (const f of b.floors) {
      for (const t of f.tiles) {
        const from = t.ahu ? ahuAt.get(t.ahu) : t.ets === b.ets?.id ? b.ets.riser : undefined;
        if (!from) continue;
        if (f.spine.length < 2) {
          t.route = [from, t.anchor];
          continue;
        }
        const s0 = nearestOn(f.spine, from);
        const s1 = nearestOn(f.spine, t.anchor);
        t.route = [from, ...subPolyline(f.spine, s0.s, s1.s), t.anchor];
      }
    }
  }

  return {
    buildings,
    pad: { x: (boundary.x0 + boundary.x1) / 2, z: (boundary.z0 + boundary.z1) / 2, w: rectW(boundary), d: rectD(boundary) },
    plant,
    boundary,
    roads,
    quad,
    paths,
    carPark: { rect: park, stalls },
    palms,
    pipes,
  };
}
