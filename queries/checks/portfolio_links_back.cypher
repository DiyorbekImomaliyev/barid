// ---
// id: check_portfolio_links_back
// title: Every portfolio aggregate leads back to the site store that holds its detail
// description: >
//   In a portfolio store each Site is DETAILED_IN exactly one SiteStore (whose id is the
//   registry id of the site store), each Building is LOCATED_AT exactly one Site, every
//   transfer station serves a building, every measured intervention was applied in a building,
//   and every SiteStore details a site. Then any portfolio answer can be followed into the site
//   store by the ids it returns. Silent on site stores, which have no SiteStore. Returns
//   violations; zero rows means pass.
// returns:
//   node: Id of the node.
//   problem: What link it lacks.
// ---
MATCH (s:Site)
WHERE COUNT { (s)-[:DETAILED_IN]->(:SiteStore) } <> 1 AND EXISTS { (:SiteStore) }
RETURN s.id AS node, 'a site must be DETAILED_IN exactly one SiteStore' AS problem
LIMIT 100
UNION ALL
MATCH (st:SiteStore)
WHERE NOT EXISTS { (:Site)-[:DETAILED_IN]->(st) }
RETURN st.id AS node, 'a SiteStore must detail a site' AS problem
LIMIT 100
UNION ALL
MATCH (b:Building)
WHERE COUNT { (b)-[:LOCATED_AT]->(:Site) } <> 1 AND EXISTS { (:SiteStore) }
RETURN b.id AS node, 'a building must be LOCATED_AT exactly one site' AS problem
LIMIT 100
UNION ALL
MATCH (e:ETS)
WHERE NOT EXISTS { (e)-[:SERVES_BUILDING]->(:Building) } AND EXISTS { (:SiteStore) }
RETURN e.id AS node, 'a transfer station must serve a building' AS problem
LIMIT 100
UNION ALL
MATCH (i:Intervention)
WHERE NOT EXISTS { (i)-[:APPLIED_TO]->(:Building) } AND EXISTS { (:SiteStore) }
RETURN i.id AS node, 'a measured intervention must be APPLIED_TO a building' AS problem
LIMIT 100
