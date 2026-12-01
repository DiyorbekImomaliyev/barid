// ---
// id: check_primary_label
// title: Every node names its most specific label in primary_label
// description: >
//   Label order is not stable on a node with two labels, so no query may read labels(n)[0];
//   it reads primary_label instead. That is one of the node's own labels, never the umbrella
//   Finding or Addressable, and GuestRoom rather than Room for a guest room. Returns
//   violations; zero rows means pass.
// returns:
//   node: Id of the node, or null when it has none.
//   labels: Its labels.
//   primary_label: Its primary_label, or null.
// ---
MATCH (n)
WHERE n.primary_label IS NULL
   OR NOT n.primary_label IN labels(n)
   OR n.primary_label IN ['Finding', 'Addressable']
   OR (n:GuestRoom AND n.primary_label <> 'GuestRoom')
RETURN n.id AS node, labels(n) AS labels, n.primary_label AS primary_label
LIMIT 100
