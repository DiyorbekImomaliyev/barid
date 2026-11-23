// ---
// id: check_day_profile_dimension
// title: Every day profile has a 24-value shape
// description: >
//   The day_profile_shape vector index compares hourly shapes; a profile of any other
//   length (or none) would be skipped by similarity search without an error. The graph type
//   already declares VECTOR<FLOAT32>(24); this keeps stores built before that honest.
//   Returns violations; zero rows means pass.
// ---
MATCH (d:DayProfile)
WHERE d.shape IS NULL OR vector_dimension_count(d.shape) <> 24
RETURN d.id AS day_profile
LIMIT 100
