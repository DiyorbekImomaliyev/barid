// ---
// id: check_portfolio_tallies
// title: The portfolio's counts and kWh add up
// description: >
//   A building FLAGGED_BY a rule counts at least one finding, no more open findings than
//   findings, no more open cards than open findings (a card stands for one or more) and no more
//   cards still to decide than open cards; its first day
//   is not after its last, and its priced kWh a year is null without an open card and never
//   negative. A building that USED a month has non-negative energy, kwh = building_kwh +
//   cooling_kwh, cooling_kwh = cooling_kwh_th at its site's plant_kw_per_tr (3.51685284 kWh_th
//   per TR-hour, barid.mv.impact), each to the 0.1 kWh rounding, and at most one reading an hour
//   of the month. Only portfolio stores have these edges. Returns violations; zero rows means
//   pass.
// returns:
//   building: Building id.
//   other: The rule or month id.
//   problem: What does not add up.
// ---
MATCH (b:Building)-[f:FLAGGED_BY]->(r:Rule)
WHERE f.findings < 1 OR f.open_findings < 0 OR f.open_findings > f.findings
   OR f.open_cards < 0 OR f.open_cards > f.open_findings OR f.first_day > f.last_day
   OR f.cards_to_decide < 0 OR f.cards_to_decide > f.open_cards
   OR f.open_kwh_per_year < 0 OR (f.open_cards = 0 AND f.open_kwh_per_year IS NOT NULL)
RETURN b.id AS building, r.id AS other, 'findings, open findings, cards or priced kWh out of range' AS problem
LIMIT 100
UNION ALL
MATCH (s:Site)<-[:LOCATED_AT]-(b:Building)-[u:USED]->(m:Month)
WHERE u.building_kwh < 0 OR u.cooling_kwh_th < 0
   OR abs(u.kwh - u.building_kwh - u.cooling_kwh) > 0.15
   OR abs(u.cooling_kwh - u.cooling_kwh_th * s.plant_kw_per_tr / 3.51685284) > 0.15
   OR u.hours < 1 OR u.hours > 24 * m.days
RETURN b.id AS building, m.id AS other, 'energy does not add up' AS problem
LIMIT 100
