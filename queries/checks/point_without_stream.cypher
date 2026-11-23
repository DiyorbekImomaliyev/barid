// ---
// id: check_point_without_stream
// title: Every point has a stream id and belongs to something
// description: >
//   Rules bind roles to Point.stream_id and reach points through POINT_OF; a point missing
//   either is invisible to fault detection. Returns the offending points with what is
//   missing; zero rows means pass.
// ---
MATCH (p:Point)
WITH p, p.stream_id IS NULL OR p.stream_id = '' AS no_stream, NOT EXISTS { MATCH (p)-[:POINT_OF]->() } AS orphan
WHERE no_stream OR orphan
RETURN p.id AS point, no_stream, orphan
LIMIT 100
