// What a person can search for, with the words they would search it by: the rows
// barid.agent.search.write_entries turns into SearchEntry nodes.
//
// One row per inbox card, piece of equipment (plant, thermal storage, ETS, AHU, FCU, VAV,
// fresh-air unit, riser), finding, room and rule, with its words: ids, names, numbers, uses,
// codes, titles, the first 200 characters of a finding's note, a rule's symptom and causes, a
// card's summary and action. A room carries the name of its floor, so 'level 12' finds it
// (rooms are read from their floors, so a room on no floor is left out), and a finding the id
// and name of what it is on. Notes are not read here: agent_search reads their words through
// their own index, so a note is found as soon as it is written.
//
// Columns: kind (card, equipment, finding, room or rule), id (the node's), label (its primary
// label), title (what to show for it) and text (the words it is searched by).
WITH COLLECT { MATCH (e:AHU) RETURN e ORDER BY e.id LIMIT 500 }
     + COLLECT { MATCH (e:Collection) RETURN e ORDER BY e.id LIMIT 100 }
     + COLLECT { MATCH (e:CoolingPlant) RETURN e ORDER BY e.id LIMIT 100 }
     + COLLECT { MATCH (e:ETS) RETURN e ORDER BY e.id LIMIT 100 }
     + COLLECT { MATCH (e:FCU) RETURN e ORDER BY e.id LIMIT 2000 }
     + COLLECT { MATCH (e:MAU) RETURN e ORDER BY e.id LIMIT 100 }
     + COLLECT { MATCH (e:ThermalStorage) RETURN e ORDER BY e.id LIMIT 100 }
     + COLLECT { MATCH (e:VAV) RETURN e ORDER BY e.id LIMIT 2000 } AS units
WITH COLLECT {
         MATCH (c:InboxItem)
         RETURN {kind: 'card', id: c.id, label: c.primary_label, title: c.title,
                 text: c.title + ' ' + coalesce(c.summary, '') + ' ' + coalesce(c.place, '') + ' '
                       + coalesce(c.recommended_action, '')} AS d
         ORDER BY d.id LIMIT 2000
       }
     + [e IN units | {kind: 'equipment', id: e.id, label: e.primary_label, title: coalesce(e.name, e.id),
                      text: e.id + ' ' + coalesce(e.name, '') + ' ' + coalesce(e.brick_class, '')}]
     + COLLECT {
         MATCH (f:Fault)-[:ON]->(e)
         RETURN {kind: 'finding', id: f.id, label: f.primary_label, title: f.title + ' on ' + e.id,
                 text: f.code + ' ' + f.title + ' ' + coalesce(f.rule_id, '') + ' ' + coalesce(f.diagnosis, '')
                       + ' ' + f.status + ' ' + coalesce(f.severity_level, '') + ' ' + e.id + ' '
                       + coalesce(e.name, '') + ' ' + left(coalesce(f.note, ''), 200)} AS d
         ORDER BY d.id LIMIT 5000
       }
     + COLLECT {
         MATCH (f:Floor)-[:HAS_ZONE]->(:Zone)-[:HAS_ROOM]->(r:Room)
         WITH r, collect(DISTINCT f.name) AS floors
         RETURN {kind: 'room', id: r.id, label: r.primary_label, title: coalesce(r.name, r.id),
                 text: r.id + ' ' + coalesce(r.name, '') + ' ' + coalesce(r.number, '') + ' '
                       + coalesce(r.use, '') + ' ' + coalesce(r.room_type, '') + ' '
                       + coalesce(r.brick_class, '') + reduce(s = '', n IN floors | s + ' ' + n)} AS d
         ORDER BY d.id LIMIT 2000
       }
     + COLLECT {
         MATCH (r:Rule)
         RETURN {kind: 'rule', id: r.id, label: r.primary_label, title: r.title,
                 text: r.id + ' ' + coalesce(r.code, '') + ' ' + r.title + ' ' + coalesce(r.phrase, '') + ' '
                       + coalesce(r.symptom, '') + ' ' + coalesce(r.diagnosis, '') + ' '
                       + coalesce(r.equipment_class, '') + reduce(s = '', c IN coalesce(r.causes, []) | s + ' ' + c)} AS d
         ORDER BY d.id LIMIT 200
       } AS documents
UNWIND documents AS d
RETURN d.kind AS kind, d.id AS id, d.label AS label, d.title AS title, d.text AS text
LIMIT 20000
