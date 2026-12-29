"""Charging sessions, event-driven garage replay and connection limits."""

from .building import BuildingLoad, load_building, local_to_gmt, table_row
from .garage import (
    RULES,
    SHORT_THRESHOLD_KWH,
    ReplayResult,
    minimum_power_kw,
    plug_and_charge,
    simulate,
)
from .limits import (
    STRICT_MISS_KWH,
    best_possible,
    feasible_connection,
    needed,
    windowed_bound,
)
from .sessions import (
    EPOCH,
    Session,
    group_by_site,
    hours_from_timestamp,
    load_sessions,
    timestamp_from_hours,
)

__version__ = "0.2.0"

__all__ = [
    "EPOCH",
    "RULES",
    "SHORT_THRESHOLD_KWH",
    "STRICT_MISS_KWH",
    "BuildingLoad",
    "ReplayResult",
    "Session",
    "best_possible",
    "feasible_connection",
    "group_by_site",
    "hours_from_timestamp",
    "load_building",
    "load_sessions",
    "local_to_gmt",
    "minimum_power_kw",
    "needed",
    "plug_and_charge",
    "simulate",
    "table_row",
    "timestamp_from_hours",
    "windowed_bound",
]
