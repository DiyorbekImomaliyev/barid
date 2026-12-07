// ---
// id: agent_whatif_preview
// title: The twin preview behind a card, a work order or a decision
// description: >
//   What the twin said a fix would do before anyone decided on it: the TwinPreview nodes that
//   PREVIEW the card or intervention `id` names, or the cards of the work order it names; for
//   a decision, the previews of the card it decides or the intervention it authorises, made
//   on or before the day of the decision. A preview is a simulation, never a measurement:
//   `simulated` is always true, `kwh` is the twin's electricity over the window, and what was
//   measured after the fact is the intervention's Outcome.
// params:
//   id:
//     type: string
//     description: Card, work order (WO-... or INT-...), intervention (I1) or decision id.
//   limit:
//     type: int
//     range: [1, 500]
//     description: Maximum number of rows to return.
// returns:
//   preview: TwinPreview id.
//   target: Id of the card or intervention it previews.
//   decision: The decision `id` names, or null.
//   as_of: Day the preview was made on; no weather after it was used.
//   window_start: First day of the window simulated.
//   window_end: Last day of the window simulated.
//   remedy: What the twin did to fix it.
//   verdict: pass, refused (by the comfort guard), no_change or not_modelled.
//   reason: The verdict in one or two sentences.
//   kwh: Electricity the fix avoids over the window on the central weather, kWh (twin preview).
//   kwh_low: Lowest of the weather runs, kWh.
//   kwh_high: Highest of the weather runs, kWh.
//   comfort_hours_before: Occupied hours out of the comfort band in the scope, without the fix.
//   comfort_hours_after: The same with the fix.
//   humid_hours_before: Hours above the humidity cap summed over the guest rooms in the scope, without the fix; null where no cap applies (the campus).
//   humid_hours_after: The same with the fix.
//   refused_zones: Zones the comfort guard refused the fix for.
//   simulated: Always true.
// ---
OPTIONAL MATCH (d:Decision {id: $id})-[:DECIDES|AUTHORISES]->(s)
WITH d, collect(s.id) AS decided
MATCH (p:TwinPreview)-[:PREVIEWS]->(t)
WHERE CASE
        WHEN d IS NULL THEN t.id = $id OR t.work_order = $id OR t.work_order_shown = $id
        ELSE t.id IN decided AND p.as_of <= date(d.at)
      END
RETURN p.id AS preview,
       t.id AS target,
       d.id AS decision,
       p.as_of AS as_of,
       p.window_start AS window_start,
       p.window_end AS window_end,
       p.remedy AS remedy,
       p.verdict AS verdict,
       p.reason AS reason,
       p.kwh AS kwh,
       p.kwh_low AS kwh_low,
       p.kwh_high AS kwh_high,
       p.comfort_hours_before AS comfort_hours_before,
       p.comfort_hours_after AS comfort_hours_after,
       p.humid_hours_before AS humid_hours_before,
       p.humid_hours_after AS humid_hours_after,
       p.refused_zones AS refused_zones,
       p.simulated AS simulated
ORDER BY as_of DESC, preview
LIMIT $limit
