import { assumptionsOf, impactOf, parseTime } from "@/data/model";
import type { DayRow, Outcome } from "@/data/types";
import type { CampusData } from "@/data/source";
import { dateFormat } from "@/lib/format";

/**
 * One source for every figure the screens share. Each fact has a stable key;
 * <Fact> renders it with data-fact="<key>", so a browser check can fail when a key shows two values.
 */
export interface F {
  key: string;
  value: number;
  text: string;
}

const nf = (d: number) => new Intl.NumberFormat("en-GB", { minimumFractionDigits: d, maximumFractionDigits: d });
const fmt = (n: number, d = 0) => (n < 0 ? `−${nf(d).format(-n)}` : nf(d).format(n));
const f = (key: string, value: number, d = 0): F => ({ key, value, text: fmt(value, d) });
const t = (key: string, text: string): F => ({ key, value: Number.NaN, text });

const DAY = 86_400_000;
const localDay = (d: Date) => new Date(d.getTime() + 3 * 3_600_000).toISOString().slice(0, 10);
const shortDate = (iso: string) => dateFormat({ day: "numeric", month: "short", timeZone: "UTC" }).format(new Date(`${iso}T00:00:00Z`));

/** Half the range as a share of the estimate, "±29 %". */
const plusMinus = (key: string, low: number, value: number, high: number) => f(key, value ? ((high - low) / 2 / value) * 100 : 0);

/** A share in percent: whole above 10, one decimal below (12 %, 1.0 %). */
const pct = (key: string, v: number) => f(key, v, Math.abs(v) >= 10 ? 0 : 1);

export interface BreakExtra {
  /** Full break days in the window, up to yesterday. */
  days: F;
  first: string;
  last: string;
  range: F;
  /** kWh of cooling above a normal closed day, summed over the break days. */
  extra: F;
  /** Mean kWh of cooling on a closed day (weekend or holiday) in the same window. */
  closedDay: F;
  closedHour: F;
  /** Lowest and highest break day, kWh of cooling (the agent's "217 to 763", in Barid's rounding). */
  breakLow: F;
  breakHigh: F;
  /** Plant electricity for the extra cooling, kWh. */
  elec: F;
  /** The extra as a share of the building's cooling on those break days, tariff-free. */
  share: F;
  /** Plant electricity for a normal closed day, kWh. */
  closedDayElec: F;
  elecPerDay: F;
  qar: F;
  /** Money per break day at this break's rate. */
  qarPerDay: F;
  /**
   * What fixing it is worth in a year, the one headline of every open finding: the money per break day
   * so far, times the break days in the last 12 months of the calendar. An estimate.
   */
  year: F;
  /** The same year in kWh of electricity: the headline unit. */
  yearElec: F;
  tco2: F;
  perDay: { day: string; kwh: number; type: string }[];
}

/**
 * Break-day extra on one meter: from the day after the last term day before `end`, to `end`.
 * "Extra" = each break day's use minus the mean of the closed days (weekends, holidays) in the same window.
 */
