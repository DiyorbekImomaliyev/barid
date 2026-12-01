import { bookedFn, dayTypes, localDay, recipeOf, runs, standbyOf, zoneWasteMask, type Lane, type LaneSet } from "@/components/lanes/build";
import type { Facts } from "@/data/facts";
import { impactOf, type Finding } from "@/data/model";
import type { Names } from "@/data/names";
import { spText } from "@/data/readings";
import type { CampusData } from "@/data/source";
import { dateFormat } from "@/lib/format";

const HOUR = 3_600_000;
const DAY = 24 * HOUR;

/**
 * Charts is the full-screen state of Explore's lanes. Same engine (EvidenceLanes), same app time,
 * same selection (building, room group, finding). This file only chooses which rows to draw over which window.
 */
export type Range = "break" | "month" | "year" | "two";
export type Measure = "cooling" | "units" | "classes" | "temp" | "outdoor";

export const RANGES: { value: Range; label: string }[] = [
  { value: "break", label: "16–31 Dec" },
  { value: "month", label: "7–31 Dec" },
  { value: "year", label: "2025 by day" },
  { value: "two", label: "2024–25 by day" },
];
export const daily = (r: Range) => r === "year" || r === "two";
export const MEASURE_WORD: Record<Measure, string> = { cooling: "Cooling", units: "Air units", classes: "Classes", temp: "Room temp", outdoor: "Outdoor air" };
const ORDER: Measure[] = ["cooling", "units", "classes", "temp", "outdoor"];
const OAT = "WS-ERA5-DOHA.OAT";

const codeOf = (data: CampusData, building: string) => data.campus.buildings.find((b) => b.id === building)?.code ?? "";

/** Hourly readings exist for this building (the exported week covers two buildings). */
export const hasHourly = (data: CampusData, building: string) => Boolean(data.series.streams[`${codeOf(data, building)}-M-CHW`]);

/** Room groups that have hourly temperatures, for the room-group picker. */
export const zonesWithReadings = (data: CampusData, building: string) =>
  data.campus.zones.filter((z) => data.campus.floors.find((f) => f.id === z.floor)?.building === building && data.series.streams[`${z.id}.ZN_T`]);

/** What can be drawn for a place and window. A day-wide view has the meter only. */
export function measuresFor(data: CampusData, building: string, zone: string | null, range: Range): Measure[] {
  if (daily(range)) return ["cooling"];
  if (!hasHourly(data, building)) return [];
  return ORDER.filter((m) => (m === "temp" ? zone !== null : true));
}

function unitsOf(data: CampusData, building: string, zone: string | null): string[] {
  const zs = zone
    ? data.campus.zones.filter((z) => z.id === zone)
    : data.campus.zones.filter((z) => data.campus.floors.find((f) => f.id === z.floor)?.building === building);
  return [...new Set(zs.map((z) => z.ahu ?? z.terminal).filter((u): u is string => Boolean(u && data.series.streams[`${u}.FAN_STATUS`])))].sort();
}

export interface ChartOpts {
  building: string;
  zone: string | null;
  range: Range;
  measures: Measure[];
  /** Reference lines: the room-temperature target and the campus-closed cooling level. */
  reference: boolean;
  /** The open finding in the selection; its rule draws the waste bands when it covers the room group. */
  finding: Finding | null;
  /** A second place to draw on the same value rows: a building against a building, a room group against a room group. */
  vs: string | null;
}

/** Like with like: other room groups for a room group (hourly); other buildings for a building (with hourly readings, unless by day). */
export function compareChoices(data: CampusData, names: Names, building: string, zone: string | null, range: Range): { value: string; label: string }[] {
  if (zone && !daily(range)) {
    return data.campus.buildings
      .flatMap((b) => zonesWithReadings(data, b.id).map((z) => ({ value: z.id, label: `${b.name} · ${names.zone(z.id)}` })))
      .filter((c) => c.value !== zone);
  }
  return data.campus.buildings.filter((b) => b.id !== building && (daily(range) || hasHourly(data, b.id))).map((b) => ({ value: b.id, label: b.name }));
}

