# QA-DOH hotel: planted faults and ground truth

> Simulated data. QA-DOH Hotel is fictional; numbers describe the twin, not a real building. The guest-room control follows ASHRAE 90.1-2019 addendum bk as a reference standard, not as Qatari law.

Simulated ground truth: counterfactual runs with one planted fault switched off at a time, over each fault's dates, and with each work order withheld, over its M&V reporting period. Plant electricity converts chilled water at the district plant's 0.9 kWh per TR-hour. Values exclude sensor noise.

## Faults

| id | kind | window | chilled water kWh_th | of counterfactual | building electricity kWh | with district plant kWh |
|---|---|---|---|---|---|---|
| H1 | pms_link_down | 2026-09-06 .. 2026-09-24 | 19,802 | 2.5 % | 3,724 | 8,792 |
| H2 | rented_setback_delay | 2026-08-09 .. 2026-10-31 | 3,163 | 0.1 % | 206 | 1,016 |
| H3 | ballroom_schedule_override | 2026-05-03 .. 2026-06-30 | 120,431 | 6.1 % | 25,123 | 55,942 |
| H4 | stuck_heating_valve | 2026-01-18 .. 2026-04-16 | 32,651 | 2.1 % | 11,440 | 19,796 |
| H5 | night_air_reduction_lost | 2025-10-12 .. 2026-02-26 | 10,147 | 0.4 % | 2,415 | 5,012 |
| H6 | low_delta_t | 2026-06-14 .. 2026-09-15 | 0 | 0.0 % | 64,504 | 64,504 |
| H7 | dehumidify_disabled | 2026-09-01 .. 2026-10-31 | -900 | -0.0 % | 16 | -215 |
| H8 | door_interlock_failed | 2026-08-15 .. 2026-10-31 | 450 | 0.0 % | 37 | 152 |

A negative impact means the fault saved energy at a cost elsewhere (H7 trades a little energy for humid rooms).

## At the meters where the fixes act

A fault can move load between branches: with the PMS link down (H1) unsold rooms keep their fresh air, so the corridor MAU treats more air while the risers carry less humid make-up air. Verify a fix on the building meter, or on every branch it touches. The riser meters are an assumption about the plant: many hotels meter only the building.

- **H1**: HTL-MAU-CORR-M-CHW 52,707 kWh_th, HTL-RISER-E-M-CHW -16,533 kWh_th, HTL-RISER-W-M-CHW -16,372 kWh_th
- **H2**: HTL-RISER-E-M-CHW 1,572 kWh_th, HTL-RISER-W-M-CHW 1,591 kWh_th
- **H3**: HTL-AHU-BALL-M-CHW 120,431 kWh_th
- **H4**: HTL-AHU-REST-M-CHW 32,651 kWh_th
- **H5**: HTL-MAU-CORR-M-CHW 21,336 kWh_th

## Evidence in the published streams

- **H1** (The PMS link to the GRMS is down; every room looks rented): rooms = 300.0, vacant_over_16h_below_80f_room_hours = 35190.3
- **H2** (Rented rooms on levels 18-23 wait 4 hours, not 20 minutes, to set back): rooms = 72.0, absences_over_20_min = 6617.0, absences_not_set_back_within_20_min = 6617.0
- **H3** (The ballroom AHU left on a daily 08:00-24:00 schedule between events): fan_on_hours_per_day = 16.25, fan_on_hours_per_day_outside = 2.75
- **H4** (The restaurants AHU heating valve sticks 35 % open): mean_hw_valve_pct = 35.0, mean_hw_valve_pct_outside = 0.0, mean_sat_above_setpoint_k = 6.73, mean_sat_above_setpoint_k_outside = 0.0
- **H5** (The corridor MAU stays at full fresh air overnight): mean_night_fan_speed_pct = 79.5, mean_night_fan_speed_pct_outside = 42.4
- **H6** (Low delta-T at the ETS (bypass valves left open on the guest floors)): median_loaded_delta_t_k = 4.55, median_loaded_delta_t_outside_k = 6.86
- **H7** (Unoccupied dehumidification switched off on levels 8-9): affected_rooms = 24.0, affected_vacant_hours_above_alarm_share = 0.0582, affected_vacant_room_hours_above_alarm = 1019.0, other_rooms = 276.0, other_vacant_hours_above_alarm_share = 0.0039, other_vacant_room_hours_above_alarm = 773.0
- **H8** (Balcony door interlocks on levels 21-24 no longer stop the fan coils): affected_rooms = 16.0, affected_door_open_hours_with_fan_coil_cooling = 188.0, other_balcony_rooms = 84.0, other_balcony_door_open_hours_with_fan_coil_cooling = 0.0

## Work orders: the true saving M&V should find

Each work order acts from its date in the published run; the same hotel with the work withheld gives the saving over its M&V reporting period.

| id | work order | reporting period | saved chilled water kWh_th | of the building's | saved electricity kWh, with district plant |
|---|---|---|---|---|---|
| I3 | Cover the indoor pool overnight | 2025-11-01 .. 2026-10-31 | 41,097 | 0.38 % | 17,974 |

- **I3** at its own meters: HTL-AHU-POOL-M-CHW 41,097 kWh_th
