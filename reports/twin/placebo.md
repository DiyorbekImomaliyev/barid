# Weather-swap placebo units

> Simulated data. The campus and the hotel are fictional twins; only the weather is real (ERA5 for Doha via Open-Meteo, CC BY 4.0; contains modified Copernicus Climate Change Service information).

Each twin runs its calendar (2025-01-01 .. 2025-12-31) once per weather year 2016-2025, with no planted fault and no intervention, on the equipment its store installs. Schedules, occupancy, bookings, equipment and meter noise are the same in every year; only the weather differs. A unit is one chilled-water meter fitted on year Y and scored on year Y + 1, so its true saving is 0 kWh_th by construction.

**189 units**: 9 year pairs x 21 meters (campus 4 building + 7 air unit; hotel 1 building + 7 air unit + 2 riser).

## Weather years on the calendar

| year | mean dry bulb degC | mean dew point degC | campus buildings MWh_th | hotel buildings MWh_th |
|---|---|---|---|---|
| 2016 | 27.77 | 17.47 | 4,815.7 | 10,131.8 |
| 2017 | 28.27 | 17.92 | 5,084.0 | 10,532.2 |
| 2018 | 28.57 | 17.77 | 5,141.6 | 10,556.1 |
| 2019 | 28.28 | 17.72 | 5,062.3 | 10,428.6 |
| 2020 | 28.20 | 17.76 | 4,972.2 | 10,368.8 |
| 2021 | 28.68 | 17.87 | 5,162.6 | 10,646.5 |
| 2022 | 28.43 | 17.69 | 5,122.0 | 10,541.9 |
| 2023 | 28.58 | 18.19 | 5,132.7 | 10,582.6 |
| 2024 | 28.51 | 18.16 | 5,182.7 | 10,582.2 |
| 2025 | 28.10 | 16.91 | 4,791.8 | 10,129.2 |

## Year-to-year change in annual cooling with no fix

Change = (cooling in Y + 1 - cooling in Y) / cooling in Y, on the metered series, with no model.

| meters | units | mean % | SD % | min % | max % | median abs % |
|---|---|---|---|---|---|---|
| campus building | 36 | +0.1 | 3.5 | -10.0 | +6.8 | 1.4 |
| campus air unit | 63 | +0.1 | 3.9 | -11.4 | +7.4 | 1.6 |
| hotel building | 9 | +0.0 | 2.4 | -4.3 | +4.0 | 1.0 |
| hotel air unit | 63 | -0.0 | 4.2 | -11.8 | +12.0 | 1.6 |
| hotel riser | 18 | +0.2 | 2.9 | -4.2 | +5.3 | 1.7 |

With no fix at all, a campus building's annual cooling moves by a median 1.4 % from one year to the next, and by up to 10.0 %. Comparing years cannot tell a fix smaller than that from the weather. A weather-normalised baseline removes part of this change; the placebo calibration measures what is left.

## Per meter

| meter | twin | role | mean annual MWh_th | SD % | min % | max % |
|---|---|---|---|---|---|---|
| ADM-M-CHW | campus | building | 405.7 | 2.6 | -3.7 | +4.1 |
| ENG-M-CHW | campus | building | 1,660.8 | 4.6 | -10.0 | +6.8 |
| LH-M-CHW | campus | building | 1,269.8 | 4.1 | -8.3 | +6.4 |
| LIB-M-CHW | campus | building | 1,710.4 | 2.9 | -5.5 | +4.2 |
| ADM-AHU-1-M-CHW | campus | air unit | 170.6 | 2.9 | -4.3 | +4.5 |
| ENG-AHU-1-M-CHW | campus | air unit | 1,180.9 | 5.2 | -11.4 | +7.4 |
| ENG-AHU-2-M-CHW | campus | air unit | 364.2 | 4.0 | -7.8 | +6.3 |
| LH-AHU-1-M-CHW | campus | air unit | 624.3 | 4.5 | -9.2 | +6.7 |
| LH-AHU-2-M-CHW | campus | air unit | 548.4 | 4.4 | -8.5 | +7.1 |
| LIB-AHU-1-M-CHW | campus | air unit | 1,012.0 | 3.5 | -6.6 | +5.0 |
| LIB-AHU-2-M-CHW | campus | air unit | 386.0 | 3.6 | -6.9 | +5.5 |
| HTL-M-CHW | hotel | building | 10,450.0 | 2.4 | -4.3 | +4.0 |
| HTL-AHU-BALL-M-CHW | hotel | air unit | 190.1 | 4.0 | -4.0 | +7.7 |
| HTL-AHU-LOBBY-M-CHW | hotel | air unit | 387.3 | 3.1 | -6.3 | +4.9 |
| HTL-AHU-MEET-M-CHW | hotel | air unit | 116.0 | 3.0 | -5.6 | +4.2 |
| HTL-AHU-POOL-M-CHW | hotel | air unit | 393.7 | 5.6 | -11.8 | +9.7 |
| HTL-AHU-REST-M-CHW | hotel | air unit | 645.0 | 3.8 | -8.2 | +5.6 |
| HTL-MAU-CORR-M-CHW | hotel | air unit | 1,259.5 | 4.3 | -9.8 | +6.2 |
| HTL-MAU-KITCHEN-M-CHW | hotel | air unit | 344.9 | 6.1 | -8.5 | +12.0 |
| HTL-RISER-E-M-CHW | hotel | riser | 1,740.9 | 3.0 | -4.2 | +5.3 |
| HTL-RISER-W-M-CHW | hotel | riser | 1,839.6 | 2.9 | -4.0 | +5.1 |

## Files

`barid twin placebo` rebuilds 31 files in `data/processed/placebo` (not committed): one weather file and one series file per twin for each year, and `units.csv`, each unit's truth (true saving, weather years, seed, meter, scenario version). Every file's SHA-256 is in `placebo.json`; the digest over all of them is `7fa7e41f592233776c9d6d5ffebe794ec55f3f7b747a6504c37e1bb0d594a7c0`.
