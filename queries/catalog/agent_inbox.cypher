// ---
// id: agent_inbox
// title: The inbox in rank order, one card per cause, with its symptoms, value, decision and evidence
// description: >
//   One row per inbox card, in rank order (open findings first, by kWh a year with a safety floor
//   never below a lower-severity finding and, in a hotel, before every waste card; then the
//   ended ones, newest first), for the site or one building. A row is the card as the inbox
//   card contract shapes it: the text, value and effect lines code rendered when the card was
//   built, the decision in force (the
//   head of its SUPERSEDES chain) and the query chips behind each fact. The value is electricity
//   in kWh. It reads measured only when the approved work order has an M&V outcome with verdict
//   verified; otherwise it is the card's estimate, or none with a note. Filter states in the
//   caller: new is "needs you"; the others are decided, suppressed or verified. Memory's flags
//   come with the notes behind them, so a suppressed card says who said what, when, and until
//   when; a card whose rank a note lowered comes after every card no note lowered.
// params:
//   building: Building id, or null for the whole site.
//   limit: Maximum number of cards to return.
// returns:
//   id: Card id (C-<finding id>; for a card that groups findings, its first finding's id).
//   state: new, suppressed, approved, dismissed, withdrawn or verified.
//   rank: Order in the inbox, 1 first; a lowered card's rank is moved past every other card.
//   title: One line in the building's words (the place's name and a short phrase, no ids).
//   summary: The reason in plain words.
//   recommended_action: The action approval opens a work order for.
//   text_source: model or fallback.
//   judgment: The judgment behind the text, or null.
//   work_order: The work order approval opens or approves.
//   work_order_shown: The same work order as a person reads it, WO- for every one; print this,
//     and send work_order in commands. The stored id on a card written before it.
//   effect_text: One sentence on what approving does.
//   opened_at: When the card opened.
//   updated_at: When a decision or a note last changed its state, or null.
//   finding: The finding (id, kind, status, rule, rule_title, severity, safety_floor, first_seen,
//     last_seen). On a card that groups findings, the id, status and rule are the representative
//     finding's, while first_seen and last_seen span the whole episode (its earliest start and
//     latest sighting).
//   where: the place's name, site, building, zone, unit, meter and symptom zones; a card that
//     groups guest rooms (a hotel's, one per cause) adds its rooms, how many are still open, their
//     floors, a few of them by name and what they share that the card is about. The card's
//     findings, all of them, are its RAISED_FOR and COVERS edges (fdd_room_findings).
//   symptoms: The card's findings by rule (the cause's symptoms), earliest first, at most 10, each
//     with its rule, its phrase, the first and last time any of its findings was seen, how many
//     findings and how many still open. One entry on a card about one finding or one rule's rooms.
//   value: what, basis, kwh, low, high, qar, tco2, period, simulated, source, verdict, note.
//   decision: The decision in force, or null.
//   flags: suppressed_by, rank_lowered_by, conflict, review_due.
//   notes: The notes in force on the card when memory last read it, oldest first, at most 10,
//     each with who (by_role), when (recorded_at), why (kind, text), until when (valid_to or
//     review_at) and, once closed, how (closed_reason).
//   cost_usd: Cost of the model call behind the text, or null.
//   evidence: Query chips (fact, query, params), at most 3.
// ---
MATCH (c:InboxItem)-[:RAISED_FOR]->(f:Finding)
WHERE $building IS NULL OR c.building = $building
OPTIONAL MATCH (f)-[:DETECTED_BY]->(r:Rule)
OPTIONAL MATCH (c)-[:EXPLAINED_BY]->(j:Judgment)
OPTIONAL MATCH (d:Decision)-[:DECIDES]->(c)
WHERE NOT EXISTS { MATCH (:Decision)-[:SUPERSEDES]->(d) }
OPTIONAL MATCH (d)-[:SUPERSEDES]->(prior:Decision)
OPTIONAL MATCH (d)-[:AUTHORISES]->(w:Intervention)-[:VERIFIED_BY]->(o:Outcome)
WHERE d.kind = 'approve'
WITH c, f, r, j, d, prior, w, o
ORDER BY o.verdict = 'verified' DESC, o.id
WITH c, f, r, j, d, prior, head(collect(w)) AS w, head(collect(o)) AS o
WITH c, f, r, j, d, prior, w, o, o IS NOT NULL AND o.verdict = 'verified' AS measured,
     CASE WHEN o IS NULL OR o.saved_kwh = 0 THEN null ELSE o.saved_kwh_elec / o.saved_kwh END AS to_elec
