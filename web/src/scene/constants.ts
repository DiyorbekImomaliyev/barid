/**
 * Every 3D build value in one place. Colours are not here: the scene reads
 * them from the CSS tokens at runtime, so both themes stay exact. Lengths are metres unless
 * the name says px; angles are degrees.
 */
export const SCENE = {
  /** Storey height. The store has no storey heights; 4.0 m suits teaching buildings. */
  storey: 4.0,
  /** Solid slab band at the foot of each storey; the rest is the glazing band. */
  slab: 0.8,
  /** Glazing band set back from the slab edge, and mullion fins along it. */
  glazingInset: 0.35,
  finStep: 3,
  finCornerClear: 1.2,
  parapet: 0.8,
  parapetWidth: 0.35,
  /** Sill band in the status fill at the foot of the glazing (closed floors only). */
  sillBand: 0.5,
  /** Floors above an opened floor rise by this many metres. */
  liftOff: 14,
  /** Explode: empty space between floors as a multiple of storey height (only for <= 8 floors). */
  explodeGap: 2.2,
  explodeMaxFloors: 8,
  /** Site positions come from building coordinates, spacing compressed for readability. */
  siteSpacing: 0.42,
  siteMargin: 22,
  /** Dollhouse floor. */
  corridor: 2.6,
  corridorMinDepth: 13,
  wallHeight: 1.2,
  wallThickness: 0.2,
  door: 1.4,
  tileHeight: 0.06,
  tileLift: 0.02,
  /** Lift of the 1 px top-edge rim above a slab or parapet top, so it never z-fights. */
  edgeLift: 0.01,
  roomInset: 0.25,
  /** Equipment boxes. */
  ahuBox: { w: 7, d: 4, h: 2.4, gap: 3 },
  etsBox: { w: 3.2, d: 2.2, h: 2.4 },
  /** Network lines: height above the ground, offset of the riser from the facade. */
  pipeLift: 0.25,
  riserOffset: 0.7,
  ductLift: 0.12,
  /** District cooling plant yard (its position is not in the store). */
  plant: {
    yard: { w: 62, d: 30 },
    hall: { w: 30, d: 16, h: 7 },
    towers: 3,
    tower: { r: 3.4, h: 5.5, gap: 1.6 },
    tank: { r: 5.2, h: 11 },
    gapToTrunk: 10,
  },
  /** Site context. */
  road: 10,
  roadGap: 6,
  path: 3.5,
  quadInset: 6,
  carPark: { w: 52, d: 30, stall: 2.6, stallDepth: 5.2, aisle: 7 },
  palms: { count: 30, trunk: 7, trunkR: 0.28, crown: 3.4, droop: 1.1, minClear: 5, scaleMin: 0.85, scaleMax: 1.15 },
  /** Camera. Azimuth is measured from the main (south) facade toward the east. */
  azimuth: 35,
  /** The site view turns to the campus's widest side. */
  azimuthSite: -20,
  /** `plan` is the 2D view: just short of 90°, where the fit's right vector is still defined; north up. */
  elevation: { site: 32, building: 24, floor: 45, path: 26, plan: 89.5 },
  elevationMin: 10,
  elevationMax: 75,
  zoomMin: 0.5,
  zoomMax: 4,
  damping: 0.08,
  /** Perspective FOV at Site and Building; FOV at which the dolly zoom swaps to orthographic. */
  fov: 32,
  fovFlat: 2,
  orthoBase: 100,
  orthoDistance: 1500,
  /** Fit margin around the focus box, inside the safe rect. */
  fitMargin: { site: 1.0, building: 1.0, floor: 1.0, path: 1.12, hop: 1.2 },
  hopMinBox: 72,
  /**
   * The site's direction is searched near its own (azimuth offsets, elevation from `elevation.site` up to
   * `maxEl`, or `maxElBare` in a card) for the best fill of the safe rect; each degree away costs a little, so the
   * view only turns or tilts when the campus gains clearly.
   */
  siteFit: { azimuths: [0, -10, 10, -20], azimuthsTall: [] as number[], elStep: 4, maxEl: 44, maxElBare: 48, elCost: 0.006, azCost: 0.004, tall: 0.75, cardLift: 0.15 },
  /** A name pill's estimated width per character of 12 px label type, and its closest approach to the canvas edge. */
  labelCharPx: 6.6,
  labelEdgeGap: 4,
  /** Floor view: x-rayed neighbours fade to nothing over this many px beyond the safe rect. */
  safeFadePx: 48,
  /** Safe areas for the canvas toolbars, px. */
  safe: { top: 16, right: 72, bottom: 72, left: 16 },
  /** Safe rect without the twin's controls (the Today card): clear of the edge fade, and of a caption along the bottom. */
  safeBare: { top: 24, right: 24, bottom: 40, left: 24 },
  /** Ground grid (metres) and its fade, as a share of the view radius. */
  gridMinor: 8,
  gridMajor: 40,
  gridFadeStart: 0.55,
  gridFadeEnd: 0.95,
  /** Baked tones: the virtual light direction (x, z) and the lift for hover. */
  light: [-0.32, 0.95] as const,
  sideBlend: [0.3, 0.9] as const,
  hoverBoost: 0.12,
  aoDarken: 0.72,
  toneSideB: -0.16,
  xrayOpacity: 0.1,
  xrayEdgeOpacity: 0.35,
  occludedLineOpacity: 0.3,
  chainRestOpacity: 0.35,
  /** Screen pixels. */
  outlineWidth: 2,
  /** Dark casing on each side of accent and status lines (px; drawn only where `scene-casing-opacity` > 0). */
  casingPx: 1,
  pipeWidth: 1.5,
  chainWidth: 2.5,
  /** Width of a hovered or active hop's outline. */
  hopWidth: 3,
  /** Width of the quiet (not active at the cursor hour) focus zone edge. */
  quietWidth: 1,
  activeWidth: 3,
  pulseHead: 8,
  labelGap: 16,
  labelMinSpacing: 18,
  /** Zone chips closer than this (px) collide; the lower-ranked one becomes a dot. */
  chipGap: 2,
  /** Room kept left of a selected building for the floor-label column. */
  labelColumn: 72,
  /** Fins fade out when 3 m of facade is drawn smaller than this many pixels. */
  finFadePx: [5, 10],
  labelBlockPad: 8,
  /** Horizontal step between hop markers that share a target. */
  /** A hop marker sits this many pixels above its anchor, on a 1 px leader. */
  markerLift: 28,
  /** Gap between the canvas edge (or an inset) and the twin's own controls. */
  chromeGap: 16,
  /** How far the legend rises when it stacks above the camera toolbar. */
  legendLift: 44,
  pinOffset: 12,
  tooltipOffset: 14,
  /**
   * Contact shadow on the ground: a blurred footprint texture in two layers (blur in metres, alpha of the layer),
   * a wide faint skirt and a tight dense core. The material's opacity is `scene-contact-opacity` (below).
   */
  contact: {
    pad: 9,
    pxPerM: 4,
    maxPx: 768,
    layers: [
      { blur: 4, alpha: 0.7 },
      { blur: 0.9, alpha: 1 },
    ],
  },
  /**
   * Ambient occlusion on the volumes, from a top-down height field of the site (geometry.heightField): a wall
   * darkens toward the surface it stands on (ground, a lower roof, a roof the plant stands on), over `wall`
   * metres; a roof darkens where something rises next to it (roof plant, a taller wing, a parapet), over `roof`
   * metres of rise. `reach` is how far in front of a wall the surface it stands on is read. Static: built once.
   */
  heightField: { pxPerM: 3, maxPx: 1536, blur: 1.6, max: 32, pad: 12 },
  ao: { wall: 3.2, roof: 1.1, reach: 1.0, tap: 0.45, match: 0.3 },
  /**
   * Building and Floor views: the flat site context (pad, roads, car park, paving) fades out from `gap` metres
   * beyond the focus building's footprint over `width` metres, so a road the frame cuts reads as context, not as
   * a wedge in the corner. Site and path views show all of it.
   */
  contextFade: { gap: 16, width: 56 },
  /** Finding bands keep at least this many screen pixels at any zoom, up to `sillMax` metres. */
  sillMinPx: 3.2,
  sillMax: 1.4,
  /**
   * Theme values that tokens.css does not hold yet (the scene reads the token when it exists, else these):
   * `scene-ao-min` (linear factor at the foot of a wall), `scene-contact-opacity`, `scene-roof-gradient`
   * (how much darker a roof gets on its far side from the light, linear factor).
   */
  local: {
    dark: { "scene-ao-min": 0.3, "scene-contact-opacity": 0.9, "scene-roof-gradient": 0.25 },
    light: { "scene-ao-min": 0.88, "scene-contact-opacity": 0.17, "scene-roof-gradient": 0.07 },
  },
  /**
   * Colour tokens whose light value changes (the scene uses these over tokens.css until the designer moves
   * them). Light edges darken one step so a building's foot keeps 3:1 on its contact shadow (2.60:1 before).
   */
  localColor: {
    dark: {},
    light: { "scene-edge": "#6e7885", "scene-edge-top": "#6e7885" },
  } as { dark: Record<string, string>; light: Record<string, string> },
  /** Pixel ratio cap (1.5 on coarse pointers). */
  maxPixelRatio: 2,
  coarsePixelRatio: 1.5,
  /** The hotel tower on Tonight (sample data). */
  tower: {
    width: 60,
    depth: 18,
    storey: 3.4,
    slab: 0.6,
    podium: [5, 5, 5],
    podiumGrow: { x: 10, z: 14 },
    lift: 14,
    room: { w: 5.4, h: 0.5, d: 6.6, step: 6, row: 4.9 },
    ahu: { w: 9, h: 2.4, d: 5, xs: [-14, 0, 14] },
    roof: 0.8,
    fov: 32,
    azimuth: 35,
    elevation: { closed: 24, open: 35 },
    margin: { closed: 1.04, open: 1.06 },
    /** Canvas padding (px): the left side leaves room for the floor label column. */
    safe: { top: 40, right: 28, bottom: 40, left: 76 },
    labelEvery: 5,
    labelGap: 8,
    /** Floor labels closer than this (px) spread around their floors' centre. */
    labelSpacing: 16,
  },
} as const;
