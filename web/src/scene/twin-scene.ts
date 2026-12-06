import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { LineMaterial } from "three/examples/jsm/lines/LineMaterial.js";
import { LineSegments2 } from "three/examples/jsm/lines/LineSegments2.js";
import { LineSegmentsGeometry } from "three/examples/jsm/lines/LineSegmentsGeometry.js";

import type { Status } from "@/data/model";
import { highest } from "@/data/model";
import { bezier, duration, easing, token, tokenNumber } from "@/lib/tokens";
import { SCENE } from "@/scene/constants";
import type { Focus, HopTarget, Insets, PathHop } from "@/scene/contract";
import * as G from "@/scene/geometry";
import { sameShape, type BuildingModel, type FloorModel, type PartModel, type SiteModel, type TileModel, type Vec2 } from "@/scene/layout";

export type CameraMode = "auto" | "ortho" | "persp";
/** Kept for older imports. */
export type CameraKind = CameraMode;
export type ViewLevel = "site" | "building" | "floor";
type FrameKind = ViewLevel | "path" | "hop";

const STATUSES: Status[] = ["fault", "waste", "verify", "ok", "dismissed"];
const V = (x: number, y: number, z: number) => new THREE.Vector3(x, y, z);

interface Palette {
  canvas: THREE.Color;
  ground: THREE.Color;
  site: THREE.Color;
  paving: THREE.Color;
  road: THREE.Color;
  boundary: THREE.Color;
  grid: THREE.Color;
  gridMajor: THREE.Color;
  slab: G.Tones;
  glass: G.Tones;
  tree: G.Tones;
  floor: THREE.Color;
  fin: THREE.Color;
  edge: THREE.Color;
  edgeStrong: THREE.Color;
  edgeTop: THREE.Color;
  wall: G.Tones;
  accent: THREE.Color;
  accentCss: string;
  pipe: THREE.Color;
  pipeOpacity: number;
  casing: THREE.Color;
  casingOpacity: number;
  shadowCss: string;
  contactOpacity: number;
  aoMin: number;
  roofGradient: number;
  fill: Record<Status, THREE.Color>;
  fg: Record<Status, THREE.Color>;
}

function color(name: string): THREE.Color {
  return new THREE.Color().setStyle(token(name), THREE.SRGBColorSpace);
}


/** Offsets lightness in sRGB HSL. */
function tone(c: THREE.Color, dl: number): THREE.Color {
  const hsl = { h: 0, s: 0, l: 0 };
  c.getHSL(hsl, THREE.SRGBColorSpace);
  return new THREE.Color().setHSL(hsl.h, hsl.s, Math.min(1, Math.max(0, hsl.l + dl)), THREE.SRGBColorSpace);
}

function readPalette(): Palette {
  const fill = {} as Record<Status, THREE.Color>;
  const fg = {} as Record<Status, THREE.Color>;
  for (const s of STATUSES) {
    fill[s] = color(s === "dismissed" ? "dismissed-fill" : `${s}-fill`);
    fg[s] = color(s === "dismissed" ? "text-2" : `${s}-fg`);
  }
  const tree = color("scene-tree");
  const wallSide = color("scene-wall-side");
  return {
    canvas: color("bg-canvas"),
    ground: color("scene-ground"),
    site: color("scene-site"),
    paving: color("scene-paving"),
    road: color("scene-road"),
    boundary: color("scene-boundary"),
    grid: color("scene-grid"),
    gridMajor: color("scene-grid-major"),
    slab: { top: color("scene-slab-top"), a: color("scene-slab-side-a"), b: color("scene-slab-side-b") },
    glass: { top: color("scene-glass-a"), a: color("scene-glass-a"), b: color("scene-glass-b") },
    tree: { top: tree, a: tree, b: tone(tree, SCENE.toneSideB / 2) },
    floor: color("scene-floor"),
    fin: color("scene-fin"),
    edge: new THREE.Color(G.localColor("scene-edge")),
    edgeStrong: color("scene-edge-strong"),
    edgeTop: new THREE.Color(G.localColor("scene-edge-top")),
    wall: { top: color("scene-wall-top"), a: wallSide, b: tone(wallSide, SCENE.toneSideB / 2) },
    accent: color("accent"),
    accentCss: token("accent"),
    pipe: color("scene-pipe"),
    pipeOpacity: tokenNumber("scene-pipe-opacity"),
    casing: color("scene-casing"),
    casingOpacity: tokenNumber("scene-casing-opacity"),
    shadowCss: token("scene-shadow"),
    contactOpacity: G.localNumber("scene-contact-opacity"),
    aoMin: G.localNumber("scene-ao-min"),
    roofGradient: G.localNumber("scene-roof-gradient"),
    fill,
    fg,
  };
}

const GRID_VERTEX = /* glsl */ `
varying vec3 vWorld;
void main() {
  vec4 w = modelMatrix * vec4(position, 1.0);
  vWorld = w.xyz;
  gl_Position = projectionMatrix * viewMatrix * w;
}`;

const GRID_FRAGMENT = /* glsl */ `
uniform vec3 uGround; uniform vec3 uGrid; uniform vec3 uMajor; uniform vec3 uCanvas;
uniform float uMinor; uniform float uMajorStep; uniform vec2 uCenter; uniform float uRadius;
uniform float uFadeStart; uniform float uFadeEnd;
varying vec3 vWorld;
float line(vec2 p, float s) {
  vec2 q = p / s;
  vec2 g = abs(fract(q - 0.5) - 0.5) / fwidth(q);
  return 1.0 - min(min(g.x, g.y), 1.0);
}
void main() {
  vec2 p = vWorld.xz;
  vec3 c = mix(uGround, uGrid, line(p, uMinor));
  c = mix(c, uMajor, line(p, uMajorStep));
  float d = length(p - uCenter);
  c = mix(c, uCanvas, smoothstep(uRadius * uFadeStart, uRadius * uFadeEnd, d));
  gl_FragColor = vec4(c, 1.0);
  #include <colorspace_fragment>
}`;

/**
 * Ambient occlusion on the volumes, read from the site's height field. A wall darkens toward
 * the surface it stands on: the height a metre in front of it says what that is (ground, a lower roof, the roof
 * under the plant); a wall with something taller in front (a room wall inside the building) is left alone. A roof
 * darkens where the blurred field rises above it (roof plant, a taller wing, its parapet), but only where it is the
 * top surface at rest, so an open floor's plate under its lifted roof stays clean. The face normal comes from screen
 * derivatives, so every unlit face material shares the one program.
 */
const AO_VERTEX = /* glsl */ `
vec4 aoW = vec4(transformed, 1.0);
#ifdef USE_INSTANCING
aoW = instanceMatrix * aoW;
#endif
vAoW = (modelMatrix * aoW).xyz;`;

const AO_DECLARE = /* glsl */ `
uniform sampler2D uHSharp; uniform sampler2D uHBlur; uniform vec4 uHRect; uniform float uHMax; uniform float uHTap;
uniform float uAoOn; uniform float uAoMin; uniform float uAoWall; uniform float uAoRoof; uniform float uAoReach; uniform float uAoMatch;
varying vec3 vAoW;
float aoHeight(sampler2D t, vec2 xz) { return texture2D(t, (xz - uHRect.xy) * uHRect.zw).r * uHMax; }
`;

const AO_FRAGMENT = /* glsl */ `
if (uAoOn > 0.5) {
  vec3 aoN = normalize(cross(dFdx(vAoW), dFdy(vAoW)));
  float ao = 1.0;
  if (abs(aoN.y) < 0.5) {
    float rise = vAoW.y - aoHeight(uHSharp, vAoW.xz + normalize(aoN.xz) * uAoReach);
    if (rise > -0.15) ao = mix(uAoMin, 1.0, smoothstep(0.0, uAoWall, rise));
  } else if (aoN.y > 0.5) {
    float y = vAoW.y;
    float m = min(
      min(abs(aoHeight(uHSharp, vAoW.xz + vec2(uHTap, uHTap)) - y), abs(aoHeight(uHSharp, vAoW.xz + vec2(-uHTap, uHTap)) - y)),
      min(abs(aoHeight(uHSharp, vAoW.xz + vec2(uHTap, -uHTap)) - y), abs(aoHeight(uHSharp, vAoW.xz - vec2(uHTap)) - y)));
    if (m < uAoMatch) ao = mix(1.0, uAoMin, smoothstep(0.0, uAoRoof, aoHeight(uHBlur, vAoW.xz) - y));
  }
  diffuseColor.rgb *= ao;
}`;

interface TileNode {
  model: TileModel;
  mesh: THREE.Mesh<THREE.BufferGeometry, THREE.MeshBasicMaterial>;
}

interface FloorNode {
  model: FloorModel;
  building: BuildingModel;
  group: THREE.Group;
  y: number;
  targetY: number;
  rings: Vec2[][];
  faceMat: THREE.MeshBasicMaterial;
  edgeMat: THREE.LineBasicMaterial;
  edgeTopMat: THREE.LineBasicMaterial;
  finMat: THREE.LineBasicMaterial;
  slab: THREE.Mesh;
  glazing: THREE.Mesh;
  slabEdges: THREE.LineSegments;
  glazEdges: THREE.LineSegments;
  fins: THREE.LineSegments;
  sill: THREE.Mesh<THREE.BufferGeometry, THREE.MeshBasicMaterial>;
  sillEdgeMat: THREE.LineBasicMaterial;
  open: THREE.Group;
  tiles: TileNode[];
}

interface RoofNode {
  part: PartModel;
  building: BuildingModel;
  group: THREE.Group;
  mesh: THREE.Mesh;
  level: number;
  y: number;
  targetY: number;
  faceMat: THREE.MeshBasicMaterial;
  edgeMat: THREE.LineBasicMaterial;
  edgeTopMat: THREE.LineBasicMaterial;
}

interface EquipNode {
  kind: "ahu" | "ets" | "plant" | "tank";
  id: string;
  name: string;
  building: string | null;
  mesh: THREE.Mesh<THREE.BufferGeometry, THREE.MeshBasicMaterial>;
  edgeMat: THREE.LineBasicMaterial;
}

interface BuildingNode {
  model: BuildingModel;
  group: THREE.Group;
  floors: FloorNode[];
  roofs: RoofNode[];
  ets: EquipNode | null;
  ahus: EquipNode[];
}

interface Tween {
  start: number;
  ms: number;
  ease: [number, number, number, number];
  step: (k: number) => void;
  done?: () => void;
  key?: string;
}

interface CamState {
  target: THREE.Vector3;
  az: number;
  el: number;
  /** World height of the whole canvas at the target. */
  viewH: number;
  /** 0 = orthographic. */
  fov: number;
}

export interface Selection {
  building: string | null;
  floor: string | null;
}

export interface Equipment {
  kind: "ahu" | "ets" | "plant" | "tank";
  id: string;
  name: string;
}

export interface Hover {
  floor: string | null;
  building: string | null;
  zone: string | null;
  room: string | null;
  equipment: Equipment | null;
  x: number;
  y: number;
}

export interface ScreenPoint {
  x: number;
  y: number;
  visible: boolean;
}

export interface SceneInputs {
  selection: Selection;
  mode: "explore" | "path";
  level: ViewLevel;
  focus: Focus | null;
  pathZones: string[];
  ghostOthers: boolean;
  selectedZone: string | null;
  /** A selected air unit, cooling station, plant or tank (store id): the model outlines it as it does a room group. */
  selectedUnit: string | null;
  /** 2D: straight down (89.5°, orthographic, north up), turning only; floors above an open floor are hidden. */
  plan: boolean;
}

const NO_INSETS: Insets = { top: 0, right: 0, bottom: 0, left: 0 };

/** A name pill the frame keeps on the canvas: its anchor, and its size in pixels (width, height above the anchor). */
interface LabelBox {
  at: THREE.Vector3;
  w: number;
  h: number;
}

export class TwinScene {
  readonly renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private root = new THREE.Group();
  private persp: THREE.PerspectiveCamera;
  private ortho: THREE.OrthographicCamera;
  private camera: THREE.PerspectiveCamera | THREE.OrthographicCamera;
  private controls: OrbitControls;
  private palette: Palette;
  private site: SiteModel;
  private buildings = new Map<string, BuildingNode>();
  private floors = new Map<string, FloorNode>();
  private tiles = new Map<string, { node: TileNode; floor: FloorNode }>();
  private equipment: EquipNode[] = [];
  private faceMats = new Set<THREE.Material>();
  private baseOpacity = new Map<THREE.Material, number>();
  private palms: THREE.InstancedMesh | null = null;
  private ground: THREE.Mesh<THREE.PlaneGeometry, THREE.ShaderMaterial>;
  private textures: THREE.Texture[] = [];
  private lineMats: LineMaterial[] = [];
  /** A dark casing under accent and status lines, so they keep 3:1 on a light roof in dark. */
  private casings = new Map<LineSegments2, LineSegments2>();
  /** Context hidden by the framing at Building level: a neighbour or the plant cut by the canvas edge in front of the focus. */
  private culled = new Set<string>();
  private shadowMeshes = new Map<string, THREE.Mesh>();
  /** Safe rect in device pixels (x0, y0, x1, y1, origin bottom-left) and the fade beyond it, shared by every context material. */
  private safeU = { value: new THREE.Vector4(-1e6, -1e6, 1e6, 1e6) };
  private safeFadeU = { value: 48 };
  /** The site's height field and the ambient-occlusion uniforms every face material shares (built once per site). */
  private heights: ReturnType<typeof G.heightField> = null;
  private aoU = {
    uHSharp: { value: null as THREE.Texture | null },
    uHBlur: { value: null as THREE.Texture | null },
    uHRect: { value: new THREE.Vector4() },
    uHMax: { value: 1 },
    uHTap: { value: SCENE.ao.tap },
    uAoMin: { value: 1 },
    uAoWall: { value: SCENE.ao.wall },
    uAoRoof: { value: SCENE.ao.roof },
    uAoReach: { value: SCENE.ao.reach },
    uAoMatch: { value: SCENE.ao.match },
  };
  /** Flat site context (pad, roads, paving) fades out around the focus building: x, z, from, to (metres). */
  private focusU = { value: new THREE.Vector4(0, 0, 1e6, 2e6) };
  private lines: Record<
    "idle" | "chain" | "chainGhost" | "active" | "activeGhost" | "hop" | "select" | "selectGhost" | "status" | "quiet",
    LineSegments2
  >;
  private heads: THREE.Points<THREE.BufferGeometry, THREE.PointsMaterial>;
  private tweens: Tween[] = [];
  private renderRequested = false;
  private disposed = false;
  private raycaster = new THREE.Raycaster();
  private pointer = new THREE.Vector2();
  private hover: Hover | null = null;
  private width = 1;
  private height = 1;
  private cameraMode: CameraMode;
  private resizeObserver: ResizeObserver;
  private container: HTMLElement;
  private insets: Insets = NO_INSETS;
  private safeOn = true;
  private centerShift: [number, number] = [0, 0];
  private lastFrame: { kind: FrameKind; hop?: number } = { kind: "site" };
  private introK = 1;
  private hops: PathHop[] = [];
  private activeHop: number | null = null;
  private hoverHop: number | null = null;
  private pulse: { start: number; ms: number } | null = null;
  /** Focus zones lit at the cursor hour (null = all), set by the view up to 10 times a second. */
  private activeZones: Set<string> | null = null;
  private activeKey = "";
  /** Zones waiting for their turn in the zones-hop stagger: zone -> time it lights. */
  private litAt = new Map<string, number>();
  /** Tile colour fades in flight. */
  private tints = new Map<THREE.MeshBasicMaterial, { from: THREE.Color; to: THREE.Color; start: number; ms: number }>();

