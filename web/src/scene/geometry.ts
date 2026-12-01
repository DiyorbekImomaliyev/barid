import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";

import { token, tokenNumber } from "@/lib/tokens";
import { SCENE } from "@/scene/constants";
import type { Rect, Seg, Vec2 } from "@/scene/layout";

/** A colour token, or the scene's local value for this theme while tokens.css still holds the old one (constants `localColor`). */
export function localColor(name: string): string {
  const theme = document.documentElement.dataset.theme === "light" ? "light" : "dark";
  return SCENE.localColor[theme][name] ?? token(name);
}

/** A theme value tokens.css does not hold yet: the token when it exists, else the scene's local value (constants `local`). */
export function localNumber(name: keyof (typeof SCENE.local)["dark"]): number {
  const v = tokenNumber(name);
  if (Number.isFinite(v)) return v;
  const theme = document.documentElement.dataset.theme === "light" ? "light" : "dark";
  return SCENE.local[theme][name];
}

/** Face tones baked into vertex colours: top, lit side, far side. */
export interface Tones {
  top: THREE.Color;
  a: THREE.Color;
  b: THREE.Color;
}

function signedArea(ring: Vec2[]): number {
  let s = 0;
  ring.forEach(([x0, z0], i) => {
    const [x1, z1] = ring[(i + 1) % ring.length] ?? [x0, z0];
    s += x0 * z1 - x1 * z0;
  });
  return s / 2;
}

/** Offsets a simple ring by d metres along its outward normals (negative = inward). Miter joins. */
export function offsetRing(ring: Vec2[], d: number): Vec2[] {
  const ccw = signedArea(ring) > 0;
  const n = ring.length;
  const normal = (a: Vec2, b: Vec2): Vec2 => {
    const dx = b[0] - a[0];
    const dz = b[1] - a[1];
    const len = Math.hypot(dx, dz) || 1;
    return ccw ? [dz / len, -dx / len] : [-dz / len, dx / len];
  };
  return ring.map((v, i) => {
    const prev = ring[(i - 1 + n) % n] ?? v;
    const next = ring[(i + 1) % n] ?? v;
    const n1 = normal(prev, v);
    const n2 = normal(v, next);
    const k = 1 + n1[0] * n2[0] + n1[1] * n2[1];
    const m = k < 1e-3 ? 0 : d / k;
    return [v[0] + (n1[0] + n2[0]) * m, v[1] + (n1[1] + n2[1]) * m];
  });
}

function shapeOf(outer: Vec2[], holes: Vec2[][]): THREE.Shape {
  // Shape y = -z, so after rotating the extrusion upright the local z comes back unchanged.
  const shape = new THREE.Shape(outer.map(([x, z]) => new THREE.Vector2(x, -z)));
  for (const h of holes) shape.holes.push(new THREE.Path(h.map(([x, z]) => new THREE.Vector2(x, -z))));
  return shape;
}

/** Keeps only position, so geometries of any origin merge cleanly. */
function positionsOnly(g: THREE.BufferGeometry): THREE.BufferGeometry {
  const src = g.index ? g.toNonIndexed() : g;
  const out = new THREE.BufferGeometry();
  out.setAttribute("position", (src.getAttribute("position") as THREE.BufferAttribute).clone());
  if (src !== g) src.dispose();
  g.dispose();
  return out;
}

/** A footprint extruded from y0 to y1. */
export function extrude(outer: Vec2[], holes: Vec2[][], y0: number, y1: number): THREE.BufferGeometry {
  const g = new THREE.ExtrudeGeometry(shapeOf(outer, holes), { depth: y1 - y0, bevelEnabled: false, curveSegments: 1 });
  g.rotateX(-Math.PI / 2);
  g.translate(0, y0, 0);
  return positionsOnly(g);
}

export function box(cx: number, cy: number, cz: number, w: number, h: number, d: number): THREE.BufferGeometry {
  const g = new THREE.BoxGeometry(w, h, d);
  g.translate(cx, cy, cz);
  return positionsOnly(g);
}

export function cylinder(cx: number, cz: number, r: number, y0: number, y1: number, segments = 18): THREE.BufferGeometry {
  const g = new THREE.CylinderGeometry(r, r, y1 - y0, segments, 1);
  g.translate(cx, (y0 + y1) / 2, cz);
  return positionsOnly(g);
}

