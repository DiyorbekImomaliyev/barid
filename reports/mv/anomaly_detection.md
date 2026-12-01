# Unexplained energy: detection on the simulated campus

Simulated data. The planted faults are the twin's own ground truth.
Development period (design settled here): scored days before 2025-04-01. Test period (quote this): from 2025-04-01.

## Test: 2025-04-01 to 2026-10-31

Planted faults found: 3 of 6 (median delay 8.0 days); not judged, baseline too poor: S2 on LIB-M-CHW, S7 on LIB-M-CHW, S9 on ADM-M-CHW. Raised days inside a fault window: 27.1 % of all raised days (precision).

Fault-free meter-months: 137; with any alarm: 33 (24.1 %). False alarms: 250 of 4174 judged meter-days (6.0 %), 42 episodes.

| slice | days | false alarms | rate |
|---|---:|---:|---:|
| all | 4174 | 250 | 6.0 % |
| summer | 1678 | 32 | 1.9 % |
| shoulder | 1528 | 94 | 6.2 % |
| winter | 968 | 124 | 12.8 % |
| ramadan | 240 | 11 | 4.6 % |
| eid_and_holidays | 92 | 6 | 6.5 % |
| weekend | 1196 | 71 | 5.9 % |

| fault | meter | found | delay (d) | raised / judged days | measured | planted |
|---|---|---|---:|---:|---:|---:|
| S2 | LIB-M-CHW | no | None | 0 / 0 | 0 kWh_th | -904.3 |
| S2 | LIB-M-ELEC | no | None | 0 / 40 | 2553.0 kWh | 848.8 |
| S4 | ADM-M-ELEC | yes | 6 | 53 / 92 | 4162.7 kWh | 4221.1 |
| S6 | LIB-M-ELEC | yes | 43 | 40 / 140 | 35695.3 kWh | 10979.0 |
| S7 | LIB-M-CHW | no | None | 0 / 0 | 0 kWh_th | -26605.6 |
| S7 | LIB-M-ELEC | yes | 8 | 40 / 105 | 31048.6 kWh | 22555.0 |
| S8 | ENG-M-CHW | no | None | 0 / 56 | 6312.4 kWh_th | 6739.4 |
| S9 | ADM-M-CHW | no | None | 0 / 0 | 0 kWh_th | 2692.0 |
| S9 | ADM-M-ELEC | no | None | 0 / 29 | 260.8 kWh | 509.6 |

## Development: 2024-09-03 to 2025-03-31

Planted faults found: 3 of 3 (median delay 1.0 days); not judged, baseline too poor: S5 on ADM-M-CHW. Raised days inside a fault window: 18.7 % of all raised days (precision).

Fault-free meter-months: 37; with any alarm: 16 (43.2 %). False alarms: 123 of 1118 judged meter-days (11.0 %), 19 episodes.

| slice | days | false alarms | rate |
|---|---:|---:|---:|
| all | 1118 | 123 | 11.0 % |
| summer | 0 | 0 | n/a |
| shoulder | 305 | 2 | 0.7 % |
| winter | 813 | 121 | 14.9 % |
| ramadan | 203 | 2 | 1.0 % |
| eid_and_holidays | 34 | 3 | 8.8 % |
| weekend | 320 | 16 | 5.0 % |

| fault | meter | found | delay (d) | raised / judged days | measured | planted |
|---|---|---|---:|---:|---:|---:|
| S3 | ENG-M-CHW | yes | 1 | 6 / 86 | 114046.2 kWh_th | 127575.3 |
| S3 | ENG-M-ELEC | yes | 1 | 6 / 86 | 30047.7 kWh | 31189.0 |
| S5 | ADM-M-CHW | no | None | 0 / 0 | 0 kWh_th | 1494.0 |
| S5 | ADM-M-ELEC | yes | 2 | 23 / 29 | 2386.5 kWh | 2350.9 |
