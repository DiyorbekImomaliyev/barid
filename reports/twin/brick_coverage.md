# Brick coverage

Class table: 1847 Brick and REC classes from releases 1.2.1, 1.4.4, 1.5.0. Mortar declares no licence, so it is reported in aggregate only; BTS and LBNL are CC BY 4.0.

## Mapping

| | mortar | bts | lbnl |
|---|---|---|---|
| models imported under the graph type | 45/45 | 3/3 | 1/1 |
| entities | 20215 | 22471 | 41 |
| known Brick/REC class | 99.8 % | 97.7 % | 100.0 % |
| classes resolved by case | 0 | 1 | 2 |
| specific Barid label | 84.5 % | 91.3 % | 87.8 % |
| relationships as typed hops | 77.9 % | 78.5 % | 87.5 % |
| dangling relationships | 0 | 358 | 0 |
| points | 12465 | 19309 | 30 |
| points with a time-series id | 57.7 % | 100.0 % | 0.0 % |
| points with a unit | 0.0 % | 14.5 % | 0.0 % |
| points lifted from equipment parts | 639 | 814 | 14 |
| known classes defined in Brick 1.2.1 | 64.6 % | 100.0 % | 97.6 % |
| known classes defined in Brick 1.4.4 | 100.0 % | 94.4 % | 95.1 % |
| known classes defined in Brick 1.5.0 | 100.0 % | 94.4 % | 95.1 % |

## AHU point roles the fault rules bind

Share of AHUs exposing each role. The core roles (supply-air temperature, its setpoint, cooling-valve command, supply-fan status) are what most AHU rules need together. Rules also need context the models do not carry (time zone, weekend, timetables, setpoints), which Barid adds when it builds a store.

| | mortar | bts | lbnl |
|---|---|---|---|
| AHUs | 194 | 51 | 1 |
| supply air temp | 75.3 % | 76.5 % | 100.0 % |
| supply air temp setpoint | 62.4 % | 60.8 % | 100.0 % |
| cooling valve command | 3.6 % | 0.0 % | 100.0 % |
| supply fan status | 0.0 % | 76.5 % | 0.0 % |
| mixed air temp | 29.4 % | 3.9 % | 100.0 % |
| outside air temp | 62.9 % | 11.8 % | 100.0 % |
| return air temp | 31.4 % | 17.6 % | 100.0 % |
| outside damper command | 0.0 % | 0.0 % | 100.0 % |
| core roles | 0.0 % | 0.0 % | 0.0 % |
| models with an AHU holding the core roles | 0 | 0 | 0 |
| zone temperature points on AHU | 44 | 79 | 0 |
| zone temperature points on Chiller | 1 | 0 | 0 |
| zone temperature points on Collection | 0 | 1 | 0 |
| zone temperature points on Entity | 0 | 16 | 0 |
| zone temperature points on Equipment | 0 | 14 | 0 |
| zone temperature points on FCU | 0 | 150 | 0 |
| zone temperature points on Floor | 0 | 2 | 0 |
| zone temperature points on Location | 198 | 84 | 0 |
| zone temperature points on Room | 0 | 323 | 0 |
| zone temperature points on VAV | 2139 | 11 | 0 |
| zone temperature points on Zone | 0 | 0 | 5 |

## Rule evaluability

