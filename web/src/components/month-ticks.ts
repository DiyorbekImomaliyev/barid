/** A month that starts this close to the right edge gets no tick: its name would sit under the lines' own labels. */
const EDGE_MS = 10 * 86_400_000;

/** The first of each month inside [x0, x1] with room after it, for the time axis. */
export function monthsIn(x0: Date, x1: Date): Date[] {
  const out: Date[] = [];
  for (
    let d = new Date(Date.UTC(x0.getUTCFullYear(), x0.getUTCMonth() + 1, 1));
    x1.getTime() - d.getTime() >= EDGE_MS;
    d = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1))
  )
    out.push(d);
  return out;
}
