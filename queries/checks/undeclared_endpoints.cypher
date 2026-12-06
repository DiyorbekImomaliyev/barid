// ---
// id: check_undeclared_endpoints
// title: Relationship types with several endpoint pairs join only their allowed pairs
// description: >
//   Relate's graph type declares one endpoint pair per relationship type, so the types that
//   join several pairs are left undeclared there and their pairs are stated here instead:
//   chilled water from a source to an air or fan-coil terminal; a terminal serving a zone; a
//   point of equipment, a part or a space; a part of equipment; a meter on a building or
//   plant; a schedule a unit follows; a finding on equipment, a zone or a meter, and the zone
//   where a fault's symptom shows; the judgment, note, intervention and ledger event that
//   point at any node; a twin preview of a card or a work order; and a correction between two
//   decisions or two notes. A source or target outside the list is reported. Returns
//   violations; zero rows means pass.
// returns:
//   type: Relationship type.
//   source: Id of the source node.
//   source_labels: Its labels.
//   target: Id of the target node.
//   target_labels: Its labels.
// ---
WITH ['CoolingPlant', 'ETS', 'Chiller', 'ThermalStorage', 'AHU', 'VAV', 'FCU', 'MAU', 'Equipment'] AS equipment,
     ['Site', 'Building', 'Floor', 'Zone', 'Room', 'Location', 'WeatherStation'] AS spaces
WITH {
  CHW_SUPPLIES: {sources: ['Chiller', 'ETS', 'CoolingPlant', 'ThermalStorage'], targets: ['AHU', 'FCU', 'MAU']},
  SERVES: {sources: ['VAV', 'FCU', 'MAU'], targets: ['Zone']},
  POINT_OF: {sources: ['Point'], targets: equipment + spaces + ['Collection', 'Entity']},
  HAS_PART: {sources: equipment + ['Collection'], targets: equipment + ['Entity']},
  METERS: {sources: ['Meter'], targets: ['Building', 'CoolingPlant', 'Chiller', 'ETS', 'AHU']},
  FOLLOWS_SCHEDULE: {sources: ['AHU', 'FCU'], targets: ['OperatingSchedule']},
  ON: {sources: ['Fault', 'Anomaly', 'DataGap'], targets: equipment + ['Zone', 'Meter']},
  SYMPTOM_IN: {sources: ['Fault'], targets: ['Zone']},
  ABOUT: {sources: ['Judgment', 'Feedback'], targets: null},
  APPLIED_TO: {sources: ['Intervention'], targets: null},
  RECORDS: {sources: ['LedgerEvent'], targets: null},
  PREVIEWS: {sources: ['TwinPreview'], targets: ['InboxItem', 'Intervention']},
  SUPERSEDES: {sources: ['Decision', 'Feedback'], targets: ['Decision', 'Feedback']}
} AS allowed
MATCH (a)-[r]->(b)
WITH a, r, b, allowed[type(r)] AS pair
WHERE pair IS NOT NULL
  AND (NOT any(label IN labels(a) WHERE label IN pair.sources)
       OR (pair.targets IS NOT NULL AND NOT any(label IN labels(b) WHERE label IN pair.targets)))
RETURN type(r) AS type, a.id AS source, labels(a) AS source_labels, b.id AS target, labels(b) AS target_labels
LIMIT 100
