"""Thermal savings become plant electricity before CO2 and money; electricity skips that step."""

from __future__ import annotations

import pytest

from barid.mv.impact import DEFAULT_FACTORS, KWH_TH_PER_TR_HOUR, ImpactFactors, MeterKind, impact, meter_unit


def test_chilled_water_goes_through_the_plant() -> None:
    one_tr_hour = impact(KWH_TH_PER_TR_HOUR, MeterKind.CHILLED_WATER)
    assert one_tr_hour.saved_kwh_elec == pytest.approx(DEFAULT_FACTORS.plant_kw_per_tr)
    assert one_tr_hour.plant_kw_per_tr == DEFAULT_FACTORS.plant_kw_per_tr
    saved = impact(100_000.0, "chilledwater")
    elec = 100_000.0 * 0.9 / KWH_TH_PER_TR_HOUR  # about 25.6 MWh of plant electricity
    assert saved.saved_kwh_elec == pytest.approx(elec)
    assert saved.saved_tco2 == pytest.approx(elec * 0.4606 / 1000.0)
    assert saved.saved_qar == pytest.approx(elec * 0.130)
    props = saved.as_properties()
    assert props["plant_kw_per_tr"] == 0.9
    assert "COP 3.9" in props["impact_assumptions"]
    assert "illustrative" in props["impact_assumptions"]
    assert "not a district-cooling bill" in props["impact_assumptions"]


def test_electricity_skips_the_thermal_step() -> None:
    saved = impact(1000.0, MeterKind.ELECTRICITY)
    assert saved.saved_kwh_elec == 1000.0
    assert saved.plant_kw_per_tr is None
    assert "plant_kw_per_tr" not in saved.as_properties()
    assert saved.kwh_elec_per_kwh == 1.0
    assert saved.saved_tco2 == pytest.approx(0.4606)


def test_factors_are_explicit_and_units_follow_the_meter() -> None:
    custom = impact(KWH_TH_PER_TR_HOUR, MeterKind.CHILLED_WATER, ImpactFactors(plant_kw_per_tr=0.7))
    assert custom.saved_kwh_elec == pytest.approx(0.7)
    assert meter_unit("chilledwater") == "kWh_th"
    assert meter_unit(MeterKind.ELECTRICITY) == "kWh"
    with pytest.raises(ValueError, match="steam"):
        impact(1.0, "steam")
