// ---
// id: fl_model_lineage
// title: How a model version came to be, and with what privacy
// description: >
//   Walks DERIVED_FROM back from one model version (up to 300 steps) to its origin. Each
//   ancestor comes with the round that trained it, the clients that round included with
//   their sample counts, the round's mean training loss, and the privacy the round had:
//   whether the server saw only the securely aggregated sum, the clip norm and noise
//   multiplier, and the cumulative (epsilon, delta) differential-privacy guarantee after
//   it. Answers "which rounds and which clients produced the model this building is
//   running?" and "what privacy did that model have?": the first ancestor with a round
//   carries the model's guarantee, since local fine-tuning never leaves the client.
// params:
//   model: ModelVersion id, e.g. 'clustered_fedavg/personalised/fox_edu'.
// returns:
//   depth: Steps back from the requested model (0 is the model itself).
//   model: Ancestor ModelVersion id.
//   kind: global, cluster or personalised.
//   strategy: fedavg, fedprox, clustered_fedavg or dp_fedavg.
//   round: Round number that produced it (null for a personalised model).
//   train_loss: Sample-weighted mean local loss in that round (null under differential privacy, which does not release it).
//   clients: Clients the round included, with their sample counts, at most 1000.
//   secure_aggregation: True when the server saw only the sum of the round's updates (null for a personalised model).
//   clip: Clip norm of each client's update (null without clipping).
//   noise_multiplier: Gaussian noise multiplier sigma (0 without differential privacy).
//   epsilon: Cumulative epsilon after this round (null when the round had no differential-privacy guarantee).
//   delta: The delta of that guarantee.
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
       r.secagg AS secure_aggregation,
       r.clip AS clip,
       r.sigma AS noise_multiplier,
       r.epsilon AS epsilon,
       r.delta AS delta,
       ancestor.weights_sha256 AS weights_sha256
ORDER BY depth
LIMIT 301
