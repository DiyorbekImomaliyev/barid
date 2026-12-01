// ---
// id: check_finding_has_label
// title: Every finding carries Finding and exactly one kind
// description: >
//   A finding is written with two labels, (:Fault:Finding), (:Anomaly:Finding) or
//   (:DataGap:Finding): the kind says what was found, and Finding lets the inbox, the trace
//   and RAISED_FOR treat all three alike. A kind without Finding is invisible to them; a
//   Finding of no kind, or of two, cannot be explained. Returns violations; zero rows means
//   pass.
// returns:
//   finding: Id of the node.
//   kinds: The finding kinds it carries.
//   problem: What is wrong.
// ---
MATCH (f)
WHERE (f:Fault OR f:Anomaly OR f:DataGap OR f:Finding)
WITH f, [kind IN ['Fault', 'Anomaly', 'DataGap'] WHERE kind IN labels(f)] AS kinds
WHERE NOT f:Finding OR size(kinds) <> 1
RETURN f.id AS finding,
       kinds,
       CASE WHEN NOT f:Finding THEN 'lacks Finding' ELSE 'a Finding of ' + toString(size(kinds)) + ' kinds' END
         AS problem
LIMIT 100
