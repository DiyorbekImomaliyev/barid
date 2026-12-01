// ---
// id: agent_expected_use
// title: Expected use of a room, zone, floor or building over a window - one contract for campus and hotel
// description: >
//   What each room was expected to be used for, interval by interval, in the site's local time,
//   so a rule or the agent asks the same question of a lecture hall, a ballroom and a guest room.
//   Campus rooms: each class of the timetable on the days it runs (regular slots outside Ramadan
//   and Ramadan slots inside it, summer courses in summer terms only, none on a campus closure
//   day), and every closure day as closed. Function rooms: each booking (banquet, conference,
//   wedding). Guest rooms: each stay from check-in to check-out and each out-of-order block, as
//   the hotel's property-management system states them; inside the room's known nights the time
//   between them is vacant, or arrival from midnight to check-in on a day a guest is due. Outside
//   a guest room's known nights its state is unknown and has no row. Whether a rented room is
//   occupied is not expected use: its occupancy point says, so the rented_occupied and
//   rented_unoccupied modes of ASHRAE 90.1-2019 addendum bk (a reference standard) come from that
//   point, not from here. Check-in and check-out are the building's check_in_min and
//   check_out_min, 15:00 and 12:00 when it states none. Time with no row has no class, booking or
//   stay stated for it.
// params:
//   space:
//     type: string
//     description: Room, Zone, Floor or Building id.
//   since:
//     type: date
//     example: '2025-03-01'
//     description: First local date (YYYY-MM-DD).
//   until:
//     type: date
//     example: '2025-03-01'
//     description: Last local date (YYYY-MM-DD).
//   limit:
//     type: int
//     range: [1, 500]
//     description: Maximum number of rows to return.
// returns:
//   space: The room the row is about (the space itself, or a room of the zone, floor or building given).
//   starts_at: Local date-time the interval begins (ISO 8601, no offset), clipped to the window.
//   ends_at: Local date-time the interval ends (not part of it), clipped to the window.
//   expected_people: Course enrolment, booking attendance or the stay's head count; 0 when
//     nobody is expected; null when the source states no count.
//   state: scheduled, closed, booked, rented, arrival, vacant or out_of_order.
//   source: timetable, calendar, booking or pms.
//   ref: The Course, Event or RoomStay id that states it (the stay due, for arrival); null for vacant.
// ---
MATCH (x:Addressable {id: $space})
WHERE x:Room OR x:Zone OR x:Floor OR x:Building
MATCH (x) (()-[:HAS_FLOOR|HAS_ZONE|HAS_ROOM]->()){0,3} (r:Room)
MATCH (r)<-[:HAS_ROOM]-(:Zone)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(b:Building)-[:LOCATED_AT]->(site:Site)
WITH DISTINCT r, b, site,
     localdatetime({date: date($since)}) AS ws,
     localdatetime({date: date($until) + duration({days: 1})}) AS we
WITH r, b, site, ws, we, EXISTS { (r)<-[:SCHEDULED_IN]-(:Course) } AS taught
UNWIND CASE WHEN taught THEN range(0, duration.inDays(date(ws), date(we)).days - 1) ELSE [null] END AS i
WITH r, b, site, ws, we, CASE WHEN i IS NOT NULL THEN date(ws) + duration({days: i}) END AS day
WITH r, b, site, ws, we, day,
     CASE WHEN day IS NULL THEN false ELSE NOT EXISTS {
       MATCH (e:Event {kind: 'holiday'})-[:AFFECTS]->(site) WHERE e.first_day <= day AND e.last_day >= day
     } END AS open
WITH r, b, site, ws, we, day, open,
     CASE WHEN open THEN EXISTS {
       MATCH (e:Event {kind: 'ramadan'})-[:AFFECTS]->(site) WHERE e.first_day <= day AND e.last_day >= day
     } END AS ramadan,
     CASE WHEN open THEN EXISTS {
       MATCH (e:Event {kind: 'academic_term', term_kind: 'regular'})-[:AFFECTS]->(site)
       WHERE e.first_day <= day AND e.last_day >= day
     } END AS regular_term,
     CASE WHEN open THEN EXISTS {
       MATCH (e:Event {kind: 'academic_term', term_kind: 'summer'})-[:AFFECTS]->(site)
       WHERE e.first_day <= day AND e.last_day >= day
     } END AS summer_term
OPTIONAL MATCH (r)<-[s:SCHEDULED_IN]-(c:Course)
WHERE open AND s.dow = day.dayOfWeek
  AND (s.regime IS NULL OR (s.regime = 'ramadan') = ramadan)
  AND (c.summer IS NULL OR CASE WHEN c.summer THEN summer_term ELSE regular_term END)
WITH r, b, site, ws, we, collect(CASE WHEN s IS NOT NULL THEN {
       a: localdatetime({date: day}) + duration({minutes: s.start_min}),
       z: localdatetime({date: day}) + duration({minutes: s.end_min}),
       people: c.enrolment, state: 'scheduled', source: 'timetable', ref: c.id
     } END) AS classes
