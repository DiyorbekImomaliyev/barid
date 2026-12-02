const HOUR = 3_600_000;

export interface Segment {
  from: number;
  to: number;
  label: string;
  on: boolean;
}

export interface ValueLane {
  kind: "value";
  id: string;
  title: string;
  values: (number | null)[];
  reference?: {
    value: number;
    label: string;
    /** Fact key and text for the reference value; the text matches the fact's text elsewhere. */
    factKey?: string;
    text?: string;
    /** Unit after the value in the label. */
    unit?: string;
    /** The line's meaning in words only, no number ("campus closed"). */
    bare?: boolean;
  };
  /** A word under the title in the gutter ("per hour"), so the value reads with its rate. */
  gutterUnit?: string;
  /** Fact key for the gutter value at the cursor. */
  factKey?: string;
  format: (v: number) => string;
  /** What the reading covers when it is wider than the place in the header ("Whole building" for a room group). */
  scope?: string;
  /** Unit after a value in the gutter ("8\u00a0kWh"). */
  suffix: string;
  domain?: [number, number];
  /** Values above the domain are clipped; the note says so. */
  clipNote?: string;
  /** Fill the area between the line and the reference inside waste bands. */
  extraArea?: boolean;
  /**
   * A second line on the same row, named in the gutter with its value: another place's in `series-3` (Charts), or with
   * `dashed` the row's own target, drawn like a reference line.
   */
  compare?: { values: (number | null)[]; label: string; dashed?: boolean };
  /** What the row shows, as a sentence ("Cooled to 21.5 °C with no class"), written on the row itself. */
  point?: string;
}

export interface StateLane {
  kind: "state";
  id: string;
  title: string;
  segments: Segment[];
  onWord: string;
  offWord: string;
  /** The word written on an "on" block itself ("on", "class"), so the row does not read as a Gantt chart. */
  blockWord: string;
}

export type Lane = ValueLane | StateLane;

export interface LaneSet {
  /** Where the lanes look, for the drawer header. */
  place: string;
  /** The chart's takeaway, 8 words or fewer. */
  takeaway: string;
  summary: string;
  t0: number;
  t1: number;
  times: number[];
  calendar: Segment[];
  waste: { from: number; to: number }[];
  /** The word beside a marked hour: "wasted" unless the finding is not about wasted energy (a room too humid). */
  flagWord?: string;
  /** Hours a class is booked, shaded behind the value lanes. */
  shade?: { from: number; to: number }[];
  /** One label for the extra area, from the same fact as the cards. */
  extraLabel: string | null;
  lanes: Lane[];
  /** The ids of the two lanes the takeaway names; the lanes open with these. */
  story: string[];
  headline: string;
  cursor: number;
  /** The width of one reading: an hour (default) or a day (Charts' year view). */
  step?: number;
  /** Axis labels when they are not one per day (Charts' year view: one per month). */
  ticks?: { t: number; label: string }[];
  /** The axis gutter's word when it is not the month ("2025"). */
  axisLabel?: string;
}

export function runs<T>(times: number[], value: (t: number, i: number) => T, label: (v: T) => string, on: (v: T) => boolean): Segment[] {
  const out: Segment[] = [];
  let start = 0;
  for (let i = 1; i <= times.length; i++) {
    const a = times[start];
    if (a === undefined) break;
    const va = value(a, start);
    const t = times[i];
    if (t !== undefined && label(value(t, i)) === label(va)) continue;
    out.push({ from: a, to: t ?? a + (i - start) * HOUR, label: label(va), on: on(va) });
    start = i;
  }
  return out;
}

export function indexAt(set: LaneSet, t: number): number {
  return Math.max(0, Math.min(set.times.length - 1, Math.round((t - set.t0) / (set.step ?? HOUR))));
}
