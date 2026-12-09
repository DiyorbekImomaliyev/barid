import type { QueryId } from "@/relate/catalogue";

/** The Relate capabilities a catalogue query can lean on, as the screen names them. */
export const RELATE_FEATURES = {
  allShortest: "all shortest paths",
  shortestGroups: "shortest groups",
  qpp: "quantified path",
  vector: "vector search",
  fulltext: "full-text search",
} as const;

export type RelateFeature = keyof typeof RELATE_FEATURES;

/**
 * What each catalogue query uses, read from its text in `queries/catalog`: `ALL SHORTEST`, `SHORTEST k GROUPS`, a
 * quantified path pattern (`(...){1,6}`), a `VECTOR INDEX` or a `FULLTEXT INDEX` search. A query that uses none is not
 * listed. `features.test.ts` reads every file again, so the map cannot drift from the queries.
 */
export const QUERY_FEATURES: Readonly<Partial<Record<QueryId, readonly RelateFeature[]>>> = {
  agent_affected: ["qpp"],
  agent_connection: ["shortestGroups", "qpp"],
  agent_equipment: ["qpp"],
  agent_expected_use: ["qpp"],
  agent_fault_detail: ["qpp"],
  agent_meter_subtree: ["qpp"],
  agent_room_stays: ["qpp"],
  agent_search: ["vector", "fulltext"],
  agent_similar_days: ["vector"],
  agent_zone_occupancy: ["qpp"],
  fdd_blast_radius: ["qpp"],
  fdd_fault_context: ["qpp"],
  fdd_fault_search: ["qpp", "fulltext"],
  fdd_shared_cause: ["qpp"],
  fl_contamination: ["qpp"],
  fl_model_lineage: ["qpp"],
  fl_similar_clients: ["qpp", "vector"],
  web_today_path: ["allShortest", "qpp"],
};

/** The features a set of queries used, each once, in the order `RELATE_FEATURES` lists them. */
export function featuresOf(queries: readonly string[]): RelateFeature[] {
  const used = new Set(queries.flatMap((q) => QUERY_FEATURES[q as QueryId] ?? []));
  return (Object.keys(RELATE_FEATURES) as RelateFeature[]).filter((f) => used.has(f));
}