OPTIONAL MATCH (site)<-[:AFFECTS]-(e:Event {kind: 'holiday'})
WHERE e.first_day < date(we) AND e.last_day >= date(ws)
WITH r, b, ws, we, classes, collect(CASE WHEN e IS NOT NULL THEN {
       a: CASE WHEN e.first_day < date(ws) THEN ws ELSE localdatetime({date: e.first_day}) END,
       z: CASE WHEN e.last_day >= date(we) THEN we ELSE localdatetime({date: e.last_day + duration({days: 1})}) END,
       people: 0, state: 'closed', source: 'calendar', ref: e.id
     } END) AS closures
OPTIONAL MATCH (r)<-[:BOOKS]-(e:Event)
WHERE e.first_day < date(we) AND e.last_day >= date(ws)
  AND localdatetime({datetime: e.start}) < we AND localdatetime({datetime: e.end}) > ws
WITH r, b, ws, we, classes, closures, collect(CASE WHEN e IS NOT NULL THEN {
       a: CASE WHEN localdatetime({datetime: e.start}) < ws THEN ws ELSE localdatetime({datetime: e.start}) END,
       z: CASE WHEN localdatetime({datetime: e.end}) > we THEN we ELSE localdatetime({datetime: e.end}) END,
       people: e.attendance, state: 'booked', source: 'booking', ref: e.id
     } END) AS bookings
WITH r, b, ws, we, classes + closures + bookings AS stated
OPTIONAL MATCH (r)<-[:IN_ROOM]-(s:RoomStay)
WHERE r:GuestRoom AND s.arrive < date(we) AND s.depart >= date(ws)
WITH r, ws, we, stated, coalesce(b.check_in_min, 900) AS cin, coalesce(b.check_out_min, 720) AS cout,
     collect(s) AS stays
WITH r, ws, we, stated, [s IN stays | {
       id: s.id, status: s.status, guests: s.guests, arrive: s.arrive,
       a: localdatetime({date: s.arrive}) + duration({minutes: CASE s.status WHEN 'rented' THEN cin ELSE 0 END}),
       z: localdatetime({date: s.depart}) + duration({minutes: CASE s.status WHEN 'rented' THEN cout ELSE 0 END})
     }] AS iv,
     CASE WHEN r.stays_from IS NULL OR r.stays_from <= date(ws) THEN ws
          ELSE localdatetime({date: r.stays_from}) END AS lo,
     CASE WHEN r.stays_until IS NULL THEN null
          WHEN r.stays_until + duration({days: 1}) >= date(we) THEN we
          ELSE localdatetime({date: r.stays_until + duration({days: 1})}) END AS hi
WITH r, ws, we, stated, iv, lo, hi, [x IN iv WHERE hi IS NOT NULL AND x.a < hi AND x.z > lo | {
       id: x.id, status: x.status, arrive: x.arrive,
       a: CASE WHEN x.a < lo THEN lo ELSE x.a END, z: CASE WHEN x.z > hi THEN hi ELSE x.z END
     }] AS known
WITH r, ws, we, stated, iv, hi, [x IN known | {
       g0: reduce(m = lo, y IN [y IN known WHERE y.a < x.a] | CASE WHEN y.z > m THEN y.z ELSE m END),
       g1: x.a, due: x
     }] + [{g0: reduce(m = lo, y IN known | CASE WHEN y.z > m THEN y.z ELSE m END), g1: hi, due: null}] AS gaps
WITH r, ws, we, stated, iv, [g IN gaps WHERE hi IS NOT NULL AND g.g0 < g.g1 | {
       g0: g.g0, g1: g.g1, due: CASE WHEN g.due.status = 'rented' THEN g.due.id END,
       cut: CASE WHEN g.due IS NULL OR g.due.status <> 'rented' THEN g.g1
                 WHEN localdatetime({date: g.due.arrive}) > g.g0 THEN localdatetime({date: g.due.arrive})
                 ELSE g.g0 END
     }] AS gaps
UNWIND stated
     + [x IN iv WHERE x.a < we AND x.z > ws | {
         a: CASE WHEN x.a < ws THEN ws ELSE x.a END, z: CASE WHEN x.z > we THEN we ELSE x.z END,
         people: CASE x.status WHEN 'rented' THEN x.guests ELSE 0 END, state: x.status, source: 'pms', ref: x.id
       }]
     + [g IN gaps WHERE g.g0 < g.cut | {a: g.g0, z: g.cut, people: 0, state: 'vacant', source: 'pms', ref: null}]
     + [g IN gaps WHERE g.cut < g.g1 | {a: g.cut, z: g.g1, people: 0, state: 'arrival', source: 'pms', ref: g.due}]
     AS row
RETURN r.id AS space,
       toString(row.a) AS starts_at,
       toString(row.z) AS ends_at,
       row.people AS expected_people,
       row.state AS state,
       row.source AS source,
       row.ref AS ref
ORDER BY space, starts_at, state, ref
LIMIT $limit
