import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import * as THREE from "three";

import { NightPreview } from "@/components/night-preview";
import { StatusIcon } from "@/components/status";
import { FLOORS, PER_FLOOR, type Hotel } from "@/data/hotel";
import type { Status } from "@/data/model";
import { cn } from "@/lib/cn";
import { bezier, duration, easing, token } from "@/lib/tokens";
import { useThemeName } from "@/lib/use-theme";
import { SCENE } from "@/scene/constants";
import * as G from "@/scene/geometry";
import { floorStatusOf, roomTone, TowerControlContext, type TowerControl, type TowerLook } from "@/scene/tower-control";

/**
 * Tonight: the hotel tower in the campus's lift-off language. Floors are slabs with a facade
 * band; a floor with a finding carries a sill band; the selected floor opens and shows its 20 rooms as tiles.
 * A floor label column, a tight fit by projected corners, and an open floor framed alone at 35°.
 */
const T = SCENE.tower;
const BASE = T.podium.reduce((s, h) => s + h, 0);
const BOTTOM = Math.min(...FLOORS);
const ROOF_Y = BASE + FLOORS.length * T.storey;
const deg = THREE.MathUtils.degToRad;

function hasWebGL() {
  try {
    const c = document.createElement("canvas");
    return Boolean(c.getContext("webgl2") ?? c.getContext("webgl"));
  } catch {
    return false;
  }
}

function color(name: string) {
  return new THREE.Color(name.startsWith("scene-edge") ? G.localColor(name) : token(name));
}

function faces(top: string, a: string, b: string, vertexColors = false) {
  // BoxGeometry material order: +x, -x, +y, -y, +z, -z.
  return [a, b, top, b, a, b].map((c) => new THREE.MeshBasicMaterial({ color: color(c), vertexColors }));
}

/**
 * Bakes the campus's ambient occlusion into a box's vertex colours: walls darken toward the
 * box's foot (`foot` at the bottom, none `over` metres up; give the box height segments so the falloff is smooth),
 * and `gradient` darkens the top away from the virtual light. The face materials need `vertexColors`.
 */
function occlude(geo: THREE.BufferGeometry, foot: number, over: number, gradient = 0) {
  geo.computeBoundingBox();
  const bb = geo.boundingBox ?? new THREE.Box3();
  const pos = geo.getAttribute("position") as THREE.BufferAttribute;
  const nrm = geo.getAttribute("normal") as THREE.BufferAttribute;
  const [lx, lz] = SCENE.light;
  const ll = Math.hypot(lx, lz);
  const along = (i: number) => (pos.getX(i) * lx + pos.getZ(i) * lz) / ll;
  const s0 = Math.min(along(0), ...Array.from({ length: pos.count }, (_, i) => along(i)));
  const s1 = Math.max(...Array.from({ length: pos.count }, (_, i) => along(i)));
  const out = new Float32Array(pos.count * 3);
  for (let i = 0; i < pos.count; i++) {
    const up = THREE.MathUtils.smoothstep(pos.getY(i) - bb.min.y, 0, over);
    let f = foot + (1 - foot) * up;
    if (nrm.getY(i) > 0.5) {
      f = 1;
      if (gradient > 0 && s1 > s0) f = 1 - gradient * (1 - (along(i) - s0) / (s1 - s0));
    }
    out.set([f, f, f], i * 3);
  }
  geo.setAttribute("color", new THREE.BufferAttribute(out, 3));
  return geo;
}

function edges(geo: THREE.BufferGeometry, tone: string) {
  return new THREE.LineSegments(new THREE.EdgesGeometry(geo), new THREE.LineBasicMaterial({ color: color(tone) }));
}

/** A floor's status: humidity risk (H7) is a fault, any other rule is waste. */
function floorStatus(hotel: Hotel, f: number): Status | null {
  return floorStatusOf(hotel.rooms, f);
}

const baseOf = (f: number) => BASE + (f - BOTTOM) * T.storey;

/** Corners of an axis-aligned box centred on x = z = 0. */
function boxPoints(w: number, d: number, y0: number, y1: number): THREE.Vector3[] {
  const out: THREE.Vector3[] = [];
  for (const x of [-w / 2, w / 2]) for (const z of [-d / 2, d / 2]) for (const y of [y0, y1]) out.push(new THREE.Vector3(x, y, z));
  return out;
}