function breakExtra(daily: DayRow[], meter: string, end: string, prefix: string, a: ReturnType<typeof assumptionsOf>, breakYear = 0): BreakExtra {
  const rows = daily.filter((d) => d.meter === meter && d.day <= end).sort((p, q) => p.day.localeCompare(q.day));
  let lastTerm = -1;
  for (let i = rows.length - 1; i >= 0; i--)
    if (rows[i]?.day_type === "term") {
      lastTerm = i;
      break;
    }
  const win = rows.slice(lastTerm + 1);
  const closed = win.filter((d) => d.day_type === "closed" || d.day_type === "saturday");
  const closedMean = closed.reduce((s, d) => s + d.kwh, 0) / Math.max(1, closed.length);
  const breaks = win.filter((d) => d.day_type === "break");
  const extra = breaks.reduce((s, d) => s + d.kwh - closedMean, 0);
  const breakTotal = breaks.reduce((s, d) => s + d.kwh, 0);
  const im = impactOf(extra, a);
  const first = breaks[0]?.day ?? "";
  const last = breaks[breaks.length - 1]?.day ?? "";
  const range = first && last ? `${shortDate(first).split(" ")[0] ?? ""}–${shortDate(last)}` : "";
  return {
    days: f(`${prefix}.days`, breaks.length),
    first,
    last,
    range: t(`${prefix}.range`, range),
    extra: f(`${prefix}.extra`, Math.round(extra)),
    closedDay: f(`${prefix}.closedDay`, Math.round(closedMean)),
    closedHour: f(`${prefix}.closedHour`, Math.round(closedMean / 24)),
    breakLow: f(`${prefix}.breakLow`, breaks.length ? Math.round(Math.min(...breaks.map((d) => d.kwh))) : 0),
    breakHigh: f(`${prefix}.breakHigh`, breaks.length ? Math.round(Math.max(...breaks.map((d) => d.kwh))) : 0),
    elec: f(`${prefix}.elec`, Math.round(im.kwhElec)),
    share: f(`${prefix}.share`, breakTotal ? Math.round((extra / breakTotal) * 100) : 0),
    closedDayElec: f(`${prefix}.closedDayElec`, Math.round(impactOf(closedMean, a).kwhElec)),
    elecPerDay: f(`${prefix}.elecPerDay`, Math.round(im.kwhElec / Math.max(1, breaks.length))),
    qar: f(`${prefix}.qar`, Math.round(im.qar)),
    qarPerDay: f(`${prefix}.qarPerDay`, Math.round(im.qar / Math.max(1, breaks.length))),
    year: f(`${prefix}.year`, Math.round((im.qar / Math.max(1, breaks.length)) * breakYear)),
    yearElec: f(`${prefix}.yearElec`, Math.round((im.kwhElec / Math.max(1, breaks.length)) * breakYear)),
    tco2: f(`${prefix}.tco2`, im.tco2, 2),
    perDay: win.map((d) => ({ day: d.day, kwh: d.kwh, type: d.day_type })),
  };
}

/** The winter break one year before `end`: from the day after its last term day to the day before the next term starts. */
function lastWinter(daily: DayRow[], meter: string, end: string, prefix: string, a: ReturnType<typeof assumptionsOf>): BreakExtra {
  const yearAgo = localDay(new Date(new Date(`${end}T12:00:00+03:00`).getTime() - 365 * DAY));
  const rows = daily.filter((d) => d.meter === meter).sort((p, q) => p.day.localeCompare(q.day));
  const nextTerm = rows.find((d) => d.day > yearAgo && d.day_type === "term")?.day ?? end;
  return breakExtra(
    daily.filter((d) => d.day < nextTerm),
    meter,
    localDay(new Date(new Date(`${nextTerm}T12:00:00+03:00`).getTime() - DAY)),
    prefix,
    a,
  );
}

function outcomeFacts(o: Outcome & Record<string, unknown>, prefix: string, a: ReturnType<typeof assumptionsOf>) {
  const num = (k: string) => (typeof o[k] === "number" ? o[k] : Number.NaN);
  const base = num("baseline_kwh");
  const elecOf = (kwh: number) => impactOf(kwh, a).kwhElec;
  const elec = num("saved_kwh_elec");
  const months = Math.round((Date.parse(o.reporting_end) - Date.parse(o.reporting_start)) / (30.44 * DAY));
  return {
    pm: plusMinus(`${prefix}.pm`, o.ci_low, o.saved_kwh, o.ci_high),
    /** Whole months from the start to the end of the reporting period ("10 months later"). */
    months: f(`${prefix}.months`, months),
    saved: f(`${prefix}.saved`, Math.round(o.saved_kwh)),
    low: f(`${prefix}.low`, Math.round(o.ci_low)),
    high: f(`${prefix}.high`, Math.round(o.ci_high)),
    elec: f(`${prefix}.elec`, Math.round(elec)),
    elecLow: f(`${prefix}.elecLow`, Math.round(elecOf(o.ci_low))),
    elecHigh: f(`${prefix}.elecHigh`, Math.round(elecOf(o.ci_high))),
    qar: f(`${prefix}.qar`, Math.round(elec * a.tariff)),
    qarLow: f(`${prefix}.qarLow`, Math.round(elecOf(o.ci_low) * a.tariff)),
    qarHigh: f(`${prefix}.qarHigh`, Math.round(elecOf(o.ci_high) * a.tariff)),
    /** Settings, "Prices and units": the same saving at half and at double the rate (sensitivity, not a quote). */
    qarHalf: f(`${prefix}.qarHalf`, Math.round((elec * a.tariff) / 2)),
    qarDouble: f(`${prefix}.qarDouble`, Math.round(elec * a.tariff * 2)),
    share: pct(`${prefix}.share`, (o.saved_kwh / base) * 100),
    shareLow: f(`${prefix}.shareLow`, (o.ci_low / base) * 100, 1),
    shareHigh: f(`${prefix}.shareHigh`, (o.ci_high / base) * 100, 1),
    tco2: f(`${prefix}.tco2`, num("saved_tco2"), 1),
    pct: f(`${prefix}.pct`, num("saved_pct"), 1),
    cv: f(`${prefix}.cv`, num("cv_rmse"), 1),
    fsu68: f(`${prefix}.fsu68`, num("fsu_68") * 100, 1),
    r2: f(`${prefix}.r2`, num("r2"), 2),
    start: t(`${prefix}.start`, o.reporting_start),
    end: t(`${prefix}.end`, o.reporting_end),
  };
}

