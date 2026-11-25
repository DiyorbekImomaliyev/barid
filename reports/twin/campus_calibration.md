# QA-DOH campus: calibration

> Simulated data. QA-DOH Campus is fictional; numbers describe the twin, not a real building.

Period 2024-01-01 .. 2025-12-31; intensities per m2 of gross floor area per year.

| building | use | gross m2 | CHW kWh_th/m2 | electricity kWh/m2 | peak CHW W/m2 | design TR | ETS TR |
|---|---|---|---|---|---|---|---|
| QA-DOH-LH | education_lecture | 5,381 | 224.8 | 71.3 | 309.5 | 359.2 | 350.0 |
| QA-DOH-LIB | education_library | 7,247 | 232.7 | 138.8 | 253.8 | 408.3 | 400.0 |
| QA-DOH-ENG | education_laboratory | 4,647 | 362.3 | 152.6 | 420.3 | 444.0 | 500.0 |
| QA-DOH-ADM | office | 2,471 | 162.7 | 88.7 | 270.0 | 140.3 | 150.0 |


Campus: 252.3 kWh_th/m2 of chilled water, 117.4 kWh/m2 of building electricity and a site EUI of 182.9 kWh/m2 including the plant's electricity (seasonal plant COP 3.99, peak 1600.0 TR of 1600.0 TR installed).

## Reference: BDG2 education buildings at hot sites (2017)

Source: BDG2 (Miller et al. 2020), CC BY 4.0. Cooling degree days (18.3 degC): Bull 1978, Fox 2982, Panther 1923. Doha has about 3,700.

| site | meter | buildings | p25 | median | p75 |
|---|---|---|---|---|---|
| Bull | electricity | 63 | 75.4 | 92.5 | 157.9 |
| Fox | electricity | 62 | 87.7 | 131.3 | 216.3 |
| Panther | electricity | 30 | 120.9 | 190.1 | 294.1 |
| Bull | chilledwater | 51 | 633.7 | 816.5 | 1084.8 |
| Fox | chilledwater | 45 | 459.3 | 672.7 | 979.3 |
| Panther | chilledwater | 11 | 633.2 | 731.7 | 997.6 |


Electricity is kWh/m2. BDG2 chilled-water units differ between sites (some are kBTU), so those medians bound the order of magnitude only.
