// ---
// id: web_explore_rules
// title: The fault detection rules, with their symptom, causes and source in words
// description: >
//   Every detection rule of the site, by id, with its stored properties: what it looks for, the
//   likely causes, the equipment class it runs on and where the rule comes from.
// returns:
//   props: The rule's stored properties.
// ---
MATCH (r:Rule)
RETURN properties(r) AS props
ORDER BY r.id
LIMIT 1000
