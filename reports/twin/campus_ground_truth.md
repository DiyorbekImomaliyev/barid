# QA-DOH campus: planted scenarios and ground truth

> Simulated data. QA-DOH Campus is fictional; numbers describe the twin, not a real building.

Simulated ground truth: counterfactual runs with one scenario switched off at a time (and the intervention withheld, its fault carrying on). Values exclude sensor noise.

## Scenarios

| id | kind | building | window | chilled water kWh_th | of counterfactual | electricity kWh |
|---|---|---|---|---|---|---|
| S1 | overcooling_unscheduled_rooms | QA-DOH-LH | 2024-01-01 .. 2025-01-11 | 52,682 | 4.1 % | 12,948 |
| S2 | ahu_cooling_capacity_fault | QA-DOH-LIB | 2025-06-08 .. 2025-07-17 | -904 | -0.3 % | 655 |
| S3 | ahu_after_hours_operation | QA-DOH-ENG | 2024-09-06 .. 2024-11-30 | 127,575 | 22.8 % | 66,738 |
| S4 | low_delta_t | QA-DOH-ADM | 2025-08-01 .. 2025-10-31 | 0 | 0.0 % | 4,221 |
| S5 | ramadan_schedule_not_updated | QA-DOH-ADM | 2025-03-01 .. 2025-03-29 | 1,494 | 12.6 % | 2,791 |
| S6 | low_delta_t | QA-DOH-LIB | 2026-06-14 .. 2026-10-31 | 0 | 0.0 % | 10,979 |
| S7 | ahu_cooling_capacity_fault | QA-DOH-LIB | 2026-07-19 .. 2026-10-31 | -26,606 | -3.5 % | 16,017 |
| S8 | overcooling_unscheduled_rooms | QA-DOH-ENG | 2026-09-06 .. 2026-10-31 | 6,739 | 1.4 % | 1,788 |
| S9 | ahu_after_hours_operation | QA-DOH-ADM | 2026-10-03 .. 2026-10-31 | 2,692 | 6.2 % | 1,325 |

Electricity is building electricity plus the district plant's share. A negative chilled-water impact means the fault removed less heat than a healthy system (comfort, not energy, suffers).

## Signatures in the published streams

- **S1**: mean_zone_temp_conditioned_c = 21.38
- **S2**: mean_sat_above_setpoint_k = 0.95, valve_saturated_share = 0.191, valve_saturated_share_outside = 0.004
- **S3**: fan_on_hours_on_fault_days = 338.0
- **S4**: median_loaded_delta_t_k = 3.17, median_loaded_delta_t_outside_k = 7.02
- **S5**: fan_on_hours_outside_ramadan_hours = 100.0
- **S6**: median_loaded_delta_t_k = 4.24, median_loaded_delta_t_outside_k = 7.0
- **S7**: mean_sat_above_setpoint_k = 3.52, valve_saturated_share = 0.52, valve_saturated_share_outside = 0.004
- **S8**: mean_zone_temp_conditioned_c = 22.0
- **S9**: fan_on_hours_on_fault_days = 40.0

## Intervention I1 (fixes S1, from 2025-01-12)

Counterfactual: S1 carries on to 2026-10-31. Savings on LH-M-CHW over the M&V reporting window 2025-01-12 .. 2025-12-31: 167,386 kWh_th (13.4 %) of chilled water and 40,823 kWh of electricity.

| month | chilled-water savings kWh_th |
|---|---|
| 2025-01 | 979 |
| 2025-02 | 2,711 |
| 2025-03 | 3,251 |
| 2025-04 | 11,557 |
| 2025-05 | 15,375 |
| 2025-06 | 16,942 |
| 2025-07 | 23,911 |
| 2025-08 | 22,401 |
| 2025-09 | 27,618 |
| 2025-10 | 21,291 |
| 2025-11 | 13,363 |
| 2025-12 | 7,987 |


## Intervention I2 (repairs no planted fault, from 2026-01-04)

Counterfactual: I2 withheld: the campus carries on as before 2026-01-04. Savings on LH-M-CHW over the M&V reporting window 2026-01-04 .. 2026-10-31: 22,500 kWh_th (2.2 %) of chilled water and 6,233 kWh of electricity.

| month | chilled-water savings kWh_th |
|---|---|
| 2026-01 | 107 |
| 2026-02 | 0 |
| 2026-03 | 0 |
| 2026-04 | 0 |
| 2026-05 | 2,383 |
| 2026-06 | -28 |
| 2026-07 | 5,202 |
| 2026-08 | 14,836 |
| 2026-09 | 0 |
| 2026-10 | 0 |

