/** Fitting WGS84 points into an SVG site plan: equirectangular, fine at campus scale. */

const METRES_PER_DEGREE = 111_320;

export interface Fit {
  /** SVG coordinates of a lon/lat. */
  project: (lon: number, lat: number) => [number, number];
  /** Metres per SVG unit. */
  metresPerUnit: number;
}

export function fitPoints(
  points: readonly { lon: number; lat: number }[],
  width: number,
  height: number,
  padding: number,
): Fit {
  const lat0 = points.length ? points.reduce((s, p) => s + p.lat, 0) / points.length : 0;
  const k = Math.cos((lat0 * Math.PI) / 180);
  const xs = points.map((p) => p.lon * k);
  const ys = points.map((p) => -p.lat);
  const [minX, maxX] = [Math.min(...xs), Math.max(...xs)];
  const [minY, maxY] = [Math.min(...ys), Math.max(...ys)];
  const spanX = Math.max(maxX - minX, 1e-6);
  const spanY = Math.max(maxY - minY, 1e-6);
  const scale = points.length > 1 ? Math.min((width - 2 * padding) / spanX, (height - 2 * padding) / spanY) : 1;
  const offsetX = (width - spanX * scale) / 2;
  const offsetY = (height - spanY * scale) / 2;
  return {
    project: (lon, lat) =>
      points.length > 1 ? [offsetX + (lon * k - minX) * scale, offsetY + (-lat - minY) * scale] : [width / 2, height / 2],
    metresPerUnit: points.length > 1 ? METRES_PER_DEGREE / scale : 1,
  };
}

/** A round scale-bar length (10, 20, 50, 100 … m) close to `targetUnits` long. */
export function scaleBar(metresPerUnit: number, targetUnits = 110): { metres: number; units: number } {
  const target = metresPerUnit * targetUnits;
  const magnitude = 10 ** Math.floor(Math.log10(target));
  const metres = [1, 2, 5, 10].map((m) => m * magnitude).reduce((best, m) => (Math.abs(m - target) < Math.abs(best - target) ? m : best));
  return { metres, units: metres / metresPerUnit };
}

/** Equal-width bins between the smallest and largest value; returns each bin's lower edge. */
export function equalBins(values: readonly number[], count: number): number[] {
  if (!values.length) return [];
  const min = Math.min(...values);
  const max = Math.max(...values);
  const step = (max - min) / count || 1;
  return Array.from({ length: count }, (_, i) => min + i * step);
}

export function binIndex(value: number, edges: readonly number[]): number {
  let index = 0;
  edges.forEach((edge, i) => {
    if (value >= edge) index = i;
  });
  return index;
}
