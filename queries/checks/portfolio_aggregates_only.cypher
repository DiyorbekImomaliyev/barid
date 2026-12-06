// ---
// id: check_portfolio_aggregates_only
// title: A portfolio store holds nothing below building level
// description: >
//   A portfolio store (one with a SiteStore node) is what an owner shares beyond a site: sites,
//   buildings, plants and transfer stations, rules and causes, months and site-wide events,
//   measured interventions and outcomes, and the store links. A floor, zone, room, unit, point,
//   meter, stay, finding, card or ledger node, or a relationship that joins them, belongs in the
//   site store; one found in a portfolio is reported. Silent on every other store. Returns
//   violations; zero rows means pass.
// returns:
//   element: Id of the node, or the relationship type.
//   labels: The node's labels, or null for a relationship.
// ---
MATCH (:SiteStore)
WITH count(*) AS portfolio WHERE portfolio > 0
MATCH (n)
WHERE any(label IN labels(n) WHERE NOT label IN ['Addressable', 'Bundle', 'SiteStore', 'Site', 'Building',
        'CoolingPlant', 'ETS', 'Rule', 'Cause', 'Month', 'Event', 'Intervention', 'MeasuredOutcome'])
RETURN n.id AS element, labels(n) AS labels
LIMIT 100
UNION ALL
MATCH (:SiteStore)
WITH count(*) AS portfolio WHERE portfolio > 0
MATCH ()-[r]->()
WHERE NOT type(r) IN ['LOCATED_AT', 'DETAILED_IN', 'SUPPLIES_ETS', 'SERVES_BUILDING', 'RUNS', 'DIAGNOSES',
        'FLAGGED_BY', 'USED', 'AFFECTS', 'DURING', 'APPLIED_TO', 'ADDRESSES', 'VERIFIED_BY']
RETURN DISTINCT type(r) AS element, null AS labels
LIMIT 100
