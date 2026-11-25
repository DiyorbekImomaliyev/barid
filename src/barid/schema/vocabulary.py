"""The Barid graph vocabulary: every node label and relationship type in one place.

Code must refer to labels and relationship types through these constants rather than
string literals, so a rename is a one-line change and typos fail at import time.

Mapping to Brick (https://brickschema.org) is recorded per label in ``BRICK_CLASS``.
Labels with no Brick equivalent (ledger, federation, district cooling transfer
stations) live in the ``barid:`` namespace and are documented in ``docs/data-model.md``.
"""

from __future__ import annotations

from enum import StrEnum


class Label(StrEnum):
    """Node labels."""

    # Place
    SITE = "Site"
    BUILDING = "Building"
    FLOOR = "Floor"
    ZONE = "Zone"
    ROOM = "Room"
    WEATHER_STATION = "WeatherStation"

    # Cooling plant and HVAC equipment (Brick-aligned)
    COOLING_PLANT = "CoolingPlant"
    ETS = "ETS"
    CHILLER = "Chiller"
    THERMAL_STORAGE = "ThermalStorage"
    AHU = "AHU"
    VAV = "VAV"
    FCU = "FCU"
    POINT = "Point"
    METER = "Meter"

    # Occupancy and calendar context
    COURSE = "Course"
    EVENT = "Event"

    # Aggregated behaviour
    DAY_PROFILE = "DayProfile"

    # Diagnostics
    RULE = "Rule"
    FAULT = "Fault"

    # Judgment ledger (agent decisions and their verification)
    JUDGMENT = "Judgment"
    QUERY_RUN = "QueryRun"
    INTERVENTION = "Intervention"
    OUTCOME = "Outcome"

    # Federation store
    CLIENT = "Client"
    FED_ROUND = "FedRound"
    MODEL_VERSION = "ModelVersion"
    FEDERATION = "Federation"  # the signature definition and standardiser clients share

    # Imported Brick models: entities with no Barid-specific label keep their Brick category
    EQUIPMENT = "Equipment"  # any other brick:Equipment (fans, pumps, coils, dampers, ...)
    LOCATION = "Location"  # any other brick:Location or rec:Space
    COLLECTION = "Collection"  # brick:Collection (systems, loops)
    ENTITY = "Entity"  # typed with a class outside the Brick and REC hierarchies

    # Operating hours a building's equipment is meant to keep, by day type (term, Ramadan, ...)
    OPERATING_SCHEDULE = "OperatingSchedule"

    # Provenance: one per packaged store, so a .rl file states its own licence and sources
    BUNDLE = "Bundle"


class Rel(StrEnum):
    """Relationship types.

    Relate's graph type allows one endpoint pair per relationship type, so each
    physical hop gets its own type instead of a generic ``FEEDS``.
    """

    # Place hierarchy (all brick:hasPart / brick:isPartOf)
    LOCATED_AT = "LOCATED_AT"  # Building -> Site
    NEAREST_STATION = "NEAREST_STATION"  # Site -> WeatherStation
    HAS_FLOOR = "HAS_FLOOR"  # Building -> Floor
    HAS_ZONE = "HAS_ZONE"  # Floor -> Zone
    HAS_ROOM = "HAS_ROOM"  # Zone -> Room

    # Chilled-water and air distribution (brick:feeds)
    SUPPLIES_ETS = "SUPPLIES_ETS"  # CoolingPlant -> ETS
    SERVES_BUILDING = "SERVES_BUILDING"  # ETS -> Building
    BUFFERS = "BUFFERS"  # ThermalStorage -> CoolingPlant
    CHW_SUPPLIES = "CHW_SUPPLIES"  # Chiller | ETS -> AHU | FCU
    FEEDS = "FEEDS"  # AHU -> VAV
    SERVES = "SERVES"  # VAV | FCU -> Zone

    # Telemetry (brick:hasPoint / brick:meters)
    POINT_OF = "POINT_OF"  # Point -> equipment or space
    METERS = "METERS"  # Meter -> Building | CoolingPlant | Chiller | ETS | AHU
    HAS_DAY = "HAS_DAY"  # Meter -> DayProfile

    # Context
    SCHEDULED_IN = "SCHEDULED_IN"  # Course -> Room {dow, start_min, end_min, term}
    AFFECTS = "AFFECTS"  # Event -> Site

    # Diagnostics
    DETECTED_BY = "DETECTED_BY"  # Fault -> Rule
    ON = "ON"  # Fault -> equipment
    SYMPTOM_IN = "SYMPTOM_IN"  # Fault -> Zone

    # Judgment ledger
    ABOUT = "ABOUT"  # Judgment -> any entity
    EVIDENCED_BY = "EVIDENCED_BY"  # Judgment -> QueryRun
    RECOMMENDS = "RECOMMENDS"  # Judgment -> Intervention
    APPLIED_TO = "APPLIED_TO"  # Intervention -> any entity
    VERIFIED_BY = "VERIFIED_BY"  # Intervention -> Outcome

    # Federation
    INCLUDED = "INCLUDED"  # FedRound -> Client
    TRAINED_IN = "TRAINED_IN"  # ModelVersion -> FedRound
    DERIVED_FROM = "DERIVED_FROM"  # ModelVersion -> ModelVersion
    USES_MODEL = "USES_MODEL"  # Client -> ModelVersion
    SIMILAR_TO = "SIMILAR_TO"  # Client -> Client {score}
    MEMBER_OF = "MEMBER_OF"  # Client -> Federation

    # Imported Brick models: the hops that have no Barid-specific type
    HAS_PART = "HAS_PART"  # brick:hasPart between entities other than the place hierarchy
    LOCATED_IN = "LOCATED_IN"  # brick:hasLocation, equipment or point -> location
    SUPPLIES = "SUPPLIES"  # brick:feeds between entities other than the hops above

    # Operating hours
    HAS_OPERATING_SCHEDULE = "HAS_OPERATING_SCHEDULE"  # Building -> OperatingSchedule
    FOLLOWS_SCHEDULE = "FOLLOWS_SCHEDULE"  # AHU | FCU -> OperatingSchedule


BRICK = "https://brickschema.org/schema/Brick#"
BARID = "https://barid.dev/schema#"

BRICK_CLASS: dict[Label, str] = {
    Label.SITE: BRICK + "Site",
    Label.BUILDING: BRICK + "Building",
    Label.FLOOR: BRICK + "Floor",
    Label.ZONE: BRICK + "HVAC_Zone",
    Label.ROOM: BRICK + "Room",
    Label.COOLING_PLANT: BRICK + "Chilled_Water_Plant",
    Label.ETS: BARID + "Energy_Transfer_Station",
    Label.CHILLER: BRICK + "Chiller",
    Label.THERMAL_STORAGE: BRICK + "Thermal_Energy_Storage",
    Label.AHU: BRICK + "AHU",
    Label.VAV: BRICK + "VAV",
    Label.FCU: BRICK + "FCU",
    Label.POINT: BRICK + "Point",
    Label.METER: BRICK + "Meter",
}

DAY_PROFILE_DIM = 24
"""Hourly resolution of a DayProfile load shape."""
