// ---
// id: fl_model_lineage
// title: How a model version came to be
// description: >
//   Walks DERIVED_FROM back from one model version (up to 300 steps) to its origin. Each
//   ancestor comes with the round that trained it, the clients that round included with
//   their sample counts, and the round's mean training loss. Answers "which rounds and
//   which clients produced the model this building is running?".
// params:
//   model: ModelVersion id, e.g. 'clustered_fedavg/personalised/fox_edu'.
// returns:
//   depth: Steps back from the requested model (0 is the model itself).
//   model: Ancestor ModelVersion id.
//   kind: global, cluster or personalised.
//   strategy: fedavg, fedprox or clustered_fedavg.
//   round: Round number that produced it (null for a personalised model).
//   train_loss: Sample-weighted mean local loss in that round.
//   clients: Clients the round included, with their sample counts, at most 1000.
//   weights_sha256: Fingerprint of the exact weights.
// ---
MATCH path = (model:ModelVersion {id: $model}) (()-[:DERIVED_FROM]->()){0,300} (ancestor:ModelVersion)
OPTIONAL MATCH (ancestor)-[:TRAINED_IN]->(r:FedRound)
RETURN length(path) AS depth,
       ancestor.id AS model,
       ancestor.kind AS kind,
       ancestor.strategy AS strategy,
       r.round AS round,
       r.train_loss AS train_loss,
       COLLECT {
         MATCH (r)-[inc:INCLUDED]->(c:Client)
         RETURN {client: c.id, n_samples: inc.n_samples} LIMIT 1000
       } AS clients,
       ancestor.weights_sha256 AS weights_sha256
ORDER BY depth
LIMIT 301
