"""Markdown summaries of the hotel reports (the JSON next to each is the record)."""

from __future__ import annotations

from typing import Any

__all__ = ["hotel_calibration_markdown", "hotel_ground_truth_markdown"]

_BANNER = (
    "> Simulated data. QA-DOH Hotel is fictional; numbers describe the twin, not a real building. "
    "The guest-room control follows ASHRAE 90.1-2019 addendum bk as a reference standard, not as "
    "Qatari law.\n\n"
)


def _table(header: list[str], rows: list[list[Any]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(str(v) for v in row) + " |" for row in rows]
    return "\n".join(lines) + "\n\n"


def hotel_ground_truth_markdown(truth: dict[str, Any]) -> str:
    """The planted faults, their windows, exact energy impacts and expected evidence."""
    rows = [
        [
            s["id"],
            s["kind"],
            f"{s['start']} .. {s['end']}",
            f"{s['impact']['chw_kwh_th']:,.0f}",
            f"{s['impact']['chw_pct_of_counterfactual']:.1f} %",
            f"{s['impact']['building_elec_kwh']:,.0f}",
            f"{s['impact']['total_elec_kwh']:,.0f}",
        ]
        for s in truth["scenarios"]
    ]
    out = [
        "# QA-DOH hotel: planted faults and ground truth\n\n",
        _BANNER,
        truth["note"] + "\n\n",
        "## Faults\n\n",
        _table(
            [
                "id",
                "kind",
                "window",
                "chilled water kWh_th",
                "of counterfactual",
                "building electricity kWh",
                "with district plant kWh",
            ],
            rows,
        ),
        "A negative impact means the fault saved energy at a cost elsewhere (H7 trades a little "
        "energy for humid rooms).\n\n",
        "## At the meters where the fixes act\n\n",
        "A fault can move load between branches: with the PMS link down (H1) unsold rooms keep their "
        "fresh air, so the corridor MAU treats more air while the risers carry less humid make-up air. "
        "Verify a fix on the building meter, or on every branch it touches. The riser meters are an "
        "assumption about the plant: many hotels meter only the building.\n\n",
    ]
    for s in truth["scenarios"]:
        branch = s["impact"]["branch_meters_kwh_th"]
        if branch:
            details = ", ".join(f"{m} {v:,.0f} kWh_th" for m, v in branch.items())
            out.append(f"- **{s['id']}**: {details}\n")
    out.append("\n## Evidence in the published streams\n\n")
    for s in truth["scenarios"]:
        details = ", ".join(f"{k} = {v}" for k, v in s["signature"].items())
        out.append(f"- **{s['id']}** ({s['title']}): {details}\n")
    out += _work_orders(truth.get("interventions", []))
    return "".join(out)


def _work_orders(fixes: list[dict[str, Any]]) -> list[str]:
    """The true saving of each work order, which M&V's estimate is scored against."""
    if not fixes:
        return []
    rows = [
        [
            f["id"],
            f["title"],
            f"{f['reporting'][0]} .. {f['reporting'][1]}",
            f"{f['savings']['chw_kwh_th']:,.0f}",
            f"{f['savings']['chw_pct_of_counterfactual']:.2f} %",
            f"{f['savings']['total_elec_kwh']:,.0f}",
        ]
        for f in fixes
    ]
    out = [
        "\n## Work orders: the true saving M&V should find\n\n",
        "Each work order acts from its date in the published run; the same hotel with the work "
        "withheld gives the saving over its M&V reporting period.\n\n",
        _table(
            [
                "id",
                "work order",
                "reporting period",
                "saved chilled water kWh_th",
                "of the building's",
                "saved electricity kWh, with district plant",
            ],
            rows,
        ),
    ]
    for f in fixes:
        branch = f["savings"]["branch_meters_kwh_th"]
        details = ", ".join(f"{m} {v:,.0f} kWh_th" for m, v in branch.items())
        out.append(f"- **{f['id']}** at its own meters: {details}\n")
    return out


def hotel_calibration_markdown(calib: dict[str, Any]) -> str:
    """Annual intensities on three bases against the published hotel benchmarks."""
    b, occ, rh = calib["building"], calib["occupancy"], calib["guest_room_humidity"]
    bases = [
        [
            name.replace("_", " "),
            v["kwh_per_chw_kwh_th"],
            v["eui_kwh_per_m2_yr"],
            v["kwh_per_occupied_room_night"],
            f"{v['cooling_share_pct']} %",
            f"{v['guest_rooms_share_pct']} %",
        ]
        for name, v in calib["intensity"].items()
    ]
    checks = [
        [
            c["metric"],
            c["value"],
            f"{c['range'][0]} .. {c['range'][1]}",
            c["reference"],
            "yes" if c["inside"] else "no",
        ]
        for c in calib["checks"]
    ]
    sources = [[key, ref["metric"], ref["band"], ref["source"]] for key, ref in calib["references"].items()]
    months = [
        [m, occ["target_by_month_pct"][m], occ["realised_by_month_pct"][m]]
        for m in occ["realised_by_month_pct"]
    ]
    return "".join(
        [
            "# QA-DOH hotel: calibration\n\n",
            _BANNER,
            calib["note"] + f" Period: {calib['period'][0]} to {calib['period'][1]}.\n\n",
            "## The building\n\n",
            _table(["quantity", "value"], [[k.replace("_", " "), v] for k, v in b.items()]),
            "## Intensities\n\n",
            "Electricity per kWh of chilled water: 0.9 / 3.517 at the district plant and 1.7 / 3.517 "
            "for on-site air-cooled chillers (KAHRAMAA district cooling workshop, 2014); 1 when counted "
            "as delivered energy.\n\n",
            _table(
                [
                    "basis",
                    "kWh per kWh_th",
                    "kWh per m2 per year",
                    "kWh per occupied room-night",
                    "cooling share",
                    "guest rooms' share",
                ],
                bases,
            ),
            "## Against the benchmarks\n\n",
            _table(["metric", "twin", "range", "reference", "inside"], checks),
            "The guest rooms' share counts the rooms' own electricity and their risers' chilled water. "
            "Below the US range it reflects the floor plan: the guest rooms are "
            f"{100.0 * b['guest_room_area_m2'] / b['gross_floor_area_m2']:.0f} % of the floor area, beside "
            "a large podium and back of house.\n\n",
            "## Occupancy\n\n",
            f"Realised {occ['realised_pct']} % against a mean target of {occ['target_mean_pct']} %; "
            f"{occ['occupied_room_nights_per_yr']:,} occupied room-nights a year. Ramadan nights take "
            "the Ramadan rate, so the months Ramadan falls in run below their targets.\n\n",
            _table(["month", "target %", "realised %"], months),
            "## Guest-room humidity\n\n",
            f"Mean {rh['mean_rh_pct']} % RH; {rh['room_hours_above_cap_pct']} % of room-hours above the "
            f"cap and {rh['room_hours_above_alarm_pct']} % above the alarm limit (editable proposals, "
            "not values from a standard).\n\n",
            "## Sources\n\n",
            _table(["reference", "metric", "band", "source"], sources),
        ]
    )
