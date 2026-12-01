// ---
// id: card_upsert
// title: Post a finding's card to the inbox, or refresh it
// description: >
//   The agent's one write to the inbox: card C-<finding id> RAISED_FOR the finding, EXPLAINED_BY
//   the judgment behind its text (none for a fallback card). A card that groups findings (a
//   hotel's guest rooms, one card per cause) is named after its first finding, RAISED_FOR the one
//   seen last and COVERS the others; a refresh moves both edges as the group grows. A new card
//   opens in state new; a refresh rewrites what code rendered (text, value, rank, place, rooms)
//   and never the state, the decisions or the flags that memory sets, so a recurring finding
//   updates its card instead of opening another. Every value is computed by barid.agent.inbox;
//   the same inputs write the same card.
// params:
//   card: STRING. The card id, C-<finding id> (C-<first finding id> for a group).
//   covers: LIST<STRING>. The group's other findings; empty for a card about one finding.
//   rooms: INTEGER or null. Guest rooms on a grouped card.
//   rooms_open: INTEGER or null. Of them, the rooms whose finding is still open.
//   floors: LIST<STRING> or null. Floor ids of its rooms, lowest first.
//   room_names: LIST<STRING> or null. A few of its rooms by name, open ones first.
//   shared: LIST<STRING> or null. What its rooms share that the card is about; empty when nothing.
//   finding: STRING. The finding id (a group's finding seen last).
//   opened_at: STRING. When the finding was detected, as a zoned date-time.
//   rank: INTEGER. Order in the inbox, 1 first.
//   judgment: STRING or null. The judgment that explains the card.
//   title: STRING. One line in the building's words (the place's name and a phrase, no ids).
//   place: STRING or null. The place's name as the graph gives it ("Classrooms 102-107").
//   summary: STRING. The reason in plain words.
//   recommended_action: STRING. The action approval opens a work order for.
//   work_order: STRING. The work order approval opens or approves.
//   work_order_shown: STRING. The same work order as a person reads it (WO-, the one prefix shown).
//   effect_text: STRING. One sentence on what approving does.
//   severity: STRING or null. The rule-derived level, stored as severity_level (the name a fault uses for its level).
//   site: STRING or null. Site id.
//   building: STRING or null. Building id.
//   zone: STRING or null. Zone id, when the finding is on a zone.
//   unit: STRING or null. Unit id, when the finding is on a unit.
//   meter: STRING or null. Meter id, when the finding is on a meter.
//   zones: LIST<STRING>. Zones that show the symptoms.
//   simulated: BOOLEAN. The site's data is simulated.
//   metered: BOOLEAN or null. A meter sees the card's place (its own, or its serving unit's); false
//     for a guest room, where approval watches whether the finding stops instead.
//   value_what: STRING. saving or excess.
//   value_basis: STRING. estimate or none (measured comes from an Outcome at read time).
//   value_kwh: FLOAT or null. Electricity, kWh.
//   value_low: FLOAT or null. Low end, kWh electricity.
//   value_high: FLOAT or null. High end, kWh electricity.
//   value_qar: FLOAT or null. Illustrative money value, QAR.
//   value_tco2: FLOAT or null. CO2, tonnes.
//   value_period: STRING or null. What the kWh covers.
//   value_source: STRING or null. The estimate or anomaly id.
//   value_note: STRING or null. Why there is no number, or what limits it.
//   value_query: STRING or null. The catalogue read behind the number.
//   value_day_types: LIST<STRING> or null. Its day types, for agent_saving_days.
// returns:
//   card: The card id.
//   state: The card's state.
// ---
MATCH (f:Finding {id: $finding})
MERGE (c:InboxItem {id: $card})
  ON CREATE SET c:Addressable, c.primary_label = 'InboxItem', c.state = 'new',
                c.opened_at = datetime($opened_at)
SET c.rank = $rank,
    c.text_source = CASE WHEN $judgment IS NULL THEN 'fallback' ELSE 'model' END,
    c.title = $title, c.place = $place, c.summary = $summary, c.recommended_action = $recommended_action,
    c.work_order = $work_order, c.work_order_shown = $work_order_shown, c.effect_text = $effect_text, c.severity_level = $severity,
    c.site = $site, c.building = $building, c.zone = $zone, c.unit = $unit, c.meter = $meter,
    c.zones = $zones, c.simulated = $simulated, c.metered = $metered,
    c.value_what = $value_what, c.value_basis = $value_basis, c.value_kwh = $value_kwh,
    c.value_low = $value_low, c.value_high = $value_high, c.value_qar = $value_qar,
    c.value_tco2 = $value_tco2, c.value_period = $value_period, c.value_source = $value_source,
    c.value_note = $value_note, c.value_query = $value_query, c.value_day_types = $value_day_types,
    c.rooms = $rooms, c.rooms_open = $rooms_open, c.floors = $floors, c.room_names = $room_names,
    c.shared = $shared
MERGE (c)-[:RAISED_FOR]->(f)
WITH c, f
OPTIONAL MATCH (c)-[moved:RAISED_FOR|COVERS]->(x:Finding)
WHERE (type(moved) = 'RAISED_FOR' AND x <> f) OR (type(moved) = 'COVERS' AND (x = f OR NOT x.id IN $covers))
DELETE moved
WITH DISTINCT c
FOREACH (x IN COLLECT { MATCH (x:Finding) WHERE x.id IN $covers RETURN x LIMIT 5000 } | MERGE (c)-[:COVERS]->(x))
WITH c
OPTIONAL MATCH (c)-[stale:EXPLAINED_BY]->(old:Judgment)
WHERE $judgment IS NULL OR old.id <> $judgment
DELETE stale
WITH DISTINCT c
OPTIONAL MATCH (j:Judgment {id: $judgment})
FOREACH (_ IN CASE WHEN j IS NULL THEN [] ELSE [1] END | MERGE (c)-[:EXPLAINED_BY]->(j))
RETURN c.id AS card, c.state AS state
