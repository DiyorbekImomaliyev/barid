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

## Store checks (models failing / rows)

| | mortar | bts | lbnl |
|---|---|---|---|
| check_building_without_cooling_source | 43 / 43 | 2 / 2 | 0 / 0 |
| check_day_profile_dimension | 0 / 0 | 0 / 0 | 0 / 0 |
| check_meter_unattached | 0 / 0 | 3 / 173 | 0 / 0 |
| check_point_without_stream | 40 / 1307 | 1 / 100 | 1 / 30 |
| check_room_without_zone | 0 / 0 | 2 / 110 | 0 / 0 |
| check_vav_without_zone | 29 / 1596 | 1 / 50 | 0 / 0 |
| check_zone_without_supply | 0 / 0 | 2 / 34 | 1 / 5 |
