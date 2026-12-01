import type { Campus } from "@/data/types";

/**
 * Plain names for graph ids: names lead, ids go in tooltips.
 * Every name is derived from store rows; nothing here is invented.
 */
export interface Names {
  zone: (id: string) => string;
  /** "Classrooms 101–103" -> "101–103" for tight places. */
  zoneShort: (id: string) => string;
  floor: (id: string) => string;
  /** "Ground floor" / "First floor"; for a list of floors "Ground and first floor". */
  floors: (ids: string[]) => string;
  building: (id: string) => string;
  /** "Air unit 2"; the number is the unit's own suffix. */
  ahu: (id: string) => string;
  ahus: (ids: string[]) => string;
  ets: (id: string) => string;
  plant: string;
}

const LEVEL = ["Ground", "First", "Second", "Third", "Fourth"];

/** A campus floor as a word ("Ground", "First"), never "L0" or "L1". */
export const floorWord = (level: number): string => LEVEL[level] ?? String(level);

function roomGroup(rooms: string[], fallback: string): string {
  if (rooms.length === 1) return rooms[0] ?? fallback;
  const nums = rooms.map((r) => /(\d+)$/.exec(r)?.[1]).filter((n): n is string => Boolean(n));
  const first = rooms[0] ?? "";
  const kind = first.startsWith("Classroom")
    ? "Classrooms"
    : first.startsWith("Faculty office")
      ? "Offices"
      : first.startsWith("Auditorium")
        ? "Auditoria"
        : "Rooms";
  if (nums.length === rooms.length && nums.length > 1) return `${kind} ${nums[0] ?? ""}–${nums[nums.length - 1] ?? ""}`;
  if (rooms.length === 2) return `${first} and ${(rooms[1] ?? "").replace(/^(Classroom|Auditorium) /, "")}`;
  return `${kind} (${String(rooms.length)})`;
}

export function namesOf(data: { campus: Campus }): Names {
  const rooms = new Map<string, string[]>();
  for (const r of data.campus.rooms) rooms.set(r.zone, [...(rooms.get(r.zone) ?? []), r.name]);
  const floors = new Map(data.campus.floors.map((f) => [f.id, f]));
  const buildings = new Map(data.campus.buildings.map((b) => [b.id, b]));
  const byCode = new Map(data.campus.buildings.map((b) => [b.code, b]));
  const zone = (id: string) => roomGroup(rooms.get(id) ?? [], id);
  const floorWord = (id: string) => LEVEL[floors.get(id)?.level ?? -1] ?? id;
  const ahuNo = (id: string) => /AHU-(\d+)$/.exec(id)?.[1] ?? id;
  return {
    zone,
    zoneShort: (id) => zone(id).replace(/^(Classrooms|Offices) /, ""),
    floor: (id) => `${floorWord(id)} floor`,
    floors: (ids) => {
      const words = [...new Set(ids)].sort((a, b) => (floors.get(a)?.level ?? 0) - (floors.get(b)?.level ?? 0)).map(floorWord);
      if (words.length <= 1) return `${words[0] ?? ""} floor`;
      return `${words.slice(0, -1).join(", ")} and ${(words[words.length - 1] ?? "").toLowerCase()} floor`;
    },
    building: (id) => buildings.get(id)?.name ?? byCode.get(id)?.name ?? id,
    ahu: (id) => `Air unit ${ahuNo(id)}`,
    ahus: (ids) => {
      const n = [...new Set(ids)].map(ahuNo).sort();
      return n.length === 1 ? `Air unit ${n[0] ?? ""}` : `Air units ${n.slice(0, -1).join(", ")} and ${n[n.length - 1] ?? ""}`;
    },
    ets: (id) => `${byCode.get(id.replace(/^ETS-/, ""))?.name ?? id} cooling station`,
    plant: "Cooling plant",
  };
}
