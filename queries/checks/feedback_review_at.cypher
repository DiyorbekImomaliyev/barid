// ---
// id: check_feedback_review_at
// title: A note in force either ends or comes back for review
// description: >
//   A Feedback note may silence findings, so one in force (not closed) states when that
//   stops: its valid_to, or, when it has none, the review_at day on which its card returns
//   with "still true?". A note with neither would silence a rule for good without anyone
//   being asked again. Returns violations; zero rows means pass.
// returns:
//   feedback: Id of the note.
//   by_role: The role that wrote it.
// ---
MATCH (f:Feedback)
WHERE f.closed_at IS NULL AND f.valid_to IS NULL AND f.review_at IS NULL
RETURN f.id AS feedback, f.by_role AS by_role
LIMIT 100