  inputs: SceneInputs = {
    selection: { building: null, floor: null },
    mode: "explore",
    level: "site",
    focus: null,
    pathZones: [],
    ghostOthers: false,
    selectedZone: null,
    selectedUnit: null,
    plan: false,
  };
  onRender: (() => void) | null = null;
  onHover: ((h: Hover | null) => void) | null = null;
  onPick: ((floor: string | null, building: string | null) => void) | null = null;
  onPickZone: ((zone: string) => boolean) | null = null;
  /**
   * WebGL runs on the processor here (`render-mode.ts`): no multisampling, pixel ratio 1, and no motion, so a change
   * draws one frame. Every frame is read back to be shown and a new GL state costs hundreds of milliseconds there.
   */
  readonly software: boolean;

  constructor(container: HTMLElement, site: SiteModel, cameraMode: CameraMode, opts: { introHold?: boolean; software?: boolean } = {}) {
    this.container = container;
    this.site = site;
    this.cameraMode = cameraMode;
    this.software = Boolean(opts.software);
    this.palette = readPalette();
    const coarse = matchMedia("(pointer: coarse)").matches;
    this.renderer = new THREE.WebGLRenderer({ antialias: !this.software, preserveDrawingBuffer: true });
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.NoToneMapping;
    this.renderer.setPixelRatio(this.software ? 1 : Math.min(devicePixelRatio, coarse ? SCENE.coarsePixelRatio : SCENE.maxPixelRatio));
    this.renderer.setClearColor(this.palette.canvas);
    const el = this.renderer.domElement;
    el.style.display = "block";
    el.style.width = "100%";
    el.style.height = "100%";
    // Context cut by the frame fades out instead of ending in a hard edge.
    el.style.maskImage = "var(--scene-edge-mask)";
    el.style.maskComposite = "intersect";
    container.appendChild(el);

    const r = container.getBoundingClientRect();
    this.width = Math.max(1, r.width);
    this.height = Math.max(1, r.height);
    const aspect = this.width / this.height;
    this.persp = new THREE.PerspectiveCamera(SCENE.fov, aspect, 1, 10000);
    this.ortho = new THREE.OrthographicCamera(
      (-SCENE.orthoBase * aspect) / 2,
      (SCENE.orthoBase * aspect) / 2,
      SCENE.orthoBase / 2,
      -SCENE.orthoBase / 2,
      0.1,
      6000,
    );
    this.camera = this.ortho;
    this.controls = new OrbitControls(this.camera, el);
    // Damping draws a tail of frames after every drag; in software each of them is read back.
    this.controls.enableDamping = !this.software;
    this.controls.dampingFactor = SCENE.damping;
    this.controls.minPolarAngle = THREE.MathUtils.degToRad(90 - SCENE.elevationMax);
    this.controls.maxPolarAngle = THREE.MathUtils.degToRad(90 - SCENE.elevationMin);
    this.controls.screenSpacePanning = true;
    this.controls.addEventListener("change", this.requestRender);

    this.ground = this.makeGround();
    const line = (width: number, opts: { ghost?: boolean; vertexColors?: boolean; cased?: boolean } = {}) => {
      const mat = new LineMaterial({
        color: this.palette.accent,
        linewidth: width,
        worldUnits: false,
        transparent: true,
        vertexColors: opts.vertexColors ?? false,
      });
      if (opts.ghost) {
        mat.depthTest = false;
        mat.opacity = SCENE.occludedLineOpacity;
      }
      this.lineMats.push(mat);
      const l = new LineSegments2(new LineSegmentsGeometry(), mat);
      l.visible = false;
      l.frustumCulled = false;
      this.scene.add(l);
      if (opts.cased) {
        const cm = new LineMaterial({ color: this.palette.casing, linewidth: width + 2 * SCENE.casingPx, worldUnits: false, transparent: true });
        cm.depthTest = mat.depthTest;
        cm.userData = { casing: true };
        this.lineMats.push(cm);
        const c = new LineSegments2(l.geometry, cm);
        c.visible = false;
        c.frustumCulled = false;
        this.scene.add(c);
        this.casings.set(l, c);
      }
      return l;
    };
    this.lines = {
      idle: line(SCENE.pipeWidth),
      chainGhost: line(SCENE.chainWidth, { ghost: true }),
      chain: line(SCENE.chainWidth, { cased: true }),
      activeGhost: line(SCENE.activeWidth, { ghost: true }),
      active: line(SCENE.activeWidth, { cased: true }),
      hop: line(SCENE.hopWidth, { ghost: true, cased: true }),
      select: line(SCENE.outlineWidth, { cased: true }),
      // A selected unit behind its parapet or its building still shows, faint (as the chain does).
      selectGhost: line(SCENE.outlineWidth, { ghost: true }),
      status: line(SCENE.outlineWidth, { vertexColors: true, cased: true }),
      quiet: line(SCENE.quietWidth, { vertexColors: true, cased: true }),
    };
    this.lines.hop.material.opacity = 1;
    this.lines.idle.renderOrder = 1;
    this.lines.status.renderOrder = 4;
    this.lines.chain.renderOrder = 5;
    this.lines.chainGhost.renderOrder = 6;
    this.lines.active.renderOrder = 7;
    this.lines.activeGhost.renderOrder = 8;
    this.lines.select.renderOrder = 9;
    this.lines.selectGhost.renderOrder = 8.5;
    this.lines.hop.renderOrder = 10;
    for (const [l, c] of this.casings) c.renderOrder = l.renderOrder - 0.5;
    this.heads = new THREE.Points(
      new THREE.BufferGeometry(),
      new THREE.PointsMaterial({ size: SCENE.pulseHead, sizeAttenuation: false, transparent: true, depthTest: false, alphaTest: 0.5 }),
    );
    this.heads.renderOrder = 11;
    this.heads.frustumCulled = false;
    this.heads.visible = false;
    this.scene.add(this.heads, this.root);
    this.buildHeights();
    this.build();

    el.addEventListener("pointermove", this.handleMove);
    el.addEventListener("pointerleave", this.handleLeave);
    el.addEventListener("click", this.handleClick);
    el.addEventListener("pointerdown", this.handleDown);
    this.resizeObserver = new ResizeObserver(() => {
      this.resize();
    });
    this.resizeObserver.observe(container);
    this.resize();
    // Never show an unframed camera, even before the view sends its inputs.
    this.frame("site", false);
    this.intro(Boolean(opts.introHold));
  }

  // ------------------------------------------------------------------ build

  private makeGround() {
    const mat = new THREE.ShaderMaterial({
      vertexShader: GRID_VERTEX,
      fragmentShader: GRID_FRAGMENT,
      uniforms: {
        uGround: { value: this.palette.ground },
        uGrid: { value: this.palette.grid },
        uMajor: { value: this.palette.gridMajor },
        uCanvas: { value: this.palette.canvas },
        uMinor: { value: SCENE.gridMinor },
        uMajorStep: { value: SCENE.gridMajor },
        uCenter: { value: new THREE.Vector2() },
        uRadius: { value: 400 },
        uFadeStart: { value: SCENE.gridFadeStart },
        uFadeEnd: { value: SCENE.gridFadeEnd },
      },
      depthWrite: false,
    });
    const mesh = new THREE.Mesh(new THREE.PlaneGeometry(6000, 6000), mat);
    mesh.rotation.x = -Math.PI / 2;
    mesh.renderOrder = -10;
    this.scene.add(mesh);
    return mesh;
  }

  /** A baked-tone face material; `ao` adds the height-field ambient occlusion (every volume but the palms). */
  private faceMat(ao = true): THREE.MeshBasicMaterial {
    const m = this.safeFade(new THREE.MeshBasicMaterial({ vertexColors: true }), ao);
    this.faceMats.add(m);
    return m;
  }

  private edgeMat(c: THREE.Color): THREE.LineBasicMaterial {
    return this.safeFade(new THREE.LineBasicMaterial({ color: c, transparent: true }));
  }

  /** Lets a material fade to nothing beyond the safe rect (x-rayed neighbours in the floor view). Off until `fadeBeyondSafe`. */
  private safeFade<M extends THREE.Material>(m: M, ao = false): M {
    const on = { value: 0 };
    m.userData.safeOn = on;
    // Per material: a building that is opened or exploded is not at rest, so its upper floors drop the (static) occlusion.
    const aoOn = { value: this.heights ? 1 : 0 };
    m.userData.aoOn = aoOn;
    m.onBeforeCompile = (shader) => {
      shader.uniforms.uSafe = this.safeU;
      shader.uniforms.uSafeFade = this.safeFadeU;
      shader.uniforms.uSafeOn = on;
      if (ao) {
        Object.assign(shader.uniforms, this.aoU, { uAoOn: aoOn });
        shader.vertexShader = shader.vertexShader
          .replace("void main() {", "varying vec3 vAoW;\nvoid main() {")
          .replace("#include <project_vertex>", `#include <project_vertex>\n${AO_VERTEX}`);
      }
      shader.fragmentShader = shader.fragmentShader
        .replace("void main() {", `uniform vec4 uSafe;\nuniform float uSafeFade;\nuniform float uSafeOn;\n${ao ? AO_DECLARE : ""}void main() {`)
        .replace(
          "#include <color_fragment>",
          [
            "#include <color_fragment>",
            "vec2 safeD = max(max(uSafe.xy - gl_FragCoord.xy, gl_FragCoord.xy - uSafe.zw), vec2(0.0));",
            "diffuseColor.a *= mix(1.0, 1.0 - clamp(length(safeD) / uSafeFade, 0.0, 1.0), uSafeOn);",
            ao ? AO_FRAGMENT : "",
          ].join("\n"),
        );
    };
    // One program per variant: the hook's source is shared, so the cache key must say which variant this is.
    m.customProgramCacheKey = () => (ao ? "twin-face-ao" : "twin-safe-fade");
    return m;
  }

  /** Flat site context fades out with distance from the focus (`focusU`), so a road cut by the frame is no wedge. */
  private contextFade<M extends THREE.Material>(m: M): M {
    m.transparent = true;
    m.onBeforeCompile = (shader) => {
      shader.uniforms.uFocus = this.focusU;
      shader.vertexShader = shader.vertexShader
        .replace("void main() {", "varying vec2 vCtxW;\nvoid main() {")
        .replace("#include <project_vertex>", "#include <project_vertex>\nvCtxW = (modelMatrix * vec4(transformed, 1.0)).xz;");
      shader.fragmentShader = shader.fragmentShader
        .replace("void main() {", "uniform vec4 uFocus;\nvarying vec2 vCtxW;\nvoid main() {")
        .replace("#include <color_fragment>", "#include <color_fragment>\ndiffuseColor.a *= 1.0 - smoothstep(uFocus.z, uFocus.w, length(vCtxW - uFocus.xy));");
    };
    m.customProgramCacheKey = () => "twin-context-fade";
    return m;
  }

  /** The site's height field (ambient occlusion): roof tops, parapets, roof plant, stations and the plant. */
  private buildHeights() {
    const S = SCENE;
    const items: G.HeightItem[] = [];
    const rect = (cx: number, cz: number, w: number, d: number): Vec2[] => [
      [cx - w / 2, cz - d / 2],
      [cx + w / 2, cz - d / 2],
      [cx + w / 2, cz + d / 2],
      [cx - w / 2, cz + d / 2],
    ];
    for (const b of this.site.buildings) {
      const at = (ring: Vec2[]): Vec2[] => ring.map(([x, z]) => [x + b.x, z + b.z]);
      for (const q of b.parts) {
        const roof = (q.top + 1) * S.storey + S.slab;
        items.push({ rings: [at(q.outer), ...q.holes.map(at)], top: roof });
        // Parapets: the ring between the edge and its inset, so a roof darkens a little along its rim.
        items.push({ rings: [at(q.outer), at(G.offsetRing(q.outer, -S.parapetWidth))], top: roof + S.parapet });
        for (const h of q.holes) items.push({ rings: [at(G.offsetRing(h, S.parapetWidth)), at(h)], top: roof + S.parapet });
        if (q.main)
          for (const a of b.ahus)
            items.push({ rings: [rect(b.x + a.x, b.z + a.z, a.alongX ? S.ahuBox.w : S.ahuBox.d, a.alongX ? S.ahuBox.d : S.ahuBox.w)], top: roof + S.ahuBox.h });
      }
      if (b.ets) {
        const alongZ = b.ets.normal[0] !== 0;
        items.push({ rings: [rect(b.x + b.ets.x, b.z + b.ets.z, alongZ ? S.etsBox.d : S.etsBox.w, alongZ ? S.etsBox.w : S.etsBox.d)], top: S.etsBox.h });
      }
    }
    const pl = this.site.plant;
    const h = pl.hall;
    items.push({ rings: [rect((h.x0 + h.x1) / 2, (h.z0 + h.z1) / 2, h.x1 - h.x0, h.z1 - h.z0)], top: S.plant.hall.h });
    for (const [x, z] of pl.towers) items.push({ circle: { x, z, r: S.plant.tower.r }, top: S.plant.tower.h });
    if (pl.tank) items.push({ circle: { x: pl.tank.x, z: pl.tank.z, r: S.plant.tank.r }, top: S.plant.tank.h });
    const pad = S.heightField.pad;
    const bd = this.site.boundary;
    const xs = [bd.x0, bd.x1, ...this.site.buildings.flatMap((b) => [b.x - b.w / 2, b.x + b.w / 2])];
    const zs = [bd.z0, bd.z1, ...this.site.buildings.flatMap((b) => [b.z - b.d / 2, b.z + b.d / 2])];
    const box = { x0: Math.min(...xs) - pad, z0: Math.min(...zs) - pad, x1: Math.max(...xs) + pad, z1: Math.max(...zs) + pad };
    const max = Math.max(S.heightField.max, ...items.map((i) => i.top + 1));
    this.heights = G.heightField(items, box, max);
    const u = this.aoU;
    if (!this.heights) return;
    u.uHSharp.value = this.heights.sharp;
    u.uHBlur.value = this.heights.blur;
    u.uHRect.value.set(box.x0, box.z0, 1 / (box.x1 - box.x0), 1 / (box.z1 - box.z0));
    u.uHMax.value = max;
  }

  private static fadeBeyondSafe(m: THREE.Material, on: boolean) {
    const u = m.userData.safeOn as { value: number } | undefined;
    if (u) u.value = on ? 1 : 0;
  }