/** `?night=H1` (or H2, H3, H7) shows the night preview for that finding, until the view passes it. */
function nightFlag(): string | null {
  const q = new URLSearchParams(window.location.hash.split("?")[1] ?? window.location.search);
  return q.get("night");
}

/**
 * Spreads sorted label positions to a minimum spacing, keeping each run of close labels centred on its floors
 * (pushing only downward drifts a long run of problem floors by a storey or more).
 */
function spread(ys: number[], gap: number): number[] {
  let runs = ys.map((y) => ({ c: y, ys: [y] }));
  for (let changed = true; changed;) {
    changed = false;
    const out: typeof runs = [];
    for (const r of runs) {
      const prev = out[out.length - 1];
      const top = (q: (typeof runs)[number]) => q.c - ((q.ys.length - 1) * gap) / 2;
      if (prev && top(r) < top(prev) + prev.ys.length * gap) {
        const all = [...prev.ys, ...r.ys];
        out[out.length - 1] = { c: all.reduce((s, v) => s + v, 0) / all.length, ys: all };
        changed = true;
      } else out.push(r);
    }
    runs = out;
  }
  return runs.flatMap((r) => r.ys.map((_, i) => r.c - ((r.ys.length - 1) * gap) / 2 + i * gap));
}

interface Cam {
  target: THREE.Vector3;
  dist: number;
  el: number;
}

/** Fits points into the canvas minus the safe padding, by projecting them (perspective). */
function fit(cam: THREE.PerspectiveCamera, pts: THREE.Vector3[], el: number, margin: number, w: number, h: number): Cam {
  const az = deg(T.azimuth);
  const dir = new THREE.Vector3(Math.sin(az) * Math.cos(deg(el)), Math.sin(deg(el)), Math.cos(az) * Math.cos(deg(el)));
  const forward = dir.clone().negate();
  const right = new THREE.Vector3().crossVectors(forward, new THREE.Vector3(0, 1, 0)).normalize();
  const up = new THREE.Vector3().crossVectors(right, forward).normalize();
  const s = T.safe;
  const sw = Math.max(80, w - s.left - s.right);
  const sh = Math.max(80, h - s.top - s.bottom);
  const scx = s.left + sw / 2;
  const scy = s.top + sh / 2;
  const box = new THREE.Box3().setFromPoints(pts);
  let target = box.getCenter(new THREE.Vector3());
  let dist = box.getSize(new THREE.Vector3()).length() / (2 * Math.tan(deg(T.fov / 2)));
  cam.aspect = w / Math.max(1, h);
  cam.updateProjectionMatrix();
  for (let i = 0; i < 6; i++) {
    cam.position.copy(target).addScaledVector(dir, dist);
    cam.lookAt(target);
    cam.updateMatrixWorld();
    let x0 = Infinity;
    let x1 = -Infinity;
    let y0 = Infinity;
    let y1 = -Infinity;
    for (const v of pts) {
      const q = v.clone().project(cam);
      const x = ((q.x + 1) / 2) * w;
      const y = ((1 - q.y) / 2) * h;
      x0 = Math.min(x0, x);
      x1 = Math.max(x1, x);
      y0 = Math.min(y0, y);
      y1 = Math.max(y1, y);
    }
    const k = (2 * dist * Math.tan(deg(T.fov / 2))) / h;
    target = target
      .clone()
      .addScaledVector(right, ((x0 + x1) / 2 - scx) * k)
      .addScaledVector(up, -((y0 + y1) / 2 - scy) * k);
    dist *= Math.max(((x1 - x0) * margin) / sw, ((y1 - y0) * margin) / sh);
  }
  return { target, dist, el };
}

function place(cam: THREE.PerspectiveCamera, c: Cam) {
  const az = deg(T.azimuth);
  const e = deg(c.el);
  cam.position.set(c.target.x + c.dist * Math.cos(e) * Math.sin(az), c.target.y + c.dist * Math.sin(e), c.target.z + c.dist * Math.cos(e) * Math.cos(az));
  cam.lookAt(c.target);
  cam.updateProjectionMatrix();
  cam.updateMatrixWorld();
}

