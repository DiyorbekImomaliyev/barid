// Barid indexes: property lookups, vector search and full-text search.
// Keys (uniqueness) are declared in graph_type.cypher, which is applied first.
// Every statement is idempotent.

CREATE INDEX point_stream IF NOT EXISTS FOR (n:Point) ON (n.stream_id);
CREATE INDEX meter_stream IF NOT EXISTS FOR (n:Meter) ON (n.stream_id);
CREATE INDEX day_profile_day IF NOT EXISTS FOR (n:DayProfile) ON (n.day);
CREATE INDEX fault_status IF NOT EXISTS FOR (n:Fault) ON (n.status);
CREATE INDEX judgment_status IF NOT EXISTS FOR (n:Judgment) ON (n.status);

CREATE VECTOR INDEX day_profile_shape IF NOT EXISTS
  FOR (d:DayProfile) ON d.shape WITH [d.building, d.season, d.dow]
  OPTIONS {indexConfig: {`vector.dimensions`: 24, `vector.similarity_function`: 'cosine'}};

CREATE FULLTEXT INDEX fault_text IF NOT EXISTS FOR (f:Fault) ON EACH [f.code, f.note];
