// ---
// id: mv_anomalies
// title: Unexplained energy, meter by meter and day by day
// description: >
//   The days a meter used more than its baseline explains: each Anomaly (a finding of the
//   unexplained_energy rule) with its size, the band it fell outside of and how sure the
//   detector is. The size is kWh of electricity first (a chilled-water meter's excess is
//   thermal energy restated as plant electricity at the factor M&V uses) with the meter's own
//   unit beside it. Newest day first. An anomaly is a day above the conformal band for two days
//   running, or a CUSUM drift; it is not a diagnosis, so follow it with agent_meter_subtree.
//   Quote `simulated` with every number: on the campus twin the data are simulated.
// params:
//   meter:
//     type: string?
//     description: Meter id, or null for every meter.
//   since:
//     type: date?
//     description: First local date (YYYY-MM-DD), or null.
//   until:
//     type: date?
//     description: Last local date (YYYY-MM-DD), or null.
//   limit:
//     type: int
//     range: [1, 500]
//     description: Maximum number of anomalies to return.
// returns:
//   anomaly: Anomaly id (A-<meter>-<day>).
//   meter: Meter id.
//   meter_kind: chilledwater or electricity.
//   day: The local day.
//   residual_kwh: Actual minus expected, kWh of electricity.
//   residual_native: The same in the meter's own unit.
//   native_unit: kWh_th or kWh.
//   expected_kwh: What the baseline explained that day, kWh of electricity.
//   band_lo: Lower edge of the conformal band on the residual, kWh of electricity.
//   band_hi: Upper edge; a residual above it is outside the band.
//   cusum: CUSUM statistic that day, in standard deviations (over 8 is a drift alarm).
//   confidence: One minus the conformal p-value of the day, 0 to 1.
//   raised_by: band, cusum or both.
//   status: open when the meter was still being flagged at the end of the data, else closed.
//   simulated: True when the meter's data are simulated.
// ---
MATCH (a:Anomaly)-[:ON_METER]->(m:Meter)
WHERE ($meter IS NULL OR m.id = $meter)
  AND ($since IS NULL OR a.day >= date($since))
  AND ($until IS NULL OR a.day <= date($until))
RETURN a.id AS anomaly,
       m.id AS meter,
       m.kind AS meter_kind,
       a.day AS day,
       a.residual_kwh AS residual_kwh,
       a.residual_native AS residual_native,
       a.native_unit AS native_unit,
       a.expected_kwh AS expected_kwh,
       a.band_lo AS band_lo,
       a.band_hi AS band_hi,
       a.cusum AS cusum,
       a.confidence AS confidence,
       a.raised_by AS raised_by,
       a.status AS status,
       a.simulated AS simulated
ORDER BY a.day DESC, a.id
LIMIT $limit