export function merge(list: THREE.BufferGeometry[]): THREE.BufferGeometry {
  if (!list.length) return new THREE.BufferGeometry();
  const g = mergeGeometries(list, false);
  for (const x of list) x.dispose();
  return g;
}

/** Walls as thin boxes along segments. */
export function walls(segs: Seg[], y0: number, h: number, t: number): THREE.BufferGeometry {
  const parts: THREE.BufferGeometry[] = [];
  for (const { a, b } of segs) {
    const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (len < 0.05) continue;
    const g = new THREE.BoxGeometry(len + t, h, t);
    g.rotateY(-Math.atan2(b[1] - a[1], b[0] - a[0]));
    g.translate((a[0] + b[0]) / 2, y0 + h / 2, (a[1] + b[1]) / 2);
    parts.push(positionsOnly(g));
  }
  return merge(parts);
}

/** Flat rectangles (tiles), each inset by `inset`, from y to y + h. */
export function tiles(rects: Rect[], y: number, h: number, inset: number): THREE.BufferGeometry {
  return merge(
    rects
      .filter((r) => r.x1 - r.x0 > 2 * inset + 0.1 && r.z1 - r.z0 > 2 * inset + 0.1)
      .map((r) => box((r.x0 + r.x1) / 2, y + h / 2, (r.z0 + r.z1) / 2, r.x1 - r.x0 - 2 * inset, h, r.z1 - r.z0 - 2 * inset)),
  );
}

/** Flat polygons on the ground, as a triangulated shape at height y. */
export function flat(rects: Rect[], y: number): THREE.BufferGeometry {
  return merge(
    rects.map((r) => {
      const g = new THREE.PlaneGeometry(r.x1 - r.x0, r.z1 - r.z0);
      g.rotateX(-Math.PI / 2);
      g.translate((r.x0 + r.x1) / 2, y, (r.z0 + r.z1) / 2);
      return positionsOnly(g);
    }),
  );
}

const smooth = (e0: number, e1: number, x: number) => {
  const t = Math.min(1, Math.max(0, (x - e0) / (e1 - e0)));
  return t * t * (3 - 2 * t);
};

/**
 * Bakes face tones into vertex colours by each triangle's normal: top, then walls
 * blended from the lit tone to the far tone. `ao` darkens vertices near y0 (`amount` at y0, none at y1).
 * `gradient` darkens top faces away from the virtual light, linearly across the piece (a roof's top-light
 * falloff); a linear function of x and z is exact under vertex interpolation, so any footprint shape works.
 */
export function bake(
  g: THREE.BufferGeometry,
  tones: Tones,
  ao?: { y0: number; y1: number; amount?: number },
  gradient = 0,
): THREE.BufferGeometry {
  const pos = g.getAttribute("position") as THREE.BufferAttribute;
  const colors = new Float32Array(pos.count * 3);
  const a = new THREE.Vector3();
  const b = new THREE.Vector3();
  const c = new THREE.Vector3();
  const n = new THREE.Vector3();
  const [lx, lz] = SCENE.light;
  const ll = Math.hypot(lx, lz);
  const tmp = new THREE.Color();
  // Extent of the piece along the light direction, for the top gradient.
  let s0 = Infinity;
  let s1 = -Infinity;
  if (gradient > 0)
    for (let i = 0; i < pos.count; i++) {
      const s = (pos.getX(i) * lx + pos.getZ(i) * lz) / ll;
      s0 = Math.min(s0, s);
      s1 = Math.max(s1, s);
    }
  const amount = ao?.amount ?? SCENE.aoDarken;
  for (let i = 0; i < pos.count; i += 3) {
    a.fromBufferAttribute(pos, i);
    b.fromBufferAttribute(pos, i + 1);
    c.fromBufferAttribute(pos, i + 2);
    n.subVectors(c, b).cross(a.clone().sub(b)).normalize();
    let col: THREE.Color;
    const top = n.y > 0.5;
    if (top) col = tones.top;
    else if (n.y < -0.5) col = tones.b;
    else {
      const h = Math.hypot(n.x, n.z) || 1;
      const t = ((n.x * lx + n.z * lz) / (h * ll) + 1) / 2;
      col = tmp.copy(tones.b).lerp(tones.a, smooth(SCENE.sideBlend[0], SCENE.sideBlend[1], t));
    }
    for (let k = 0; k < 3; k++) {
      let f = 1;
      if (ao) {
        const y = pos.getY(i + k);
        f = y < ao.y1 ? amount + (1 - amount) * smooth(ao.y0, ao.y1, y) : 1;
      }
      if (top && gradient > 0 && s1 > s0) {
        const t = ((pos.getX(i + k) * lx + pos.getZ(i + k) * lz) / ll - s0) / (s1 - s0);
        f *= 1 - gradient * (1 - t);
      }
      colors[(i + k) * 3] = col.r * f;
      colors[(i + k) * 3 + 1] = col.g * f;
      colors[(i + k) * 3 + 2] = col.b * f;
    }
  }
  g.setAttribute("color", new THREE.BufferAttribute(colors, 3));
  return g;
}

