# Twin previews

What the twin says each open card's fix would do over the 365 days to the store's last day,
before anyone decides. A twin preview is a simulation, not a measured saving: kWh is electricity
(chilled water at 0.9 kW/TR plus the buildings' own meters). Each day takes its own weather if
the store had seen it, else the same day a year earlier; the range is the same pair run with each
month's mildest and hottest year on record by then. Comfort is occupied hours outside the band
(1 K below, 2 K above the set point), and, in hotel guest rooms, hours above the 60 % RH cap.
The guard refuses a fix that leaves a zone out of band for more than 3 % of its occupied hours
with more than 1 % added. Seconds to compute are printed by `barid whatif`, not stored here.

## Campus

| Card | Fix | kWh | Range | Comfort h before / after | Humid h before / after | Verdict |
|---|---|--:|--:|--:|--:|---|
| `C-ahu_cooling_on_weekend:ADM-AHU-1:20261003T0700` | restore_schedule | 10,274 | 10,024 to 10,510 | 306 / 526 |  | refused |
| `C-zone_too_cold:ENG-L1-Z2:20260906T1600` | zone_standby | 17,654 | 16,780 to 18,778 | 1947 / 80 |  | pass |
| `C-ahu_sat_high_cooling_saturated:LIB-AHU-1:20260719T0900` | restore_capacity | 20,744 | 19,582 to 22,656 | 2091 / 351 |  | pass |
| `C-zone_overcooled_unscheduled:LH-L1-Z1:20251217T0600` | zone_standby | 7,496 | 6,868 to 8,347 | 146 / 151 |  | pass |
| `C-zone_overcooled_unscheduled:ENG-L1-Z2:20251217T0600` | zone_standby | 10,168 | 9,565 to 11,077 | 671 / 278 |  | pass |
| `C-zone_overcooled_unscheduled:LH-L0-Z1:20251221T0700` | zone_standby | 27,445 | 25,026 to 31,085 | 76 / 81 |  | pass |
| `C-zone_overcooled_unscheduled:ENG-L1-Z1:20251221T0700` | zone_standby |  |  |  |  | no change |
| `C-ets_low_delta_t:ETS-ADM:20250803T0600` | restore_delta_t |  |  |  |  | no change |
| `C-ahu_sat_high_cooling_saturated:LIB-AHU-2:20250611T0900` | restore_capacity |  |  |  |  | no change |
| `C-ahu_cooling_ramadan_offhours:ADM-AHU-1:20250303T1400` | restore_schedule |  |  |  |  | no change |
| `C-zone_overcooled_unscheduled:LH-L1-Z3:20240623T1200` | zone_standby |  |  |  |  | no change |
| `C-zone_overcooled_unscheduled:LH-L1-Z4:20240623T1200` | zone_standby |  |  |  |  | no change |
| `C-zone_overcooled_unscheduled:ENG-L1-Z2:20241201T0600` | zone_standby | 10,168 | 9,565 to 11,077 | 671 / 278 |  | pass |
| `C-zone_overcooled_unscheduled:ENG-L1-Z1:20241216T0600` | zone_standby |  |  |  |  | no change |
| `C-ahu_cooling_on_weekend:ENG-AHU-1:20240906T0700` | restore_schedule |  |  |  |  | no change |
| `C-ahu_sat_high_cooling_saturated:LIB-AHU-2:20240622T1100` | restore_capacity |  |  |  |  | no change |

## Hotel

| Card | Fix | kWh | Range | Comfort h before / after | Humid h before / after | Verdict |
|---|---|--:|--:|--:|--:|---|
| `C-guest_room_humidity_high:HTL-Z906:20260925T0200` | restore_dehumidify | -1,297 | -1,504 to -822 | 4004 / 4287 | 14688 / 10726 | pass |
| `C-guest_room_humidity_high:HTL-Z2102:20260922T2000` | restore_dehumidify |  |  |  |  | no change |
| `C-guest_room_rented_setback:HTL-Z2301:20260809T0900` | restore_rented_setback | 2,560 | 2,506 to 2,599 | 12630 / 11502 | 36531 / 34072 | pass |
| `C-guest_room_door_open_cooling:HTL-Z2302:20261027T2000` | restore_door_interlock | 173 | 163 to 181 | 4164 / 4266 | 11200 / 11081 | pass |
| `C-guest_room_rented_setback:HTL-Z1705:20261027T1530` | restore_rented_setback |  |  |  |  | no change |
| `C-guest_room_door_open_cooling:HTL-Z2311:20260817T1100` | restore_door_interlock | 152 | 136 to 152 | 8249 / 8353 | 22387 / 22268 | pass |
| `C-guest_room_rented_setback:HTL-Z1110:20261009T1540` | restore_rented_setback |  |  |  |  | no change |
| `C-guest_room_rented_setback:HTL-Z1005:20260928T1530` | restore_rented_setback |  |  |  |  | no change |
| `C-guest_room_unrented_setback:HTL-Z1001:20260906T0000` | restore_pms_link |  |  |  |  | no change |
| `C-mau_reduction_lost:HTL-MAU-CORR:20260906T0100` | restore_night_reduction | 3,463 | 2,856 to 4,237 | 4334 / 3830 | 11285 / 10968 | pass |
| `C-ets_low_delta_t:HTL-ETS:20260614T0000` | restore_delta_t | 64,504 | 60,750 to 66,789 | 3685 / 3685 | 7277 / 7277 | pass |
| `C-guest_room_humidity_high:HTL-Z2711:20260914T2000` | restore_dehumidify |  |  |  |  | no change |
| `C-guest_room_humidity_high:HTL-Z1701:20260905T0800` | restore_dehumidify |  |  |  |  | no change |
| `C-guest_room_humidity_high:HTL-Z2002:20260803T2000` | restore_dehumidify | -215 | -215 to -147 | 44603 / 44600 | 116024 / 114782 | pass |
| `C-guest_room_rented_setback:HTL-Z812:20260826T1530` | restore_rented_setback |  |  |  |  | no change |
| `C-function_space_unbooked_cooling:HTL-AHU-BALL:20260503T0800` | restore_schedule | 55,123 | 53,502 to 62,289 | 85 / 114 | 0 / 0 | refused |
| `C-ahu_simultaneous_heating_cooling:HTL-AHU-REST:20260118T0700` | repair_heating_valve | 19,796 | 19,460 to 20,026 | 0 / 0 | 0 / 0 | pass |
| `C-mau_reduction_lost:HTL-MAU-CORR:20251012T0100` | restore_night_reduction | 3,463 | 2,856 to 4,237 | 4334 / 3830 | 11285 / 10968 | pass |

## The twin's interventions against M&V

Each preview is made as on the day before the intervention: the weather after that day is
not known, so each day takes the same day a year earlier. It is set against what M&V measured
on the same meter over the same reporting window. The twin on the window's own weather, known
only afterwards, splits the gap into the year's weather and the twin against the M&V estimate.
M&V's interval is the calibrated one where the store holds it (`mv_outcomes`).

| Intervention | Site | Meter | Preview kWh_th | Own weather kWh_th | Measured kWh_th (interval) | Gap |
|---|---|---|--:|--:|--:|--:|
| I1 | campus | LH-AHU-2-M-CHW | 188,280 | 167,386 | 164,310 (90 %: 161,554 to 175,114) | +23,971 (+14.6 %) |
| I2 | campus | LH-M-CHW | 22,377 | 22,500 | 21,572 (90 %: 17,669 to 25,813) | +805 (+3.7 %) |
| I3 | hotel | HTL-AHU-POOL-M-CHW | 38,979 | 41,097 | 42,145 (90 %: 34,873 to 92,798) | -3,166 (-7.5 %) |

- **I1**: the preview is +14.6 % from the measurement, outside M&V's interval; +20,895 kWh_th of the gap is the year's weather, +3,076 kWh_th is between the twin and the M&V estimate (the twin on the year's own weather lies inside the interval).
- **I2**: the preview is +3.7 % from the measurement, inside M&V's interval; -123 kWh_th of the gap is the year's weather, +928 kWh_th is between the twin and the M&V estimate (the twin on the year's own weather lies inside the interval).
- **I3**: the preview is -7.5 % from the measurement, inside M&V's interval; -2,118 kWh_th of the gap is the year's weather, -1,048 kWh_th is between the twin and the M&V estimate (the twin on the year's own weather lies inside the interval).
