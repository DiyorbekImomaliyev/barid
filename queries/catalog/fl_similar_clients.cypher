// ---
// id: fl_similar_clients
// title: Nearest federation clients to a signature, and the cluster model to start from
// description: >
//   Cold start. A new client computes its graph signature in its own store
//   (fl_client_signature), standardises it with the Federation node's signature_mean and
//   signature_scale, and asks which members look most like it. Each match comes with its
//   cluster and that cluster's shared model (never another client's personalised model).
//   Similarity is cosine on standardised signatures, rescaled to [0, 1].
// params:
//   signature: Standardised signature vector (same length and order as Federation.signature_features).
//   k: Number of nearest clients to return.
// returns:
//   client: Member Client id.
//   cluster: Its cluster.
//   score: Cosine similarity in [0, 1].
//   cluster_model: The shared cluster ModelVersion the member's deployment derives from.
// ---
MATCH (c:Client)
SEARCH c IN (VECTOR INDEX client_signature FOR $signature LIMIT $k) SCORE AS score
OPTIONAL MATCH (c)-[:USES_MODEL]->(:ModelVersion) (()-[:DERIVED_FROM]->()){0,1} (m:ModelVersion {kind: 'cluster'})
RETURN c.id AS client, c.cluster AS cluster, score, m.id AS cluster_model
ORDER BY score DESC
LIMIT $k
