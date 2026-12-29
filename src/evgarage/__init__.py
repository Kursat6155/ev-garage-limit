"""Charging sessions, event-driven garage replay and connection limits."""

from .garage import (
    RULES,
    SHORT_THRESHOLD_KWH,
    ReplayResult,
    minimum_power_kw,
    plug_and_charge,
    simulate,
)
from .limits import STRICT_MISS_KWH, best_possible, feasible_connection, needed
from .sessions import (
    EPOCH,
    Session,
    group_by_site,
    hours_from_timestamp,
    load_sessions,
    timestamp_from_hours,
)

__version__ = "0.1.0"

__all__ = [
    "EPOCH",
    "RULES",
    "SHORT_THRESHOLD_KWH",
    "STRICT_MISS_KWH",
    "ReplayResult",
    "Session",
    "best_possible",
    "feasible_connection",
    "group_by_site",
    "hours_from_timestamp",
    "load_sessions",
    "minimum_power_kw",
    "needed",
    "plug_and_charge",
    "simulate",
    "timestamp_from_hours",
]
