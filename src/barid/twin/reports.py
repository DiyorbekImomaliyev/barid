"""Markdown summaries of the campus reports (the JSON next to each is the record)."""

from __future__ import annotations

from typing import Any

__all__ = ["calibration_markdown", "ground_truth_markdown"]

_BANNER = "> Simulated data. QA-DOH Campus is fictional; numbers describe the twin, not a real building.\n\n"


def _table(header: list[str], rows: list[list[Any]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(str(v) for v in row) + " |" for row in rows]
    return "\n".join(lines) + "\n\n"


def ground_truth_markdown(truth: dict[str, Any]) -> str:
    """The planted scenarios, their windows and exact energy impacts."""
    rows = [
        [
            s["id"],
            s["kind"],
            s["building"],
            f"{s['start']} .. {s['end']}",
            f"{s['impact']['chw_kwh_th']:,.0f}",
            f"{s['impact']['chw_pct_of_counterfactual']:.1f} %",
            f"{s['impact']['total_elec_kwh']:,.0f}",
        ]
        for s in truth["scenarios"]
    ]
    out = [
        "# QA-DOH campus: planted scenarios and ground truth\n\n",
        _BANNER,
        truth["note"] + "\n\n",
        "## Scenarios\n\n",
        _table(
            [
                "id",
                "kind",
                "building",
                "window",
                "chilled water kWh_th",
                "of counterfactual",
                "electricity kWh",
            ],
            rows,
        ),
        "Electricity is building electricity plus the district plant's share. A negative chilled-water "
        "impact means the fault removed less heat than a healthy system (comfort, not energy, suffers).\n\n",
        "## Signatures in the published streams\n\n",
    ]
    for s in truth["scenarios"]:
        details = ", ".join(f"{k} = {v}" for k, v in s["signature"].items())
        out.append(f"- **{s['id']}**: {details}\n")
    for fix in truth["interventions"]:
        savings = fix["savings"]
        out += [
            f"\n## Intervention {fix['id']} ({_repairs(fix)}, from {fix['date']})\n\n",
            f"Counterfactual: {fix['counterfactual']}. Savings on {fix['meter']} over the M&V "
            f"reporting window {fix['reporting'][0]} .. {fix['reporting'][1]}: "
            f"{savings['chw_kwh_th']:,.0f} kWh_th ({savings['chw_pct_of_counterfactual']:.1f} %) "
            "of chilled water and "
            f"{savings['total_elec_kwh']:,.0f} kWh of electricity.\n\n",
            _table(
                ["month", "chilled-water savings kWh_th"],
                [[m, f"{v:,.0f}"] for m, v in fix["monthly_chw_savings_kwh_th"].items()],
            ),
        ]
    return "".join(out)


def _repairs(fix: dict[str, Any]) -> str:
    return f"fixes {fix['fixes']}" if fix.get("fixes") else "repairs no planted fault"


def calibration_markdown(calib: dict[str, Any]) -> str:
    """Simulated intensities next to the BDG2 hot-site education buildings."""
    campus = calib["campus"]
    out = [
        "# QA-DOH campus: calibration\n\n",
        _BANNER,
        f"Period {calib['period'][0]} .. {calib['period'][1]}; "
        "intensities per m2 of gross floor area per year.\n\n",
        _table(
            [
                "building",
                "use",
                "gross m2",
                "CHW kWh_th/m2",
                "electricity kWh/m2",
                "peak CHW W/m2",
                "design TR",
                "ETS TR",
            ],
            [
                [
                    b["id"],
                    b["use_type"],
                    f"{b['gross_floor_area_m2']:,.0f}",
                    b["chw_kwh_th_per_m2_yr"],
                    b["elec_kwh_per_m2_yr"],
                    b["peak_chw_w_per_m2"],
                    b["design_load_tr"],
                    b["ets_contracted_tr"],
                ]
                for b in calib["buildings"]
            ],
        ),
        f"\nCampus: {campus['chw_kwh_th_per_m2_yr']} kWh_th/m2 of chilled water, "
        f"{campus['building_elec_kwh_per_m2_yr']} kWh/m2 of building electricity and a site EUI of "
        f"{campus['site_eui_kwh_per_m2_yr']} kWh/m2 including the plant's electricity "
        f"(seasonal plant COP {campus['plant_seasonal_cop']}, peak {campus['plant_peak_tr']} TR "
        f"of {campus['plant_capacity_tr']} TR installed).\n",
    ]
    reference = calib.get("reference")
    if reference:
        out += [
            f"\n## Reference: BDG2 education buildings at hot sites ({reference['year']})\n\n",
            f"Source: {reference['source']}. Cooling degree days (18.3 degC): "
            + ", ".join(f"{k} {v}" for k, v in reference["cdd_18_3"].items())
            + ". Doha has about 3,700.\n\n",
            _table(
                ["site", "meter", "buildings", "p25", "median", "p75"],
                [
                    [site, meter, v["buildings"], v["p25"], v["median"], v["p75"]]
                    for meter in ("electricity", "chilledwater")
                    for site, v in reference[meter].items()
                ],
            ),
            "\nElectricity is kWh/m2. BDG2 chilled-water units differ between sites (some are kBTU), "
            "so those medians bound the order of magnitude only.\n",
        ]
    else:
        out.append("\nThe BDG2 reference is omitted because data/raw/D001_bdg2 is not present.\n")
    return "".join(out)
