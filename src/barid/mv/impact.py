"""From a verified saving to plant electricity, CO2 and an illustrative cost.

A chilled-water meter measures **thermal** energy (kWh_th). Pricing it, or turning it into
CO2, with electricity factors would overstate both about fourfold, so a chilled-water saving
first becomes the electricity the cooling plant no longer draws; an electricity saving skips
that step. The conversions are deterministic and done once, here; the factors travel with
the result onto the Outcome, so the agent and the UI only display them and never compute.

Factors and sources
-------------------
``plant_kw_per_tr = 0.9`` kW of plant electricity per ton of refrigeration (COP 3.9).
    KAHRAMAA District Cooling Services Department, "Opportunities of DC in Qatar",
    KAHRAMAA district cooling workshop, 16 June 2014: "Electricity Consumption for 1 TR hour
    Cooling ... District Cooling System - 0.9 kW hr" (air-cooled chillers 1.7, split and
    window units 2.0), and its demand estimates are "Based on District Cooling Electricity
    Demand of 0.9 kW/TR".
    https://km.qa/MediaCenter/Documents/district/KM%20CD%20_oopertunities%20in%20DC-%20KM%20DC%20Workshop%2016062014.pdf
    It is a planning figure for the whole plant (chillers, cooling towers, plant pumps) per
    TR-hour delivered; it excludes the building's own secondary pumps and fans. The Barid
    twin's simulated plant runs at about 0.76 to 0.95 kW/TR, so the two agree.

``grid_kgco2_per_kwh = 0.4606`` kg CO2 per kWh of electricity in Qatar.
    IEA (2025) emission factors, as tabulated in ABB, "2025 Electricity Emission Factors"
    (9AKK108472A2616): Qatar, 460.6 gCO2/kWh.
    https://library.e.abb.com/public/bb45e69a3f44492da7594ae927bc1b74/9AKK108472A2616_en_A_2025%20Electricity%20Emission%20Factors.pdf
    Generation-based CO2 only (no other greenhouse gases, no transmission and distribution
    losses); Qatar's electricity is almost entirely gas-fired.

``tariff_qar_per_kwh = 0.130`` QAR per kWh, **illustrative**.
    GlobalPetrolPrices.com, "Qatar electricity prices": business price QAR 0.130/kWh,
    March 2026, including power, transmission, distribution, taxes and fees.
    https://www.globalpetrolprices.com/Qatar/electricity_prices/
    A secondary source; KAHRAMAA's tariff calculator is authoritative, and the real rate
    depends on the premises category and consumption slab. A district-cooled campus pays its
    provider for chilled water (capacity and consumption charges), not for plant electricity,
    so ``saved_qar`` values the plant electricity avoided; it is not the campus's bill saving.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

__all__ = [
    "DEFAULT_FACTORS",
    "KWH_TH_PER_TR_HOUR",
    "Impact",
    "ImpactFactors",
    "MeterKind",
    "impact",
    "meter_unit",
    "whole_kwh",
]

KWH_TH_PER_TR_HOUR = 3.51685284
"""One ton of refrigeration for one hour: 12,000 Btu/h x 0.29307107 W per Btu/h."""


class MeterKind(StrEnum):
    """What a meter measures; the values are ``Meter.kind`` in every Barid store."""

    CHILLED_WATER = "chilledwater"
    ELECTRICITY = "electricity"


_UNITS = {MeterKind.CHILLED_WATER: "kWh_th", MeterKind.ELECTRICITY: "kWh"}


def meter_unit(kind: MeterKind | str) -> str:
    """The energy unit of a meter kind: ``kWh_th`` for chilled water, ``kWh`` for electricity."""
    return _UNITS[MeterKind(kind)]


def whole_kwh(kwh: float) -> int:
    """An energy figure as it is shown in whole kWh: the value the Outcome stores, rounded half up.

    The one rounding rule for a figure a report and a screen both show. It rounds the stored value
    (kept to 0.1 kWh), never the unrounded figure that was stored, and rounds halves up as the
    browser's ``Math.round`` does, so the measurement report and the app print the same number:
    a bound stored as 41,343.5 kWh is 41,344 in both. Python's own ``format`` rounds halves to even
    and would print 8,924 for 8,924.5.
    """
    return math.floor(kwh + 0.5)


@dataclass(frozen=True, slots=True)
class ImpactFactors:
    """Conversion factors; the defaults are cited in the module docstring."""

    plant_kw_per_tr: float = 0.9
    plant_source: str = "KAHRAMAA district cooling planning figure (DC workshop, 2014)"
    grid_kgco2_per_kwh: float = 0.4606
    grid_source: str = "IEA (2025), Qatar, via ABB 2025 Electricity Emission Factors"
    tariff_qar_per_kwh: float = 0.130
    tariff_source: str = "GlobalPetrolPrices.com, Qatar business electricity price, March 2026"


DEFAULT_FACTORS = ImpactFactors()


@dataclass(frozen=True, slots=True)
class Impact:
    """A saving restated as electricity, CO2 and (illustrative) money, with its assumptions."""

    saved_kwh_elec: float
    plant_kw_per_tr: float | None
    """None for an electricity meter: there is no thermal step."""
    grid_kgco2_per_kwh: float
    saved_tco2: float
    tariff_qar_per_kwh: float
    saved_qar: float
    assumptions: str

    @property
    def kwh_elec_per_kwh(self) -> float:
        """Electricity per unit of metered energy (1 for an electricity meter)."""
        return 1.0 if self.plant_kw_per_tr is None else self.plant_kw_per_tr / KWH_TH_PER_TR_HOUR

    def as_properties(self) -> dict[str, Any]:
        """The Outcome properties; ``plant_kw_per_tr`` only when there was a thermal step."""
        out: dict[str, Any] = {
            "saved_kwh_elec": round(self.saved_kwh_elec, 1),
            "grid_kgco2_per_kwh": self.grid_kgco2_per_kwh,
            "saved_tco2": round(self.saved_tco2, 2),
            "tariff_qar_per_kwh": self.tariff_qar_per_kwh,
            "impact_assumptions": self.assumptions,
        }
        if self.plant_kw_per_tr is not None:
            out["plant_kw_per_tr"] = self.plant_kw_per_tr
        return out


def impact(saved_kwh: float, kind: MeterKind | str, factors: ImpactFactors = DEFAULT_FACTORS) -> Impact:
    """Restate ``saved_kwh`` (in the meter's own unit) as plant electricity, CO2 and QAR."""
    kind = MeterKind(kind)
    f = factors
    money = (
        f"electricity to money at an illustrative {f.tariff_qar_per_kwh:.3f} QAR/kWh ({f.tariff_source}; "
        "KAHRAMAA's tariff depends on premises category and slab)"
    )
    carbon = (
        f"electricity to CO2 at {f.grid_kgco2_per_kwh:.4f} kg/kWh ({f.grid_source}; generation, CO2 only)"
    )
    if kind is MeterKind.CHILLED_WATER:
        plant: float | None = f.plant_kw_per_tr
        elec = saved_kwh / KWH_TH_PER_TR_HOUR * f.plant_kw_per_tr
        assumptions = (
            f"Thermal saving (kWh_th) to plant electricity at {f.plant_kw_per_tr:.2f} kW/TR, COP "
            f"{KWH_TH_PER_TR_HOUR / f.plant_kw_per_tr:.1f} ({f.plant_source}); {carbon}; {money}. "
            "The money values the plant electricity avoided, not a district-cooling bill, which is "
            "charged per TR-hour and contracted capacity."
        )
    else:
        plant = None
        elec = saved_kwh
        assumptions = f"Electricity saving, no thermal step; {carbon}; {money}."
    return Impact(
        saved_kwh_elec=elec,
        plant_kw_per_tr=plant,
        grid_kgco2_per_kwh=f.grid_kgco2_per_kwh,
        saved_tco2=elec * f.grid_kgco2_per_kwh / 1000.0,
        tariff_qar_per_kwh=f.tariff_qar_per_kwh,
        saved_qar=elec * f.tariff_qar_per_kwh,
        assumptions=assumptions,
    )
