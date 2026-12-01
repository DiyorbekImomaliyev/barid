// ---
// id: check_feedback_scope
// title: A note's scope matches the level of what it is about
// description: >
//   A Feedback note is ABOUT exactly one node, and its scope names that node's level: 'site'
//   a Site, 'building' a Building, 'zone' a Zone, 'unit' a piece of equipment. Suppression
//   reaches every finding under the target, so a scope that disagrees with the target would
//   silence more, or less, than the person meant. Returns violations; zero rows means pass.
// returns:
//   feedback: Id of the note.
//   scope: Its scope.
//   targets: Ids of what it is ABOUT (at most 3 listed).
//   target_label: Primary label of its only target, or null.
// ---
MATCH (f:Feedback)
WITH f, COLLECT { MATCH (f)-[:ABOUT]->(t) RETURN t ORDER BY t.id LIMIT 3 } AS targets
WITH f, targets, targets[0] AS t
WHERE size(targets) <> 1
   OR NOT coalesce(
        CASE f.scope
          WHEN 'site' THEN t:Site
          WHEN 'building' THEN t:Building
          WHEN 'zone' THEN t:Zone
          WHEN 'unit' THEN t:CoolingPlant OR t:ETS OR t:Chiller OR t:ThermalStorage OR t:AHU OR t:VAV
            OR t:FCU OR t:MAU OR t:Equipment
        END, false)
RETURN f.id AS feedback, f.scope AS scope, [x IN targets | x.id] AS targets,
       CASE WHEN size(targets) = 1 THEN t.primary_label END AS target_label
LIMIT 100