RETURN c.id AS id,
       c.state AS state,
       c.rank + CASE WHEN c.rank_lowered_by IS NULL THEN 0 ELSE COUNT { MATCH (:InboxItem) } END AS rank,
       c.title AS title,
       c.summary AS summary,
       c.recommended_action AS recommended_action,
       c.text_source AS text_source,
       j.id AS judgment,
       c.work_order AS work_order,
       coalesce(c.work_order_shown, c.work_order) AS work_order_shown,
       c.effect_text AS effect_text,
       toString(c.opened_at) AS opened_at,
       toString(c.updated_at) AS updated_at,
       {id: f.id,
        kind: CASE WHEN f:Anomaly THEN 'anomaly' WHEN f:DataGap THEN 'data_gap' ELSE 'fault' END,
        status: f.status,
        rule: r.id,
        rule_title: coalesce(r.title, f.title),
        severity: c.severity_level,
        safety_floor: EXISTS { MATCH (c)-[:RAISED_FOR|COVERS]->(:Finding)-[:DETECTED_BY]->(s:Rule) WHERE s.safety_floor = true },
        first_seen: toString(coalesce(head(COLLECT {
          MATCH (c)-[:RAISED_FOR|COVERS]->(s:Finding) WHERE s.first_seen IS NOT NULL
          RETURN s.first_seen ORDER BY s.first_seen LIMIT 1 }), f.first_seen)),
        last_seen: toString(coalesce(head(COLLECT {
          MATCH (c)-[:RAISED_FOR|COVERS]->(s:Finding) WHERE s.last_seen IS NOT NULL
          RETURN s.last_seen ORDER BY s.last_seen DESC LIMIT 1 }), f.last_seen))} AS finding,
       CASE WHEN c.rooms IS NULL
         THEN {place: c.place, site: c.site, building: c.building, zone: c.zone, unit: c.unit, meter: c.meter,
               zones: coalesce(c.zones, [])}
         ELSE {place: c.place, site: c.site, building: c.building, zone: c.zone, unit: c.unit, meter: c.meter,
               zones: coalesce(c.zones, []), rooms: c.rooms, rooms_open: c.rooms_open,
               floors: coalesce(c.floors, []), room_names: coalesce(c.room_names, []),
               shared: coalesce(c.shared, [])}
       END AS where,
       COLLECT {
         MATCH (c)-[:RAISED_FOR|COVERS]->(s:Finding)-[:DETECTED_BY]->(sr:Rule)
         WITH sr, min(s.first_seen) AS since, max(s.last_seen) AS last, count(s) AS findings,
              count(CASE WHEN s.status = 'open' THEN 1 END) AS still
         RETURN {rule: sr.id, phrase: sr.phrase, first_seen: toString(since), last_seen: toString(last),
                 findings: findings, open: still} AS symptom
         ORDER BY symptom.first_seen, symptom.rule LIMIT 10 } AS symptoms,
       CASE WHEN measured
         THEN {what: 'saving', basis: 'measured', kwh: o.saved_kwh_elec,
               low: round(coalesce(o.ci_low_cal, o.ci_low) * to_elec, 1),
               high: round(coalesce(o.ci_high_cal, o.ci_high) * to_elec, 1),
               qar: round(o.saved_kwh_elec * o.tariff_qar_per_kwh), tco2: o.saved_tco2,
               period: 'measured from ' + o.reporting_start + ' to ' + o.reporting_end,
               simulated: coalesce(o.simulated, c.simulated), source: o.id, verdict: o.verdict, note: null}
         ELSE {what: c.value_what, basis: c.value_basis, kwh: c.value_kwh, low: c.value_low,
               high: c.value_high, qar: c.value_qar, tco2: c.value_tco2, period: c.value_period,
               simulated: c.simulated, source: c.value_source, verdict: o.verdict, note: c.value_note}
       END AS value,
       CASE WHEN d IS NULL THEN null
         ELSE {id: d.id, kind: d.kind, role: d.role, at: toString(d.at), command_id: d.command_id,
               card: c.id, reason: d.reason, reason_code: d.reason_code, work_order: d.work_order,
               supersedes: prior.id}
       END AS decision,
       {suppressed_by: c.suppressed_by, rank_lowered_by: c.rank_lowered_by,
        conflict: coalesce(c.conflict, false), review_due: coalesce(c.review_due, false)} AS flags,
       COLLECT {
         UNWIND coalesce(c.note_ids, []) AS note
         MATCH (n:Feedback {id: note})-[:ABOUT]->(x)
         RETURN {id: n.id, kind: n.kind, text: n.text, by_role: n.by_role, scope: n.scope, about: x.id,
                 recorded_at: toString(n.recorded_at), valid_to: toString(n.valid_to),
                 review_at: toString(n.review_at), closed_reason: n.closed_reason}
         ORDER BY n.recorded_at, n.id LIMIT 10 } AS notes,
       c.cost_usd AS cost_usd,
       [chip IN [
          CASE WHEN f:Fault THEN {fact: 'finding', query: 'agent_fault_detail', params: {fault: f.id}} END,
          CASE WHEN j IS NOT NULL THEN {fact: 'reason', query: 'agent_judgment_trace', params: {judgment: j.id}} END,
          CASE
            WHEN measured THEN {fact: 'value', query: 'agent_outcome_lookup', params: {ids: [w.id]}}
            WHEN c.value_query = 'agent_saving_zone_inputs'
              THEN {fact: 'value', query: c.value_query, params: {fault: f.id}}
            WHEN c.value_query = 'agent_saving_days'
              THEN {fact: 'value', query: c.value_query, params: {fault: f.id, day_types: c.value_day_types}}
            WHEN c.value_query = 'agent_daily_energy'
              THEN {fact: 'value', query: c.value_query,
                    params: {building: c.building, since: toString(f.day), until: toString(f.day), limit: 1}}
          END
        ] WHERE chip IS NOT NULL] AS evidence
ORDER BY rank, id
LIMIT $limit
