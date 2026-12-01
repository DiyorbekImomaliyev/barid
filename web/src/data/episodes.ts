import type { ExploreFinding } from "@/data/explore";
import { faultStatus, highest, buildingOf, parseTime, type Status, type Twin } from "@/data/model";
import { needsYou } from "@/data/fields/today";
import type { Names } from "@/data/names";
import type { Campus, Fault, Rule } from "@/data/types";

/**
 * A finding in time: one fault the detectors raised, where it is, what it is called and the hours it ran. Explore marks
 * a place, lists its findings and draws the hours behind one from these, so all three agree on what is running at the
 * selected time. A fault with a card is named by the card; one without is named by its rule's phrase and its place.
 */

/** Where a finding is and how it reads: what the scene, the graph and the panel need of a card or a bare fault. */
export interface FindingPlace {
  /** The card id, or the fault id when the finding has no card. */
  id: string;
  title: string;
  status: Status;
  building: string | null;
  floors: string[];
  zones: string[];
  /** The air unit or cooling station it is on; null for a finding on its room groups. */
  unit: string | null;
}

export interface Episode extends FindingPlace {
  fault: Fault;
  rule: string;
  card: ExploreFinding | null;
  /** First hour it was seen, an instant. */
  from: number;
  /** The instant it ended (the hour after the last it was seen), or null while it runs. */
  to: number | null;
  /** The last hour it was seen. */
  lastSeen: number;
}

/** Running at `t`: seen by then and not yet ended. */
export const isActive = (e: Pick<Episode, "from" | "to">, t: number): boolean => e.from <= t && (e.to === null || e.to > t);

/** A rule in a few words ("cooled while empty"); a rule without a phrase reads as its title. */
export const phraseOf = (rule: Pick<Rule, "title" | "phrase">): string => rule.phrase ?? rule.title.toLowerCase();

const uniq = <T>(xs: readonly T[]): T[] => [...new Set(xs)];

/** The room groups a fault is on, or (for a unit's fault) the room groups it shows in. */
const zonesOf = (f: Fault): string[] => (f.equipment_kind === "Zone" ? uniq([f.equipment, ...f.zones]) : f.zones);

/** "Library cooling station", "Administration air unit 1", "Classrooms 102–107": where a fault is, in words. */
function placeName(campus: Campus, names: Names, f: Fault): string {
  if (f.equipment_kind === "Zone") return names.zone(f.equipment);
  if (f.equipment_kind === "ETS") return names.ets(f.equipment);
  const b = buildingOf({ campus }, f.equipment);
  const unit = names.ahu(f.equipment).toLowerCase();
  return b ? `${names.building(b.id)} ${unit}` : unit;
}

/** One episode per fault of the store, matched to the card it opened (card ids are "C-" and the fault's id). */
export function episodesOf(
  data: { campus: Campus; faults: readonly Fault[]; rules: readonly Rule[] },
  names: Names,
  cards: readonly ExploreFinding[],
): Episode[] {
  const cardOf = new Map(cards.map((c) => [c.item.card.finding.id, c]));
  const phrases = new Map(data.rules.map((r) => [r.id, phraseOf(r)]));
  const floorOf = new Map(data.campus.zones.map((z) => [z.id, z.floor]));
  const buildingOfFloor = new Map(data.campus.floors.map((f) => [f.id, f.building]));
  return data.faults.map((f) => {
    const card = cardOf.get(f.id) ?? null;
    const zones = card?.zones ?? zonesOf(f);
    const floors = card?.floors ?? uniq(zones.map((z) => floorOf.get(z)).filter((x): x is string => Boolean(x))).sort();
    const unit = card ? card.unit : f.equipment_kind === "Zone" ? null : f.equipment;
    const building = card?.building ?? buildingOfFloor.get(floors[0] ?? "") ?? buildingOf(data, f.equipment)?.id ?? null;
    const phrase = phrases.get(f.rule_id);
    return {
      id: card?.id ?? f.id,
      title: card?.title ?? `${placeName(data.campus, names, f)} ${phrase ?? f.title}`,
      status: card?.status ?? faultStatus(f),
      building,
      floors,
      zones,
      unit,
      fault: f,
      rule: f.rule_id,
      card,
      from: parseTime(f.first_seen).getTime(),
      to: f.resolved_at ? parseTime(f.resolved_at).getTime() : null,
      lastSeen: parseTime(f.last_seen).getTime(),
    };
  });
}

/** Whether an episode marks a place: a card that someone has decided on no longer asks for attention. */
const marks = (e: Episode): boolean => !e.card || needsYou(e.card.item.card);

/** The twin as it stands at `t`: a place is marked only by the findings running then. */
export function twinAtTime(episodes: readonly Episode[], asOf: Date, t: number): Twin {
  const twin: Twin = { asOf, openFaults: [], zoneStatus: new Map(), floorStatus: new Map(), buildingStatus: new Map(), floorFaults: new Map() };
  const raise = (map: Map<string, Status>, key: string | null, status: Status) => {
    if (key) map.set(key, highest([status, map.get(key) ?? null]) ?? status);
  };
  for (const e of episodes) {
    if (!isActive(e, t) || !marks(e)) continue;
    for (const z of e.zones) raise(twin.zoneStatus, z, e.status);
    for (const f of e.floors) raise(twin.floorStatus, f, e.status);
    raise(twin.buildingStatus, e.building, e.status);
  }
  return twin;
}

/** The episodes that touch a place, running at `t` first (then earlier ones, latest end first). */
export function splitAt(episodes: readonly Episode[], t: number): { running: Episode[]; earlier: Episode[] } {
  const running = episodes.filter((e) => isActive(e, t));
  const earlier = episodes.filter((e) => e.to !== null && e.to <= t).sort((p, q) => (q.to ?? 0) - (p.to ?? 0));
  const rank = (e: Episode) => e.card?.item.card.rank ?? Number.MAX_SAFE_INTEGER;
  running.sort((p, q) => rank(p) - rank(q) || q.from - p.from);
  return { running, earlier };
}

/** How many of these episodes run at `t`. */
export const runningAt = (episodes: readonly Pick<Episode, "from" | "to">[], t: number): number => episodes.filter((e) => isActive(e, t)).length;
