/** Reads design tokens at runtime for code that cannot use CSS (three.js, Observable Plot). */
export function token(name: string, el: Element = document.documentElement): string {
  return getComputedStyle(el).getPropertyValue(`--${name}`).trim();
}

export function tokenNumber(name: string, el?: Element): number {
  return Number.parseFloat(token(name, el));
}

/** Milliseconds from a duration token such as `--dur-7: 600ms`, or the reduced-motion value. */
export function duration(name: string): number {
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  // The build may write 6000ms as 6s, so the unit is read, not assumed.
  const value = token(reduce ? "dur-reduced" : name);
  return Number.parseFloat(value) * (/\d\s*s$/.test(value) ? 1000 : 1);
}

/** Cubic-bezier control points from an easing token. */
export function easing(name: string): [number, number, number, number] {
  const m = /cubic-bezier\(([^)]+)\)/.exec(token(name));
  const pts = (m?.[1] ?? "0.2,0,0,1").split(",").map((v) => Number.parseFloat(v));
  return [pts[0] ?? 0.2, pts[1] ?? 0, pts[2] ?? 0, pts[3] ?? 1];
}

/** Evaluates a CSS cubic-bezier easing at progress t (0..1). */
export function bezier([x1, y1, x2, y2]: [number, number, number, number], t: number): number {
  const cx = 3 * x1,
    bx = 3 * (x2 - x1) - cx,
    ax = 1 - cx - bx;
  const cy = 3 * y1,
    by = 3 * (y2 - y1) - cy,
    ay = 1 - cy - by;
  let u = t;
  for (let i = 0; i < 6; i++) {
    const x = ((ax * u + bx) * u + cx) * u - t;
    const dx = (3 * ax * u + 2 * bx) * u + cx;
    if (Math.abs(dx) < 1e-6) break;
    u -= x / dx;
  }
  u = Math.min(1, Math.max(0, u));
  return ((ay * u + by) * u + cy) * u;
}
