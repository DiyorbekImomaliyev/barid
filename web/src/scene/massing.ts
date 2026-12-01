/**
 * Hand-authored massing by building use. The store has no footprints, so each use
 * type gets a recognisable shape; `buildSite` scales it so the floor area matches the store.
 * Nominal coordinates: metres, x east, z south, origin at the north-west corner.
 */
export type Vec2 = [number, number];

export interface Rect {
  x0: number;
  z0: number;
  x1: number;
  z1: number;
}

export interface PartDef {
  id: string;
  outer: Vec2[];
  holes: Vec2[][];
  /** Lowest and highest floor level the part spans. */
  base: number;
  top: number;
  /** The roof that carries the AHU boxes. */
  main: boolean;
}

/** A run of floor plate that zones are laid along: `axis` is the long direction, `dir` the walking order. */
export interface BayDef {
  rect: Rect;
  axis: "x" | "z";
  dir: 1 | -1;
  /** Auditorium blocks take auditorium rooms only. */
  tag?: "auditorium";
}

export interface Recipe {
  parts: PartDef[];
  bays: (level: number) => BayDef[];
  /** The main door and the first metres of its path, so paths leave the building cleanly. */
  door: Vec2[];
}

const rect = (x0: number, z0: number, x1: number, z1: number): Rect => ({ x0, z0, x1, z1 });
const poly = (r: Rect): Vec2[] => [
  [r.x0, r.z0],
  [r.x1, r.z0],
  [r.x1, r.z1],
  [r.x0, r.z1],
];

/** Lecture hall: an L-shaped teaching wing with single-storey auditorium blocks in the crook. */
function lecture(floors: number, auditoria: number): Recipe {
  const top = floors - 1;
  const audA = rect(46, 18, 70, 43.4);
  const audB = rect(18, 43, 40.5, 65.4);
  const blocks = [audA, audB].slice(0, Math.min(2, auditoria));
  const wingBays: BayDef[] = [
    { rect: rect(0, 18, 18, 65.4), axis: "z", dir: -1 },
    { rect: rect(0, 0, 70, 18), axis: "x", dir: 1 },
  ];
  return {
    parts: [
      {
        id: "wing",
        outer: [
          [0, 0],
          [70, 0],
          [70, 18],
          [18, 18],
          [18, 65.4],
          [0, 65.4],
        ],
        holes: [],
        base: 0,
        top,
        main: true,
      },
      ...blocks.map((r, i) => ({ id: `auditorium-${String(i + 1)}`, outer: poly(r), holes: [], base: 0, top: 0, main: false })),
    ],
    bays: (level) =>
      level === 0 ? [...blocks.map((r) => ({ rect: r, axis: "x" as const, dir: 1 as const, tag: "auditorium" as const })), ...wingBays] : wingBays,
    door: [
      [18, 30],
      [43.25, 30],
      [43.25, 70],
    ],
  };
}

/** Library: a ring around a courtyard; the top floor steps back from both edges. */
function library(floors: number): Recipe {
  const stepped = floors >= 2;
  const lowTop = stepped ? floors - 2 : floors - 1;
  const ring = (o: number, i: number): BayDef[] => [
    { rect: rect(o, o, 58 - o, i), axis: "x", dir: 1 },
    { rect: rect(58 - i, i, 58 - o, 58 - i), axis: "z", dir: 1 },
    { rect: rect(o, 58 - i, 58 - o, 58 - o), axis: "x", dir: -1 },
    { rect: rect(o, i, i, 58 - i), axis: "z", dir: -1 },
  ];
  const parts: PartDef[] = [{ id: "ring", outer: poly(rect(0, 0, 58, 58)), holes: [poly(rect(15, 15, 43, 43))], base: 0, top: lowTop, main: !stepped }];
  if (stepped)
    parts.push({ id: "ring-top", outer: poly(rect(4, 4, 54, 54)), holes: [poly(rect(12, 12, 46, 46))], base: floors - 1, top: floors - 1, main: true });
  return {
    parts,
    bays: (level) => (stepped && level === floors - 1 ? ring(4, 12) : ring(0, 15)),
    door: [
      [29, 58],
      [29, 62],
    ],
  };
}

/** Laboratory: a long bar with a stair core on the north face. */
function laboratory(floors: number): Recipe {
  return {
    parts: [
      {
        id: "bar",
        outer: [
          [0, 0],
          [44, 0],
          [44, -6],
          [56, -6],
          [56, 0],
          [100, 0],
          [100, 21],
          [0, 21],
        ],
        holes: [],
        base: 0,
        top: floors - 1,
        main: true,
      },
    ],
    bays: () => [{ rect: rect(0, 0, 100, 21), axis: "x", dir: 1 }],
    door: [
      [50, -6],
      [50, -10],
    ],
  };
}

/** Office: a low bar with an entrance recess on the south face. */
function office(floors: number): Recipe {
  return {
    parts: [
      {
        id: "block",
        outer: [
          [0, 0],
          [46, 0],
          [46, 26],
          [28, 26],
          [28, 22],
          [18, 22],
          [18, 26],
          [0, 26],
        ],
        holes: [],
        base: 0,
        top: floors - 1,
        main: true,
      },
    ],
    bays: () => [{ rect: rect(0, 0, 46, 22), axis: "x", dir: 1 }],
    door: [
      [23, 22],
      [23, 30],
    ],
  };
}

export function recipeFor(useType: string, floors: number, auditoria: number): Recipe {
  if (useType.includes("lecture")) return lecture(floors, auditoria);
  if (useType.includes("library")) return library(floors);
  if (useType.includes("laboratory")) return laboratory(floors);
  return office(floors);
}

export function ringArea(ring: Vec2[]): number {
  let a = 0;
  ring.forEach(([x0, z0], i) => {
    const [x1, z1] = ring[(i + 1) % ring.length] ?? [x0, z0];
    a += x0 * z1 - x1 * z0;
  });
  return Math.abs(a) / 2;
}

export function partArea(p: { outer: Vec2[]; holes: Vec2[][] }): number {
  return ringArea(p.outer) - p.holes.reduce((s, h) => s + ringArea(h), 0);
}