  /** Turns a face material's height-field occlusion on or off (it is built for the model at rest). */
  private occlude(m: THREE.Material, on: boolean) {
    const u = m.userData.aoOn as { value: number } | undefined;
    if (u) u.value = on && this.heights ? 1 : 0;
  }

  private updateSafeUniform() {
    const sr = this.safeRect();
    const d = this.renderer.getPixelRatio();
    this.safeU.value.set(sr.l * d, (this.height - sr.b) * d, sr.r * d, (this.height - sr.t) * d);
    this.safeFadeU.value = SCENE.safeFadePx * d;
  }

  /** 1 px line segments from flat positions, drawn after the edges they sit on. */
  private lineGeo(pos: number[], mat: THREE.LineBasicMaterial): THREE.LineSegments {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    const l = new THREE.LineSegments(g, mat);
    l.renderOrder = 1;
    return l;
  }

  /** Builds every object from the site model and the current palette. */
  private build() {
    const p = this.palette;
    const s = this.site;
    this.aoU.uAoMin.value = p.aoMin;
    const flat = (rects: Parameters<typeof G.flat>[0], c: THREE.Color, order: number) => {
      const m = new THREE.Mesh(G.flat(rects, 0), this.contextFade(new THREE.MeshBasicMaterial({ color: c, depthWrite: false })));
      m.renderOrder = order;
      this.root.add(m);
    };
    // Site context: flat polygons one step lighter than the ground.
    flat([s.boundary], p.site, -9);
    flat(s.roads, p.road, -8);
    flat([s.carPark.rect], p.road, -7);
    flat([s.quad, ...s.paths, s.plant.yard], p.paving, -6);
    const ground = (pos: number[], c: THREE.Color, order: number) => {
      const g = new THREE.BufferGeometry();
      g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
      const l = new THREE.LineSegments(g, this.contextFade(new THREE.LineBasicMaterial({ color: c, depthWrite: false })));
      l.renderOrder = order;
      this.root.add(l);
    };
    const b = s.boundary;
    ground(
      G.ringSegments(
        [
          [
            [b.x0, b.z0],
            [b.x1, b.z0],
            [b.x1, b.z1],
            [b.x0, b.z1],
          ],
        ],
        0.05,
      ),
      p.boundary,
      -5,
    );
    ground(
      s.carPark.stalls.flatMap(({ a, b: q }) => [a[0], 0.05, a[1], q[0], 0.05, q[1]]),
      p.boundary,
      -5,
    );
    const y = s.plant.yard;
    ground(
      G.ringSegments(
        [
          [
            [y.x0, y.z0],
            [y.x1, y.z0],
            [y.x1, y.z1],
            [y.x0, y.z1],
          ],
        ],
        0.05,
      ),
      p.boundary,
      -5,
    );

    // Palms (instanced, neutral).
    const palmGeo = G.palm({ top: p.slab.a, a: p.slab.a, b: p.slab.b }, p.tree);
    const palmMat = this.faceMat(false);
    palmMat.side = THREE.FrontSide;
    this.palms = new THREE.InstancedMesh(palmGeo, palmMat, s.palms.length);
    const m4 = new THREE.Matrix4();
    s.palms.forEach((t, i) => {
      m4.compose(V(t.x, 0, t.z), new THREE.Quaternion().setFromAxisAngle(V(0, 1, 0), t.r), V(t.s, t.s, t.s));
      this.palms?.setMatrixAt(i, m4);
    });
    this.root.add(this.palms);

    this.buildPlant();
    for (const bm of s.buildings) this.buildBuilding(bm);

    // Pulse head: a round dot painted in the accent token.
    const cv = document.createElement("canvas");
    cv.width = cv.height = 32;
    // CPU-backed: the canvas becomes a texture, and a GPU-backed one would stall on upload.
    const ctx = cv.getContext("2d", { willReadFrequently: true });
    if (ctx) {
      ctx.fillStyle = p.accentCss;
      ctx.beginPath();
      ctx.arc(16, 16, 15, 0, Math.PI * 2);
      ctx.fill();
    }
    const tex = new THREE.CanvasTexture(cv);
    tex.colorSpace = THREE.SRGBColorSpace;
    this.textures.push(tex);
    this.heads.material.map = tex;
    this.heads.material.needsUpdate = true;
    for (const m of this.lineMats) if (!m.vertexColors && !m.userData.casing) m.color.copy(p.accent);
  }

  private shadow(id: string, rings: { outer: Vec2[]; holes: Vec2[][] }[], circles: { x: number; z: number; r: number }[], at: Vec2) {
    const sh = G.shadowTexture(rings, circles, this.palette.shadowCss);
    if (!sh) return;
    this.textures.push(sh.tex);
    const mat = new THREE.MeshBasicMaterial({ map: sh.tex, transparent: true, opacity: this.palette.contactOpacity, depthWrite: false });
    const g = new THREE.PlaneGeometry(sh.rect.x1 - sh.rect.x0, sh.rect.z1 - sh.rect.z0);
    g.rotateX(-Math.PI / 2);
    const mesh = new THREE.Mesh(g, mat);
    mesh.position.set(at[0] + (sh.rect.x0 + sh.rect.x1) / 2, 0.04, at[1] + (sh.rect.z0 + sh.rect.z1) / 2);
    mesh.renderOrder = -4;
    this.root.add(mesh);
    this.shadowMeshes.set(id, mesh);
  }

  private equip(kind: EquipNode["kind"], id: string, name: string, building: string | null, geo: THREE.BufferGeometry, parent: THREE.Object3D) {
    const mat = this.faceMat();
    const mesh = new THREE.Mesh(geo, mat);
    mesh.userData = { equipment: { kind, id, name }, building };
    const edgeMat = this.edgeMat(this.palette.edge);
    mesh.add(new THREE.LineSegments(new THREE.EdgesGeometry(geo, 30), edgeMat));
    parent.add(mesh);
    const node: EquipNode = { kind, id, name, building, mesh, edgeMat };
    this.equipment.push(node);
    return node;
  }

  private buildPlant() {
    const pl = this.site.plant;
    const p = this.palette;
    const P = SCENE.plant;
    const h = pl.hall;
    // Contact darkening at the foot comes from the faces' height-field occlusion, not from vertex tones.
    const hall = G.bake(G.box((h.x0 + h.x1) / 2, P.hall.h / 2, (h.z0 + h.z1) / 2, h.x1 - h.x0, P.hall.h, h.z1 - h.z0), p.slab, undefined, p.roofGradient);
    const towers = pl.towers.map(([x, z]) => G.bake(G.cylinder(x, z, P.tower.r, 0, P.tower.h), p.slab));
    this.equip("plant", pl.id, pl.name, null, G.merge([hall, ...towers]), this.root);
    if (pl.tank) {
      this.equip(
        "tank",
        pl.tank.id,
        "Chilled-water storage tank",
        null,
        G.bake(G.cylinder(pl.tank.x, pl.tank.z, P.tank.r, 0, P.tank.h, 24), p.slab),
        this.root,
      );
    }
    const hallRing: Vec2[] = [
      [h.x0, h.z0],
      [h.x1, h.z0],
      [h.x1, h.z1],
      [h.x0, h.z1],
    ];
    this.shadow(
      "plant",
      [{ outer: hallRing, holes: [] }],
      [...pl.towers.map(([x, z]) => ({ x, z, r: P.tower.r })), ...(pl.tank ? [{ x: pl.tank.x, z: pl.tank.z, r: P.tank.r }] : [])],
      [0, 0],
    );
  }

  private buildBuilding(b: BuildingModel) {
    const p = this.palette;
    const group = new THREE.Group();
    group.position.set(b.x, 0, b.z);
    this.root.add(group);
    const node: BuildingNode = { model: b, group, floors: [], roofs: [], ets: null, ahus: [] };
    this.buildings.set(b.id, node);
    this.shadow(
      b.id,
      b.parts.filter((q) => q.base === 0),
      [],
      [b.x, b.z],
    );
    const glassTop = SCENE.storey;

    for (const f of b.floors) {
      const parts = b.parts.filter((q) => f.level >= q.base && f.level <= q.top);
      const fg = new THREE.Group();
      const faceMat = this.faceMat();
      const edgeMat = this.edgeMat(p.edge);
      const finMat = this.edgeMat(p.fin);
      const slabGeo = G.merge(parts.map((q) => G.bake(G.extrude(q.outer, q.holes, 0, SCENE.slab), p.slab)));
      const inset = (q: PartModel) => ({ outer: G.offsetRing(q.outer, -SCENE.glazingInset), holes: q.holes.map((h) => G.offsetRing(h, SCENE.glazingInset)) });
      const glazGeo = G.merge(
        parts.map((q) => {
          const i = inset(q);
          return G.bake(G.extrude(i.outer, i.holes, SCENE.slab, glassTop), p.glass);
        }),
      );
      const slab = new THREE.Mesh(slabGeo, faceMat);
      const glazing = new THREE.Mesh(glazGeo, faceMat);
      slab.userData = { floor: f.id, building: b.id };
      glazing.userData = { floor: f.id, building: b.id };
      const slabEdges = new THREE.LineSegments(new THREE.EdgesGeometry(slabGeo, 20), edgeMat);
      // A 1 px rim on the slab's top edge: lighter than the top in dark, so every storey reads.
      const edgeTopMat = this.edgeMat(p.edgeTop);
      const topEdges = this.lineGeo(
        parts.flatMap((q) => G.ringSegments([q.outer, ...q.holes], SCENE.slab + SCENE.edgeLift)),
        edgeTopMat,
      );
      const glazEdges = new THREE.LineSegments(new THREE.EdgesGeometry(glazGeo, 20), edgeMat);
      const finPos = parts.flatMap((q) => {
        const i = inset(q);
        return [i.outer, ...i.holes].flatMap((ring) => G.finSegments(ring, SCENE.slab, glassTop, SCENE.finStep, SCENE.finCornerClear));
      });
      const finGeo = new THREE.BufferGeometry();
      finGeo.setAttribute("position", new THREE.Float32BufferAttribute(finPos, 3));
      const fins = new THREE.LineSegments(finGeo, finMat);
      // A thin band just proud of the glass, never a filled plate. Built from its foot (y 0) so
      // `sizeSills` can grow it to stay 3 px tall when the camera is far.
      const proud = 0.04;
      const sillGeo = G.merge(
        parts.flatMap((q) => {
          const i = inset(q);
          const y0 = 0;
          const y1 = SCENE.sillBand;
          return [
            G.extrude(G.offsetRing(i.outer, proud), [G.offsetRing(i.outer, -SCENE.parapetWidth)], y0, y1),
            ...i.holes.map((h) => G.extrude(G.offsetRing(h, SCENE.parapetWidth), [G.offsetRing(h, -proud)], y0, y1)),
          ];
        }),
      );
      const sillMat = new THREE.MeshBasicMaterial({ color: p.fill.waste });
      this.faceMats.add(sillMat);
      const sill = new THREE.Mesh(sillGeo, sillMat);
      sill.position.y = SCENE.slab;
      sill.visible = false;
      // A 1 px status -fg edge keeps the band at 3:1 against light glazing.
      const sillEdgeMat = new THREE.LineBasicMaterial({ color: p.fg.waste });
      sill.add(new THREE.LineSegments(new THREE.EdgesGeometry(sillGeo, 20), sillEdgeMat));

      // The dollhouse: tiles and low walls on the slab.
      const open = new THREE.Group();
      open.visible = false;
      const tileY = SCENE.slab + SCENE.tileLift;
      const tiles: TileNode[] = f.tiles.map((t) => {
        const mesh = new THREE.Mesh(
          G.tiles(
            t.pieces.map((x) => x.rect),
            tileY,
            SCENE.tileHeight,
            SCENE.wallThickness / 2,
          ),
          new THREE.MeshBasicMaterial({ color: p.floor }),
        );
        this.faceMats.add(mesh.material);
        mesh.userData = { floor: f.id, building: b.id, zone: t.zone };
        open.add(mesh);
        return { model: t, mesh };
      });
      const wallMat = this.faceMat();
      // Room walls darken toward the plate they stand on (they are inside the building, so the height field leaves them alone).
      const wallAo = { y0: SCENE.slab, y1: SCENE.slab + SCENE.wallHeight, amount: Math.sqrt(p.aoMin) };
      const wallGeo = G.bake(G.walls(f.walls, SCENE.slab, SCENE.wallHeight, SCENE.wallThickness), p.wall, wallAo);
      const wallMesh = new THREE.Mesh(wallGeo, wallMat);
      wallMesh.userData = { floor: f.id, building: b.id };
      wallMesh.add(new THREE.LineSegments(new THREE.EdgesGeometry(wallGeo, 20), this.edgeMat(p.edgeTop)));
      open.add(wallMesh);
      // Room outlines: 1 px round every tile, so rooms read where the low walls have door gaps.
      open.add(
        this.lineGeo(
          G.rectSegments(
            f.tiles.flatMap((t) => t.pieces.map((x) => x.rect)),
            tileY + SCENE.tileHeight + SCENE.edgeLift,
            SCENE.wallThickness / 2,
          ),
          this.edgeMat(p.edge),
        ),
      );

      fg.add(slab, glazing, slabEdges, topEdges, glazEdges, fins, sill, open);
      const y0 = f.level * SCENE.storey;
      fg.position.y = y0;
      group.add(fg);
      const fn: FloorNode = {
        model: f,
        building: b,
        group: fg,
        y: y0,
        targetY: y0,
        rings: parts.map((q) => q.outer),
        faceMat,
        edgeMat,
        edgeTopMat,
        finMat,
        slab,
        glazing,
        slabEdges,
        glazEdges,
        fins,
        sill,
        sillEdgeMat,
        open,
        tiles,
      };
      node.floors.push(fn);
      this.floors.set(f.id, fn);
      for (const t of tiles) this.tiles.set(t.model.zone, { node: t, floor: fn });
    }

    // Roofs: a slab band plus a parapet, one per part, sitting on the part's top floor.
    for (const part of b.parts) {
      const rg = new THREE.Group();
      const faceMat = this.faceMat();
      const edgeMat = this.edgeMat(p.edge);
      const pw = SCENE.parapetWidth;
      // A top-light falloff across the roof; the parapet carries the same one.
      // Baked as one piece, so the slab and both parapets share one gradient.
      const geo = G.bake(
        G.merge([
          G.extrude(part.outer, part.holes, 0, SCENE.slab),
          G.extrude(part.outer, [G.offsetRing(part.outer, -pw)], SCENE.slab, SCENE.slab + SCENE.parapet),
          ...part.holes.map((h) => G.extrude(G.offsetRing(h, pw), [h], SCENE.slab, SCENE.slab + SCENE.parapet)),
        ]),
        p.slab,
        undefined,
        p.roofGradient,
      );
      const mesh = new THREE.Mesh(geo, faceMat);
      mesh.userData = { building: b.id, floor: b.floors.find((f) => f.level === part.top)?.id ?? null };
      rg.add(mesh, new THREE.LineSegments(new THREE.EdgesGeometry(geo, 20), edgeMat));
      const edgeTopMat = this.edgeMat(p.edgeTop);
      rg.add(
        this.lineGeo(
          G.ringSegments(
            [part.outer, G.offsetRing(part.outer, -pw), ...part.holes, ...part.holes.map((h) => G.offsetRing(h, pw))],
            SCENE.slab + SCENE.parapet + SCENE.edgeLift,
          ),
          edgeTopMat,
        ),
      );
      const level = part.top + 1;
      rg.position.y = level * SCENE.storey;
      group.add(rg);
      node.roofs.push({ part, building: b, group: rg, mesh, level, y: rg.position.y, targetY: rg.position.y, faceMat, edgeMat, edgeTopMat });
      if (part.main) {
        const A = SCENE.ahuBox;
        for (const a of b.ahus) {
          const g = G.bake(G.box(a.x, SCENE.slab + A.h / 2, a.z, a.alongX ? A.w : A.d, A.h, a.alongX ? A.d : A.w), p.slab);
          node.ahus.push(this.equip("ahu", a.id, a.name, b.id, g, rg));
        }
      }
    }

    if (b.ets) {
      const E = SCENE.etsBox;
      const alongZ = b.ets.normal[0] !== 0;
      const g = G.bake(G.box(b.ets.x, E.h / 2, b.ets.z, alongZ ? E.d : E.w, E.h, alongZ ? E.w : E.d), p.slab);
      node.ets = this.equip("ets", b.ets.id, `${b.name} cooling station`, b.id, g, group);
    }
  }