/** Line segment positions for rings at a height. */
export function ringSegments(rings: Vec2[][], y: number, out: number[] = []): number[] {
  for (const ring of rings) {
    ring.forEach((p, i) => {
      const q = ring[(i + 1) % ring.length] ?? p;
      out.push(p[0], y, p[1], q[0], y, q[1]);
    });
  }
  return out;
}

/** A prism outline: rings at y0 and y1 plus a vertical at each vertex. */
export function prismSegments(rings: Vec2[][], y0: number, y1: number, out: number[] = []): number[] {
  ringSegments(rings, y0, out);
  ringSegments(rings, y1, out);
  for (const ring of rings) for (const p of ring) out.push(p[0], y0, p[1], p[0], y1, p[1]);
  return out;
}

/** Mullion fins every `step` metres along a ring, from y0 to y1, just proud of the glazing. */
export function finSegments(ring: Vec2[], y0: number, y1: number, step: number, clear: number): number[] {
  const out: number[] = [];
  const proud = offsetRing(ring, 0.05);
  proud.forEach((p, i) => {
    const q = proud[(i + 1) % proud.length] ?? p;
    const len = Math.hypot(q[0] - p[0], q[1] - p[1]);
    const n = Math.floor((len - 2 * clear) / step);
    if (n < 1) return;
    const start = (len - n * step) / 2;
    for (let k = 0; k <= n; k++) {
      const t = (start + k * step) / len;
      const x = p[0] + (q[0] - p[0]) * t;
      const z = p[1] + (q[1] - p[1]) * t;
      out.push(x, y0, z, x, y1, z);
    }
  });
  return out;
}

/** Rectangle outlines (zone and room pieces), inset, at height y. */
export function rectSegments(rects: Rect[], y: number, inset: number, out: number[] = []): number[] {
  for (const r of rects) {
    const x0 = r.x0 + inset;
    const x1 = r.x1 - inset;
    const z0 = r.z0 + inset;
    const z1 = r.z1 - inset;
    if (x1 <= x0 || z1 <= z0) continue;
    out.push(x0, y, z0, x1, y, z0, x1, y, z0, x1, y, z1, x1, y, z1, x0, y, z1, x0, y, z1, x0, y, z0);
  }
  return out;
}

/** A low-poly palm: a slim trunk and six drooping fronds (one geometry, baked). */
export function palm(trunk: Tones, crown: Tones): THREE.BufferGeometry {
  const P = SCENE.palms;
  const t = new THREE.CylinderGeometry(P.trunkR * 0.75, P.trunkR, P.trunk, 5, 1);
  t.translate(0, P.trunk / 2, 0);
  const tg = bake(positionsOnly(t), trunk);
  const pts: number[] = [];
  const top = P.trunk;
  for (let i = 0; i < 6; i++) {
    const a = (i / 6) * Math.PI * 2;
    const side = 0.32;
    const tip = [Math.cos(a) * P.crown, top - P.droop, Math.sin(a) * P.crown];
    const l = [Math.cos(a - side) * P.crown * 0.5, top + 0.35, Math.sin(a - side) * P.crown * 0.5];
    const r = [Math.cos(a + side) * P.crown * 0.5, top + 0.35, Math.sin(a + side) * P.crown * 0.5];
    const base = [0, top + 0.1, 0];
    // Both windings, so fronds read from above and below without DoubleSide sorting issues.
    pts.push(...base, ...tip, ...l, ...base, ...r, ...tip, ...base, ...l, ...tip, ...base, ...tip, ...r);
  }
  const cg = new THREE.BufferGeometry();
  cg.setAttribute("position", new THREE.Float32BufferAttribute(pts, 3));
  bake(cg, crown);
  const g = mergeGeometries([tg, cg], false);
  tg.dispose();
  cg.dispose();
  return g;
}

