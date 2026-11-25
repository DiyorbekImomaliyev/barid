# Gulf context

Building cooling in Qatar follows a calendar and a climate that most energy tools do not
model: an Islamic calendar that moves eleven days a year, a Friday-Saturday weekend,
government-set working hours in Ramadan, a summer ban on midday outdoor work, district
cooling, and humid air that adds load a dry-bulb thermometer cannot see. This page explains
each, gives a source for every external figure, and says where Barid models it.

## Why cooling matters here

* Kahramaa, Qatar's electricity and water utility, says air conditioning accounts for around
  60 to 70 % of the electricity used in most buildings during the summer
  ([The Peninsula, 26 July 2026](https://www.thepeninsulaqatar.com/article/26/07/2026/qatar-makes-significant-progress-in-water-power-conservation-goals)).
* A Hamad Bin Khalifa University project on a Qatar thermal comfort standard states that
  energy demand for air conditioning in buildings is directly responsible for 36 % of Qatar's
  electricity consumption
  ([HBKU, Qatar Thermal Comfort Standard project](https://elmi.hbku.edu.qa/en/projects/qatar-thermal-comfort-standard-qtcs-maximizing-comfort-to-minimiz/)).

The two figures measure different things: the share of a building's own use in summer, and the
share of national consumption over the year.

## The Islamic calendar: Ramadan and Eid

Ramadan and the two Eids follow the lunar Hijri calendar, so they move about eleven days
earlier each Gregorian year. In 2025 Ramadan began on 1 March and Eid al-Fitr fell on 30 March.

* **Ramadan working hours.** For Ramadan 2025, official working hours were five hours a day,
  9am to 2pm, set by the General Secretariat of the Council of Ministers
  ([Gulf Times, 26 February 2025](https://gulf-times.com/article/701048/qatar/ramadan-working-hours-announced)).
  A building that keeps its normal schedule through Ramadan cools empty rooms every
  afternoon.
* **Eid.** Offices and campuses close for several days around each Eid; government closures
  are set by decree each year and are often longer than the three days of the festival.

**In Barid.** `barid.features.calendar` computes Ramadan and Eid from the Umm al-Qura
calendar and overrides them with announced Qatari dates where Barid has a source
([`calendar_overrides.yaml`](../src/barid/features/calendar_overrides.yaml) lists them). The
campus graph has `Event` nodes for every Ramadan, Eid and public holiday, and each building's
`OperatingSchedule` has Ramadan hours of 09:00 to 14:00. The campus timetable compresses
every class into that window in Ramadan. Planted fault S5 is an air handler left on its
normal schedule in Ramadan 2025; the `ahu_cooling_ramadan_offhours` rule finds it by asking
the graph which days are Ramadan working days and what hours the unit should keep.

Query 2 in the [README](../README.md#3-queries-to-try) shows the effect in the data: the days
whose 24-hour load shape is closest to a Ramadan Monday are all Ramadan days.

## The Friday-Saturday weekend

Qatar's weekend is Friday and Saturday, as in Oman, Bahrain and Kuwait
([The National, 7 December 2021](https://www.thenationalnews.com/mena/2021/12/07/when-is-the-weekend-in-the-arab-world)).
A tool that assumes Saturday and Sunday reads Friday's empty building as a fault and Sunday's
working day as waste.

**In Barid.** The weekend is a property of the region (`QATAR` in `barid.features.calendar`),
and the campus Site records its weekend days (`weekend_dows`). The campus library keeps Saturday
hours in term, so its weekend is Friday only; its `OperatingSchedule` says so, and the
weekend rule reads the schedule rather than assuming one weekend for every building. Planted
fault S3 is an air handler running through the weekend for three months; the weekend rule
finds it with no false alarms.

## The summer midday outdoor-work ban

Ministerial Decision No. 17 of 2021 bans outdoor work from 10:00 to 15:30 between 1 June and
15 September, and requires all work to stop when the wet-bulb globe temperature exceeds
32.1 °C. It replaced the 2007 rule, which covered 11:30 to 15:00 from 15 June to 31 August
([ILO, 27 May 2021](https://www.ilo.org/resource/news/new-legislation-qatar-provides-greater-protection-workers-heat-stress)).
The same window applies in 2026
([The Peninsula, 31 May 2026](https://www.thepeninsulaqatar.com/article/31/05/2026/regulated-outdoor-summer-working-hours-come-into-force-on-june-1-in-qatar)).

**In Barid.** The ban is an `Event` of kind `outdoor_work_ban` in the campus graph, with its
daily window. The campus simulation does not change any load for it; the event is context
the agent and future rules can read (for example, maintenance crews indoors at midday).

## District cooling and energy transfer stations

Much of Doha's cooling comes from district plants: central chillers that pump chilled water to
many buildings. Each building takes it through an energy transfer station (ETS), a heat
exchanger between the network and the building's own loop.

* Qatar has about 70 district cooling plants with a combined installed capacity of about
  1.15 million refrigeration tons, and Kahramaa says district cooling reduces electricity use
  by 30 to 40 % against conventional systems
  ([Gulf Times, 18 May 2026](https://www.gulf-times.com/article/725732/qatar/district-cooling-helps-reduce-electricity-usage)).
* Kahramaa's district cooling department gives the electricity used per ton-hour of cooling as
  0.9 kWh for district cooling, 1.7 kWh for air-cooled chillers and 2.0 kWh for split and
  window units, and notes that district cooling uses 50 to 80 % more water
  ([Kahramaa, "Opportunities of DC in Qatar", district cooling workshop, 16 June 2014](https://km.qa/MediaCenter/Documents/district/KM%20CD%20_oopertunities%20in%20DC-%20KM%20DC%20Workshop%2016062014.pdf)).

A building that returns chilled water too cold (a low delta-T) makes the plant pump more
water for the same cooling. District cooling operators contract capacity in refrigeration
tons and watch delta-T at each ETS.

**In Barid.** The ETS is a first-class node (`barid:Energy_Transfer_Station`; Brick has no
class for it), between the plant (`SUPPLIES_ETS`) and the building's AHUs and fan-coil units
(`CHW_SUPPLIES`), with its contracted capacity and its supply, return and flow points. The
`ets_low_delta_t` rule watches it, and planted fault S4 is a low delta-T at the
Administration building's ETS. In the twin S4 costs no chilled water but 4,221 kWh of plant
electricity ([campus_ground_truth.md](../reports/twin/campus_ground_truth.md)), which is the
pattern a district operator cares about. M&V turns a thermal saving into plant electricity
with the 0.9 kW/TR figure above (`barid.mv.impact`). Query 1 in the README walks from a fault
at an ETS to every zone it reaches.

## Humidity and latent load

Doha is hot and, for much of the year, humid. Cooling coils must remove moisture as well as
heat, from the outdoor air brought in for ventilation and from the people inside. That latent
load depends on the air's moisture content, not its dry-bulb temperature, so a baseline that
knows only dry-bulb temperature mistakes a dry spring for a saving and a humid one for waste.

**In Barid.**

* The campus simulation removes the ventilation load from the outdoor air's enthalpy and the
  occupants' latent gain at every coil (`barid.twin.simulate`).
* The M&V of intervention I1 shows the effect. The published TOWT model and the calendar-aware
  model use dry-bulb temperature only, and their baselines miss Guideline 14 (CV(RMSE) 79.2 %
  and 37.8 %). Adding outdoor humidity ratio as a covariate brings the baseline to 24.1 %, and
  it is the model recorded. The report also explains why that candidate was added: spring 2025
  was markedly drier than spring 2024 at similar dry-bulb temperatures
  ([campus_I1.md](../reports/mv/campus_I1.md)).
* On LBNL's data, a supply-air sensor bias and a leaking cooling valve are found on 1 % of
  summer days, because both are observable only when the cooling coil is shut, and in summer
  it rarely is. In Doha's climate those faults need other evidence, such as chilled-water
  energy at the ETS ([lbnl_eval.md](../reports/fdd/lbnl_eval.md)).

## What Barid cannot show

The metered buildings Barid uses (Building Data Genome 2) are in the United States. The
Ramadan, Eid, weekend and work-ban effects appear only on the simulated campus. They show
that Barid can represent and reason about them, not how large they are in real Doha
buildings.
