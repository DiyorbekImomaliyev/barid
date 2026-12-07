# Unexplained-energy detector against a plain comparator

Simulated data. Same meter-days, same scoring rule; the comparator's threshold was chosen on the development days 2024-09-03 to 2025-03-31, the judged days from 2025-04-01 to 2026-10-31 were not read for it.

Comparator: raise a day when its energy is more than the threshold standard deviations above the mean of the same weekday of the previous eight weeks (at least four of them present). It knows daily energy only: no weather, no calendar, no operating mode, no persistence rule. Threshold 1.0 (smallest with a development false-alarm rate at or under 5.0 %).

| detector | faults found | detection (95 % exact) | median delay (d) | false-alarm days | rate | 95 % interval (meter-month bootstrap) |
|---|---:|---|---:|---:|---:|---|
| unexplained-energy detector | 3 of 6 | 11.8 to 88.2 % | 8.0 | 250 of 4174 | 6.0 % | 3.7 to 8.5 % |
| same-weekday rolling z-score | 6 of 6 | 54.1 to 100.0 % | 4.0 | 677 of 4174 | 16.2 % | 13.4 to 19.4 % |

False-alarm rate, comparator minus detector: 10.2 % (6.5 to 13.9 %), over 137 fault-free meter-months resampled in pairs.

| fault and meter | judged days | detector | comparator |
|---|---:|---|---|
| S2 on LIB-M-ELEC | 40 | missed, delay None, 0 days | found, delay 3, 4 days |
| S4 on ADM-M-ELEC | 92 | found, delay 6, 53 days | found, delay 5, 5 days |
| S6 on LIB-M-ELEC | 140 | found, delay 43, 40 days | found, delay 13, 9 days |
| S7 on LIB-M-ELEC | 105 | found, delay 8, 40 days | found, delay 7, 8 days |
| S8 on ENG-M-CHW | 56 | missed, delay None, 0 days | found, delay 0, 6 days |
| S9 on ADM-M-ELEC | 29 | missed, delay None, 0 days | found, delay 0, 4 days |

## Meters the detector did not judge (baseline over the Guideline 14 limit)

| fault and meter | scored days | comparator |
|---|---:|---|
| S9 on ADM-M-CHW | 29 | found, delay 0, 3 days |
| S2 on LIB-AHU-1-M-CHW | 40 | found, delay 3, 5 days |
| S7 on LIB-AHU-1-M-CHW | 105 | found, delay 35, 12 days |
| S2 on LIB-AHU-2-M-CHW | 40 | found, delay 3, 5 days |
| S7 on LIB-AHU-2-M-CHW | 105 | found, delay 14, 14 days |
| S2 on LIB-M-CHW | 40 | found, delay 3, 5 days |
| S7 on LIB-M-CHW | 105 | found, delay 35, 12 days |

## Development period (where the threshold was chosen)

| detector | false-alarm days | rate |
|---|---:|---:|
| unexplained-energy detector | 123 of 1118 | 11.0 % |
| same-weekday rolling z-score | 48 of 1118 | 4.3 % |