/** Traces rings (outer and holes) as one path, for an even-odd fill. */
function tracePath(ctx: CanvasRenderingContext2D, rings: Vec2[][], map: (p: Vec2) => [number, number]) {
  ctx.beginPath();
  for (const ring of rings) {
    ring.forEach((p, i) => {
      const [x, y] = map(p);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.closePath();
  }
}

/**
 * A soft contact shadow texture from footprint rings, with its world rectangle. Two layers, as ambient
 * occlusion falls off: a wide, faint skirt that seats the volume in the ground, and a tight, dense core where the
 * wall meets it. No offset: it is occlusion, not a cast shadow.
 */
export function shadowTexture(
  rings: { outer: Vec2[]; holes: Vec2[][] }[],
  circles: { x: number; z: number; r: number }[],
  fill: string,
  /** Keeps the shadow inside this ring (a roof's edge), so no halo hangs in the air beyond it. */
  clip?: Vec2[],
): { tex: THREE.CanvasTexture; rect: Rect } | null {
  const pts = [
    ...rings.flatMap((r) => r.outer),
    ...circles.flatMap((c): Vec2[] => [
      [c.x - c.r, c.z - c.r],
      [c.x + c.r, c.z + c.r],
    ]),
  ];
  if (!pts.length) return null;
  const C = SCENE.contact;
  const pad = C.pad;
  const rect: Rect = {
    x0: Math.min(...pts.map((p) => p[0])) - pad,
    z0: Math.min(...pts.map((p) => p[1])) - pad,
    x1: Math.max(...pts.map((p) => p[0])) + pad,
    z1: Math.max(...pts.map((p) => p[1])) + pad,
  };
  const ppm = Math.min(C.pxPerM, C.maxPx / Math.max(rect.x1 - rect.x0, rect.z1 - rect.z0));
  const cv = document.createElement("canvas");
  cv.width = Math.ceil((rect.x1 - rect.x0) * ppm);
  cv.height = Math.ceil((rect.z1 - rect.z0) * ppm);
  // CPU-backed: the canvas becomes a texture, and a GPU-backed one would stall on upload.
  const ctx = cv.getContext("2d", { willReadFrequently: true });
  if (!ctx) return null;
  // Painted in the shadow token; the material only sets the opacity.
  ctx.fillStyle = fill;
  const map = (p: Vec2): [number, number] => [(p[0] - rect.x0) * ppm, (p[1] - rect.z0) * ppm];
  for (const layer of C.layers) {
    ctx.filter = `blur(${String(layer.blur * ppm)}px)`;
    ctx.globalAlpha = layer.alpha;
    for (const r of rings) {
      tracePath(ctx, [r.outer, ...r.holes], map);
      ctx.fill("evenodd");
    }
    for (const c of circles) {
      const [x, y] = map([c.x, c.z]);
      ctx.beginPath();
      ctx.arc(x, y, c.r * ppm, 0, Math.PI * 2);
      ctx.fill();
    }
  }
  if (clip) {
    ctx.filter = "none";
    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = "destination-in";
    tracePath(ctx, [clip], map);
    ctx.fill();
  }
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;
  return { tex, rect };
}

/** One solid in the height field: a footprint (rings, even-odd) or a circle, and the height of its top. */
export type HeightItem = { rings: Vec2[][]; top: number } | { circle: { x: number; z: number; r: number }; top: number };

/** Three box-blur passes (close to a Gaussian of sigma ~ r), separable, on a w x h field. */
function blurField(src: Float32Array, w: number, h: number, r: number): Float32Array {
  let a = new Float32Array(src);
  let b = new Float32Array(src.length);
  const pass = (from: Float32Array, to: Float32Array, horizontal: boolean) => {
    const n = horizontal ? w : h;
    const lines = horizontal ? h : w;
    const step = horizontal ? 1 : w;
    const k = 1 / (2 * r + 1);
    for (let l = 0; l < lines; l++) {
      const base = horizontal ? l * w : l;
      let acc = 0;
      // Clamp to the edge: the field is padded, so the border is open ground.
      for (let i = -r; i <= r; i++) acc += from[base + Math.min(n - 1, Math.max(0, i)) * step] ?? 0;
      for (let i = 0; i < n; i++) {
        to[base + i * step] = acc * k;
        acc += (from[base + Math.min(n - 1, i + r + 1) * step] ?? 0) - (from[base + Math.max(0, i - r) * step] ?? 0);
      }
    }
  };
  for (let it = 0; it < 3; it++) {
    pass(a, b, true);
    [a, b] = [b, a];
    pass(a, b, false);
    [a, b] = [b, a];
  }
  return a;
}

/**
 * A top-down height field of the site's solids (roof tops, roof plant, the plant), for the faces' ambient occlusion:
 * `sharp` says which surface is on top at a point (and what a wall faces), `blur` how much rises around it.
 * Heights are stored as 0..255 over 0..`max` metres. Built once per site; it does not depend on the theme.
 */
export function heightField(items: HeightItem[], rect: Rect, max: number): { sharp: THREE.DataTexture; blur: THREE.DataTexture; rect: Rect } | null {
  const H = SCENE.heightField;
  const ppm = Math.min(H.pxPerM, H.maxPx / Math.max(rect.x1 - rect.x0, rect.z1 - rect.z0));
  const w = Math.ceil((rect.x1 - rect.x0) * ppm);
  const h = Math.ceil((rect.z1 - rect.z0) * ppm);
  const cv = document.createElement("canvas");
  cv.width = w;
  cv.height = h;
  const ctx = cv.getContext("2d", { willReadFrequently: true });
  if (!ctx) return null;
  ctx.fillStyle = "#000";
  ctx.fillRect(0, 0, w, h);
  const map = (p: Vec2): [number, number] => [(p[0] - rect.x0) * ppm, (p[1] - rect.z0) * ppm];
  // Lowest first, so a solid standing on another (roof plant on a roof) wins where they overlap.
  for (const it of [...items].sort((p, q) => p.top - q.top)) {
    const v = Math.round(THREE.MathUtils.clamp(it.top / max, 0, 1) * 255);
    ctx.fillStyle = `rgb(${String(v)},${String(v)},${String(v)})`;
    if ("rings" in it) {
      tracePath(ctx, it.rings, map);
      ctx.fill("evenodd");
    } else {
      const [x, y] = map([it.circle.x, it.circle.z]);
      ctx.beginPath();
      ctx.arc(x, y, it.circle.r * ppm, 0, Math.PI * 2);
      ctx.fill();
    }
  }
  const img = ctx.getImageData(0, 0, w, h).data;
  const sharp = new Uint8Array(w * h);
  const field = new Float32Array(w * h);
  for (let i = 0; i < w * h; i++) {
    const v = img[i * 4] ?? 0;
    sharp[i] = v;
    field[i] = v;
  }
  const soft = blurField(field, w, h, Math.max(1, Math.round(H.blur * ppm)));
  const blur = new Uint8Array(w * h);
  for (let i = 0; i < w * h; i++) blur[i] = Math.round(soft[i] ?? 0);
  const tex = (data: Uint8Array, filter: THREE.MagnificationTextureFilter) => {
    const t = new THREE.DataTexture(data, w, h, THREE.RedFormat, THREE.UnsignedByteType);
    t.magFilter = filter;
    t.minFilter = filter;
    t.wrapS = THREE.ClampToEdgeWrapping;
    t.wrapT = THREE.ClampToEdgeWrapping;
    t.unpackAlignment = 1;
    t.needsUpdate = true;
    return t;
  };
  return { sharp: tex(sharp, THREE.NearestFilter), blur: tex(blur, THREE.LinearFilter), rect };
}
