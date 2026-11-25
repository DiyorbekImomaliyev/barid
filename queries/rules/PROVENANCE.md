# Where the fault-detection rules come from

Every rule in this folder has two halves: a Cypher binding query (`<rule_id>.cypher`) that finds the equipment and points a rule needs through the graph, and a condition in `src/barid/fdd/rules.py` that judges the bound series. This file says where each condition comes from. The descriptions are in our own words.

## Sources

- **APAR**: House, J. M., Vaezi-Nejad, H. and Whitcomb, J. M. (2001). *An expert rule set for fault detection in air-handling units.* ASHRAE Transactions 107(1). APAR (AHU Performance Assessment Rules) sorts an air handler's samples into operating modes from its valve and damper commands, and judges each mode by temperature and outdoor-air balances that should hold in that mode.
- **NISTIR 7365**: Schein, J. (2006). *Results from Field Testing of Air Handling Unit and Variable Air Volume Box Fault Detection Tools.* National Institute of Standards and Technology. A work of the US government. We take APAR's rule numbering, its operating modes and the recommended parameters of its Table 4.1 from it: temperature tolerance 2.0 °C, valve and damper tolerance 0.02, outdoor-air fraction tolerance 0.3, a 90 min start-up delay, a 60 min mode-switch delay and fan heat of 1.1 °C.
- **Barid**: rules we wrote from first principles, or from what the graph knows about the building (timetable, calendar, design values). They reuse APAR's tolerances where a tolerance of the same kind is needed, and add a 60 min persistence before any episode becomes an alarm.

ASHRAE Guideline 36 is not a source: no text, table or sequence from it is reproduced here, in the rules or in their reports.

The thresholds are fixed in `src/barid/fdd/config.py` and were set before any score was computed. Nothing was fitted to the LBNL files (`reports/fdd/lbnl_eval.md`) or to the campus twin (`reports/fdd/campus_scenarios.md`).

## Which points a rule accepts

A binding query accepts, per role, the Brick classes the rule was written for, and a few more that Brick's own semantics justify. A `Discharge_Fan` part is a `Supply_Fan` (its subclass). A plain `Fan` part counts as the supply fan only when its own air path (`brick:feeds`) reaches a terminal unit or a zone. A valve on a `Chilled_Water_Valve` or `Cooling_Valve` part belongs to the cooling coil, and heating valves work the same way. `Cooling_Command` ("controls the amount of cooling to be delivered, typically as a proportion of total cooling output") is the cooling control signal APAR reads. The rules that use that signal accept it when there is no valve command. The two valve-feedback rules do not, because they compare a valve's command with that valve's position. The table and its reasons are in `src/barid/fdd/roles.py`, and `tests/fdd/test_roles.py` holds every AHU query to it. Nothing else is stretched: a pressure or airflow sensor is not a fan status. `reports/twin/brick_coverage.md` reports, per dataset and rule, how many AHUs a rule can run on before and after these extensions, and what each rule lacks where it cannot.

## Rules

| Rule | Code | Source | Equipment |
|---|---|---|---|
| `ahu_sat_high_cooling_saturated` | APAR-R19 | APAR R13 and R19 | AHU |
| `ahu_sat_below_mat_valve_closed` | APAR-R1-R7L | APAR R1 and R7 (low side) | AHU |
| `ahu_sat_above_mat_coil_off` | APAR-R7H | APAR R7 (high side) | AHU |
| `ahu_oa_fraction_off_minimum` | APAR-R2-R18 | APAR R2 and R18 | AHU |
| `ahu_mat_not_oat_full_economizer` | APAR-R10 | APAR R10 | AHU |
| `ahu_mat_outside_oa_ra_range` | APAR-R26-R27 | APAR R26 and R27 | AHU |
| `ahu_fan_on_unoccupied` | SCHED-FAN | Barid, with APAR's occupancy gating turned round | AHU |
| `ahu_cooling_valve_not_closing` | FB-CCV-CLOSE | Barid (actuator feedback) | AHU |
| `ahu_cooling_valve_not_tracking` | FB-CCV-TRACK | Barid (actuator feedback) | AHU |
| `ahu_oa_damper_feedback_mismatch` | FB-OAD | Barid (actuator feedback) | AHU |
| `zone_too_cold` | ZONE-COLD | Barid, with APAR's temperature tolerance | Zone |
| `vav_damper_feedback_mismatch` | FB-VAV | Barid (actuator feedback) | VAV |
| `ets_low_delta_t` | DC-LOWDT | Barid (district-cooling practice) | ETS |
| `zone_overcooled_unscheduled` | CTX-UNSCHED | Barid (graph: timetable, terms, Ramadan) | Zone |
| `ahu_cooling_on_weekend` | CTX-WEEKEND | Barid (graph: operating schedule, calendar and timetable) | AHU |
| `ahu_cooling_ramadan_offhours` | CTX-RAMADAN | Barid (graph: operating schedule, calendar and timetable) | AHU |

### APAR rules

All six are judged only on settled samples: the fan has run for the start-up delay and the unit has kept its operating mode for the mode-switch delay, so transients after a start or a change of mode are never reported.

