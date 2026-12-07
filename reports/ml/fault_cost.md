# Fault-cost screening estimate: error

Simulated data, `reports/fdd/hotel_scenarios.json`. Error is (estimate - simulated impact) / simulated impact. n = 3; interval: none: three cases are three cases, and the cases share one hotel.

| case | simulated (kWh_th) | estimated (kWh_th) | signed error (%) | absolute error (%) |
|---|---:|---:|---:|---:|
| H3 | 120430.7 | 135456.4 | 12.5 | 12.5 |
| H4 | 32651.4 | 68548.9 | 109.9 | 109.9 |
| H5 | 10146.9 | 0.0 | -100.0 | 100.0 |

Overall (n = 3): mean signed 7.5 %, mean absolute 74.1 %, pooled signed 25.0 %.
Not covered: the campus has no estimates; faults without their own chilled-water meter have none.
