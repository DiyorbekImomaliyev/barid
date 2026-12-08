# Three queries to run in the Aura console

Read-only, on the pushed portfolio store (simulated data). Paste one at a time into the
Query tab of the instance's console; each returns the rows below.

## 1. The two sites side by side, each with the site store that holds its detail

```cypher
MATCH (s:Site)-[:DETAILED_IN]->(st:SiteStore)
MATCH (b:Building)-[:LOCATED_AT]->(s)
OPTIONAL MATCH (b)-[f:FLAGGED_BY]->(:Rule)
WITH s, st, b, sum(f.open_findings) AS still_open
RETURN s.id AS site, st.id AS site_store, s.simulated AS simulated, count(b) AS buildings,
       sum(still_open) AS open_findings
ORDER BY site
```

| site | site_store | simulated | buildings | open_findings |
|---|---|---|---|---|
| QA-DOH | qa-doh-campus | true | 4 | 5 |
| QA-DOH-HOTEL | qa-doh-hotel | true | 1 | 100 |

## 2. Which rule wastes the most electricity across the sites (open findings priced a year ahead)

```cypher
MATCH (s:Site)<-[:LOCATED_AT]-(b:Building)-[f:FLAGGED_BY]->(r:Rule)
WHERE f.open_kwh_per_year IS NOT NULL
WITH r, s, sum(f.open_findings) AS still_open, sum(f.open_kwh_per_year) AS kwh
ORDER BY r.id, s.id
WITH r, collect(s.id) AS sites, sum(still_open) AS open_findings, sum(kwh) AS kwh
RETURN r.id AS rule, sites, open_findings, round(kwh, 1) AS open_kwh_per_year
ORDER BY open_kwh_per_year DESC, rule
LIMIT 5
```

| rule | sites | open_findings | open_kwh_per_year |
|---|---|---|---|
| ahu_cooling_on_weekend | ["QA-DOH"] | 1 | 9943.1 |
| zone_too_cold | ["QA-DOH"] | 1 | 3732.1 |
| guest_room_rented_setback | ["QA-DOH-HOTEL"] | 71 | 3003.2 |

## 3. Where the same cause repeats: causes the rules found at more than one site

```cypher
MATCH (s:Site)<-[:LOCATED_AT]-(:Building)-[f:FLAGGED_BY]->(:Rule)-[:DIAGNOSES]->(c:Cause)
WITH c, s, sum(f.findings) AS findings, sum(f.open_findings) AS still_open
ORDER BY c.id, s.id
WITH c, collect(s.id) AS sites, sum(findings) AS findings, sum(still_open) AS open_findings
WHERE size(sites) > 1
RETURN c.id AS cause, sites, findings, open_findings
ORDER BY findings DESC, cause
```

| cause | sites | findings | open_findings |
|---|---|---|---|
| schedule | ["QA-DOH", "QA-DOH-HOTEL"] | 6 | 1 |
| low_delta_t | ["QA-DOH", "QA-DOH-HOTEL"] | 3 | 1 |
