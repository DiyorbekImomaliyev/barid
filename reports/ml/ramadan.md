# Ramadan load shape on real meters

Dataset D009: Power consumption of Tetouan city (UCI Machine Learning Repository, id 849), licence CC BY 4.0. Citation: Salam A., El Hibaoui A. (2018), IRSEC 2018; doi 10.24432/C5B034. Ramadan 2017-05-27 to 2017-06-25 (Morocco's Ministry of Habous and Islamic Affairs, as reported by the press; https://fr.le360.ma/societe/officiel-samedi-sera-le-1er-jour-du-ramadan-120669/, https://www.bladi.net/date-aid-al-fitr-2017-maroc,48679.html).

Ratios are mean load in Ramadan over mean load in the comparison weeks, working days only (Monday to Friday), with 95 % bootstrap intervals over days. Night is hours 0 to 3, morning is hours 8 to 10, in the dataset's clock.

| zone | days (before, Ramadan, after) | night vs before | night vs after | morning vs before | morning vs after | peak hour before, Ramadan, after |
|---|---|---|---|---|---|---|
| zone 1 | 20, 20, 20 | 1.42 (1.39 to 1.46) | 1.21 (1.19 to 1.24) | 0.92 (0.90 to 0.95) | 0.88 (0.84 to 0.94) | 20, 20, 20 |
| zone 2 | 20, 20, 20 | 1.41 (1.37 to 1.45) | 1.12 (1.09 to 1.15) | 0.88 (0.86 to 0.91) | 0.80 (0.75 to 0.86) | 20, 19, 20 |
| zone 3 | 20, 20, 20 | 1.45 (1.41 to 1.49) | 0.92 (0.88 to 0.95) | 0.92 (0.90 to 0.95) | 0.61 (0.57 to 0.65) | 20, 20, 20 |

## Context of the three periods

| period | mean temperature (C) | last hour with daylight |
|---|---:|---:|
| before | 20.0 | 19 |
| ramadan | 21.8 | 20 |
| after | 26.7 | 20 |

## Next to the twins

- Campus twin: teaching hours in Ramadan are 09:00 to 14:00, and no evening or night load is encoded (equipment is off then).
- Hotel twin: Ramadan occupancy share 0.52; the share of staying guests out in the morning drops from 0.72 to 0.45; iftar function bookings are added.

- Morning (hours 8 to 10) load in Ramadan is 0.88 to 0.92 of the weeks before and 0.61 to 0.88 of the weeks after, in the three zones: lower, but a dip, not a collapse. The campus twin's compressed day (first class 09:00) points the same way for the morning; a city feeder cannot show whether a campus's 09:00 start and 14:00 end are right, so the meters neither support nor contradict those two times.
- Night (hours 0 to 3) load is 1.41 to 1.45 of the weeks before and 0.92 to 1.21 of the weeks after, and the daily peak stays at hours 19 to 20 in every period (it moves by at most one hour). The shape moves toward the night and the evening plateau. The campus twin encodes no night or evening load in Ramadan; a city's night load is not a campus's, so that is neither supported nor contradicted here.
- The hotel twin's iftar function bookings and its evening and night guests point the same way as the night rise. Its Ramadan occupancy share (0.52) and morning absence (0.45 against 0.72) are not testable here: a feeder has no keys rented and no guests out.
- Nothing in these meters is a reason to change either simulator, and nothing here confirms them. What they carry is the direction and size of a city's Ramadan shape in one year in Morocco.

## Limits

- one city network in Morocco, not a building in Doha: a campus's closed evenings and a hotel's guest rooms are not what a city feeder measures
- one year, one Ramadan: nothing here separates Ramadan from a cause specific to 2017
- season: Ramadan fell in late May and June, so the weeks before are spring and the weeks after are July; the temperature and daylight of each period are in `context`, and none of it is removed from the ratios
- twenty working days per period; intervals are over days, and days of one period are not independent draws of a year
