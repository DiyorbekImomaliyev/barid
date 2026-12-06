// Barid indexes: property lookups, vector search and full-text search.
// Keys (uniqueness) are declared in graph_type.cypher, which is applied first. The id lookup
// by the shared Addressable label needs no index here: its key in the graph type backs it.
// Every statement is idempotent.

// Ingest and filters
CREATE INDEX point_stream IF NOT EXISTS FOR (n:Point) ON (n.stream_id);
CREATE INDEX meter_stream IF NOT EXISTS FOR (n:Meter) ON (n.stream_id);
CREATE INDEX day_profile_day IF NOT EXISTS FOR (n:DayProfile) ON (n.day);
CREATE INDEX fault_status IF NOT EXISTS FOR (n:Fault) ON (n.status);
CREATE INDEX judgment_status IF NOT EXISTS FOR (n:Judgment) ON (n.status);

// Silent or rejecting inputs behind a finding
CREATE INDEX stream_health IF NOT EXISTS FOR (n:Point) ON (n.health);

// Unexplained energy by day, and tonight's rack of room stays
CREATE INDEX anomaly_day IF NOT EXISTS FOR (n:Anomaly) ON (n.day);
CREATE INDEX room_stay_arrive IF NOT EXISTS FOR (n:RoomStay) ON (n.arrive);

// Inbox, memory and ledger. As-of ranges seek only with a literal or a typed parameter
// (a Python datetime or date), never with datetime($p) or date($p).
CREATE INDEX inbox_state IF NOT EXISTS FOR (n:InboxItem) ON (n.state);
CREATE INDEX feedback_valid_from IF NOT EXISTS FOR (n:Feedback) ON (n.valid_from);
CREATE INDEX feedback_valid_to IF NOT EXISTS FOR (n:Feedback) ON (n.valid_to);
CREATE INDEX feedback_review_at IF NOT EXISTS FOR (n:Feedback) ON (n.review_at);
CREATE INDEX ledger_seq IF NOT EXISTS FOR (n:LedgerEvent) ON (n.seq);

// Federation lineage
CREATE INDEX fed_round_round IF NOT EXISTS FOR (n:FedRound) ON (n.round);
CREATE INDEX model_version_kind IF NOT EXISTS FOR (n:ModelVersion) ON (n.kind);

// Days like this: filter inside SEARCH only on the properties declared in WITH [...].
CREATE VECTOR INDEX day_profile_shape IF NOT EXISTS
  FOR (d:DayProfile) ON d.shape WITH [d.building, d.season, d.dow]
  OPTIONS {indexConfig: {`vector.dimensions`: 24, `vector.similarity_function`: 'cosine'}};

// Full-text input is sanitised first: Relate 1.4 rejects quotes and parentheses in it.
CREATE FULLTEXT INDEX fault_text IF NOT EXISTS FOR (f:Fault) ON EACH [f.code, f.note];

// Search (agent_search): the words and the embedding of every searchable node, and the words of
// every note. The query's words arrive split into terms already, so the analyzer only lowercases
// and folds accents; the vector search filters by kind inside SEARCH.
CREATE FULLTEXT INDEX search_entry_text IF NOT EXISTS FOR (e:SearchEntry) ON EACH [e.text]
  OPTIONS {indexConfig: {`fulltext.analyzer`: 'standard-folding'}};
CREATE VECTOR INDEX search_entry_embedding IF NOT EXISTS
  FOR (e:SearchEntry) ON e.embedding WITH [e.kind]
  OPTIONS {indexConfig: {`vector.dimensions`: 384, `vector.similarity_function`: 'cosine'}};
CREATE FULLTEXT INDEX feedback_text IF NOT EXISTS FOR (f:Feedback) ON EACH [f.text]
  OPTIONS {indexConfig: {`fulltext.analyzer`: 'standard-folding'}};