export function chartLanes(data: CampusData, facts: Facts, names: Names, o: ChartOpts): LaneSet {
  const code = codeOf(data, o.building);
  const meter = `${code}-M-CHW`;
  const dayType = dayTypes(data, meter);
  const asOf = facts.asOf.getTime();
  const bName = names.building(o.building);
  const zName = o.zone ? names.zone(o.zone) : null;
  const toElec = impactOf(1, facts.assumptions).kwhElec;
  const place = [bName, zName].filter(Boolean).join(" · ");
  const want = (m: Measure) => o.measures.includes(m);

  if (daily(o.range)) {
    // The daily export has the building's meter only, so the place is the building.
    // One reading a day, from the daily export, to the last full day before the app time.
    const first = o.range === "two" ? "2024-01-01" : "2025-01-01";
    const t0 = new Date(`${first}T00:00:00+03:00`).getTime();
    const lastFull = localDay(asOf - DAY);
    const rows = data.daily.filter((d) => d.meter === meter && d.day >= first && d.day <= lastFull);
    const vsBuilding = o.vs && data.campus.buildings.some((b) => b.id === o.vs) && o.vs !== o.building ? o.vs : null;
    const vsByDay = vsBuilding ? new Map(data.daily.filter((d) => d.meter === `${codeOf(data, vsBuilding)}-M-CHW`).map((d) => [d.day, d.kwh])) : null;
    const times = rows.map((r) => new Date(`${r.day}T00:00:00+03:00`).getTime());
    const t1 = (times.at(-1) ?? t0) + DAY;
    const raw = rows.map((r) => (r.day_type === "break" ? "Break" : r.day_type === "term" ? "Term" : r.day_type === "ramadan" ? "Ramadan" : "closed"));
    // Weekends and single holidays take the period around them; a closure longer than three days is its own band.
    const words = raw.map((w, i) => {
      if (w !== "closed") return w;
      let a = i;
      while (a > 0 && raw[a - 1] === "closed") a--;
      let b = i;
      while (b < raw.length - 1 && raw[b + 1] === "closed") b++;
      if (b - a + 1 > 3) return "Closed";
      return raw.slice(0, a).findLast((x) => x !== "closed") ?? raw.slice(b + 1).find((x) => x !== "closed") ?? "Closed";
    });
    const calendar = runs(
      times,
      (_, i) => words[i] ?? "",
      (v) => v,
      (v) => v === "Break",
    );
    // One tick a month for a year; one a quarter for two, with the year on January.
    const years = o.range === "two" ? [2024, 2025] : [2025];
    const months = years.flatMap((y) =>
      Array.from({ length: 12 }, (_, m) => m)
        .filter((m) => o.range !== "two" || m % 3 === 0)
        .map((m) => ({ y, m, t: new Date(`${String(y)}-${String(m + 1).padStart(2, "0")}-01T00:00:00+03:00`).getTime() })),
    );
    const fmt = dateFormat({ month: "short", timeZone: "Asia/Qatar" });
    const total = rows.reduce((s, r) => s + r.kwh, 0);
    return {
      place: bName,
      takeaway: "Cooling by day",
      summary: `${bName}: cooling each day from ${first} to ${lastFull}`,
      headline: `${bName}: chilled-water cooling each day from ${first} to the last full day, ${String(rows.length)} days, ${String(Math.round(total))} kWh in all.${vsBuilding ? ` Compared with ${names.building(vsBuilding)}.` : ""} Simulated.`,
      t0,
      t1,
      times,
      calendar,
      waste: [],
      extraLabel: null,
      story: [],
      cursor: t1 - DAY,
      step: DAY,
      ticks: months.map(({ y, m, t }) => ({ t, label: o.range === "two" && m === 0 ? String(y) : fmt.format(new Date(t + 12 * HOUR)) })),
      axisLabel: o.range === "two" ? "By day" : "2025",
      lanes: [
        {
          kind: "value",
          id: "chw",
          title: "Electricity",
          gutterUnit: "for cooling, a day",
          values: rows.map((r) => r.kwh * toElec),
          format: (v) => v.toFixed(0),
          suffix: "kWh",
          ...(vsBuilding && vsByDay
            ? {
                compare: {
                  values: rows.map((r) => {
                    const v = vsByDay.get(r.day);
                    return v === undefined ? null : v * toElec;
                  }),
                  label: names.building(vsBuilding),
                },
              }
            : {}),
        },
      ],
    };
  }

  // Hourly: the exported weeks, to the app's latest reading.
  const s = data.series;
  const start = new Date(s.start).getTime();
  const t0 = o.range === "break" ? new Date("2025-12-16T00:00:00+03:00").getTime() : start;
  const t1 = asOf;
  const i0 = Math.round((t0 - start) / HOUR);
  const i1 = Math.round((t1 - start) / HOUR);
  const times: number[] = [];
  for (let i = i0; i < i1; i++) times.push(start + i * HOUR);
  const slice = (id: string) => (s.streams[id] ?? []).slice(i0, i1);
  const holidays = new Set(data.campus.events.filter((e) => e.kind === "public_holiday").map((e) => e.first_day));
  const word = (t: number) => {
    const d = localDay(t);
    const dt = dayType.get(d) ?? "";
    if (dt === "term") return "Term";
    if (dt === "break") return "Break";
    return holidays.has(d) ? "Holiday" : "Weekend";
  };
  const calendar = runs(
    times,
    (t) => word(t),
    (v) => v,
    (v) => v === "Break",
  );

  // The finding's rule draws the bands only for a room group it covers (the same rule as Explore and the 3D tints).
  const recipe = recipeOf(o.finding?.id);
  const covers = Boolean(o.finding && recipe && o.zone && o.finding.zones.includes(o.zone));
  const full = covers && o.finding && o.zone ? (zoneWasteMask(data, o.finding.id, o.zone) ?? []) : [];
  const waste = covers
    ? runs(
        times,
        (_, i) => full[i0 + i] ?? false,
        (v) => (v ? "w" : ""),
        (v) => v,
      )
        .filter((r) => r.on)
        .map((r) => ({ from: r.from, to: r.to }))
    : [];
  const ex = code === "LH" ? facts.lh : code === "ENG" ? facts.eng : null;

  // Compare, like with like: a room group against a room group (its temperature, and its building's meter if it is
  // another building), a building against a building (its meter). Both lines share the row's scale.
  const vsZone = o.vs && o.zone && o.vs !== o.zone && data.series.streams[`${o.vs}.ZN_T`] ? o.vs : null;
  const vsZoneBuilding = vsZone ? data.campus.floors.find((f) => f.id === data.campus.zones.find((z) => z.id === vsZone)?.floor)?.building : undefined;
  const vsMeterBuilding = vsZone
    ? vsZoneBuilding && vsZoneBuilding !== o.building
      ? vsZoneBuilding
      : null
    : o.vs && !o.zone && o.vs !== o.building && hasHourly(data, o.vs)
      ? o.vs
      : null;
  const vsCooling = vsMeterBuilding ? slice(`${codeOf(data, vsMeterBuilding)}-M-CHW`) : null;
  const vsTemp = vsZone ? slice(`${vsZone}.ZN_T`) : null;

  const lanes: Lane[] = [];
  if (want("cooling")) {
    // Charts is the analysis view, so every range is drawn at full scale (no clipping, no "off scale"), in plant
    // electricity like every other energy figure.
    const cooling = slice(meter).map((v) => (v === null ? null : v * toElec));
    const closed = ex ? ex.closedHour.value * toElec : undefined;
    const extra = covers && recipe?.kind === "break" && o.reference && closed !== undefined;
    lanes.push({
      kind: "value",
      id: "chw",
      title: "Electricity",
      gutterUnit: "for cooling, an hour",
      // The meter is the building's: with a room group open, the row says it covers every room.
      ...(o.zone ? { scope: "Whole building" } : {}),
      values: cooling,
      format: (v) => v.toFixed(v < 10 ? 1 : 0),
      suffix: "kWh",
      ...(o.reference && closed !== undefined ? { reference: { value: closed, label: "closed day", bare: true } } : {}),
      extraArea: extra,
      ...(vsCooling && vsMeterBuilding
        ? { compare: { values: vsCooling.map((v) => (v === null ? null : v * toElec)), label: names.building(vsMeterBuilding) } }
        : {}),
    });
  }
  if (want("units")) {
    for (const u of unitsOf(data, o.building, o.zone)) {
      const fan = slice(`${u}.FAN_STATUS`);
      lanes.push({
        kind: "state",
        id: `fan-${u}`,
        title: data.campus.ahus.some((a) => a.id === u) ? names.ahu(u) : "Own fan coil",
        segments: runs(
          times,
          (_, i) => (fan[i] ?? 0) > 0.5,
          (v) => (v ? "Running" : "Off"),
          (v) => v,
        ),
        onWord: "Running",
        offWord: "Off",
        blockWord: "on",
      });
    }
  }
  if (want("classes")) {
    const zs = o.zone ? [o.zone] : data.campus.zones.filter((z) => data.campus.floors.find((f) => f.id === z.floor)?.building === o.building).map((z) => z.id);
    const booked = bookedFn(data, zs, dayType);
    lanes.push({
      kind: "state",
      id: "booked",
      title: o.zone ? "Classes" : "Classes, any room",
      segments: runs(
        times,
        (t) => booked(t),
        (v) => (v ? "Class" : "None"),
        (v) => v,
      ),
      onWord: "Class",
      offWord: "None",
      blockWord: "class",
    });
  }
  if (want("temp") && o.zone) {
    const zone = data.campus.zones.find((z) => z.id === o.zone);
    const temp = slice(`${o.zone}.ZN_T`);
    const temps = [...temp, ...(vsTemp ?? [])].filter((v): v is number => v !== null);
    const standby = covers && recipe?.kind === "standby";
    const ref = standby ? standbyOf(data, o.zone) : (zone?.setpoint_c ?? 23.5);
    lanes.push({
      kind: "value",
      id: "temp",
      title: "Room temp",
      values: temp,
      factKey: `zone.${o.zone}.temp`,
      ...(o.reference
        ? {
            reference: {
              value: ref,
              label: standby ? "empty" : "target",
              factKey: `zone.${o.zone}.${standby ? "standby" : "occupied"}`,
              text: spText(ref),
              unit: "°C",
            },
          }
        : {}),
      format: (v) => (Math.round(v * 10) / 10).toFixed(1),
      suffix: "°C",
      domain: [Math.floor(Math.min(...temps) - 0.5), Math.ceil(Math.max(o.reference ? ref : -99, ...temps) + 0.5)],
      ...(vsTemp && vsZone ? { compare: { values: vsTemp, label: names.zone(vsZone) } } : {}),
    });
  }
  if (want("outdoor")) {
    const oat = slice(OAT);
    const vals = oat.filter((v): v is number => v !== null);
    lanes.push({
      kind: "value",
      id: "oat",
      title: "Outdoor air",
      values: oat,
      format: (v) => (Math.round(v * 10) / 10).toFixed(1),
      suffix: "°C",
      domain: [Math.floor(Math.min(...vals) - 0.5), Math.ceil(Math.max(...vals) + 0.5)],
    });
  }

  return {
    place,
    takeaway: "Readings",
    summary: `${place}, hourly`,
    headline: `${place}: ${lanes.map((l) => l.title.toLowerCase()).join(", ")}, hour by hour.${o.vs && (vsZone ?? vsMeterBuilding) ? ` Compared with ${vsZone ? names.zone(vsZone) : names.building(o.vs)}.` : ""} Simulated.`,
    t0,
    t1,
    times,
    calendar,
    waste,
    extraLabel:
      covers && recipe?.kind === "break" && ex && o.reference ? `${bName}, all rooms: ${ex.elec.text}\u00a0kWh extra over ${ex.days.text} break days` : null,
    story: [],
    cursor: t1 - HOUR,
    lanes,
  };
}