AHUs on which every point role an AHU rule requires resolves, before → after the role extensions that Brick's semantics justify (`barid.fdd.roles`): a `Discharge_Fan` is a `Supply_Fan`; a plain `Fan` part is the supply fan when its air path reaches a terminal unit or zone; a valve on a `Chilled_Water_Valve` or `Cooling_Valve` part is the cooling coil's; and `Cooling_Command` is the cooling control signal for the rules that read one (not for the two valve-feedback rules, which compare a valve's command with its position). Counts come from points alone: a store adds the context a rule also needs (time zone, calendar, setpoints) and time-series ids where the model lacks them. The zone rules are not counted: they bind zones, and where a model puts zone temperatures on VAVs with no zone (the rows above), treating the VAV as its zone would invent an entity the model does not declare.

| Rule | mortar (194 AHUs) | bts (51 AHUs) | lbnl (1 AHU) |
|---|---|---|---|
| `ahu_sat_high_cooling_saturated` | 0 | 0 → 20 | 0 |
| `ahu_sat_below_mat_valve_closed` | 0 | 0 → 2 | 0 |
| `ahu_sat_above_mat_coil_off` | 0 | 0 | 0 |
| `ahu_oa_fraction_off_minimum` | 0 | 0 | 0 |
| `ahu_mat_not_oat_full_economizer` | 0 | 0 | 0 |
| `ahu_mat_outside_oa_ra_range` | 0 | 0 | 0 |
| `ahu_fan_on_unoccupied` | 0 | 0 | 0 |
| `ahu_cooling_valve_not_closing` | 0 | 0 | 0 |
| `ahu_cooling_valve_not_tracking` | 0 | 0 | 0 |
| `ahu_oa_damper_feedback_mismatch` | 0 | 0 | 0 |
| `ahu_cooling_on_weekend` | 0 | 39 | 0 |
| `ahu_cooling_ramadan_offhours` | 0 | 39 | 0 |

Plain `Fan` parts with no air path hold the only fan statuses on 0 AHUs in mortar, 0 AHUs in bts, 1 AHU in lbnl: Brick cannot tell which of them supplies air. A `Cooling_Command` but no valve command: 152 AHUs in mortar, 32 AHUs in bts, 0 AHUs in lbnl.

Why a rule cannot run (AHUs lacking each point, the two most common), and what made it evaluable:

**mortar**

| Rule | Reason |
|---|---|
| `ahu_sat_high_cooling_saturated` | not evaluable: no supply-fan status point (194); not evaluable: no supply-air temperature setpoint point (73) |
| `ahu_sat_below_mat_valve_closed` | not evaluable: no supply-fan status point (194); not evaluable: no mixed-air temperature point (137) |
| `ahu_sat_above_mat_coil_off` | not evaluable: no supply-fan status point (194); not evaluable: no outside-air damper command point (194) |
| `ahu_oa_fraction_off_minimum` | not evaluable: no supply-fan status point (194); not evaluable: no outside-air damper command point (194) |
| `ahu_mat_not_oat_full_economizer` | not evaluable: no supply-fan status point (194); not evaluable: no outside-air damper command point (194) |
| `ahu_mat_outside_oa_ra_range` | not evaluable: no supply-fan status point (194); not evaluable: no mixed-air temperature point (137) |
| `ahu_fan_on_unoccupied` | not evaluable: no supply-fan status point (194); not evaluable: no occupancy status point (194) |
| `ahu_cooling_valve_not_closing` | not evaluable: no valve position point (194); not evaluable: no supply-fan status point (194) |
| `ahu_cooling_valve_not_tracking` | not evaluable: no valve position point (194); not evaluable: no supply-fan status point (194) |
| `ahu_oa_damper_feedback_mismatch` | not evaluable: no supply-fan status point (194); not evaluable: no outside-air damper command point (194) |
| `ahu_cooling_on_weekend` | not evaluable: no supply-fan status point (194) |
| `ahu_cooling_ramadan_offhours` | not evaluable: no supply-fan status point (194) |

**bts**

| Rule | Reason |
|---|---|
| `ahu_sat_high_cooling_saturated` | not evaluable: no supply-air temperature setpoint point (20); not evaluable: no valve command or cooling command point (19); evaluable via Cooling_Command as the cooling signal (20) |
| `ahu_sat_below_mat_valve_closed` | not evaluable: no mixed-air temperature point (49); not evaluable: no valve command or cooling command point (19); evaluable via Cooling_Command as the cooling signal (2) |
| `ahu_sat_above_mat_coil_off` | not evaluable: no outside-air damper command point (51); not evaluable: no mixed-air temperature point (49) |
| `ahu_oa_fraction_off_minimum` | not evaluable: no outside-air damper command point (51); not evaluable: no mixed-air temperature point (49) |
| `ahu_mat_not_oat_full_economizer` | not evaluable: no outside-air damper command point (51); not evaluable: no mixed-air temperature point (49) |
| `ahu_mat_outside_oa_ra_range` | not evaluable: no mixed-air temperature point (49); not evaluable: no outside-air temperature point (45) |
| `ahu_fan_on_unoccupied` | not evaluable: no occupancy status point (51); not evaluable: no supply-fan status point (12) |
| `ahu_cooling_valve_not_closing` | not evaluable: no valve command point (51); not evaluable: no valve position point (12) |
| `ahu_cooling_valve_not_tracking` | not evaluable: no valve command point (51); not evaluable: no valve position point (12) |
| `ahu_oa_damper_feedback_mismatch` | not evaluable: no outside-air damper command point (51); not evaluable: no outside-air damper position point (15) |
| `ahu_cooling_on_weekend` | not evaluable: no supply-fan status point (12) |
| `ahu_cooling_ramadan_offhours` | not evaluable: no supply-fan status point (12) |

**lbnl**

| Rule | Reason |
|---|---|
| `ahu_sat_high_cooling_saturated` | not evaluable: no supply-fan status point (1) |
| `ahu_sat_below_mat_valve_closed` | not evaluable: no supply-fan status point (1) |
| `ahu_sat_above_mat_coil_off` | not evaluable: no supply-fan status point (1) |
| `ahu_oa_fraction_off_minimum` | not evaluable: no supply-fan status point (1) |
| `ahu_mat_not_oat_full_economizer` | not evaluable: no supply-fan status point (1) |
| `ahu_mat_outside_oa_ra_range` | not evaluable: no supply-fan status point (1) |
| `ahu_fan_on_unoccupied` | not evaluable: no supply-fan status point (1) |
| `ahu_cooling_valve_not_closing` | not evaluable: no supply-fan status point (1) |
| `ahu_cooling_valve_not_tracking` | not evaluable: no supply-fan status point (1) |
| `ahu_oa_damper_feedback_mismatch` | not evaluable: no supply-fan status point (1) |
| `ahu_cooling_on_weekend` | not evaluable: no supply-fan status point (1) |
| `ahu_cooling_ramadan_offhours` | not evaluable: no supply-fan status point (1) |

## Store checks (models failing / rows)

| | mortar | bts | lbnl |
|---|---|---|---|
| check_addressable_missing | 0 / 0 | 0 / 0 | 0 / 0 |
| check_building_without_cooling_source | 43 / 43 | 2 / 2 | 0 / 0 |
| check_day_profile_dimension | 0 / 0 | 0 / 0 | 0 / 0 |
| check_dismiss_has_reason | 0 / 0 | 0 / 0 | 0 / 0 |
| check_fault_resolution | 0 / 0 | 0 / 0 | 0 / 0 |
| check_feedback_provenance | 0 / 0 | 0 / 0 | 0 / 0 |
| check_feedback_review_at | 0 / 0 | 0 / 0 | 0 / 0 |
| check_feedback_scope | 0 / 0 | 0 / 0 | 0 / 0 |
| check_feedback_validity | 0 / 0 | 0 / 0 | 0 / 0 |
| check_finding_has_label | 0 / 0 | 0 / 0 | 0 / 0 |
| check_guest_room_is_room | 0 / 0 | 0 / 0 | 0 / 0 |
| check_judgment_has_action | 0 / 0 | 0 / 0 | 0 / 0 |
| check_ledger_chain_shape | 0 / 0 | 0 / 0 | 0 / 0 |
| check_meter_unattached | 0 / 0 | 3 / 173 | 0 / 0 |
| check_no_personal_data | 0 / 0 | 0 / 0 | 0 / 0 |
| check_one_card_per_finding | 0 / 0 | 0 / 0 | 0 / 0 |
| check_outcome_measured_on | 0 / 0 | 0 / 0 | 0 / 0 |
| check_point_without_stream | 40 / 1307 | 1 / 100 | 1 / 30 |
| check_portfolio_aggregates_only | 0 / 0 | 0 / 0 | 0 / 0 |
| check_portfolio_links_back | 0 / 0 | 0 / 0 | 0 / 0 |
| check_portfolio_tallies | 0 / 0 | 0 / 0 | 0 / 0 |
| check_primary_label | 0 / 0 | 0 / 0 | 0 / 0 |
| check_room_without_zone | 0 / 0 | 2 / 110 | 0 / 0 |
| check_safety_floor_never_suppressed | 0 / 0 | 0 / 0 | 0 / 0 |
| check_schedule_versions | 0 / 0 | 0 / 0 | 0 / 0 |
| check_search_entry_target | 0 / 0 | 0 / 0 | 0 / 0 |
| check_stays_do_not_overlap | 0 / 0 | 0 / 0 | 0 / 0 |
| check_supersedes_same_label | 0 / 0 | 0 / 0 | 0 / 0 |
| check_supersedes_same_role | 0 / 0 | 0 / 0 | 0 / 0 |
| check_undeclared_endpoints | 29 / 2268 | 3 / 300 | 1 / 5 |
| check_vav_without_zone | 29 / 1596 | 1 / 50 | 0 / 0 |
| check_zone_without_supply | 0 / 0 | 2 / 34 | 1 / 5 |