- **`ahu_sat_high_cooling_saturated`**. In the mechanical-cooling modes, the supply air stays more than the temperature tolerance above its setpoint while the cooling valve is commanded fully open (within the valve tolerance). The coil is doing all it can and still falls short: lost capacity, a fouled coil, or chilled water that is too warm. We report the setpoint shortfall only while the valve is saturated, because a valve at 100 % with supply air on setpoint is not a fault.
- **`ahu_sat_below_mat_valve_closed`**. With the cooling coil off (heating or free cooling), supply air should be mixed air plus fan heat. Supply air more than the tolerance below that means air is being cooled by a coil that is supposed to be shut: a leaking or stuck valve, or a biased sensor.
- **`ahu_sat_above_mat_coil_off`**. In free cooling (outdoor-air damper modulating, both coils off), supply air should not be warmer than mixed air plus fan heat by more than the tolerance. When it is, either the supply or the mixed-air sensor reads wrong, or a heating coil is passing heat.
- **`ahu_oa_fraction_off_minimum`**. While the damper sits at its minimum position (heating, or mechanical cooling at minimum outdoor air), the outdoor-air fraction computed from the mixed, return and outdoor temperatures should be near the design minimum. It is judged only when outdoor and return air differ by at least APAR's minimum spread, since the fraction is meaningless when they are close. A large gap points at a damper that is stuck, mis-linked or mis-commissioned.
- **`ahu_mat_not_oat_full_economizer`**. In mechanical cooling with the outdoor-air damper fully open, the unit takes in only outdoor air, so mixed air should equal outdoor air within the tolerance. A difference means return air is leaking in or a temperature sensor is off.
- **`ahu_mat_outside_oa_ra_range`**. In any mode, mixed air is a blend of outdoor and return air and cannot be colder than the colder of the two or warmer than the warmer, beyond the tolerance. When it is, one of the three sensors is wrong.

### Barid rules

- **`ahu_fan_on_unoccupied`**. APAR uses the occupancy signal to decide when to start judging; we use it the other way round. The supply fan runs while the controller itself reports the system unoccupied.
- **`ahu_cooling_valve_not_closing`**, **`ahu_cooling_valve_not_tracking`**, **`ahu_oa_damper_feedback_mismatch`** and **`vav_damper_feedback_mismatch`**. When an actuator reports its position, the position should follow the command. The first rule looks only at times the cooling valve is commanded shut, so a valve that will not close is told apart from one that does not follow its command at all. These need position feedback, which many building automation systems do not log; on the LBNL data they drop out cleanly when only basic points are kept.
- **`zone_too_cold`**. After the serving unit's start-up delay, a zone stays more than APAR's temperature tolerance below its lower setpoint (the heating setpoint where the graph has one, otherwise its cooling setpoint).
- **`ets_low_delta_t`**. At a district-cooling energy transfer station under load (flow above a tenth of its 99th-percentile flow, when flow is metered), the return water should come back close to the design temperature rise. A shortfall larger than the tolerance is low delta-T, the familiar district-cooling problem: bypassing valves or coils, a fouled heat exchanger, or supply-air setpoints set too low. The design rise is read from the ETS node in the graph.

### Context rules (the graph is the reason they exist)

These join telemetry with what only the graph knows. None can be written from the time series alone.

- **`zone_overcooled_unscheduled`**. It binds only zones that contain teaching rooms (classrooms, auditoriums, laboratories), since for offices "nothing timetabled" says nothing about who is there. While the serving unit runs and no class is timetabled in any of the zone's rooms, the zone is more than the overcooling band below its comfort setpoint. A timetable slot counts only while it runs: Ramadan slots during Ramadan, regular slots outside it, and summer courses only in summer terms, all read from `SCHEDULED_IN` properties and the academic-term and Ramadan events in the graph. Classes may be pre-cooled for a short lead time before they start.
- **`ahu_cooling_on_weekend`**. The unit cools (cooling valve open, or simply running when it has no valve point) on a day its operating schedule keeps no hours for, while no class is timetabled in any room it serves. The schedule is the `OperatingSchedule` the unit `FOLLOWS_SCHEDULE` in the graph on that date: the edge carries `from` and `until` dates (inclusive; a missing bound is unbounded), so a work order that changes a unit's hours partway through its history changes the judgment only from its first day, and `check_schedule_versions` keeps two edges from being in force on one date. A date's day type (closed, saturday, ramadan, term or break) is resolved from the site's closure, holiday, Ramadan and academic-term events by the same function the campus twin runs its schedules through: Fridays, holidays, Eid and campus closures and Saturdays out of term are closed, and a term Saturday is its own day type, so a library open on Saturdays is not judged on them. A date with no schedule in force falls back to the building's weekend days (then the site's) and the closure events, and the fault note names the schedule version or the fallback that judged each day.
- **`ahu_cooling_ramadan_offhours`**. On a Ramadan workday the unit cools before its schedule's Ramadan hours open (less a pre-cooling lead) or after they close, with no class timetabled. With an operating schedule, only dates that resolve to the `ramadan` day type are judged, against the Ramadan windows of the schedule in force on that date: a term Saturday in Ramadan keeps its Saturday hours, and a closed day belongs to the weekend rule. A date with no schedule in force falls back to the working hours on the Ramadan event in the graph (Qatar's 09:00 to 14:00 by default) on every Ramadan day outside the building's weekend. The fault note names the schedule version (its id and the dates it is in force) or the fallback, and states the overrun, for example "running 2 h past its Ramadan schedule end of 14:00".
