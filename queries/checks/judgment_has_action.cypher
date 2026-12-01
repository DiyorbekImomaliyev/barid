// ---
// id: check_judgment_has_action
// title: Every judgment written from 6 December 2026 states its recommended action
// description: >
//   From schema 2.0.0's re-recording on 6 December 2026 (Doha time), each judgment carries
//   recommended_action: one sentence, a verb and its object, from the model's structured
//   report, so the inbox card and the work order say what to do in the model's own words.
//   Judgments created before then are kept as recorded. Returns violations; zero rows means
//   pass.
// returns:
//   judgment: Id of the judgment.
//   created_at: When it was written.
// ---
MATCH (j:Judgment)
WHERE j.created_at >= datetime('2026-12-06T00:00:00+03:00')
  AND (j.recommended_action IS NULL OR trim(j.recommended_action) = '')
RETURN j.id AS judgment, j.created_at AS created_at
LIMIT 100
