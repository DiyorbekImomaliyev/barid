// ---
// id: agent_fault_severity
// title: Rule-derived severity of the faults a diagnosis cites
// description: >
//   The harness copies each finding's severity from here, so a model never assigns one: for
//   every cited fault id that exists, its severity score and level as the rule engine wrote
//   them, its rule, status and equipment. Ids that do not exist return no row.
// audience: harness
// params:
//   ids: List of Fault ids.
// returns:
//   fault: Fault id.
//   severity: Severity score in [0, 1].
//   severity_level: low, medium, high or critical.
//   rule: Rule id.
//   status: open or resolved.
//   equipment: Id of the equipment or zone the fault is on.
// ---
UNWIND $ids AS id
MATCH (f:Fault {id: id})-[:ON]->(eq)
RETURN f.id AS fault,
       f.severity AS severity,
       f.severity_level AS severity_level,
       f.rule_id AS rule,
       f.status AS status,
       eq.id AS equipment
ORDER BY fault
LIMIT 500
