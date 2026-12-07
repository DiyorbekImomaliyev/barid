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
    GUEST_ROOM = "GuestRoom"  # a hotel guest room, always written with Room: (:GuestRoom:Room)
    WEATHER_STATION = "WeatherStation"

    # Cooling plant and HVAC equipment (Brick-aligned)
    COOLING_PLANT = "CoolingPlant"
    ETS = "ETS"
    CHILLER = "Chiller"
    THERMAL_STORAGE = "ThermalStorage"
    AHU = "AHU"
    VAV = "VAV"
    FCU = "FCU"
    MAU = "MAU"  # make-up air: corridor fresh air, kitchen make-up air
    POINT = "Point"
    METER = "Meter"

    # Occupancy and calendar context
    COURSE = "Course"
    EVENT = "Event"
    ROOM_STAY = "RoomStay"  # a hotel room's stay as the PMS states it: state and a count, no identity

    # Aggregated behaviour
    DAY_PROFILE = "DayProfile"

    # Diagnostics: every finding carries Finding and its kind, e.g. (:Fault:Finding)
    RULE = "Rule"
    FINDING = "Finding"
    FAULT = "Fault"
    ANOMALY = "Anomaly"  # unexplained energy on a meter-day
    DATA_GAP = "DataGap"  # a rule could not judge: an input was silent or rejected

    # Judgment ledger (agent decisions and their verification)
    JUDGMENT = "Judgment"
    QUERY_RUN = "QueryRun"
    INTERVENTION = "Intervention"  # also the work order
    OUTCOME = "Outcome"

    # Inbox, decisions, memory and the hash-chained ledger
    INBOX_ITEM = "InboxItem"  # one card per finding
    DECISION = "Decision"
    FEEDBACK = "Feedback"
    LEDGER_EVENT = "LedgerEvent"
    TWIN_PREVIEW = "TwinPreview"  # the twin's what-if of a fix before approval: simulated, never an Outcome

    # Live operations
    LIVE_STATE = "LiveState"
    NOTICE = "Notice"  # one channel's delivery of a card that needs a person (barid.live.notices)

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

    # Search: one entry per searchable node, its words and their vector (barid.agent.search)
    SEARCH_ENTRY = "SearchEntry"

    # Provenance: one per packaged store, so a .rl file states its own licence and sources
    BUNDLE = "Bundle"

    # The shared lookup label of every node with an id (the bundle and the search entries aside)
    ADDRESSABLE = "Addressable"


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
    CHW_SUPPLIES = "CHW_SUPPLIES"  # Chiller | ETS -> AHU | FCU | MAU
    FEEDS = "FEEDS"  # AHU -> VAV
    SERVES = "SERVES"  # VAV | FCU | MAU -> Zone

    # Telemetry (brick:hasPoint / brick:meters)
    POINT_OF = "POINT_OF"  # Point -> equipment, part or space
    METERS = "METERS"  # Meter -> Building | CoolingPlant | Chiller | ETS | AHU
    HAS_DAY = "HAS_DAY"  # Meter -> DayProfile

    # Context
    SCHEDULED_IN = "SCHEDULED_IN"  # Course -> Room {dow, start_min, end_min, term}
    AFFECTS = "AFFECTS"  # Event -> Site
    BOOKS = "BOOKS"  # Event -> Room (a function-space or room booking)
    IN_ROOM = "IN_ROOM"  # RoomStay -> Room

    # Diagnostics
    DETECTED_BY = "DETECTED_BY"  # Finding -> Rule
    ON = "ON"  # Finding -> equipment, Zone or Meter
    ON_METER = "ON_METER"  # Anomaly -> Meter
    SYMPTOM_IN = "SYMPTOM_IN"  # Fault -> Zone

    # Judgment ledger
    ABOUT = "ABOUT"  # Judgment | Feedback -> any entity
    EVIDENCED_BY = "EVIDENCED_BY"  # Judgment -> QueryRun
    RECOMMENDS = "RECOMMENDS"  # Judgment -> Intervention
    APPLIED_TO = "APPLIED_TO"  # Intervention -> any entity
    VERIFIED_BY = "VERIFIED_BY"  # Intervention -> Outcome
    MEASURED_ON = "MEASURED_ON"  # Outcome -> Meter
    BOUNDED_BY = "BOUNDED_BY"  # Intervention -> Meter (the M&V boundary frozen with the plan)

    # Inbox, decisions, memory and the ledger
    RAISED_FOR = "RAISED_FOR"  # InboxItem -> Finding
    COVERS = "COVERS"  # InboxItem -> Finding (the other findings of a card that groups them)
    EXPLAINED_BY = "EXPLAINED_BY"  # InboxItem -> Judgment
    DECIDES = "DECIDES"  # Decision -> InboxItem
    AUTHORISES = "AUTHORISES"  # Decision -> Intervention
    SUPERSEDES = "SUPERSEDES"  # Decision -> Decision | Feedback -> Feedback (a correction, nothing deleted)
    SILENCES = "SILENCES"  # Feedback -> Rule
    FROM = "FROM"  # Feedback -> LedgerEvent (the event that wrote the note: its provenance)
    CLOSED_BY = "CLOSED_BY"  # Feedback -> LedgerEvent (the retraction or newer note that closed it)
    PREV = "PREV"  # LedgerEvent -> LedgerEvent (seq - 1)
    RECORDS = "RECORDS"  # LedgerEvent -> any entity
    PREVIEWS = "PREVIEWS"  # TwinPreview -> InboxItem | Intervention (the card or work order it informs)
    OF_SITE = "OF_SITE"  # LiveState -> Site
    NOTICE_OF = "NOTICE_OF"  # Notice -> InboxItem (the card the facility team was told about)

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

    # Search
    DESCRIBES = "DESCRIBES"  # SearchEntry -> the Addressable node it makes searchable


BRICK = "https://brickschema.org/schema/Brick#"
BARID = "https://barid.dev/schema#"

BRICK_CLASS: dict[Label, str] = {
    Label.SITE: BRICK + "Site",
    Label.BUILDING: BRICK + "Building",
    Label.FLOOR: BRICK + "Floor",
    Label.ZONE: BRICK + "HVAC_Zone",
    Label.ROOM: BRICK + "Room",
    Label.GUEST_ROOM: BARID + "Guest_Room",
    Label.COOLING_PLANT: BRICK + "Chilled_Water_Plant",
    Label.ETS: BARID + "Energy_Transfer_Station",
    Label.CHILLER: BRICK + "Chiller",
    Label.THERMAL_STORAGE: BRICK + "Thermal_Energy_Storage",
    Label.AHU: BRICK + "AHU",
    Label.VAV: BRICK + "VAV",
    Label.FCU: BRICK + "FCU",
    Label.MAU: BRICK + "Makeup_Air_Unit",
    Label.POINT: BRICK + "Point",
    Label.METER: BRICK + "Meter",
}

DAY_PROFILE_DIM = 24
"""Hourly resolution of a DayProfile load shape."""

SEARCH_DIM = 384
"""Dimensions of a SearchEntry's hashed embedding (``barid.agent.search.embed``)."""
