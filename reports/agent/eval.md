# Agent evaluation

Replay of the recorded sessions against `stores/qa-doh-campus-2025.rl, stores/qa-doh-campus.rl`, the campus as of 2025-12-31, 2026-10-31 (model `claude-sonnet-5-5`). The campus is **simulated**; ground truth is the planted scenarios of `src/barid/twin/scenarios/doha_campus.yaml`. Produced by `barid agent eval`.

- Questions: 6 (6 replayed with every digest matching)
- Entity precision: 44 %; recall of core entities: 72 % (strict, every planted entity)
- Recall of observable core entities: 96 % (planted entities the store measures by a point, a meter or a metered M&V outcome; the others are listed below)
- Catalogue compliance: 100 % of statements that reached the store; first-try compliance 100 % of the model's attempts
- Evidence completeness: 100 % of 25 findings
- Hallucinated-entity rate: 0 %
- Per question: 15.333 tool calls, 45.983 s, 188,664 tokens; total cost $1.4476

| Question | Findings | Precision | Recall | Recall (observable) | Compliance | First try | Evidence | Hallucinated | Calls | Denied | Time (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| s1 | 4 | 64 % | 60 % | 100 % | 100 % | 100 % | 100 % | 0 % | 15 | 0 | 58.3 |
| s2 | 5 | 57 % | 100 % | 100 % | 100 % | 100 % | 100 % | 0 % | 15 | 0 | 48.2 |
| s3 | 3 | 50 % | 100 % | 100 % | 100 % | 100 % | 100 % | 0 % | 14 | 0 | 34.9 |
| s4 | 5 | 12 % | 100 % | 100 % | 100 % | 100 % | 100 % | 0 % | 15 | 0 | 40.0 |
| s5 | 3 | 33 % | 25 % | 100 % | 100 % | 100 % | 100 % | 0 % | 18 | 0 | 38.3 |
| flagship | 5 | 47 % | 50 % | 75 % | 100 % | 100 % | 100 % | 0 % | 15 | 0 | 56.2 |

## Per question

**s1**: named ETS-LH, LH-AHU-1, LH-AHU-2, LH-L1-Z1, LH-L1-Z2, LH-L1-Z3, LH-L1-Z4, LH-L1-Z6, LH-R107, LH-R108, LH-R109, LH-R110, LH-R111, LH-R112.
Missed: LH-L1-Z3-VAV, LH-L1-Z4-VAV.
Planted but unobservable: LH-L1-Z3-VAV (VAV: no point measures it and no meter meters it); LH-L1-Z4-VAV (VAV: no point measures it and no meter meters it).
Outside the planted scenarios: ETS-LH, LH-AHU-1, LH-L1-Z1, LH-L1-Z2, LH-L1-Z6.

**s2**: named ETS-LIB, LIB-AHU-1, LIB-AHU-2, LIB-L2-Z1, LIB-L2-Z2, LIB-L2-Z3, LIB-M-CHW.
Outside the planted scenarios: ETS-LIB, LIB-AHU-1, LIB-M-CHW.

**s3**: named ENG-AHU-1, ENG-L0-Z1, ENG-L0-Z2, ENG-L0-Z3, ENG-L1-Z1, ENG-R001, ENG-R002, ENG-R003, ENG-R101, ETS-ENG.
Outside the planted scenarios: ENG-R001, ENG-R002, ENG-R003, ENG-R101, ETS-ENG.
Saving estimates (Barid estimator, simulated data): EST-1dd7523b33 weekend_schedule: 138,950 kWh_th (138,944-138,958), the fault window 2024-09-06 to 2024-11-30 (26 closed days).

**s4**: named ADM-AHU-1, ADM-L0-Z1, ADM-L0-Z2, ADM-L0-Z3, ADM-L0-Z3-FCU, ADM-L1-Z1-FCU, ADM-L1-Z2, ADM-L1-Z3, ADM-L1-Z3-FCU, ADM-M-CHW, ADM-R001, ADM-R002, ADM-R101, ADM-R102, ETS-ADM, ETS-LIB, QA-DOH-ADM.
Outside the planted scenarios: ADM-AHU-1, ADM-L0-Z1, ADM-L0-Z2, ADM-L0-Z3, ADM-L0-Z3-FCU, ADM-L1-Z1-FCU, ADM-L1-Z2, ADM-L1-Z3, ADM-L1-Z3-FCU, ADM-M-CHW, ADM-R001, ADM-R002, ADM-R101, ADM-R102, ETS-LIB.
Saving estimates (Barid estimator, simulated data): EST-284f950182 weekend_schedule: 4,314 kWh_th (4,312-4,314), the fault window 2026-10-03 to 2026-10-31 (9 closed days).

**s5**: named ADM-AHU-1, ADM-L0-Z1, ADM-L0-Z2, ADM-L1-Z2, ADM-M-CHW, ADM-R001, ADM-R002, ADM-R102, QA-DOH-ADM.
Missed: ADM-L0-Z3-FCU, ADM-L1-Z1-FCU, ADM-L1-Z3-FCU.
Planted but unobservable: ADM-L0-Z3-FCU (FCU: no point measures it and no meter meters it); ADM-L1-Z1-FCU (FCU: no point measures it and no meter meters it); ADM-L1-Z3-FCU (FCU: no point measures it and no meter meters it).
Outside the planted scenarios: ADM-L0-Z1, ADM-L0-Z2, ADM-L1-Z2, ADM-R001, ADM-R002, ADM-R102.
Saving estimates (Barid estimator, simulated data): EST-284f950182 weekend_schedule: 4,314 kWh_th (4,312-4,314), the fault window 2026-10-03 to 2026-10-31 (9 closed days).

**flagship**: named ADM-AHU-1, ENG-AHU-1-M-CHW, ENG-L1-Z1, ENG-L1-Z2, ENG-L1-Z4, LH-AHU-1, LH-AHU-2, LH-L0-Z1, LH-L0-Z2, LH-L0-Z4, LH-L1-Z1, LH-L1-Z2, LH-L1-Z3, LH-L1-Z4, LH-M-CHW, QA-DOH-ADM, QA-DOH-LH.
Missed: I1, LH-L1-Z3-VAV, LH-L1-Z4-VAV.
Planted but unobservable: LH-L1-Z3-VAV (VAV: no point measures it and no meter meters it); LH-L1-Z4-VAV (VAV: no point measures it and no meter meters it).
Outside the planted scenarios: ENG-AHU-1-M-CHW, ENG-L1-Z2, ENG-L1-Z4, LH-AHU-1, LH-L0-Z1, LH-L0-Z2, LH-L0-Z4, LH-L1-Z1, LH-L1-Z2.
Saving estimates (Barid estimator, simulated data): EST-efc6559948 zone_standby: 119,145 kWh_th (85,104-153,186), per year (the 365 days ending on the last day of each zone's longest episode), covers LH-L1-Z3, LH-L1-Z4 only; EST-c8e346ced3 zone_standby: not quantified; the method credits only teaching area with no class in the timetable, and these zones have none; EST-779159329a ramadan_schedule: 2,050 kWh_th (947-2,876), the fault window 2025-03-03 to 2025-03-27 (19 Ramadan working days).

Definitions are in `src/barid/agent/eval.py`. Precision is strict: an entity with a real, rule-detected fault that no scenario planted counts as a false positive.
