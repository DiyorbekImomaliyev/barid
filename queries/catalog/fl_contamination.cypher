// ---
// id: fl_contamination
// title: Blast radius of a bad client update
// description: >
//   If a client sent bad data (a broken meter, a poisoned update) in a given round, every
//   model aggregated from that round onwards inherits it. Starting from the model versions
//   trained in rounds that included the client at that round number, this follows
//   DERIVED_FROM forward (up to 300 steps) to every descendant, including personalised
//   models, and lists the clients that deploy an affected model. The fix list for an
//   incident: which versions to roll back and which buildings to re-forecast.
// params:
//   client: Client id that sent the bad update, e.g. 'panther'.
//   round: Round number of the bad update.
// returns:
//   model: Affected ModelVersion id.
//   kind: global, cluster or personalised.
//   strategy: Strategy that produced it.
//   round: Its round (null for personalised models).
//   contaminated_at: Id of the round where the client's update entered this lineage.
//   deployed_by: Clients whose USES_MODEL points at this version, at most 1000.
// ---
MATCH (:Client {id: $client})<-[:INCLUDED]-(bad:FedRound {round: $round})<-[:TRAINED_IN]-(origin:ModelVersion)
MATCH (origin) (()<-[:DERIVED_FROM]-()){0,300} (affected:ModelVersion)
OPTIONAL MATCH (affected)-[:TRAINED_IN]->(r:FedRound)
WITH affected, r, collect(DISTINCT bad.id) AS contaminated_at
RETURN affected.id AS model,
       affected.kind AS kind,
       affected.strategy AS strategy,
       r.round AS round,
       contaminated_at,
       COLLECT { MATCH (u:Client)-[:USES_MODEL]->(affected) RETURN u.id LIMIT 1000 } AS deployed_by
ORDER BY strategy, round, model
LIMIT 2000
