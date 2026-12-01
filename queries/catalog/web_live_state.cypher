// ---
// id: web_live_state
// title: How far the live twin has got on a site - ingested, derived and committed
// description: >
//   The site's LiveState, which the live twin rewrites on every commit. Every reading before the
//   watermark is in the store; the rules and the inbox have run on the readings before
//   derived_to; the clock is the latest reading accepted. Commit lag is the wall time since
//   committed_at; derive lag is the watermark minus derived_to. The counts are of the whole live
//   run: readings kept, deliveries dropped as duplicates, rejected and late readings (each kept
//   with its reason), windows reopened by a late reading, and commands applied and refused. No
//   row while no live twin has run on the store.
// params:
//   site: Site id.
// returns:
//   id: The LiveState id (LIVE-<site>).
//   site: The site.
//   source: Where the readings come from (mqtt://host:port, or replay <file>).
//   store: The committed store the live twin started from.
//   watermark: Every reading before this time is in (ISO 8601).
//   clock: The latest reading accepted (ISO 8601).
//   derived_to: Fault detection and the inbox have run on the readings before this time (ISO 8601).
//   committed_at: When the live twin last committed to the graph (ISO 8601, UTC).
//   readings: Readings kept.
//   duplicates: Deliveries dropped because the reading was already kept.
//   rejects: Readings rejected (contract, range, unknown stream, off the clock, ahead of it).
//   late: Readings later than the lateness allowed, kept aside and never applied.
//   revisions: Closed windows a late reading reopened.
//   commands: Commands applied from the queue.
//   commands_refused: Commands refused, each with its reason.
//   last_command: The id of the last command applied, or null.
// ---
MATCH (s:Site {id: $site})<-[:OF_SITE]-(live:LiveState)
RETURN live.id AS id,
       s.id AS site,
       live.source AS source,
       live.store AS store,
       toString(live.watermark) AS watermark,
       toString(live.clock) AS clock,
       toString(live.derived_to) AS derived_to,
       toString(live.committed_at) AS committed_at,
       coalesce(live.readings, 0) AS readings,
       coalesce(live.duplicates, 0) AS duplicates,
       coalesce(live.rejects, 0) AS rejects,
       coalesce(live.late, 0) AS late,
       coalesce(live.revisions, 0) AS revisions,
       coalesce(live.commands, 0) AS commands,
       coalesce(live.commands_refused, 0) AS commands_refused,
       live.last_command AS last_command
LIMIT 1
