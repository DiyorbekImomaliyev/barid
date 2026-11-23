import { describe, expect, it } from "vitest";

import { binIndex, equalBins, fitPoints, scaleBar } from "./geo";

describe("fitPoints", () => {
  const points = [
    { lon: 51.438, lat: 25.315 },
    { lon: 51.441, lat: 25.317 },
  ];

  it("keeps every point inside the padded frame, north up", () => {
    const fit = fitPoints(points, 800, 400, 40);
    for (const p of points) {
      const [x, y] = fit.project(p.lon, p.lat);
      expect(x).toBeGreaterThanOrEqual(40);
      expect(x).toBeLessThanOrEqual(760);
      expect(y).toBeGreaterThanOrEqual(40);
      expect(y).toBeLessThanOrEqual(360);
    }
    const [, ySouth] = fit.project(51.438, 25.315);
    const [, yNorth] = fit.project(51.441, 25.317);
    expect(yNorth).toBeLessThan(ySouth);
  });

  it("reports a plausible ground scale", () => {
    const fit = fitPoints(points, 800, 400, 40);
    const [x1] = fit.project(51.438, 25.315);
    const [x2] = fit.project(51.441, 25.315);
    // 0.003° of longitude at 25.3° N is about 302 m.
    expect((x2 - x1) * fit.metresPerUnit).toBeCloseTo(302, -1);
  });

  it("centres a single point", () => {
    expect(fitPoints([{ lon: 1, lat: 2 }], 100, 50, 10).project(1, 2)).toEqual([50, 25]);
  });
});

describe("scaleBar and bins", () => {
  it("picks a round length", () => {
    expect(scaleBar(1.2, 100).metres).toBe(100);
    expect(scaleBar(0.4, 110).metres).toBe(50);
  });

  it("bins values by lower edge", () => {
    const edges = equalBins([0, 10, 50], 5);
    expect(edges).toEqual([0, 10, 20, 30, 40]);
    expect(binIndex(0, edges)).toBe(0);
    expect(binIndex(15, edges)).toBe(1);
    expect(binIndex(50, edges)).toBe(4);
  });
});