  private clear() {
    this.tints.clear();
    this.shadowMeshes.clear();
    this.root.traverse((o) => {
      if (o instanceof THREE.Mesh || o instanceof THREE.LineSegments || o instanceof THREE.InstancedMesh) {
        (o.geometry as THREE.BufferGeometry).dispose();
        const m = o.material as THREE.Material | THREE.Material[];
        if (Array.isArray(m)) m.forEach((x) => x.dispose());
        else m.dispose();
      }
    });
    this.root.clear();
    for (const t of this.textures) t.dispose();
    this.textures = [];
    this.buildings.clear();
    this.floors.clear();
    this.tiles.clear();
    this.equipment = [];
    this.faceMats.clear();
    this.baseOpacity.clear();
    this.palms = null;
  }

  // ------------------------------------------------------------------ intro

  /** No motion: the visitor asked for reduced motion, or WebGL runs on the processor. */
  private get still(): boolean {
    return this.software || matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  private intro(hold: boolean) {
    if (this.still && !hold) return;
    this.introK = 0;
    this.applyOpacity();
    if (hold) return;
    const wait = duration("dur-5");
    window.setTimeout(() => {
      if (this.disposed) return;
      this.tween(duration("dur-3"), easing("ease-standard"), (k) => {
        this.introK = k;
        this.applyOpacity();
      });
    }, wait);
  }

  private setOpacity(m: THREE.Material, base: number) {
    this.baseOpacity.set(m, base);
  }

  private applyOpacity() {
    for (const m of this.faceMats) {
      const base = this.baseOpacity.get(m) ?? 1;
      const o = base * this.introK;
      const transparent = o < 0.999;
      if (m.transparent !== transparent) {
        m.transparent = transparent;
        m.depthWrite = !transparent;
        m.needsUpdate = true;
      }
      m.opacity = o;
    }
    this.requestRender();
  }

  // ------------------------------------------------------------------ state

  /** The why-path presentation: in path mode, and anywhere while the reasoning plays. */
  private get pathView(): boolean {
    return this.inputs.mode === "path" || (this.activeHop !== null && this.hops.length > 0);
  }

  private get pathBuilding(): string | null {
    const { mode, selection, focus } = this.inputs;
    return mode === "path" ? selection.building : (focus?.building ?? selection.building);
  }

  /** 2D: the plan view, in Explore only (the reasoning walk keeps its own camera). */
  private get planOn(): boolean {
    return this.inputs.plan && !this.pathView;
  }

  private get openFloor(): FloorNode | null {
    const id = this.inputs.selection.floor;
    return !this.pathView && id ? (this.floors.get(id) ?? null) : null;
  }

  private get focusZones(): Set<string> {
    const { focus, mode, pathZones } = this.inputs;
    if (focus) return new Set(focus.zones);
    return mode === "path" ? new Set(pathZones) : new Set();
  }

  /** Base height of a level (or a roof as level top+1), with explode and lift-off. */
  private levelY(b: BuildingModel, level: number): number {
    const y = level * SCENE.storey;
    if (this.pathView && b.id === this.pathBuilding && b.floors.length <= SCENE.explodeMaxFloors) return y + level * SCENE.storey * SCENE.explodeGap;
    const open = this.openFloor;
    if (open?.building.id === b.id && level > open.model.level) return y + SCENE.liftOff;
    return y;
  }

  private isOpened(f: FloorNode): boolean {
    if (!this.pathView) return f.model.id === this.inputs.selection.floor;
    const fz = this.focusZones;
    return f.building.id === this.pathBuilding && f.model.tiles.some((t) => fz.has(t.zone));
  }

  /** Applies colours, x-ray, tiles, outlines and network lines for the current inputs and hover. */
  applyStyles(animate = true) {
    const p = this.palette;
    const { selection, ghostOthers, focus } = this.inputs;
    const path = this.pathView;
    const focusBuilding = path ? this.pathBuilding : selection.building;
    const fz = this.focusZones;
    const hasFocus = fz.size > 0;
    const open = this.openFloor;
    // 2D: from straight above, lifted x-ray floors would sit over the plan; they are hidden instead.
    const planAbove = this.planOn && open ? open : null;
    for (const bn of this.buildings.values()) {
      const b = bn.model;
      const inFocus = b.id === focusBuilding;
      const ghostBuilding = (path || ghostOthers) && !inFocus;
      // Floor view: x-rayed neighbours fade out beyond the safe rect. Building view: context cut by the near edge is hidden.
      const fadeOut = ghostBuilding && ghostOthers;
      bn.group.visible = !this.culled.has(b.id);
      const shadowMesh = this.shadowMeshes.get(b.id);
      if (shadowMesh) shadowMesh.visible = bn.group.visible;
      const above = (level: number) => planAbove?.building.id === b.id && level > planAbove.model.level;
      for (const r of bn.roofs) r.group.visible = !above(r.level);
      // The height field holds the model at rest: an opened or exploded building keeps only its ground contact.
      const atRest = open?.building.id !== b.id && !(path && b.id === this.pathBuilding && b.floors.length <= SCENE.explodeMaxFloors);
      for (const f of bn.floors) {
        f.group.visible = !above(f.model.level);
        const opened = this.isOpened(f);
        const xray = ghostBuilding || (!path && open !== null && inFocus && !opened);
        const hovered = this.hover?.floor === f.model.id && !this.hover.zone && !opened;
        f.slab.visible = true;
        f.glazing.visible = !opened;
        f.glazEdges.visible = !opened;
        f.fins.visible = !opened && !xray;
        f.open.visible = opened;
        f.faceMat.color.setScalar(hovered ? 1 + SCENE.hoverBoost : 1);
        this.setOpacity(f.faceMat, xray ? SCENE.xrayOpacity : 1);
        f.edgeMat.color.copy(hovered ? p.edgeStrong : p.edge);
        f.edgeMat.opacity = xray ? SCENE.xrayEdgeOpacity : 1;
        f.edgeTopMat.opacity = xray ? SCENE.xrayEdgeOpacity : 1;
        for (const m of [f.faceMat, f.edgeMat, f.edgeTopMat, f.finMat]) TwinScene.fadeBeyondSafe(m, fadeOut);
        this.occlude(f.faceMat, atRest || f.model.level === 0);
        // Sill band: the only status colour a closed floor shows.
        let sill: Status | null = null;
        if (!opened && !xray) {
          if (hasFocus) {
            const mine = f.model.tiles.filter((t) => fz.has(t.zone));
            if (mine.length) sill = focus?.status ?? highest(mine.map((t) => t.status)) ?? null;
          } else sill = f.model.status;
        }
        this.paintSill(f, sill);
        f.targetY = this.levelY(b, f.model.level);
      }
      for (const r of bn.roofs) {
        const xray = ghostBuilding || (open !== null && inFocus && r.level > open.model.level);
        this.setOpacity(r.faceMat, xray ? SCENE.xrayOpacity : 1);
        r.edgeMat.opacity = xray ? SCENE.xrayEdgeOpacity : 1;
        r.edgeTopMat.opacity = xray ? SCENE.xrayEdgeOpacity : 1;
        for (const m of [r.faceMat, r.edgeMat, r.edgeTopMat]) TwinScene.fadeBeyondSafe(m, fadeOut);
        this.occlude(r.faceMat, atRest);
        r.targetY = this.levelY(b, r.level);
      }
      for (const e of [...bn.ahus, ...(bn.ets ? [bn.ets] : [])]) {
        this.setOpacity(e.mesh.material, ghostBuilding ? SCENE.xrayOpacity : 1);
        e.edgeMat.opacity = ghostBuilding ? SCENE.xrayEdgeOpacity : 1;
        TwinScene.fadeBeyondSafe(e.mesh.material, fadeOut);
        TwinScene.fadeBeyondSafe(e.edgeMat, fadeOut);
        this.occlude(e.mesh.material, atRest || e.kind === "ets");
      }
    }
    for (const e of this.equipment) {
      const hov = this.hover?.equipment?.id === e.id;
      e.mesh.material.color.setScalar(hov ? 1 + SCENE.hoverBoost : 1);
      e.edgeMat.color.copy(hov ? p.edgeStrong : p.edge);
      if (e.kind === "plant" || e.kind === "tank") {
        this.setOpacity(e.mesh.material, ghostOthers ? SCENE.xrayOpacity : 1);
        e.edgeMat.opacity = ghostOthers ? SCENE.xrayEdgeOpacity : 1;
        e.mesh.visible = !this.culled.has("plant");
        TwinScene.fadeBeyondSafe(e.mesh.material, ghostOthers);
        TwinScene.fadeBeyondSafe(e.edgeMat, ghostOthers);
      }
    }
    if (this.palms) {
      this.setOpacity(this.palms.material as THREE.Material, ghostOthers || path ? SCENE.xrayOpacity * 3 : 1);
      TwinScene.fadeBeyondSafe(this.palms.material as THREE.Material, ghostOthers);
    }
    const plantShadow = this.shadowMeshes.get("plant");
    if (plantShadow) plantShadow.visible = !this.culled.has("plant");

    this.applyOpacity();
    this.updateTints(false);
    this.animateFloors(animate);
    this.updateLines();
    this.requestRender();
  }

  private animateFloors(animate: boolean) {
    const items: { y: number; targetY: number; group: THREE.Group }[] = [];
    for (const bn of this.buildings.values()) items.push(...bn.floors, ...bn.roofs);
    const moves = items.filter((n) => Math.abs(n.targetY - n.y) > 0.001);
    if (!moves.length) return;
    const from = moves.map((n) => n.y);
    const apply = (k: number) => {
      moves.forEach((n, i) => {
        const f0 = from[i] ?? n.y;
        n.y = f0 + (n.targetY - f0) * k;
        n.group.position.y = n.y;
      });
      this.updateLines();
      this.tintLines();
    };
    if (!animate) apply(1);
    else this.tween(duration("dur-6"), easing("ease-decel"), apply);
  }

  // ------------------------------------------------------------------ zone tints

  /** Focus zones are dark while the reasoning plays a hop before the first zones hop. */
  private get zonesDark(): boolean {
    if (!this.pathView || this.activeHop === null) return false;
    const first = this.hops.find((h) => h.at.kind === "zones");
    return first !== undefined && this.activeHop < first.n;
  }

  /** How a zone tile looks: a status fill (2 px -fg edge), quiet (neutral, 1 px -fg edge), an outline (another finding) or plain. */
  private tileLook(t: TileNode): { fill: Status | null; edge: Status | null; quiet: boolean } {
    const fz = this.focusZones;
    const st = t.model.status;
    const zone = t.model.zone;
    if (fz.size === 0) return { fill: st, edge: st, quiet: false };
    if (fz.has(zone)) {
      const s = this.inputs.focus?.status ?? st;
      if (!s) return { fill: null, edge: null, quiet: false };
      const lit = (!this.activeZones || this.activeZones.has(zone)) && !this.zonesDark && !this.litAt.has(zone);
      return lit ? { fill: s, edge: s, quiet: false } : { fill: null, edge: s, quiet: true };
    }
    return { fill: null, edge: this.pathView ? null : st, quiet: false };
  }

  /**
   * Tile colours and their status edges. Cheap: no rebuild, no refit, so the view can call it 10 times a second.
   * With `fade`, colours ease over dur-2 (none under reduced motion).
   */
  private updateTints(fade: boolean) {
    const p = this.palette;
    const ms = fade && !this.still ? duration("dur-2") : 0;
    const now = performance.now();
    for (const f of this.floors.values()) {
      for (const t of f.tiles) {
        const look = this.tileLook(t);
        const hov = this.hover?.zone === t.model.zone || this.inputs.selectedZone === t.model.zone;
        const base = look.fill ? p.fill[look.fill] : p.floor;
        const to = hov ? tone(base, SCENE.hoverBoost / 2) : base;
        const mat = t.mesh.material;
        const running = this.tints.get(mat);
        if (running?.to.equals(to)) continue;
        if (ms > 0 && f.open.visible && !mat.color.equals(to)) this.tints.set(mat, { from: mat.color.clone(), to, start: now, ms });
        else {
          this.tints.delete(mat);
          mat.color.copy(to);
        }
      }
    }
    this.tintLines();
    this.requestRender();
  }

  /** Status edges on open floors: 2 px for filled tiles and other findings, 1 px for quiet focus zones. */
  private tintLines() {
    const p = this.palette;
    const full = { segs: [] as number[], cols: [] as number[] };
    const quiet = { segs: [] as number[], cols: [] as number[] };
    for (const f of this.floors.values()) {
      if (!f.open.visible) continue;
      const b = f.building;
      const y = f.y + SCENE.slab + SCENE.tileLift + SCENE.tileHeight + 0.02;
      for (const t of f.tiles) {
        const look = this.tileLook(t);
        if (!look.edge) continue;
        const out = look.quiet ? quiet : full;
        const n0 = out.segs.length;
        G.rectSegments(
          t.model.pieces.map((x) => ({ x0: x.rect.x0 + b.x, z0: x.rect.z0 + b.z, x1: x.rect.x1 + b.x, z1: x.rect.z1 + b.z })),
          y,
          SCENE.roomInset,
          out.segs,
        );
        const c = p.fg[look.edge];
        for (let i = n0; i < out.segs.length; i += 3) out.cols.push(c.r, c.g, c.b);
      }
    }
    this.setLine(this.lines.status, full.segs, full.cols);
    this.setLine(this.lines.quiet, quiet.segs, quiet.cols);
  }

  private paintSill(f: FloorNode, sill: Status | null) {
    f.sill.visible = sill !== null;
    if (!sill) return;
    f.sill.material.color.copy(this.palette.fill[sill]);
    f.sillEdgeMat.color.copy(this.palette.fg[sill]);
  }

  /** Which focus zones are wasting at the cursor hour (null = all). Called often; changes only tints. */
  setActiveZones(zones: string[] | null) {
    const k = zones ? `[${zones.join(",")}]` : "";
    if (k === this.activeKey) return;
    this.activeKey = k;
    this.activeZones = zones ? new Set(zones) : null;
    this.updateTints(true);
  }

  /**
   * A site that differs from the one drawn only in its statuses (another hour, the cards arriving): the scene takes the
   * new models and restyles in place, keeping its WebGL context, its camera and whatever the visitor turned. Returns
   * false when the buildings, floors or room groups differ; the caller then builds a new scene.
   */
  setSite(site: SiteModel): boolean {
    if (site === this.site) return true;
    if (!sameShape(this.site, site)) return false;
    this.site = site;
    for (const b of site.buildings) {
      const node = this.buildings.get(b.id);
      if (!node) continue;
      node.model = b;
      for (const r of node.roofs) r.building = b;
      for (const f of b.floors) {
        const fn = this.floors.get(f.id);
        if (!fn) continue;
        fn.model = f;
        fn.building = b;
        // Tiles were built in the floor model's order, which a status never changes.
        f.tiles.forEach((t, i) => {
          const tn = fn.tiles[i];
          if (tn) tn.model = t;
        });
      }
    }
    this.applyStyles(false);
    return true;
  }

  setTheme() {
    this.palette = readPalette();
    const p = this.palette;
    this.renderer.setClearColor(p.canvas);
    const u = this.ground.material.uniforms;
    (u.uGround as THREE.IUniform<THREE.Color>).value = p.ground;
    (u.uGrid as THREE.IUniform<THREE.Color>).value = p.grid;
    (u.uMajor as THREE.IUniform<THREE.Color>).value = p.gridMajor;
    (u.uCanvas as THREE.IUniform<THREE.Color>).value = p.canvas;
    this.clear();
    this.build();
    this.applyStyles(false);
  }

  // ------------------------------------------------------------------ network lines

  private setLine(l: LineSegments2, pos: number[], colors?: number[]) {
    const g = new LineSegmentsGeometry();
    if (pos.length) {
      g.setPositions(pos);
      if (colors) g.setColors(colors);
    }
    l.geometry.dispose();
    l.geometry = g;
    l.visible = pos.length > 0;
    const c = this.casings.get(l);
    if (c) {
      const p = this.palette;
      c.geometry = g;
      c.visible = l.visible && p.casingOpacity > 0;
      c.material.color.copy(p.casing);
      c.material.opacity = l.material.opacity * p.casingOpacity;
    }
  }

  private roofY(b: BuildingModel, partId: string): number {
    const r = this.buildings.get(b.id)?.roofs.find((x) => x.part.id === partId);
    return (r?.y ?? 0) + SCENE.slab;
  }

  private floorTop(f: FloorNode): number {
    return f.y + SCENE.slab;
  }

  private groundRoute(b: BuildingModel): THREE.Vector3[] {
    const pipe = this.site.pipes.find((x) => x.building === b.id);
    return pipe ? pipe.points.map(([x, z]) => V(x, SCENE.pipeLift, z)) : [];
  }

  /** From the ETS up the facade to the main roof. */
  private riser(b: BuildingModel): THREE.Vector3[] {
    if (!b.ets) return [];
    const rx = b.x + b.ets.riser[0];
    const rz = b.z + b.ets.riser[1];
    const etsPart = b.parts.find((q) => q.id === b.ets?.part);
    const main = b.parts.find((q) => q.main) ?? etsPart;
    if (!etsPart || !main) return [];
    const lift = 0.15;
    const pts = [V(rx, SCENE.pipeLift, rz), V(rx, this.roofY(b, etsPart.id) + lift, rz)];
    if (main.id !== etsPart.id && main.top > etsPart.top) {
      // Step across the lower roof to the upper part's facade, then climb again.
      let best: Vec2 = [rx - b.x, rz - b.z];
      let bd = Infinity;
      const ring = G.offsetRing(main.outer, SCENE.riserOffset);
      ring.forEach((a, i) => {
        const c = ring[(i + 1) % ring.length] ?? a;
        const dx = c[0] - a[0];
        const dz = c[1] - a[1];
        const len2 = dx * dx + dz * dz || 1;
        const t = Math.min(1, Math.max(0, ((rx - b.x - a[0]) * dx + (rz - b.z - a[1]) * dz) / len2));
        const q: Vec2 = [a[0] + dx * t, a[1] + dz * t];
        const d = Math.hypot(q[0] - (rx - b.x), q[1] - (rz - b.z));
        if (d < bd) {
          bd = d;
          best = q;
        }
      });
      const y1 = this.roofY(b, etsPart.id) + lift;
      pts.push(V(b.x + best[0], y1, b.z + best[1]), V(b.x + best[0], this.roofY(b, main.id) + lift, b.z + best[1]));
    }
    return pts;
  }

  private roofRun(b: BuildingModel, ahuId: string, from: THREE.Vector3): THREE.Vector3[] {
    const a = b.ahus.find((x) => x.id === ahuId);
    if (!a) return [];
    return [V(b.x + a.x, from.y, from.z), V(b.x + a.x, from.y, b.z + a.z)];
  }

  /** Polylines from the plant to a hop's objects, through the real chilled-water graph. */
  private chainFor(target: HopTarget): THREE.Vector3[][] {
    const byId = (id: string) => this.site.buildings.find((b) => b.id === id);
    const out: THREE.Vector3[][] = [];
    const toAhu = (b: BuildingModel, ahu: string) => {
      const base = [...this.groundRoute(b), ...this.riser(b)];
      const top = base[base.length - 1];
      return top ? [...base, ...this.roofRun(b, ahu, top)] : base;
    };
    switch (target.kind) {
      case "plant":
        return [];
      case "ets":
      case "building": {
        const b = byId(target.building);
        return b ? [this.groundRoute(b)] : [];
      }
      case "ahu":
      case "schedule":
        for (const id of target.ahus) {
          const b = this.site.buildings.find((x) => x.ahus.some((a) => a.id === id));
          if (b) out.push(toAhu(b, id));
        }
        return out;
      case "zones":
        for (const z of target.zones) {
          const hit = this.tiles.get(z);
          if (!hit) continue;
          const b = hit.floor.building;
          const t = hit.node.model;
          const y = this.floorTop(hit.floor) + SCENE.ductLift;
          const route = t.route.map(([x, zz]) => V(b.x + x, y, b.z + zz));
          if (t.ahu) {
            const run = toAhu(b, t.ahu);
            const end = run[run.length - 1];
            if (end && route[0]) out.push([...run, V(route[0].x, end.y, route[0].z), ...route]);
          } else if (t.ets === b.ets?.id) {
            const r = [...this.groundRoute(b), V(b.x + b.ets.riser[0], SCENE.pipeLift, b.z + b.ets.riser[1])];
            out.push([...r, ...route]);
          }
        }
        return out;
    }
  }

  private static segs(lines: THREE.Vector3[][], out: number[] = []): number[] {
    for (const l of lines)
      for (let i = 1; i < l.length; i++) {
        const a = l[i - 1];
        const b = l[i];
        if (a && b) out.push(a.x, a.y, a.z, b.x, b.y, b.z);
      }
    return out;
  }

  private hopTarget(n: number | null): HopTarget | null {
    return n === null ? null : (this.hops.find((h) => h.n === n)?.at ?? null);
  }

  /** Rebuilds every network and outline line from the current floor heights. */
  private updateLines() {
    const { focus, mode } = this.inputs;
    // Idle network: plant -> every ETS -> riser -> every AHU, plus ducts on an open floor. Always all of it:
    // the graph is the context.
    const idle: THREE.Vector3[][] = [];
    for (const b of this.site.buildings) {
      const g = this.groundRoute(b);
      idle.push(g);
      if (this.culled.has(b.id)) continue;
      const r = this.riser(b);
      idle.push(r);
      const top = r[r.length - 1];
      if (top) for (const a of b.ahus) idle.push([top, ...this.roofRun(b, a.id, top)]);
    }
    const open = this.openFloor;
    if (open) {
      const b = open.building;
      for (const t of open.tiles) {
        const y = this.floorTop(open) + SCENE.ductLift;
        const route = t.model.route.map(([x, z]) => V(b.x + x, y, b.z + z));
        const first = route[0];
        if (!first) continue;
        if (t.model.ahu) idle.push([V(first.x, this.roofY(b, b.parts.find((q) => q.main)?.id ?? "") + 0.15, first.z), ...route]);
        else idle.push([V(first.x, SCENE.pipeLift, first.z), ...route]);
      }
    }
    this.lines.idle.material.color.copy(this.palette.pipe);
    this.lines.idle.material.opacity = this.palette.pipeOpacity;
    this.setLine(this.lines.idle, TwinScene.segs(idle));

    // Focus chain: the selected finding's path through the graph.
    const chain: THREE.Vector3[][] = [];
    const zones = focus ? focus.zones : mode === "path" ? this.inputs.pathZones : [];
    if (zones.length) chain.push(...this.chainFor({ kind: "zones", zones }));
    if (focus?.ahus.length) chain.push(...this.chainFor({ kind: "ahu", ahus: focus.ahus }));
    const active = this.hopTarget(this.shownHop);
    const rest = active ? SCENE.chainRestOpacity : 1;
    this.lines.chain.material.opacity = rest;
    this.lines.chainGhost.material.opacity = SCENE.occludedLineOpacity * rest;
    const chainPos = TwinScene.segs(chain);
    this.setLine(this.lines.chain, chainPos);
    this.setLine(this.lines.chainGhost, chainPos);
    this.updateActive();

    // Hop outlines (hover and active) and the selected-floor outline.
    const hopPos: number[] = [];
    for (const n of new Set([this.activeHop, this.hoverHop])) {
      const t = this.hopTarget(n);
      if (t) this.outlineOf(t, hopPos);
    }
    this.setLine(this.lines.hop, hopPos);
    const selPos: number[] = [];
    if (open) {
      const b = open.building;
      const rings = open.rings.map((r) => r.map(([x, z]): Vec2 => [x + b.x, z + b.z]));
      G.prismSegments(rings, open.y, open.y + SCENE.slab, selPos);
      // The selected zone: a 2 px accent outline on its rooms.
      const hit = this.inputs.selectedZone ? this.tiles.get(this.inputs.selectedZone) : undefined;
      if (hit?.floor === open)
        G.rectSegments(
          hit.node.model.pieces.map((x) => ({ x0: x.rect.x0 + b.x, z0: x.rect.z0 + b.z, x1: x.rect.x1 + b.x, z1: x.rect.z1 + b.z })),
          open.y + SCENE.slab + SCENE.tileLift + SCENE.tileHeight + 0.04,
          SCENE.wallThickness / 2,
          selPos,
        );
    }
    // A selected unit or station: the same 2 px accent outline as a selected room group, drawn faint where hidden.
    const unitPos: number[] = [];
    const unit = this.unitNode;
    if (unit) TwinScene.meshEdges(unit.mesh, unitPos);
    this.setLine(this.lines.select, [...selPos, ...unitPos]);
    this.setLine(this.lines.selectGhost, unitPos);
  }

  /** The hop whose chain is drawn: a hovered hop shows like the active one. */
  private get shownHop(): number | null {
    return this.hoverHop ?? this.activeHop;
  }

  /** The shown hop's chain, cut at the pulse's head (only the active hop pulses). */
  private updateActive() {
    const t = this.hopTarget(this.shownHop);
    const lines = t ? this.chainFor(t) : [];
    let cut = Infinity;
    if (this.pulse && this.shownHop === this.activeHop) {
      const k = Math.min(1, (performance.now() - this.pulse.start) / this.pulse.ms);
      const total = Math.max(0, ...lines.map((l) => l.reduce((s, p, i) => s + (i ? p.distanceTo(l[i - 1] ?? p) : 0), 0)));
      cut = bezier(easing("ease-standard"), k) * total;
      if (k >= 1) this.pulse = null;
    }
    const heads: number[] = [];
    const clipped = lines.map((l) => {
      const out: THREE.Vector3[] = [];
      let s = 0;
      for (let i = 0; i < l.length; i++) {
        const p = l[i];
        if (!p) continue;
        if (i === 0) {
          out.push(p);
          continue;
        }
        const prev = l[i - 1] ?? p;
        const d = prev.distanceTo(p);
        if (s + d <= cut) {
          out.push(p);
          s += d;
        } else {
          const head = prev.clone().lerp(p, Math.max(0, (cut - s) / (d || 1)));
          out.push(head);
          heads.push(head.x, head.y, head.z);
          break;
        }
      }
      return out;
    });
    const pos = TwinScene.segs(clipped);
    this.setLine(this.lines.active, pos);
    this.setLine(this.lines.activeGhost, pos);
    this.heads.geometry.dispose();
    this.heads.geometry = new THREE.BufferGeometry();
    this.heads.geometry.setAttribute("position", new THREE.Float32BufferAttribute(heads, 3));
    this.heads.visible = heads.length > 0;
  }

  /** World-space edge segments of a mesh, for an outline line. */
  private static meshEdges(mesh: THREE.Mesh, out: number[]) {
    mesh.updateWorldMatrix(true, false);
    const e = new THREE.EdgesGeometry(mesh.geometry, 30);
    e.applyMatrix4(mesh.matrixWorld);
    const a = e.getAttribute("position") as THREE.BufferAttribute;
    for (let i = 0; i < a.count; i++) out.push(a.getX(i), a.getY(i), a.getZ(i));
    e.dispose();
  }

  /** The selected unit's mesh (an air unit, a cooling station, the plant or the tank), if the model shows it. */
  private get unitNode(): EquipNode | null {
    const id = this.inputs.selectedUnit;
    if (!id) return null;
    const e = this.equipment.find((x) => x.id === id);
    if (!e || !e.mesh.visible || e.mesh.parent?.visible === false || (e.building && this.culled.has(e.building))) return null;
    return e;
  }

  /** Where the selected unit's name pill sits: the top centre of its box, or null when the model does not show it. */
  unitTop(): THREE.Vector3 | null {
    const e = this.unitNode;
    if (!e) return null;
    e.mesh.updateWorldMatrix(true, false);
    e.mesh.geometry.computeBoundingBox();
    const bb = (e.mesh.geometry.boundingBox ?? new THREE.Box3()).clone().applyMatrix4(e.mesh.matrixWorld);
    const c = bb.getCenter(new THREE.Vector3());
    return c.setY(bb.max.y);
  }

  /** 2 px outline segments for a hop's objects. */
  private outlineOf(t: HopTarget, out: number[]) {
    const edgesOf = (mesh: THREE.Mesh) => {
      TwinScene.meshEdges(mesh, out);
    };
    switch (t.kind) {
      case "plant":
        for (const e of this.equipment) if (e.kind === "plant") edgesOf(e.mesh);
        return;
      case "ets": {
        const e = this.buildings.get(t.building)?.ets;
        if (e) edgesOf(e.mesh);
        return;
      }
      case "ahu":
      case "schedule":
        for (const e of this.equipment) if (e.kind === "ahu" && t.ahus.includes(e.id)) edgesOf(e.mesh);
        return;
      case "zones":
        for (const z of t.zones) {
          const hit = this.tiles.get(z);
          if (!hit) continue;
          const b = hit.floor.building;
          G.rectSegments(
            hit.node.model.pieces.map((x) => ({ x0: x.rect.x0 + b.x, z0: x.rect.z0 + b.z, x1: x.rect.x1 + b.x, z1: x.rect.z1 + b.z })),
            hit.floor.y + SCENE.slab + SCENE.tileLift + SCENE.tileHeight + 0.04,
            SCENE.wallThickness / 2,
            out,
          );
        }
        return;
      case "building": {
        const bn = this.buildings.get(t.building);
        if (!bn) return;
        const b = bn.model;
        for (const r of bn.roofs) {
          const ring = r.part.outer.map(([x, z]): Vec2 => [x + b.x, z + b.z]);
          G.prismSegments([ring], this.levelY(b, r.part.base), r.y + SCENE.slab + SCENE.parapet, out);
        }
        return;
      }
    }
  }

  /** Hops of a "why" path: outline on hover/active, a pulse and (optionally) a camera move on a new active hop. */
  setHops(hops: PathHop[], active: number | null, hover: number | null, follow: boolean, animate = true) {
    const changed = active !== this.activeHop;
    const wasPath = this.pathView;
    const before = this.hopTarget(this.activeHop);
    this.hops = hops;
    this.activeHop = active;
    this.hoverHop = hover;
    if (changed && active !== null) this.pulse = this.still || !animate ? null : { start: performance.now(), ms: tokenNumber("scene-pulse-dur") };
    if (active === null) this.pulse = null;
    // Entering a zones hop: the zones light one by one, dur-2 apart (all at once under reduced motion).
    const now = this.hopTarget(active);
    this.litAt.clear();
    if (changed && now?.kind === "zones" && before?.kind !== "zones" && animate && !this.still) {
      const t0 = performance.now();
      const step = duration("dur-2");
      now.zones.forEach((z, i) => this.litAt.set(z, t0 + i * step));
    }
    if (wasPath !== this.pathView) this.applyStyles(animate);
    else {
      this.updateLines();
      this.updateTints(animate);
    }
    if (changed && follow) {
      if (active !== null) this.frame("hop", animate);
      else this.frame(this.inputs.mode === "path" ? "path" : this.inputs.level, animate);
    }
    this.requestRender();
  }

  // ------------------------------------------------------------------ camera

  setCameraMode(mode: CameraMode) {
    this.cameraMode = mode;
  }

  setInsets(insets: Insets, safeOn: boolean, centerShift: [number, number] = [0, 0]) {
    this.insets = insets;
    this.safeOn = safeOn;
    this.centerShift = centerShift;
  }

  private kindFor(kind: FrameKind): "ortho" | "persp" {
    if (this.planOn) return "ortho";
    if (this.cameraMode !== "auto") return this.cameraMode;
    return kind === "site" || kind === "building" ? "persp" : "ortho";
  }

  private dirOf(az: number, el: number) {
    const a = THREE.MathUtils.degToRad(az);
    const e = THREE.MathUtils.degToRad(el);
    return V(Math.sin(a) * Math.cos(e), Math.sin(e), Math.cos(a) * Math.cos(e));
  }

  private place(cam: THREE.PerspectiveCamera | THREE.OrthographicCamera, s: CamState) {
    const dir = this.dirOf(s.az, s.el);
    if (cam instanceof THREE.PerspectiveCamera) {
      cam.fov = s.fov;
      cam.aspect = this.width / this.height;
      const dist = s.viewH / 2 / Math.tan(THREE.MathUtils.degToRad(s.fov / 2));
      cam.position.copy(s.target).addScaledVector(dir, dist);
      cam.near = Math.max(0.5, dist * 0.02);
      cam.far = dist + 4000;
    } else {
      cam.zoom = SCENE.orthoBase / s.viewH;
      cam.position.copy(s.target).addScaledVector(dir, SCENE.orthoDistance);
    }
    cam.up.set(0, 1, 0);
    cam.lookAt(s.target);
    cam.updateProjectionMatrix();
    cam.updateMatrixWorld();
  }

  private applyCam(s: CamState) {
    const cam = s.fov > 0 ? this.persp : this.ortho;
    this.place(cam, s);
    if (cam !== this.camera) {
      this.camera = cam;
      this.controls.object = cam;
    }
    this.controls.target.copy(s.target);
  }

  private readCam(): CamState {
    const target = this.controls.target.clone();
    const off = this.camera.position.clone().sub(target);
    const len = off.length() || 1;
    const el = THREE.MathUtils.radToDeg(Math.asin(Math.min(1, Math.max(-1, off.y / len))));
    const az = THREE.MathUtils.radToDeg(Math.atan2(off.x, off.z));
    if (this.camera instanceof THREE.PerspectiveCamera) {
      return { target, az, el, fov: this.camera.fov, viewH: 2 * len * Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2)) };
    }
    return { target, az, el, fov: 0, viewH: SCENE.orthoBase / this.camera.zoom };
  }

  private safeRect() {
    const s = this.safeOn ? SCENE.safe : SCENE.safeBare;
    const i = this.insets;
    const k = this.lastFrame.kind;
    // The view shows the floor-label column for a selected building outside path mode.
    const column = this.inputs.mode === "explore" && this.inputs.selection.building && k !== "site" && !this.planOn ? SCENE.labelColumn : 0;
    // The site keeps its outermost buildings clear of the canvas edge fade.
    const fade = k === "site" ? (tokenNumber("scene-edge-fade") || SCENE.safeFadePx) : 0;
    const l = Math.max(s.left + i.left + column, i.left + fade);
    const r = Math.min(this.width - s.right - i.right, this.width - i.right - fade);
    const t = s.top + i.top;
    const b = this.height - s.bottom - i.bottom;
    return { l, r: Math.max(r, l + 80), t, b: Math.max(b, t + 80) };
  }

  /** Fits a box into the safe rect for a camera direction and kind. */
  /** Fits points (box corners, or footprint corners for the site) into the safe rect for a camera direction and kind. */
  private fit(pts: THREE.Vector3[], az: number, el: number, fov: number, margin: number, labels: LabelBox[] = []): CamState {
    const dir = this.dirOf(az, el);
    const forward = dir.clone().negate();
    const right = new THREE.Vector3().crossVectors(forward, V(0, 1, 0)).normalize();
    const up = new THREE.Vector3().crossVectors(right, forward).normalize();
    const c = new THREE.Box3().setFromPoints(pts).getCenter(new THREE.Vector3());
    let minX = Infinity;
    let maxX = -Infinity;
    let minY = Infinity;
    let maxY = -Infinity;
    const corners = pts;
    for (const v of pts) {
      const d = v.clone().sub(c);
      minX = Math.min(minX, d.dot(right));
      maxX = Math.max(maxX, d.dot(right));
      minY = Math.min(minY, d.dot(up));
      maxY = Math.max(maxY, d.dot(up));
    }
    const sr = this.safeRect();
    const sw = sr.r - sr.l;
    const sh = sr.b - sr.t;
    const H = this.height;
    const W = this.width;
    let viewH = margin * Math.max(((maxY - minY) * H) / sh, ((maxX - minX) * H) / sw);
    const scx = (sr.l + sr.r) / 2 + this.centerShift[0] * W;
    const scy = (sr.t + sr.b) / 2 + this.centerShift[1] * H;
    let target = c
      .clone()
      .addScaledVector(right, (minX + maxX) / 2 - ((scx - W / 2) * viewH) / H)
      .addScaledVector(up, (minY + maxY) / 2 + ((scy - H / 2) * viewH) / H);
    if (fov > 0) {
      // Perspective: refine by projecting the corners. A name pill is a box of pixels above its anchor: it is added as
      // world points at the current scale, so the frame leaves it room (it may use the edge fade, not the canvas edge).
      const cam = new THREE.PerspectiveCamera(fov, W / H, 0.5, 20000);
      for (let it = 0; it < (labels.length ? 8 : 4); it++) {
        this.place(cam, { target, az, el, viewH, fov });
        let a = Infinity;
        let bx = -Infinity;
        let t = Infinity;
        let bt = -Infinity;
        const perPx = viewH / H;
        const pills = labels.flatMap((l) => {
          const hw = Math.max(0, l.w / 2 - (sr.l - SCENE.labelEdgeGap));
          const lift = Math.max(0, l.h - (sr.t - SCENE.labelEdgeGap));
          return [
            l.at.clone().addScaledVector(right, -hw * perPx),
            l.at.clone().addScaledVector(right, hw * perPx),
            l.at.clone().addScaledVector(up, lift * perPx),
          ];
        });
        for (const v of [...corners, ...pills]) {
          const q = v.clone().project(cam);
          const x = ((q.x + 1) / 2) * W;
          const y = ((1 - q.y) / 2) * H;
          a = Math.min(a, x);
          bx = Math.max(bx, x);
          t = Math.min(t, y);
          bt = Math.max(bt, y);
        }
        const scale = Math.max(((bx - a) * margin) / sw, ((bt - t) * margin) / sh);
        const k = viewH / H;
        target = target
          .clone()
          .addScaledVector(right, ((a + bx) / 2 - scx) * k)
          .addScaledVector(up, -((t + bt) / 2 - scy) * k);
        viewH *= scale;
      }
    }
    return { target, az, el, viewH, fov };
  }

  /** The site's name pills (Explore and the Today card show them), as pixel boxes over their anchors. */
  private siteLabels(): LabelBox[] {
    if (this.inputs.mode !== "explore") return [];
    // A pill: 12 px label type, a status icon, 8 px padding a side (twin-view's `bp-` pills); 6 px above the anchor.
    const pill = (text: string, icon: boolean) => text.length * SCENE.labelCharPx + (icon ? 20 : 0) + 18;
    const out: LabelBox[] = [];
    // A card (no chrome) names only the buildings with a finding (twin-view's pills follow the same rule).
    for (const n of this.buildings.values()) {
      const at = this.buildingTop(n.model.id);
      if (at && (this.safeOn || n.model.status !== null)) out.push({ at, w: pill(n.model.name, n.model.status !== null), h: 28 });
    }
    if (this.safeOn) out.push({ at: this.plantTop(), w: pill("Cooling plant", false), h: 28 });
    return out;
  }

  /**
   * The site picks, near its own direction, the
   * azimuth and elevation at which the campus fills the safe rect best, leaving room for every name pill.
   */
  private fitSite(fov: number, margin: number): CamState {
    const pts = this.pointsFor("site");
    const labels = this.siteLabels();
    const sr = this.safeRect();
    const area = (sr.r - sr.l) * (sr.b - sr.t);
    const F = SCENE.siteFit;
    const maxEl = this.safeOn ? F.maxEl : F.maxElBare;
    let best: { cam: CamState; score: number } | null = null;
    // A tall card (Today with the dock open) may also turn the campus a quarter, so its long side runs up the card.
    const tall = !this.safeOn && sr.b - sr.t > (sr.r - sr.l) * F.tall;
    for (const daz of tall ? [...F.azimuths, ...F.azimuthsTall] : F.azimuths) {
      for (let el = SCENE.elevation.site; el <= maxEl; el += F.elStep) {
        const az = SCENE.azimuthSite + daz;
        const cam = this.fit(pts, az, el, fov, margin, labels);
        const box = this.screenBox(pts, cam);
        const score = (box.w * box.h) / area - F.elCost * (el - SCENE.elevation.site) - F.azCost * Math.min(Math.abs(daz), 20);
        if (!best || score > best.score) best = { cam, score };
      }
    }
    const cam = best?.cam ?? this.fit(pts, SCENE.azimuthSite, SCENE.elevation.site, fov, margin, labels);
    if (this.safeOn) return cam;
    // A card: the campus sits high in the room left to it; what is left runs below,
    // as the ground it stands on. Name pills keep their room above the top edge (the fit counted them).
    const box = this.screenBox([...pts, ...labels.map((l) => l.at)], cam);
    const spare = sr.b - sr.t - box.h;
    if (spare <= 0) return cam;
    const lift = spare * F.cardLift;
    const forward = this.dirOf(cam.az, cam.el).negate();
    const right = new THREE.Vector3().crossVectors(forward, V(0, 1, 0)).normalize();
    const up = new THREE.Vector3().crossVectors(right, forward).normalize();
    // Moving the target down moves the picture up.
    return { ...cam, target: cam.target.clone().addScaledVector(up, (-lift * cam.viewH) / this.height) };
  }

  /** The screen box of points for a camera state (px). */
  private screenBox(pts: THREE.Vector3[], s: CamState) {
    const cam = s.fov > 0 ? new THREE.PerspectiveCamera(s.fov, this.width / this.height, 0.5, 20000) : this.ortho.clone();
    this.place(cam, s);
    let x0 = Infinity;
    let x1 = -Infinity;
    let y0 = Infinity;
    let y1 = -Infinity;
    for (const v of pts) {
      const q = v.clone().project(cam);
      const x = ((q.x + 1) / 2) * this.width;
      const y = ((1 - q.y) / 2) * this.height;
      x0 = Math.min(x0, x);
      x1 = Math.max(x1, x);
      y0 = Math.min(y0, y);
      y1 = Math.max(y1, y);
    }
    return { w: x1 - x0, h: y1 - y0 };
  }

  private boxFor(kind: FrameKind): THREE.Box3 {
    const box = new THREE.Box3();
    const { selection } = this.inputs;
    const bid = kind === "path" || kind === "hop" ? this.pathBuilding : selection.building;
    const bn = bid ? this.buildings.get(bid) : undefined;
    const buildingBox = (n: BuildingNode) => {
      const b = n.model;
      const top = Math.max(...n.roofs.map((r) => r.targetY + SCENE.slab + SCENE.parapet)) + (n.ahus.length ? SCENE.ahuBox.h : 0);
      return new THREE.Box3(V(b.x - b.w / 2, 0, b.z - b.d / 2), V(b.x + b.w / 2, top, b.z + b.d / 2));
    };
    if (kind === "hop") {
      const t = this.hopTarget(this.activeHop);
      const pts = t ? this.anchorsOf(t) : [];
      if (!pts.length) return this.boxFor("path");
      box.setFromPoints(pts);
      const c = box.getCenter(new THREE.Vector3());
      const size = box.getSize(new THREE.Vector3());
      box.setFromCenterAndSize(c, V(Math.max(size.x, SCENE.hopMinBox), Math.max(size.y, 4), Math.max(size.z, SCENE.hopMinBox)));
      return box;
    }
    if (kind === "site" || !bn) {
      // Every building and the plant yard; the context around them may fade at the edge.
      for (const n of this.buildings.values()) box.union(buildingBox(n));
      const y = this.site.plant.yard;
      return box.expandByPoint(V(y.x0, 0, y.z0)).expandByPoint(V(y.x1, SCENE.plant.tank.h, y.z1));
    }
    if (kind === "floor") {
      const f = selection.floor ? this.floors.get(selection.floor) : undefined;
      if (f) {
        const b = f.building;
        const pts = f.rings.flat();
        const xs = pts.map((p) => p[0] + b.x);
        const zs = pts.map((p) => p[1] + b.z);
        const plate = new THREE.Box3(
          V(Math.min(...xs), f.targetY, Math.min(...zs)),
          V(Math.max(...xs), f.targetY + SCENE.slab + SCENE.wallHeight, Math.max(...zs)),
        );
        // The path stub: the cooling station where the path enters the building.
        const ets = bn.ets?.mesh;
        if (ets) {
          ets.updateWorldMatrix(true, false);
          ets.geometry.computeBoundingBox();
          if (ets.geometry.boundingBox) plate.union(ets.geometry.boundingBox.clone().applyMatrix4(ets.matrixWorld));
        }
        return plate;
      }
    }
    const bb = buildingBox(bn);
    if (kind === "path") {
      const y = this.site.plant.yard;
      bb.expandByPoint(V(y.x0, 0, y.z0)).expandByPoint(V(y.x1, SCENE.plant.hall.h, y.z1));
    }
    return bb;
  }

  /** The points a frame must contain: footprint corners for the site (an AABB leaves empty corners), box corners otherwise. */
  private pointsFor(kind: FrameKind): THREE.Vector3[] {
    const pts: THREE.Vector3[] = [];
    if (kind === "site" || (kind !== "hop" && !(kind === "path" ? this.pathBuilding : this.inputs.selection.building))) {
      for (const n of this.buildings.values()) {
        const b = n.model;
        for (const r of n.roofs) {
          const top = r.targetY + SCENE.slab + SCENE.parapet + (r.part.main && n.ahus.length ? SCENE.ahuBox.h : 0);
          for (const [x, z] of r.part.outer) pts.push(V(b.x + x, 0, b.z + z), V(b.x + x, top, b.z + z));
        }
      }
      const y = this.site.plant.yard;
      for (const [x, z] of [
        [y.x0, y.z0],
        [y.x1, y.z0],
        [y.x1, y.z1],
        [y.x0, y.z1],
      ] as const)
        pts.push(V(x, 0, z), V(x, SCENE.plant.tank.h, z));
      return pts;
    }
    // Footprint corners, not the bounding box: an L-shaped building's box has an empty corner that shrank the frame.
    const sel = this.inputs.selection;
    const bn = sel.building ? this.buildings.get(sel.building) : undefined;
    const f = sel.floor ? this.floors.get(sel.floor) : undefined;
    const boxPts = (box: THREE.Box3) => {
      for (let i = 0; i < 8; i++) pts.push(V(i & 1 ? box.max.x : box.min.x, i & 2 ? box.max.y : box.min.y, i & 4 ? box.max.z : box.min.z));
    };
    if (kind === "floor" && f && bn) {
      const b = f.building;
      const y0 = f.targetY;
      const y1 = f.targetY + SCENE.slab + SCENE.wallHeight;
      for (const ring of f.rings) for (const [x, z] of ring) pts.push(V(b.x + x, y0, b.z + z), V(b.x + x, y1, b.z + z));
      const ets = bn.ets?.mesh;
      if (ets) {
        ets.updateWorldMatrix(true, false);
        ets.geometry.computeBoundingBox();
        if (ets.geometry.boundingBox) boxPts(ets.geometry.boundingBox.clone().applyMatrix4(ets.matrixWorld));
      }
      return pts;
    }
    if (kind === "building" && bn) {
      const b = bn.model;
      for (const r of bn.roofs) {
        const top = r.targetY + SCENE.slab + SCENE.parapet + (r.part.main && bn.ahus.length ? SCENE.ahuBox.h : 0);
        for (const [x, z] of r.part.outer) pts.push(V(b.x + x, 0, b.z + z), V(b.x + x, top, b.z + z));
      }
      return pts;
    }
    boxPts(this.boxFor(kind));
    return pts;
  }

  /** Moves the camera to frame a level of detail, over dur-7; under reduced motion it cuts. */
  frame(kind: FrameKind, animate = true) {
    this.lastFrame = { kind };
    const elev =
      kind === "site"
        ? SCENE.elevation.site
        : kind === "building"
          ? SCENE.elevation.building
          : kind === "floor"
            ? this.inputs.selection.floor
              ? SCENE.elevation.floor
              : SCENE.elevation.building
            : SCENE.elevation.path;
    const effective: FrameKind = kind === "floor" && !this.inputs.selection.floor ? "building" : kind;
    const margin = SCENE.fitMargin[effective];
    const fov = this.kindFor(effective) === "persp" ? SCENE.fov : 0;
    // The site turns to its widest side, so the campus fills the canvas's width. 2D: north up, from above.
    const plan = this.planOn && (kind === "site" || kind === "building" || kind === "floor");
    const az = plan ? 0 : effective === "site" ? SCENE.azimuthSite : SCENE.azimuth;
    const to =
      effective === "site" && !plan && fov > 0
        ? this.fitSite(fov, margin)
        : this.fit(this.pointsFor(effective), az, plan ? SCENE.elevation.plan : elev, fov, margin);
    this.updateSafeUniform();
    this.updateCull(to, effective);
    this.updateContextFade(effective, animate && !this.still);
    this.moveTo(to, animate && !this.still);
  }

  /** Building and Floor views fade the flat site context around the focus building; other views show all of it. */
  private updateContextFade(kind: FrameKind, animate: boolean) {
    const bd = this.site.boundary;
    const all = Math.hypot(bd.x1 - bd.x0, bd.z1 - bd.z0);
    const bn = (kind === "building" || kind === "floor") && !this.pathView && this.inputs.selection.building ? this.buildings.get(this.inputs.selection.building) : undefined;
    const C = SCENE.contextFade;
    const r0 = bn ? Math.hypot(bn.model.w, bn.model.d) / 2 + C.gap : all;
    const to = new THREE.Vector4(bn?.model.x ?? (bd.x0 + bd.x1) / 2, bn?.model.z ?? (bd.z0 + bd.z1) / 2, r0, r0 + (bn ? C.width : all));
    const v = this.focusU.value;
    if (!animate) {
      this.stopTweens("contextFade");
      v.copy(to);
      this.requestRender();
      return;
    }
    const from = v.clone();
    this.tween(
      duration("dur-7"),
      easing("ease-standard"),
      (k) => {
        v.copy(from).lerp(to, k);
      },
      undefined,
      "contextFade",
    );
  }

  /**
   * Building level: a neighbour or the plant that the canvas edge cuts and that stands in front of the focus building
   * is hidden (a cropped tank in the foreground read as a bug). Other levels hide nothing.
   */
  private updateCull(to: CamState, kind: FrameKind) {
    const next = new Set<string>();
    const focus = this.inputs.selection.building ? this.buildings.get(this.inputs.selection.building) : undefined;
    if (kind === "building" && focus && !this.pathView) {
      const cam = to.fov > 0 ? new THREE.PerspectiveCamera(to.fov, this.width / this.height, 0.5, 20000) : this.ortho.clone();
      this.place(cam, to);
      const W = this.width;
      const H = this.height;
      const depth = (v: THREE.Vector3) => v.distanceTo(cam.position);
      const centre = (pts: THREE.Vector3[]) => new THREE.Box3().setFromPoints(pts).getCenter(new THREE.Vector3());
      const fp = (n: BuildingNode) =>
        n.roofs.flatMap((r) => r.part.outer.flatMap(([x, z]) => [V(n.model.x + x, 0, n.model.z + z), V(n.model.x + x, r.targetY + SCENE.slab, n.model.z + z)]));
      const y = this.site.plant.yard;
      const items: [string, THREE.Vector3[]][] = [...this.buildings.values()].filter((n) => n !== focus).map((n) => [n.model.id, fp(n)]);
      items.push(["plant", [V(y.x0, 0, y.z0), V(y.x1, 0, y.z1), V(y.x0, SCENE.plant.tank.h, y.z1), V(y.x1, SCENE.plant.tank.h, y.z0)]]);
      const focusDepth = depth(centre(fp(focus)));
      for (const [id, pts] of items) {
        const scr = pts.map((v) => v.clone().project(cam)).map((q) => ({ x: ((q.x + 1) / 2) * W, y: ((1 - q.y) / 2) * H }));
        const inside = scr.filter((q) => q.x >= 0 && q.x <= W && q.y >= 0 && q.y <= H).length;
        const cut = inside > 0 && inside < scr.length;
        if (cut && depth(centre(pts)) < focusDepth) next.add(id);
      }
    }
    const same = next.size === this.culled.size && [...next].every((id) => this.culled.has(id));
    if (same) return;
    this.culled = next;
    this.applyStyles(false);
  }

  /** Re-runs the last framing, for a new size or new insets. */
  refit(animate = true) {
    this.frame(this.lastFrame.kind, animate);
  }

  private moveTo(to: CamState, animate: boolean) {
    const setLimits = () => {
      // 2D: the orbit is locked to turning (the plan stays north-up until the person turns it).
      const plan = this.planOn;
      this.controls.minPolarAngle = THREE.MathUtils.degToRad(90 - (plan ? SCENE.elevation.plan : SCENE.elevationMax));
      this.controls.maxPolarAngle = THREE.MathUtils.degToRad(90 - (plan ? SCENE.elevation.plan : SCENE.elevationMin));
      const s = this.readCam();
      if (this.camera instanceof THREE.OrthographicCamera) {
        this.controls.minZoom = this.camera.zoom * SCENE.zoomMin;
        this.controls.maxZoom = this.camera.zoom * SCENE.zoomMax;
        // OrbitControls also clamps an orthographic camera's distance; free it so the camera stays outside the scene.
        this.controls.minDistance = 0;
        this.controls.maxDistance = Infinity;
      } else {
        const d = this.camera.position.distanceTo(s.target);
        this.controls.minDistance = d / SCENE.zoomMax;
        this.controls.maxDistance = d / SCENE.zoomMin;
      }
    };
    if (!animate) {
      // A cut wins over a move still in flight (a resize while the camera flies), which would otherwise land on its stale target.
      this.stopTweens("camera");
      this.applyCam(to);
      setLimits();
      this.controls.enabled = true;
      this.controls.update();
      this.requestRender();
      return;
    }
    const from = this.readCam();
    const toOrtho = to.fov === 0;
    const fromOrtho = from.fov === 0;
    const both = fromOrtho && toOrtho;
    const f0 = fromOrtho ? SCENE.fovFlat : from.fov;
    const f1 = toOrtho ? SCENE.fovFlat : to.fov;
    let dAz = to.az - from.az;
    dAz = ((((dAz + 180) % 360) + 360) % 360) - 180;
    // Dolly zoom: interpolate the FOV on a log scale so the flattening reads evenly.
    this.controls.enabled = false;
    this.tween(
      duration("dur-7"),
      easing("ease-standard"),
      (k) => {
        const fov = both ? 0 : k >= 1 && toOrtho ? 0 : Math.exp(Math.log(f0) + (Math.log(f1) - Math.log(f0)) * k);
        this.applyCam({
          target: from.target.clone().lerp(to.target, k),
          az: from.az + dAz * k,
          el: from.el + (to.el - from.el) * k,
          viewH: from.viewH + (to.viewH - from.viewH) * k,
          fov,
        });
      },
      () => {
        this.applyCam(to);
        setLimits();
        this.controls.enabled = true;
        this.controls.update();
      },
      "camera",
    );
  }

  zoomBy(factor: number) {
    if (this.camera instanceof THREE.OrthographicCamera) {
      const cam = this.camera;
      const from = cam.zoom;
      const to = THREE.MathUtils.clamp(from * factor, this.controls.minZoom, this.controls.maxZoom);
      this.tween(duration("dur-4"), easing("ease-standard"), (k) => {
        cam.zoom = from + (to - from) * k;
        cam.updateProjectionMatrix();
      });
    } else {
      const offset = this.camera.position.clone().sub(this.controls.target);
      const from = offset.length();
      const to = THREE.MathUtils.clamp(from / factor, this.controls.minDistance, this.controls.maxDistance);
      this.tween(duration("dur-4"), easing("ease-standard"), (k) => {
        offset.setLength(from + (to - from) * k);
        this.camera.position.copy(this.controls.target).add(offset);
      });
    }
  }

  // ------------------------------------------------------------------ projection helpers (HTML overlay)

  toScreen(v: THREE.Vector3): ScreenPoint {
    const p = v.clone().project(this.camera);
    return { x: ((p.x + 1) / 2) * this.width, y: ((1 - p.y) / 2) * this.height, visible: Math.abs(p.z) <= 1 };
  }

  /** World position of a floor's outline corner at mid-height; side picks the left- or right-most on screen. */
  floorAnchor(floorId: string, side: "left" | "right"): THREE.Vector3 | null {
    const n = this.floors.get(floorId);
    if (!n) return null;
    const b = n.building;
    let best: THREE.Vector3 | null = null;
    let bestX = side === "left" ? Infinity : -Infinity;
    const y = n.y + (this.isOpened(n) ? SCENE.slab / 2 : SCENE.storey / 2);
    for (const ring of n.rings) {
      for (const [x, z] of ring) {
        const v = V(b.x + x, y, b.z + z);
        const s = this.toScreen(v).x;
        if ((side === "left" && s < bestX) || (side === "right" && s > bestX)) {
          bestX = s;
          best = v;
        }
      }
    }
    return best;
  }

  buildingScreenBox(buildingId: string) {
    const bn = this.buildings.get(buildingId);
    if (!bn) return null;
    let minX = Infinity;
    let maxX = -Infinity;
    let minY = Infinity;
    let maxY = -Infinity;
    const b = bn.model;
    for (const f of bn.floors) {
      for (const ring of f.rings) {
        for (const [x, z] of ring) {
          for (const y of [f.y, f.y + SCENE.storey]) {
            const s = this.toScreen(V(b.x + x, y, b.z + z));
            minX = Math.min(minX, s.x);
            maxX = Math.max(maxX, s.x);
            minY = Math.min(minY, s.y);
            maxY = Math.max(maxY, s.y);
          }
        }
      }
    }
    return { minX, maxX, minY, maxY };
  }

  buildingTop(buildingId: string): THREE.Vector3 | null {
    const bn = this.buildings.get(buildingId);
    if (!bn) return null;
    const b = bn.model;
    const top = Math.max(...bn.roofs.map((r) => r.y + SCENE.slab + SCENE.parapet));
    const main = bn.roofs.find((r) => r.part.main) ?? bn.roofs[0];
    const ring = main?.part.outer ?? [];
    const cx = ring.reduce((s, p) => s + p[0], 0) / Math.max(1, ring.length);
    const cz = ring.reduce((s, p) => s + p[1], 0) / Math.max(1, ring.length);
    return V(b.x + cx, top + SCENE.ahuBox.h, b.z + cz);
  }

  /** Where a zone's value or name sits on its floor. */
  tileTop(zoneId: string): THREE.Vector3 | null {
    const hit = this.tiles.get(zoneId);
    if (!hit) return null;
    const b = hit.floor.building;
    const [x, z] = hit.node.model.anchor;
    return V(b.x + x, hit.floor.y + SCENE.slab + SCENE.tileLift + SCENE.tileHeight, b.z + z);
  }

  floorY(floorId: string): number | null {
    return this.floors.get(floorId)?.targetY ?? null;
  }

  plantTop(): THREE.Vector3 {
    const h = this.site.plant.hall;
    return V((h.x0 + h.x1) / 2, SCENE.plant.hall.h, (h.z0 + h.z1) / 2);
  }

  /** World points that stand for a hop's objects (marker position and hop framing). */
  anchorsOf(t: HopTarget): THREE.Vector3[] {
    const top = (m: THREE.Mesh) => {
      m.geometry.computeBoundingBox();
      const bb = (m.geometry.boundingBox ?? new THREE.Box3()).clone().applyMatrix4(m.matrixWorld);
      return [bb.min, bb.max];
    };
    switch (t.kind) {
      case "plant": {
        const y = this.site.plant.yard;
        return [V(y.x0, 0, y.z0), V(y.x1, SCENE.plant.tank.h, y.z1)];
      }
      case "ets": {
        const e = this.buildings.get(t.building)?.ets;
        return e ? top(e.mesh) : [];
      }
      case "ahu":
      case "schedule":
        return this.equipment.filter((e) => e.kind === "ahu" && t.ahus.includes(e.id)).flatMap((e) => top(e.mesh));
      case "zones":
        return t.zones.flatMap((z) => {
          const hit = this.tiles.get(z);
          if (!hit) return [];
          const b = hit.floor.building;
          const y = hit.floor.targetY + SCENE.slab;
          return hit.node.model.pieces.flatMap((p) => [V(b.x + p.rect.x0, y, b.z + p.rect.z0), V(b.x + p.rect.x1, y + SCENE.wallHeight, b.z + p.rect.z1)]);
        });
      case "building": {
        const bn = this.buildings.get(t.building);
        if (!bn) return [];
        const b = bn.model;
        return [V(b.x - b.w / 2, 0, b.z - b.d / 2), V(b.x + b.w / 2, Math.max(...bn.roofs.map((r) => r.targetY + SCENE.slab)), b.z + b.d / 2)];
      }
    }
  }

  /**
   * The point on the object a hop's marker leader ends at: the plant hall's roof, the top of the ETS,
   * the top of the AHU nearest the row's centre, the largest zone's tile on the highest open floor, a building's roof.
   */
  hopAnchor(t: HopTarget): THREE.Vector3 | null {
    switch (t.kind) {
      case "plant":
        return this.plantTop();
      case "zones": {
        const hits = t.zones.map((z) => this.tiles.get(z)).filter((h) => h !== undefined);
        if (!hits.length) return null;
        const area = (h: (typeof hits)[number]) => h.node.model.pieces.reduce((s, x) => s + (x.rect.x1 - x.rect.x0) * (x.rect.z1 - x.rect.z0), 0);
        const topY = Math.max(...hits.map((h) => h.floor.targetY));
        const best = hits.filter((h) => h.floor.targetY === topY).sort((a, b) => area(b) - area(a))[0];
        if (!best) return null;
        const b = best.floor.building;
        const [x, z] = best.node.model.anchor;
        return V(b.x + x, best.floor.targetY + SCENE.slab + SCENE.tileLift + SCENE.tileHeight, b.z + z);
      }
      case "ahu":
      case "schedule": {
        const tops = this.equipment
          .filter((e) => e.kind === "ahu" && t.ahus.includes(e.id))
          .map((e) => {
            e.mesh.updateWorldMatrix(true, false);
            e.mesh.geometry.computeBoundingBox();
            const bb = (e.mesh.geometry.boundingBox ?? new THREE.Box3()).clone().applyMatrix4(e.mesh.matrixWorld);
            const c = bb.getCenter(new THREE.Vector3());
            return V(c.x, bb.max.y, c.z);
          });
        if (!tops.length) return null;
        const mean = tops.reduce((s, v) => s.add(v), V(0, 0, 0)).multiplyScalar(1 / tops.length);
        return tops.sort((a, b) => a.distanceTo(mean) - b.distanceTo(mean))[0] ?? null;
      }
      case "building": {
        const top = this.buildingTop(t.building);
        return top ? top.setY(top.y - SCENE.ahuBox.h) : null;
      }
      case "ets": {
        const pts = this.anchorsOf(t);
        if (!pts.length) return null;
        const bb = new THREE.Box3().setFromPoints(pts);
        const c = bb.getCenter(new THREE.Vector3());
        return V(c.x, bb.max.y, c.z);
      }
    }
  }

  /** Screen angle of north (degrees, clockwise from up). */
  northAngle(): number {
    const t = this.controls.target;
    const a = this.toScreen(t);
    const b = this.toScreen(t.clone().add(V(0, 0, -10)));
    return THREE.MathUtils.radToDeg(Math.atan2(b.x - a.x, a.y - b.y));
  }

  get size() {
    return { width: this.width, height: this.height };
  }

  // ------------------------------------------------------------------ loop

  /** A tween with a `key` replaces the one in flight with the same key: the newest camera move or fade wins. */
  private tween(ms: number, ease: [number, number, number, number], step: (k: number) => void, done?: () => void, key?: string) {
    if (key) this.stopTweens(key);
    if (ms <= 0 || this.software) {
      step(1);
      done?.();
      this.requestRender();
      return;
    }
    this.tweens.push({ start: performance.now(), ms, ease, step, ...(done ? { done } : {}), ...(key ? { key } : {}) });
    this.requestRender();
  }

  /** Drops the tweens in flight with this key, without their `done`. */
  private stopTweens(key: string) {
    this.tweens = this.tweens.filter((t) => t.key !== key);
  }

  readonly requestRender = () => {
    if (this.renderRequested || this.disposed) return;
    this.renderRequested = true;
    requestAnimationFrame(this.renderFrame);
  };

  private renderFrame = (now: number) => {
    this.renderRequested = false;
    if (this.disposed) return;
    const running: Tween[] = [];
    const finished: Tween[] = [];
    for (const t of this.tweens) {
      const k = Math.min(1, (now - t.start) / t.ms);
      t.step(bezier(t.ease, k));
      if (k < 1) running.push(t);
      else finished.push(t);
    }
    this.tweens = running;
    for (const t of finished) t.done?.();
    if (this.pulse) this.updateActive();
    if (this.litAt.size) {
      let due = false;
      for (const [z, t] of this.litAt)
        if (t <= now) {
          this.litAt.delete(z);
          due = true;
        }
      if (due) this.updateTints(true);
    }
    for (const [mat, t] of this.tints) {
      const k = Math.min(1, Math.max(0, (now - t.start) / t.ms));
      mat.color.copy(t.from).lerp(t.to, k);
      if (k >= 1) this.tints.delete(mat);
    }
    const animating = this.tweens.length > 0 || this.pulse !== null || this.litAt.size > 0 || this.tints.size > 0;
    if (this.controls.enabled) this.controls.update();
    if (this.camera instanceof THREE.PerspectiveCamera) {
      const d = this.camera.position.distanceTo(this.controls.target);
      this.camera.near = Math.max(0.5, d * 0.02);
      this.camera.far = d + 4000;
      this.camera.updateProjectionMatrix();
    }
    const finK = THREE.MathUtils.clamp((this.pxPerMetre() * SCENE.finStep - SCENE.finFadePx[0]) / (SCENE.finFadePx[1] - SCENE.finFadePx[0]), 0, 1);
    for (const f of this.floors.values()) f.finMat.opacity = finK * this.introK;
    const u = this.ground.material.uniforms;
    const target = this.controls.target;
    (u.uCenter as THREE.IUniform<THREE.Vector2>).value.set(target.x, target.z);
    (u.uRadius as THREE.IUniform<number>).value = this.viewRadius();
    this.sizeSills();
    this.renderer.render(this.scene, this.camera);
    this.onRender?.();
    if (animating) this.requestRender();
  };

  /**
   * Finding bands stay at least `sillMinPx` tall on screen: each visible
   * band is measured at its floor's farthest corner and grown from its foot, up to `sillMax` metres. Cheap: a few
   * projections per floor with a band, in the frame that renders anyway.
   */
  private sizeSills() {
    this.camera.updateMatrixWorld();
    const cam = this.camera.position;
    const a = new THREE.Vector3();
    const b = new THREE.Vector3();
    for (const f of this.floors.values()) {
      if (!f.sill.visible) continue;
      const bm = f.building;
      let far: Vec2 | null = null;
      let fd = -1;
      for (const ring of f.rings)
        for (const [x, z] of ring) {
          const d = (bm.x + x - cam.x) ** 2 + (bm.z + z - cam.z) ** 2;
          if (d > fd) {
            fd = d;
            far = [bm.x + x, bm.z + z];
          }
        }
      if (!far) continue;
      const y0 = f.y + SCENE.slab;
      a.set(far[0], y0, far[1]).project(this.camera);
      b.set(far[0], y0 + 1, far[1]).project(this.camera);
      const pxPerM = Math.abs(a.y - b.y) * (this.height / 2);
      const h = THREE.MathUtils.clamp(SCENE.sillMinPx / Math.max(pxPerM, 1e-3), SCENE.sillBand, SCENE.sillMax);
      f.sill.scale.y = h / SCENE.sillBand;
    }
  }

  /** Screen pixels per metre at the orbit target. */
  private pxPerMetre(): number {
    if (this.camera instanceof THREE.OrthographicCamera) return (this.height * this.camera.zoom) / (this.camera.top - this.camera.bottom);
    const d = this.camera.position.distanceTo(this.controls.target);
    return this.height / (2 * d * Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2)));
  }

  private viewRadius(): number {
    const aspect = this.width / this.height;
    if (this.camera instanceof THREE.OrthographicCamera) {
      return ((this.camera.top - this.camera.bottom) / this.camera.zoom) * Math.max(1, aspect) * 0.9;
    }
    const d = this.camera.position.distanceTo(this.controls.target);
    return d * Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2)) * 2 * Math.max(1, aspect) * 1.2;
  }

  private resize() {
    const r = this.container.getBoundingClientRect();
    const w = Math.max(1, r.width);
    const h = Math.max(1, r.height);
    const changed = Math.abs(w - this.width) > 1 || Math.abs(h - this.height) > 1;
    this.width = w;
    this.height = h;
    this.renderer.setSize(w, h, false);
    const aspect = w / h;
    this.ortho.left = (-SCENE.orthoBase * aspect) / 2;
    this.ortho.right = (SCENE.orthoBase * aspect) / 2;
    this.ortho.top = SCENE.orthoBase / 2;
    this.ortho.bottom = -SCENE.orthoBase / 2;
    this.ortho.updateProjectionMatrix();
    this.persp.aspect = aspect;
    this.persp.updateProjectionMatrix();
    for (const m of this.lineMats) m.resolution.set(w, h);
    if (changed) this.refit(false);
    this.requestRender();
  }

  // ------------------------------------------------------------------ input

  private pick(e: PointerEvent | MouseEvent): Hover {
    const r = this.renderer.domElement.getBoundingClientRect();
    this.pointer.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    this.raycaster.setFromCamera(this.pointer, this.camera);
    const targets: THREE.Object3D[] = [];
    for (const f of this.floors.values()) {
      // The raycaster does not check visibility: skip culled buildings and floors hidden in 2D.
      if (this.culled.has(f.building.id) || !f.group.visible) continue;
      targets.push(f.slab);
      if (f.glazing.visible) targets.push(f.glazing);
      if (f.open.visible) for (const t of f.tiles) targets.push(t.mesh);
    }
    for (const bn of this.buildings.values()) if (bn.group.visible) for (const r of bn.roofs) if (r.group.visible) targets.push(r.mesh);
    for (const e of this.equipment)
      if (e.mesh.visible && e.mesh.parent?.visible !== false && !(e.building && this.culled.has(e.building))) targets.push(e.mesh);
    const hit = this.raycaster.intersectObjects(targets, false)[0];
    const data = (hit?.object.userData ?? {}) as { floor?: string; building?: string; zone?: string; equipment?: Equipment };
    let room: string | null = null;
    if (data.zone && hit) {
      const t = this.tiles.get(data.zone);
      if (t) {
        const b = t.floor.building;
        const lx = hit.point.x - b.x;
        const lz = hit.point.z - b.z;
        room = t.node.model.pieces.find((p) => lx >= p.rect.x0 && lx <= p.rect.x1 && lz >= p.rect.z0 && lz <= p.rect.z1)?.name ?? null;
      }
    }
    return {
      floor: data.floor ?? null,
      building: data.building ?? null,
      zone: data.zone ?? null,
      room,
      equipment: data.equipment ?? null,
      x: e.clientX - r.left,
      y: e.clientY - r.top,
    };
  }

  private moveQueued: PointerEvent | null = null;

  private handleMove = (e: PointerEvent) => {
    if (e.buttons) return;
    const first = !this.moveQueued;
    this.moveQueued = e;
    if (!first) return;
    requestAnimationFrame(() => {
      const ev = this.moveQueued;
      this.moveQueued = null;
      if (!ev || this.disposed) return;
      const h = this.pick(ev);
      const prev = this.hover;
      const key = (x: Hover | null) => (x ? `${x.floor ?? ""}|${x.zone ?? ""}|${x.equipment?.id ?? ""}` : "");
      const any = h.floor !== null || h.equipment !== null;
      this.hover = any ? h : null;
      if (key(prev) !== key(this.hover)) this.applyStyles(false);
      this.renderer.domElement.style.cursor = h.floor || h.zone ? "pointer" : "";
      this.onHover?.(this.hover);
    });
  };

  private handleLeave = () => {
    this.hover = null;
    this.applyStyles(false);
    this.onHover?.(null);
  };

  private downAt = { x: 0, y: 0 };

  private handleDown = (e: PointerEvent) => {
    this.downAt = { x: e.clientX, y: e.clientY };
  };

  /** A click selects; a drag that ends on the canvas (an orbit) does not. */
  private handleClick = (e: MouseEvent) => {
    if (Math.hypot(e.clientX - this.downAt.x, e.clientY - this.downAt.y) > 4) return;
    const h = this.pick(e);
    if (h.zone && this.onPickZone?.(h.zone)) return;
    if (h.equipment && !h.floor) return;
    this.onPick?.(h.floor, h.building);
  };

  dispose() {
    this.disposed = true;
    this.resizeObserver.disconnect();
    const el = this.renderer.domElement;
    el.removeEventListener("pointermove", this.handleMove);
    el.removeEventListener("pointerleave", this.handleLeave);
    el.removeEventListener("click", this.handleClick);
    el.removeEventListener("pointerdown", this.handleDown);
    this.controls.dispose();
    this.clear();
    for (const l of Object.values(this.lines)) l.geometry.dispose();
    for (const m of this.lineMats) m.dispose();
    this.heads.geometry.dispose();
    this.heads.material.dispose();
    this.ground.geometry.dispose();
    this.ground.material.dispose();
    this.heights?.sharp.dispose();
    this.heights?.blur.dispose();
    this.renderer.dispose();
    el.remove();
  }
}