export function Tower3D({
  hotel,
  floor,
  onFloor,
  onRoom,
  room,
  label,
  className,
  children,
}: {
  hotel: Hotel;
  floor: number | null;
  onFloor: (f: number | null) => void;
  onRoom: (id: string) => void;
  room: string | null;
  label: string;
  className?: string;
  /** Overlays that may preview another state of the tower (TowerControl), e.g. NightPreview. */
  children?: ReactNode;
}) {
  const host = useRef<HTMLDivElement>(null);
  const theme = useThemeName();
  const [failed] = useState(() => !hasWebGL());
  const cb = useRef({ onFloor, onRoom });
  useEffect(() => {
    cb.current = { onFloor, onRoom };
  });
  // The previous open floor and camera, so a rebuild continues from where the view was instead of jumping.
  const prev = useRef<{ floor: number | null; cam: Cam | null }>({ floor: null, cam: null });
  const labelEls = useRef(new Map<number, HTMLDivElement>());
  // A child may show another state of the tower, a preview (TowerControl).
  const [look, setLook] = useState<TowerLook | null>(null);
  const lookRef = useRef<TowerLook | null>(null);
  const applyLook = useRef<((l: TowerLook | null) => void) | null>(null);
  const control = useMemo<TowerControl>(() => ({ setLook }), []);
  useEffect(() => {
    lookRef.current = look;
    applyLook.current?.(look);
  }, [look]);
  const flag = useMemo(() => nightFlag(), []);
  const flagged = flag ? hotel.findings.find((f) => f.id === flag) : undefined;
  const statusOf = (f: number) => (look?.floors.has(f) ? (look.floors.get(f) ?? null) : floorStatus(hotel, f));

  // Floor label column: every 5th floor, each floor with a problem, and the selected floor.
  const labels = FLOORS.map((f) => ({ f, status: statusOf(f), selected: f === floor })).filter(
    (x) => x.f % T.labelEvery === 0 || x.status !== null || x.selected,
  );

  useEffect(() => {
    const el = host.current;
    if (!el || failed) return;
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    } catch {
      return;
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, SCENE.maxPixelRatio));
    el.appendChild(renderer.domElement);
    renderer.domElement.style.display = "block";
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(T.fov, 1, 1, 4000);
    const W = T.width;
    const D = T.depth;
    const PW = W + T.podiumGrow.x;
    const PD = D + T.podiumGrow.z;

    // Ground and podium.
    const ground = new THREE.Mesh(new THREE.PlaneGeometry(600, 600), new THREE.MeshBasicMaterial({ color: color("scene-ground") }));
    ground.rotation.x = -Math.PI / 2;
    scene.add(ground);
    const site = new THREE.Mesh(new THREE.PlaneGeometry(PW + 60, PD + 50), new THREE.MeshBasicMaterial({ color: color("scene-site") }));
    site.rotation.x = -Math.PI / 2;
    site.position.y = 0.02;
    scene.add(site);
    // Contact shadow: the campus's soft two-layer footprint, centred (occlusion, not a cast shadow).
    const aoMin = G.localNumber("scene-ao-min");
    const contact = (rings: [number, number][][], y: number, clip?: [number, number][], opacity = 1) => {
      const sh = G.shadowTexture(
        rings.map((outer) => ({ outer, holes: [] })),
        [],
        token("scene-shadow"),
        clip,
      );
      if (!sh) return null;
      const g = new THREE.PlaneGeometry(sh.rect.x1 - sh.rect.x0, sh.rect.z1 - sh.rect.z0);
      g.rotateX(-Math.PI / 2);
      const m = new THREE.Mesh(
        g,
        new THREE.MeshBasicMaterial({ map: sh.tex, transparent: true, opacity: G.localNumber("scene-contact-opacity") * opacity, depthWrite: false }),
      );
      m.position.set((sh.rect.x0 + sh.rect.x1) / 2, y, (sh.rect.z0 + sh.rect.z1) / 2);
      return m;
    };
    const rectRing = (cx: number, cz: number, w: number, d: number): [number, number][] => [
      [cx - w / 2, cz - d / 2],
      [cx + w / 2, cz - d / 2],
      [cx + w / 2, cz + d / 2],
      [cx - w / 2, cz + d / 2],
    ];
    const groundShadow = contact([rectRing(0, 0, PW, PD)], 0.04);
    if (groundShadow) scene.add(groundShadow);
    let y = 0;
    T.podium.forEach((h, i) => {
      // The podium's lowest block darkens toward the ground, as the campus's walls do.
      const geo = i === 0 ? occlude(new THREE.BoxGeometry(PW, h, PD, 1, 6, 1), aoMin, SCENE.ao.wall) : new THREE.BoxGeometry(PW, h, PD);
      const m = new THREE.Mesh(
        geo,
        faces("scene-slab-top", i === 1 ? "scene-glass-a" : "scene-slab-side-a", i === 1 ? "scene-glass-b" : "scene-slab-side-b", i === 0),
      );
      m.position.set(0, y + h / 2, 0);
      scene.add(m);
      const e = edges(geo, "scene-edge");
      e.position.copy(m.position);
      scene.add(e);
      y += h;
    });
    // The tower stands in the podium deck, not on it: the same contact, kept inside the deck's edge.
    const deckShadow = contact([rectRing(0, 0, W, D)], BASE + 0.02, rectRing(0, 0, PW, PD));
    if (deckShadow) scene.add(deckShadow);
    const rim = edges(new THREE.BoxGeometry(PW, 0.01, PD), "scene-edge-top");
    rim.position.y = BASE + 0.01;
    scene.add(rim);
    // Finding bands grow from their foot to stay 3 px tall; `bands` is sized on every draw.
    const bands: { mesh: THREE.Object3D; edge?: THREE.Object3D; h: number; y: number; on: boolean }[] = [];
    const ballroomBad = hotel.findings.some((f) => f.rule === "H3");
    let ballroom: THREE.Mesh | null = null;
    if (ballroomBad) {
      const bandGeo = new THREE.BoxGeometry(24, 0.5, PD + 0.2);
      bandGeo.translate(0, 0.25, 0);
      ballroom = new THREE.Mesh(bandGeo, new THREE.MeshBasicMaterial({ color: color("waste-fg") }));
      ballroom.position.set(W / 2 - 14, T.podium[0] - 0.25, 0);
      scene.add(ballroom);
      bands.push({ mesh: ballroom, h: 0.5, y: ballroom.position.y, on: true });
    }
    // What a preview recolours without a rebuild: each floor's band and each open room's tile.
    const slabs = new Map<number, { mats: THREE.MeshBasicMaterial[]; band: (typeof bands)[number] }>();
    const tiles = new Map<string, { mat: THREE.MeshBasicMaterial; edge: THREE.LineBasicMaterial }>();

    // Tower floors, each a group that can lift and open.
    const meshes: THREE.Object3D[] = [];
    const groups = new Map<number, { g: THREE.Group; closed: THREE.Group; open: THREE.Group; base: number }>();
    for (const f of FLOORS) {
      const base = baseOf(f);
      const closed = new THREE.Group();
      const geo = new THREE.BoxGeometry(W, T.storey - T.slab, D);
      const body = new THREE.Mesh(geo, faces("scene-slab-top", "scene-glass-a", "scene-glass-b"));
      body.position.y = T.slab + (T.storey - T.slab) / 2;
      body.userData = { floor: f };
      const slabGeo = new THREE.BoxGeometry(W + 0.4, T.slab, D + 0.4);
      const st = floorStatus(hotel, f);
      const band = st === "fault" ? "fault-fg" : st === "waste" ? "waste-fg" : null;
      // Built from its foot, so a status band can grow upward over the glazing without moving.
      const bandGeo = slabGeo.clone().translate(0, T.slab / 2, 0);
      const slabMats = faces("scene-slab-top", band ?? "scene-slab-side-a", band ?? "scene-slab-side-b");
      const slab = new THREE.Mesh(bandGeo, slabMats);
      slab.userData = { floor: f };
      const e1 = edges(geo, "scene-edge");
      e1.position.copy(body.position);
      // The slab's edges are the lighter rim, so every storey reads in dark.
      const e0 = edges(bandGeo, "scene-edge-top");
      closed.add(body, slab, e1, e0);
      const slabBand = { mesh: slab, edge: e0, h: T.slab, y: 0, on: band !== null };
      bands.push(slabBand);
      slabs.set(f, { mats: slabMats, band: slabBand });
      meshes.push(body, slab);

      const open = new THREE.Group();
      const plate = new THREE.Mesh(slabGeo, faces("scene-slab-top", "scene-slab-side-a", "scene-slab-side-b"));
      plate.position.y = T.slab / 2;
      plate.userData = { floor: f };
      const e2 = edges(slabGeo, "scene-edge-strong");
      e2.position.copy(plate.position);
      open.add(plate, e2);
      const R = T.room;
      for (const r of hotel.rooms.filter((x) => x.floor === f)) {
        const row = r.n <= PER_FLOOR / 2 ? 1 : -1;
        const i = row === 1 ? r.n - 1 : r.n - 1 - PER_FLOOR / 2;
        const tile = new THREE.BoxGeometry(R.w, R.h, R.d);
        const mat = new THREE.MeshBasicMaterial({ color: color(roomTone(r)) });
        const m = new THREE.Mesh(tile, mat);
        m.position.set(-W / 2 + R.step / 2 + i * R.step, T.slab + R.h / 2, row * R.row);
        m.userData = { floor: f, room: r.id };
        const e = edges(tile, r.id === room ? "accent" : "scene-edge");
        e.position.copy(m.position);
        open.add(m, e);
        tiles.set(r.id, { mat, edge: e.material });
        meshes.push(m);
      }
      open.visible = false;
      const g = new THREE.Group();
      g.add(closed, open);
      g.position.y = base;
      scene.add(g);
      groups.set(f, { g, closed, open, base });
    }
    // Roof plant.
    const roof = new THREE.Group();
    // The roof falls off away from the light; the roof plant darkens at its foot and on the roof around it.
    const roofGeo = occlude(new THREE.BoxGeometry(W, T.roof, D), 1, 1, G.localNumber("scene-roof-gradient"));
    const roofMesh = new THREE.Mesh(roofGeo, faces("scene-slab-top", "scene-slab-side-a", "scene-slab-side-b", true));
    roofMesh.position.y = T.roof / 2;
    const roofRim = edges(roofGeo, "scene-edge-top");
    roofRim.position.copy(roofMesh.position);
    const A = T.ahu;
    const ahuGeo = occlude(new THREE.BoxGeometry(A.w, A.h, A.d, 1, 4, 1), Math.sqrt(aoMin), A.h);
    for (const x of A.xs) {
      const a = new THREE.Mesh(ahuGeo, faces("scene-slab-top", "scene-slab-side-a", "scene-slab-side-b", true));
      a.position.set(x, T.roof + A.h / 2, 0);
      const ae = edges(ahuGeo, "scene-edge");
      ae.position.copy(a.position);
      roof.add(a, ae);
    }
    const plantShadow = contact(
      A.xs.map((x) => rectRing(x, 0, A.w, A.d)),
      T.roof + 0.02,
      rectRing(0, 0, W, D),
    );
    if (plantShadow) roof.add(plantShadow);
    roof.add(roofMesh, roofRim);
    roof.position.y = ROOF_Y;
    scene.add(roof);

    // Camera: the closed tower fitted by its corners; an open floor framed alone at 35°.
    let podium = Boolean(lookRef.current?.podium);
    const camFor = (w: number, h: number): Cam => {
      if (floor === null) {
        const pts = [...boxPoints(PW, PD, 0, BASE), ...boxPoints(W, D, BASE, ROOF_Y + T.roof + A.h)];
        return fit(camera, pts, T.elevation.closed, T.margin.closed, w, h);
      }
      const b = baseOf(floor);
      // The lifted floors are framed whole, up to the
      // roof plant, so the lift reads as a lift and the roof keeps a margin; the podium may run off the bottom.
      const pts = [...boxPoints(W, D, b, b + T.slab + T.room.h), ...boxPoints(W, D, ROOF_Y + T.lift, ROOF_Y + T.lift + T.roof + A.h)];
      // A preview of the ballroom keeps the podium in view.
      if (podium) pts.push(...boxPoints(PW, PD, 0, BASE));
      return fit(camera, pts, T.elevation.open, T.margin.open, w, h);
    };
    let size = { w: Math.max(1, el.clientWidth), h: Math.max(1, el.clientHeight) };
    renderer.setSize(size.w, size.h);
    let to = camFor(size.w, size.h);
    const from = prev.current.cam ?? to;
    const fromFloor = prev.current.floor;

    // Floor label column, placed after each frame.
    const placeLabels = () => {
      let minX = Infinity;
      const left = new Map<number, number>();
      for (const [f, g] of groups) {
        for (const v of boxPoints(W, D, g.g.position.y, g.g.position.y + T.storey)) minX = Math.min(minX, ((v.project(camera).x + 1) / 2) * size.w);
        // At azimuth 35° the west-south corner is the left-most on screen.
        const mid = new THREE.Vector3(-W / 2, g.g.position.y + T.storey / 2, D / 2).project(camera);
        left.set(f, ((1 - mid.y) / 2) * size.h);
      }
      const items: { el: HTMLDivElement; y: number }[] = [];
      for (const [f, node] of labelEls.current) {
        const ly = left.get(f);
        if (ly === undefined) continue;
        items.push({ el: node, y: ly });
      }
      items.sort((a, b) => a.y - b.y);
      const ys = spread(
        items.map((it) => it.y),
        T.labelSpacing,
      );
      const x = minX - T.labelGap;
      items.forEach((it, i) => {
        const yy = ys[i] ?? it.y;
        it.el.style.left = `${String(Math.round(x))}px`;
        it.el.style.top = `${String(Math.round(yy))}px`;
        it.el.style.visibility = x - it.el.offsetWidth < 0 || yy > size.h ? "hidden" : "visible";
      });
    };

    // Lift-off and camera: continue from the previous state; reduced motion cuts.
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const liftMs = reduce ? 0 : duration("dur-6");
    const camMs = reduce ? 0 : duration("dur-7");
    const ease = easing("ease-standard");
    const decel = easing("ease-decel");
    const t0 = performance.now();
    const lifted = (fl: number | null, f: number) => (fl !== null && f > fl ? T.lift : 0);
    // Bands at least `sillMinPx` tall, measured at the tower's far top corner, up to `sillMax` metres.
    const far = new THREE.Vector3();
    const near = new THREE.Vector3();
    const sizeBands = () => {
      camera.updateMatrixWorld();
      let best = -1;
      for (const v of boxPoints(PW, PD, 0, ROOF_Y)) {
        const d = v.distanceToSquared(camera.position);
        if (d > best) {
          best = d;
          far.copy(v);
        }
      }
      near.copy(far).setY(far.y + 1);
      const px = Math.abs(far.project(camera).y - near.project(camera).y) * (size.h / 2);
      for (const b of bands) {
        const h = b.on ? THREE.MathUtils.clamp(SCENE.sillMinPx / Math.max(px, 1e-3), b.h, SCENE.sillMax) : b.h;
        b.mesh.scale.y = h / b.h;
        if (b.edge) b.edge.scale.y = h / b.h;
      }
    };
    let raf = 0;
    const draw = () => {
      const now = performance.now();
      const kl = liftMs > 0 ? Math.min(1, (now - t0) / liftMs) : 1;
      const kc = camMs > 0 ? Math.min(1, (now - t0) / camMs) : 1;
      const p = bezier(decel, kl);
      for (const [f, g] of groups) {
        const a = lifted(fromFloor, f);
        g.g.position.y = g.base + a + (lifted(floor, f) - a) * p;
        g.open.visible = floor === f;
        g.closed.visible = floor !== f;
      }
      const ra = fromFloor !== null ? T.lift : 0;
      roof.position.y = ROOF_Y + ra + ((floor !== null ? T.lift : 0) - ra) * p;
      const c = bezier(ease, kc);
      const cur: Cam = { target: from.target.clone().lerp(to.target, c), dist: from.dist + (to.dist - from.dist) * c, el: from.el + (to.el - from.el) * c };
      place(camera, cur);
      prev.current = { floor, cam: cur };
      sizeBands();
      renderer.render(scene, camera);
      placeLabels();
      if (kl < 1 || kc < 1) raf = requestAnimationFrame(draw);
      else prev.current = { floor, cam: to };
    };
    // A preview's look (or tonight's, for null): recolours bands and tiles, then draws one frame.
    const roomsById = new Map(hotel.rooms.map((r) => [r.id, r]));
    const paint = (l: TowerLook | null) => {
      for (const [f, sl] of slabs) {
        const st = l?.floors.has(f) ? (l.floors.get(f) ?? null) : floorStatus(hotel, f);
        const band = st === "fault" ? "fault-fg" : st === "waste" ? "waste-fg" : null;
        // Face order +x, -x, +y, -y, +z, -z: side a on +x and +z, side b on the others, the top untouched.
        sl.mats.forEach((m, i) => {
          if (i !== 2) m.color.copy(color(band ?? (i === 0 || i === 4 ? "scene-slab-side-a" : "scene-slab-side-b")));
        });
        sl.band.on = band !== null;
      }
      if (ballroom) ballroom.visible = l?.ballroom === undefined ? true : l.ballroom !== null;
      for (const [id, t] of tiles) {
        const r = roomsById.get(id);
        if (!r) continue;
        t.mat.color.copy(color(l?.rooms.get(id) ?? roomTone(r)));
        t.edge.color.copy(color(id === room ? "accent" : l?.changed.has(id) ? "text" : "scene-edge"));
      }
    };
    paint(lookRef.current);
    draw();
    applyLook.current = (l) => {
      paint(l);
      if (Boolean(l?.podium) !== podium) {
        podium = Boolean(l?.podium);
        to = camFor(size.w, size.h);
      }
      cancelAnimationFrame(raf);
      draw();
    };

    const ray = new THREE.Raycaster();
    const hit = (e: PointerEvent) => {
      const r = renderer.domElement.getBoundingClientRect();
      ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), camera);
      const h = ray.intersectObjects(meshes.filter((m) => m.parent?.visible && m.parent.parent?.visible !== false))[0];
      return h?.object.userData as { floor?: number; room?: string } | undefined;
    };
    const onClick = (e: PointerEvent) => {
      const d = hit(e);
      if (d?.room) cb.current.onRoom(d.room);
      else if (d?.floor !== undefined) cb.current.onFloor(d.floor === floor ? null : d.floor);
      else cb.current.onFloor(null);
    };
    const onMove = (e: PointerEvent) => {
      renderer.domElement.style.cursor = hit(e) ? "pointer" : "default";
    };
    renderer.domElement.addEventListener("pointerup", onClick);
    renderer.domElement.addEventListener("pointermove", onMove);
    const ro = new ResizeObserver(() => {
      const w = Math.max(1, el.clientWidth);
      const h = Math.max(1, el.clientHeight);
      if (w === size.w && h === size.h) return;
      size = { w, h };
      renderer.setSize(w, h);
      to = camFor(w, h);
      cancelAnimationFrame(raf);
      place(camera, to);
      prev.current = { floor, cam: to };
      sizeBands();
      renderer.render(scene, camera);
      placeLabels();
    });
    ro.observe(el);
    return () => {
      applyLook.current = null;
      cancelAnimationFrame(raf);
      ro.disconnect();
      renderer.domElement.removeEventListener("pointerup", onClick);
      renderer.domElement.removeEventListener("pointermove", onMove);
      scene.traverse((o) => {
        if (o instanceof THREE.Mesh || o instanceof THREE.LineSegments) {
          const obj = o as THREE.Mesh;
          obj.geometry.dispose();
          const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
          for (const m of mats) {
            if (m instanceof THREE.MeshBasicMaterial) m.map?.dispose();
            m.dispose();
          }
        }
      });
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, [hotel, floor, room, theme, failed]);

  // A child (the night preview) renders under the canvas, in the same card: the tower keeps its size.
  return (
    <>
      <div className={cn("relative isolate overflow-hidden bg-canvas", className)}>
        {failed ? (
          <p className="absolute inset-0 flex items-center justify-center p-6 text-center type-copy-13 text-text-2">
            3D is not available on this device. The room rack shows every room.
          </p>
        ) : (
          <>
            <div ref={host} role="img" aria-label={label} className="absolute inset-0 [mask-image:var(--scene-edge-mask)]" />
            {/* Floor label column (the rack beside the tower is the accessible copy). */}
            <div aria-hidden className="pointer-events-none absolute inset-0">
              {labels.map((x) => (
                <div
                  key={x.f}
                  ref={(node) => {
                    if (node) labelEls.current.set(x.f, node);
                    else labelEls.current.delete(x.f);
                  }}
                  style={{ visibility: "hidden" }}
                  className="absolute flex -translate-x-full -translate-y-1/2 items-center gap-1.5 whitespace-nowrap"
                >
                  {x.status ? <StatusIcon status={x.status} size="sm" /> : null}
                  <span className={cn("type-mono-12 tabular", x.selected ? "text-text" : "text-text-3")}>{String(x.f)}</span>
                  <span className={cn("h-0.5 w-3 rounded-(--radius-full)", x.selected ? "bg-accent" : "bg-transparent")} />
                </div>
              ))}
            </div>
          </>
        )}
      </div>
      {failed ? null : (
        <TowerControlContext.Provider value={control}>{flagged ? <NightPreview hotel={hotel} finding={flagged} /> : children}</TowerControlContext.Provider>
      )}
    </>
  );
}