/** `tariff`: the viewer's rate from Settings (QAR per kWh of plant electricity), or null for the store's. */
export function factsOf(data: CampusData, tariff: number | null = null) {
  const asOf = new Date(data.meta.as_of);
  const stored = assumptionsOf(data);
  const a = tariff ? { ...stored, tariff } : stored;
  const yesterday = localDay(new Date(asOf.getTime() - DAY));
  const yearStart = localDay(new Date(asOf.getTime() - 365 * DAY));
  const i1o = data.interventions.find((i) => i.id === "I1")?.outcome;
  // The break days in the last 12 months, from the calendar in the data (any meter carries the day type).
  const breakYear = f(
    "calendar.breakYear",
    data.daily.filter((d) => d.meter === "LH-M-CHW" && d.day > yearStart && d.day <= yesterday && d.day_type === "break").length,
  );
  const byBuilding = new Map(
    data.campus.buildings.map(
      (b) => [b.id, breakExtra(data.daily, `${b.code}-M-CHW`, yesterday, `${b.code.toLowerCase()}.break`, a, breakYear.value)] as const,
    ),
  );
  const lh = byBuilding.get("QA-DOH-LH") ?? breakExtra(data.daily, "LH-M-CHW", yesterday, "lh.break", a, breakYear.value);
  const eng = byBuilding.get("QA-DOH-ENG") ?? breakExtra(data.daily, "ENG-M-CHW", yesterday, "eng.break", a, breakYear.value);
  const lhLast = lastWinter(data.daily, "LH-M-CHW", yesterday, "lh.lastWinter", a);
  const yRow = lh.perDay.find((d) => d.day === yesterday);

  const i1 = i1o;
  const i2 = data.interventions.find((i) => i.id === "I2")?.outcome;
  const i2r = data.mv.I2.report;

  const standby = data.judgments.find((j) => j.id === "J-e8ced5148a09");
  const est = standby?.estimated_kwh ?? 0;
  const estIm = impactOf(est, a);
  const yearAgo = localDay(new Date(asOf.getTime() - 366 * DAY));
  const lhYear = data.daily.filter((d) => d.meter === "LH-M-CHW" && d.day > yearAgo && d.day <= yesterday).reduce((s, d) => s + d.kwh, 0);

  // A fixed fault's estimate covers the window it ran ("the fault window 2024-09-06 to 2024-11-30 (26 closed days)").
  const windows = new Map(
    data.judgments.flatMap((j) => {
      const m = /fault window (\d{4}-\d{2}-\d{2}) to (\d{4}-\d{2}-\d{2}) \((\d+) ([a-z ]+?) days?\)/.exec(j.saving_note ?? "");
      if (!m || !j.estimated_kwh) return [];
      const im = impactOf(j.estimated_kwh, a);
      const code = /\b(LH|LIB|ENG|ADM)-/.exec(j.claim)?.[1] ?? "";
      const over = data.daily.filter((d) => d.meter === `${code}-M-CHW` && d.day >= (m[1] ?? "") && d.day <= (m[2] ?? "")).reduce((s, d) => s + d.kwh, 0);
      return [
        [
          j.id,
          {
            kwh: f(`window.${j.id}.kwh`, Math.round(j.estimated_kwh)),
            elec: f(`window.${j.id}.elec`, Math.round(im.kwhElec)),
            qar: f(`window.${j.id}.qar`, Math.round(im.qar)),
            share: over ? pct(`window.${j.id}.share`, (j.estimated_kwh / over) * 100) : null,
            code,
            days: f(`window.${j.id}.days`, Number(m[3])),
            dayWord: m[4] ?? "",
            from: m[1] ?? "",
            to: m[2] ?? "",
          },
        ] as const,
      ];
    }),
  );

  const open = data.faults.filter((x) => parseTime(x.first_seen) <= asOf && (!x.resolved_at || parseTime(x.resolved_at) > asOf));
  const cited = new Set(
    data.judgments
      .filter((j) => ["J-3b8f8a29288e", "J-e8ced5148a09", "J-32793b7bbe65"].includes(j.id))
      .flatMap((j) => j.about.filter((x) => x.kind === "Fault").map((x) => x.id)),
  );
  const coldZones = new Set(open.filter((x) => x.rule_id === "zone_too_cold").map((x) => x.equipment));

  return {
    asOf,
    assumptions: a,
    breakYear,
    lh: {
      ...lh,
      yesterday: f("lh.yesterday", Math.round(yRow?.kwh ?? 0)),
      yesterdayExtra: f("lh.yesterdayExtra", Math.round((yRow?.kwh ?? 0) - lh.closedDay.value)),
      yesterdayElec: f("lh.yesterdayElec", Math.round(impactOf(yRow?.kwh ?? 0, a).kwhElec)),
      yesterdayExtraElec: f("lh.yesterdayExtraElec", Math.round(impactOf((yRow?.kwh ?? 0) - lh.closedDay.value, a).kwhElec)),
    },
    eng,
    byBuilding,
    lhLast: lhLast,
    windows,
    standby: {
      kwh: f("standby.kwh", est),
      low: f("standby.low", standby?.estimated_kwh_low ?? est),
      high: f("standby.high", standby?.estimated_kwh_high ?? est),
      elec: f("standby.elec", Math.round(estIm.kwhElec)),
      elecLow: f("standby.elecLow", Math.round(impactOf(standby?.estimated_kwh_low ?? est, a).kwhElec)),
      elecHigh: f("standby.elecHigh", Math.round(impactOf(standby?.estimated_kwh_high ?? est, a).kwhElec)),
      /** The estimate as a share of the Lecture Hall's cooling over the last 12 months. */
      share: pct("standby.share", lhYear ? (est / lhYear) * 100 : 0),
      qar: f("standby.qar", Math.round(estIm.qar)),
      tco2: f("standby.tco2", estIm.tco2, 1),
      /** The range in money, same assumptions. */
      qarLow: f("standby.qarLow", Math.round(impactOf(standby?.estimated_kwh_low ?? est, a).qar)),
      qarHigh: f("standby.qarHigh", Math.round(impactOf(standby?.estimated_kwh_high ?? est, a).qar)),
      pm: plusMinus("standby.pm", standby?.estimated_kwh_low ?? est, est, standby?.estimated_kwh_high ?? est),
    },
    i1: i1 ? outcomeFacts(i1 as Outcome & Record<string, unknown>, "i1", a) : null,
    i2: i2
      ? {
          ...outcomeFacts(i2 as Outcome & Record<string, unknown>, "i2", a),
          truth: f("i2.truth", Math.round(i2r.true_saved_kwh)),
          truthInside: i2r.true_in_interval,
        }
      : null,
    alarms: {
      open: f("alarms.open", open.length),
      zones: f("alarms.zones", new Set(open.map((x) => x.equipment)).size),
      cited: f("alarms.cited", open.filter((x) => cited.has(x.id)).length),
    },
    coldEmpty: f("cold.zones", coldZones.size),
    coldZones,
    zones: f("campus.zones", data.campus.zones.length),
    ahus: f("campus.ahus", data.campus.ahus.length),
  };
}

export type Facts = ReturnType<typeof factsOf>;
