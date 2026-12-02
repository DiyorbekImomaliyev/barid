// ---
// id: web_day_shapes
// title: The hourly load shape of a few day profiles
// description: >
//   For each DayProfile id given, the share of the day's chilled-water energy in each local
//   hour (24 values that sum to 1) and its peak hour's energy. Ask Barid draws them as small
//   profiles beside the days agent_similar_days finds alike. Ids that do not exist return no row.
// params:
//   days:
//     type: strings
//     description: DayProfile ids, '<meter>:<YYYY-MM-DD>'.
// returns:
//   day: DayProfile id.
//   building: The building whose meter it is.
//   shape: Share of the day's energy in each local hour, 0 to 23.
//   peak_kwh: Energy in the busiest hour, kWh thermal.
// ---
UNWIND $days AS id
WITH DISTINCT id
MATCH (d:DayProfile {id: id})
RETURN d.id AS day,
       d.building AS building,
       [x IN toFloatList(d.shape) | round(x, 4)] AS shape,
       d.peak_kwh AS peak_kwh
ORDER BY day
LIMIT 50
