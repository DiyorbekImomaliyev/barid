# QA-DOH hotel: calibration

> Simulated data. QA-DOH Hotel is fictional; numbers describe the twin, not a real building. The guest-room control follows ASHRAE 90.1-2019 addendum bk as a reference standard, not as Qatari law.

Simulated hotel, not measured. Chilled water bought from the district plant is counted three ways: at the district plant's electricity, as if the hotel ran its own air-cooled chillers (the plant most benchmarked hotels have), and as delivered thermal energy. Period: 2024-01-01 to 2025-12-31.

## The building

| quantity | value |
|---|---|
| gross floor area m2 | 37500.0 |
| keys | 300 |
| m2 per key | 125.0 |
| guest room area m2 | 15750.0 |
| chw kwh th per m2 yr | 276.4 |
| elec kwh per m2 yr | 162.5 |
| peak chw w per m2 | 90.3 |
| design load tr | 846.7 |
| m2 per design tr | 44.3 |
| ets contracted tr | 1350.0 |
| guest risers share of chw pct | 34.2 |

## Intensities

Electricity per kWh of chilled water: 0.9 / 3.517 at the district plant and 1.7 / 3.517 for on-site air-cooled chillers (KAHRAMAA district cooling workshop, 2014); 1 when counted as delivered energy.

| basis | kWh per kWh_th | kWh per m2 per year | kWh per occupied room-night | cooling share | guest rooms' share |
|---|---|---|---|---|---|
| district cooling | 0.2559 | 233.2 | 114.5 | 30.3 % | 19.6 % |
| own air cooled plant | 0.4834 | 296.1 | 145.4 | 45.1 % | 22.7 % |
| delivered | 1.0 | 438.9 | 215.5 | 63.0 % | 26.4 % |

## Against the benchmarks

| metric | twin | range | reference | inside |
|---|---|---|---|---|
| EUI, own-plant basis | 296.1 | 224 .. 589 | chsb_doha_5star_eui | yes |
| EUI, district-cooling basis | 233.2 | 224 .. 589 | chsb_doha_5star_eui | yes |
| EUI, own-plant basis | 296.1 | 104 .. 721 | emiratesgbc_uae_hotels_eui | yes |
| kWh per occupied room-night, own-plant basis | 145.4 | 122 .. 487 | chsb_doha_5star_per_occupied_room | yes |
| Cooling share, own-plant basis | 45.1 | 35 .. 50 | cooling_share | yes |
| Guest rooms' share, own-plant basis | 22.7 | 40 .. 80 | guest_rooms_share | no |

The guest rooms' share counts the rooms' own electricity and their risers' chilled water. Below the US range it reflects the floor plan: the guest rooms are 42 % of the floor area, beside a large podium and back of house.

## Occupancy

Realised 69.7 % against a mean target of 71.2 %; 76,363 occupied room-nights a year. Ramadan nights take the Ramadan rate, so the months Ramadan falls in run below their targets.

| month | target % | realised % |
|---|---|---|
| 1 | 78.0 | 78.2 |
| 2 | 75.0 | 74.6 |
| 3 | 68.0 | 54.5 |
| 4 | 77.0 | 73.3 |
| 5 | 70.0 | 69.5 |
| 6 | 62.0 | 62.5 |
| 7 | 58.0 | 57.7 |
| 8 | 60.0 | 60.9 |
| 9 | 68.0 | 67.9 |
| 10 | 75.0 | 74.4 |
| 11 | 84.0 | 83.8 |
| 12 | 80.0 | 80.1 |

## Guest-room humidity

Mean 50.7 % RH; 4.37 % of room-hours above the cap and 0.45 % above the alarm limit (editable proposals, not values from a standard).

## Sources

| reference | metric | band | source |
|---|---|---|---|
| chsb_doha_5star_eui | kWh per m2 per year | lower to upper quartile, n = 16 | Cornell Hotel Sustainability Benchmarking Index 2024 (calendar year 2022), Doha, five-star non-resort hotels, sheet M6 (Cornell eCommons, CC BY 4.0) |
| chsb_doha_5star_per_occupied_room | kWh per occupied room-night | lower to upper quartile, n = 16 | Cornell Hotel Sustainability Benchmarking Index 2024, Doha, five-star non-resort hotels, sheet M5 |
| emiratesgbc_uae_hotels_eui | kWh per m2 per year | full range, 46 hotels (9 on district cooling), 2013-2015 | Emirates Green Building Council, Energy and Water Benchmarking for UAE Hotels (2016) |
| cooling_share | percent of hotel energy | hotels in hot and humid climates | Emirates Green Building Council (2016), quoting the IIEC and TFG hotel guides |
| guest_rooms_share | percent of hotel energy | depending on size, location, type and equipment | PNNL for the US Department of Energy (2012), guest-room occupancy-based controls report |

