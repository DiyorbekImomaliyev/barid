// ---
// id: agent_stream_health
// title: Health of each telemetry stream - one point or meter, or every stream of a piece of equipment or a space
// description: >
//   Whether a stream can be trusted before a finding or a saving leans on it. Given a Point or
//   a Meter id, one row for that stream; given any other id (an AHU, an ETS, a zone, a guest
//   room, a building), one row per point of it and per meter on it. A stream's health is what
//   the live twin last derived for it (fresh, stale, silent or rejecting, with the time it
//   became so and its late and rejected reading counts); with no live state it is silent while
//   a data gap on it is open, otherwise unknown. Data gaps are the silent spans fault detection
//   found on the stream (open while it is still silent), listed where the graph lets a gap sit
//   on the stream's equipment, zone or meter.
// params:
//   id:
//     type: string
//     description: A Point or Meter id, or the id of the equipment or space whose streams to list.
//   limit:
//     type: int
//     range: [1, 500]
//     description: Maximum number of rows to return.
// returns:
//   stream: The Point or Meter id.
//   kind: point or meter.
//   stream_id: The stream the time series is stored under.
//   of: The equipment or space the point belongs to, or the node the meter meters.
//   class: The point's Brick class, or the meter's kind (chilledwater, electricity, ...).
//   unit: Unit of the stream's values.
//   health: fresh, stale (behind its clock), silent (more than three intervals behind), rejecting
//     (its latest reading was refused) from the live twin; else silent (an open data gap) or unknown.
//   health_since: Since when the stream has had that health (ISO 8601), or null.
//   last_ts: The stream's latest reading the live twin accepted (ISO 8601), or null.
//   late_count: Readings that came later than the lateness allowed.
//   reject_count: Readings the live twin rejected.
//   open_gaps: Data gaps on the stream that are still open.
//   gaps: The five latest data gaps [{id, status, first_seen, last_seen, silent_hours}], newest first.
// ---
MATCH (x:Addressable {id: $id})
OPTIONAL MATCH (p:Point)-[:POINT_OF]->(x)
WITH x, collect(p) AS points
OPTIONAL MATCH (m:Meter)-[:METERS]->(x)
WITH x, points, collect(m) AS meters
UNWIND CASE WHEN x:Point OR x:Meter THEN [x] ELSE [] END + points + meters AS s
OPTIONAL MATCH (s)-[:POINT_OF|METERS]->(owner)
WITH s, CASE WHEN s:Meter THEN 'meter' ELSE 'point' END AS kind, head(collect(owner)) AS owner
WITH s, kind, owner, CASE WHEN kind = 'meter' THEN s ELSE owner END AS on_node
OPTIONAL MATCH (on_node)<-[:ON]-(g:DataGap)
WHERE g.stream_id = coalesce(s.stream_id, s.id)
WITH s, kind, owner, g
ORDER BY g.first_seen DESC
WITH s, kind, owner,
     collect(g {.id, .status, first_seen: toString(g.first_seen), last_seen: toString(g.last_seen), .silent_hours}) AS gaps,
     sum(CASE WHEN g.status = 'open' THEN 1 ELSE 0 END) AS open_gaps
RETURN s.id AS stream,
       kind,
       coalesce(s.stream_id, s.id) AS stream_id,
       owner.id AS of,
       CASE WHEN kind = 'meter' THEN s.kind ELSE s.brick_class END AS class,
       s.unit AS unit,
       coalesce(s.health, CASE WHEN open_gaps > 0 THEN 'silent' ELSE 'unknown' END) AS health,
       toString(s.health_since) AS health_since,
       toString(s.last_ts) AS last_ts,
       coalesce(s.late_count, 0) AS late_count,
       coalesce(s.reject_count, 0) AS reject_count,
       open_gaps,
       gaps[..5] AS gaps
ORDER BY kind DESC, stream
LIMIT $limit
