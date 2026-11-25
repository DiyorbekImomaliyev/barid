# Agent evaluation

Replay of the recorded sessions against `stores/qa-doh-campus.rl` (model `claude-opus-5-5`). The campus is **simulated**; ground truth is the planted scenarios of `src/barid/twin/scenarios/doha_campus.yaml`. Produced by `barid agent eval`.

- Questions: 6 (6 replayed with every digest matching)
- Entity precision: 49 %; recall of core entities: 85 % (strict, every planted entity)
- Recall of observable core entities: 100 % (planted entities the store measures by a point, a meter or a metered M&V outcome; the others are listed below)
- Catalogue compliance: 100 % of statements that reached the store; first-try compliance 100 % of the model's attempts
- Evidence completeness: 100 % of 21 findings
- Hallucinated-entity rate: 0 %
- Per question: 10.5 tool calls, 50.167 s, 128,415 tokens; total cost $2.0519

| Question | Findings | Precision | Recall | Recall (observable) | Compliance | First try | Evidence | Hallucinated | Calls | Denied | Time (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| s1 | 3 | 58 % | 100 % | 100 % | 100 % | 100 % | 100 % | 0 % | 11 | 0 | 49.3 |
| s2 | 3 | 67 % | 100 % | 100 % | 100 % | 100 % | 100 % | 0 % | 11 | 0 | 58.0 |
| s3 | 3 | 78 % | 100 % | 100 % | 100 % | 100 % | 100 % | 0 % | 9 | 0 | 44.7 |
| s4 | 4 | 9 % | 100 % | 100 % | 100 % | 100 % | 100 % | 0 % | 11 | 0 | 50.7 |
| s5 | 3 | 33 % | 25 % | 100 % | 100 % | 100 % | 100 % | 0 % | 8 | 0 | 33.5 |
| flagship | 5 | 50 % | 83 % | 100 % | 100 % | 100 % | 100 % | 0 % | 13 | 0 | 64.8 |

## Per question

**s1**: named DCP-1, ETS-LH, LH-AHU-1, LH-AHU-2, LH-L0-Z1, LH-L0-Z2, LH-L0-Z4, LH-L1-Z1, LH-L1-Z2, LH-L1-Z3, LH-L1-Z3-VAV, LH-L1-Z4, LH-L1-Z4-VAV, LH-R107, LH-R108, LH-R109, LH-R110, LH-R111, LH-R112.
Planted but unobservable: LH-L1-Z3-VAV (VAV: no point measures it and no meter meters it); LH-L1-Z4-VAV (VAV: no point measures it and no meter meters it).
Outside the planted scenarios: DCP-1, ETS-LH, LH-AHU-1, LH-L0-Z1, LH-L0-Z2, LH-L0-Z4, LH-L1-Z1, LH-L1-Z2.
Saving estimates (Barid estimator, simulated data): EST-1cc2f2101e zone_standby: 119,145 kWh_th (85,104-153,186), per year (the 365 days ending on the last day of each zone's longest episode); EST-338673dd50 zone_standby: not quantified; the method credits only teaching area with no class in the timetable, and these zones have none.

**s2**: named ETS-LIB, LIB-AHU-1, LIB-AHU-2, LIB-L2-Z1, LIB-L2-Z2, LIB-L2-Z3.
Outside the planted scenarios: ETS-LIB, LIB-AHU-1.
Saving estimates (Barid estimator, simulated data): EST-c1d9fba7ea: not estimable. A saturated coil is a capacity and comfort fault; repairing it can raise cooling use, so there is no saving to estimate.

**s3**: named ENG-AHU-1, ENG-L0-Z1, ENG-L0-Z2, ENG-L0-Z3, ENG-L1-Z1, ENG-L1-Z2, ENG-M-CHW, QA-DOH-ENG, QA-DOH-ENG:SCHEDULE:laboratory.
Outside the planted scenarios: ENG-L1-Z2, QA-DOH-ENG:SCHEDULE:laboratory.
Saving estimates (Barid estimator, simulated data): EST-1dd7523b33 weekend_schedule: 138,950 kWh_th (138,943-138,957), the fault window 2024-09-06 to 2024-11-30 (26 closed days).

**s4**: named ADM-AHU-1, ADM-L0-Z1, ADM-L0-Z2, ADM-L0-Z3, ADM-L1-Z1, ADM-L1-Z2, ADM-L1-Z3, ETS-ADM, ETS-ENG, ETS-LH, ETS-LIB.
Outside the planted scenarios: ADM-AHU-1, ADM-L0-Z1, ADM-L0-Z2, ADM-L0-Z3, ADM-L1-Z1, ADM-L1-Z2, ADM-L1-Z3, ETS-ENG, ETS-LH, ETS-LIB.
Saving estimates (Barid estimator, simulated data): EST-0b68d21f04: not estimable. Low delta-T costs pumping energy and contracted capacity at the energy transfer station, not metered cooling energy; Barid has no deterministic estimator for it.

**s5**: named ADM-AHU-1, ADM-L0-Z1, ADM-L0-Z2, ADM-L1-Z2, QA-DOH-ADM, QA-DOH-ADM:SCHEDULE:office.
Missed: ADM-L0-Z3-FCU, ADM-L1-Z1-FCU, ADM-L1-Z3-FCU.
Planted but unobservable: ADM-L0-Z3-FCU (FCU: no point measures it and no meter meters it); ADM-L1-Z1-FCU (FCU: no point measures it and no meter meters it); ADM-L1-Z3-FCU (FCU: no point measures it and no meter meters it).
Outside the planted scenarios: ADM-L0-Z1, ADM-L0-Z2, ADM-L1-Z2, QA-DOH-ADM:SCHEDULE:office.
Saving estimates (Barid estimator, simulated data): EST-779159329a ramadan_schedule: 2,050 kWh_th (947-2,876), the fault window 2025-03-03 to 2025-03-27 (19 Ramadan working days).

**flagship**: named ENG-AHU-2, ENG-L1-Z1, ENG-L1-Z2, ENG-L1-Z4, ETS-ADM, I1, LH-AHU-1, LH-AHU-2, LH-L0-Z1, LH-L0-Z2, LH-L0-Z4, LH-L1-Z1, LH-L1-Z2, LH-L1-Z3, LH-L1-Z3-VAV, LH-L1-Z4, LH-M-CHW, LIB-AHU-2.
Missed: LH-L1-Z4-VAV.
Planted but unobservable: LH-L1-Z3-VAV (VAV: no point measures it and no meter meters it); LH-L1-Z4-VAV (VAV: no point measures it and no meter meters it).
Outside the planted scenarios: ENG-AHU-2, ENG-L1-Z2, ENG-L1-Z4, LH-AHU-1, LH-L0-Z1, LH-L0-Z2, LH-L0-Z4, LH-L1-Z1, LH-L1-Z2.
Saving estimates (Barid estimator, simulated data): EST-e0e81de3f4 zone_standby: 119,145 kWh_th (85,104-153,186), per year (the 365 days ending on the last day of each zone's longest episode), covers LH-L1-Z3, LH-L1-Z4 only; EST-2dfee478a6 zone_standby: not quantified; the method credits only teaching area with no class in the timetable, and these zones have none.

Definitions are in `src/barid/agent/eval.py`. Precision is strict: an entity with a real, rule-detected fault that no scenario planted counts as a false positive.
