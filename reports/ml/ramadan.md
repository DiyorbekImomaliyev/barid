# Ramadan load shape on real meters

**Not run.** No dataset in the data manifests covers Ramadan on real meters. Manifests checked: D001, D002, D003, D004, D005, D006, D007, D008. Nothing was downloaded.

## What the twin assumes

- campus: a compressed working and teaching day, 09:00 to 14:00, in Ramadan (src/barid/twin/scenarios/doha_campus.yaml); no evening peak is encoded
- hotel: a Ramadan share of occupancy (src/barid/twin/hotel/stays.py) and iftar function bookings

## The open dataset that would answer it

- Power consumption of Tetouan city (UCI Machine Learning Repository, id 849), doi 10.24432/C5B034, licence CC BY 4.0.
- ten-minute readings of three distribution zones in Morocco, 2017, with weather (as its publisher describes it; unchecked until fetched); Ramadan inside: 2017-05-27 to 2017-06-24.
- Limit: a city feeder in Morocco: it can show the shape of the effect, not its Gulf size.

Method, once the file is in the manifests: `barid.stats.report.ramadan_shape on the hourly load, with the Ramadan dates from the calendar; night and morning load ratios and the modal peak hour, with bootstrap intervals`.
