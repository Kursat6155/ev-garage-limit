"""London building demand and the calendar mapping for the garage study.

The household electricity data cover the year 2013 in London. Local garage
times in 2018, 2019 and 2020 are shifted back by whole weeks so that weekdays
match 2019 and 2013, then converted from London local clock time to GMT.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Iterable

import numpy as np

from .sessions import EPOCH, Session

LOCAL_START = datetime(2018, 11, 12)
LOCAL_END = datetime(2020, 2, 8)
HALF_HOUR_H = 0.5
TABLE_ROWS = 17520
TABLE_START = datetime(2013, 1, 1)
WEEK_SHIFTS = {2018: 261, 2019: 313, 2020: 365}
BST_START_GMT = datetime(2013, 3, 31, 1)
BST_END_GMT = datetime(2013, 10, 27, 1)
_TOLERANCE_H = 1e-9


@dataclass(frozen=True)
class BuildingLoad:
    """Half-hourly background electricity demand of a building.

    Attributes:
        start_h: Start time of the first half hour, in hours from 2018-01-01
            00:00 local time.
        demand_kw: Demand in each successive half hour, in kW.
    """

    start_h: float
    demand_kw: tuple[float, ...]

    def __post_init__(self) -> None:
        values = tuple(float(value) for value in self.demand_kw)
        object.__setattr__(self, "demand_kw", values)
        if not values:
            raise ValueError("demand_kw must contain at least one half hour")
        if any(not math.isfinite(value) or value < 0.0 for value in values):
            raise ValueError("demand_kw must contain finite non-negative numbers")
        if not math.isfinite(self.start_h):
            raise ValueError("start_h must be finite")

    @property
    def end_h(self) -> float:
        """End time after the last half hour, in hours from 2018-01-01."""
        return self.start_h + HALF_HOUR_H * len(self.demand_kw)

    @property
    def start(self) -> float:
        """Alias for ``start_h``."""
        return self.start_h

    @property
    def start_time(self) -> float:
        """Alias for ``start_h``."""
        return self.start_h

    @property
    def demand(self) -> tuple[float, ...]:
        """Alias for ``demand_kw``."""
        return self.demand_kw

    @property
    def peak_kw(self) -> float:
        """Highest half-hour demand, in kW."""
        return max(self.demand_kw)

    def demand_at(self, time_h: float) -> float:
        """Return the demand in the half hour containing ``time_h``.

        Raises:
            ValueError: If ``time_h`` is outside the covered half hours.
        """
        if not math.isfinite(time_h):
            raise ValueError("time_h must be finite")
        index = math.floor((time_h - self.start_h) / HALF_HOUR_H + 1e-9)
        if index < 0 or index >= len(self.demand_kw):
            start = EPOCH + timedelta(hours=self.start_h)
            end = EPOCH + timedelta(hours=self.end_h)
            raise ValueError(
                f"time {time_h:.6g} h is outside the covered range "
                f"{start.isoformat(sep=' ')} to {end.isoformat(sep=' ')}"
            )
        return self.demand_kw[index]

    def scaled(self, factor: float) -> BuildingLoad:
        """Return a copy with every demand multiplied by ``factor``."""
        if not math.isfinite(factor) or factor < 0.0:
            raise ValueError("factor must be a finite non-negative number")
        return BuildingLoad(self.start_h, tuple(factor * value for value in self.demand_kw))


def _check_local_time(local: datetime) -> None:
    if not isinstance(local, datetime):
        raise TypeError("local must be a datetime")
    if not (LOCAL_START <= local < LOCAL_END):
        raise ValueError(
            f"local time {local.isoformat(sep=' ')} is outside the covered range "
            f"{LOCAL_START.isoformat(sep=' ')} to {LOCAL_END.isoformat(sep=' ')}"
        )


def local_to_gmt(local: datetime) -> datetime:
    """Map a local clock time in 2018-2020 to its 2013 GMT table time.

    Whole weeks are subtracted by year (261 for 2018, 313 for 2019 and 365
    for 2020). British Summer Time is the interval of GMT instants from
    2013-03-31 01:00 inclusive to 2013-10-27 01:00 exclusive, during which
    the London local clock is one hour ahead of GMT.

    Args:
        local: London local clock time between 2018-11-12 00:00 and
            2020-02-08 00:00.

    Returns:
        The corresponding GMT time in 2013.

    Raises:
        ValueError: If ``local`` is outside the covered range.
    """
    _check_local_time(local)
    shifted = local - timedelta(weeks=WEEK_SHIFTS[local.year])
    candidate_gmt = shifted - timedelta(hours=1)
    if BST_START_GMT <= candidate_gmt < BST_END_GMT:
        return candidate_gmt
    return shifted


def table_row(local: datetime) -> int:
    """Return the 2013 half-hour table row for a local clock time.

    The row is ``floor(seconds since 2013-01-01 00:00 GMT / 1800)`` modulo
    17520.

    Raises:
        ValueError: If ``local`` is outside the covered range.
    """
    gmt = local_to_gmt(local)
    delta = gmt - TABLE_START
    seconds = delta.days * 86400.0 + delta.seconds + delta.microseconds / 1_000_000.0
    return int(math.floor(seconds / 1800.0)) % TABLE_ROWS


@lru_cache(maxsize=1)
def _mapped_rows() -> tuple[int, ...]:
    count = int((LOCAL_END - LOCAL_START).total_seconds() // 1800)
    rows = []
    for offset in range(count):
        local = LOCAL_START + timedelta(minutes=30 * offset)
        rows.append(table_row(local))
    return tuple(rows)


def _resource_path() -> Path:
    resource = resources.files("evgarage").joinpath("data", "buildings.npz")
    with resources.as_file(resource) as path:
        return Path(path)


def load_building(homes: int = 40, index: int = 0) -> BuildingLoad:
    """Load one building's half-hourly demand over the covered local range.

    The demand starts at 2018-11-12 00:00 local time and covers 21,744 half
    hours up to 2020-02-08 00:00. Values come from the bundled copy of
    ``buildings.npz``, converted from units of 0.01 kW to kW.

    Args:
        homes: Number of homes in the building: 21, 40 or 80.
        index: Zero-based building index within that homes group.

    Returns:
        A :class:`BuildingLoad` with its start time and half-hour demands.

    Raises:
        ValueError: If ``homes`` or ``index`` is invalid.
    """
    if homes not in (21, 40, 80):
        raise ValueError("homes must be one of 21, 40 or 80")
    if isinstance(index, bool) or not isinstance(index, int):
        raise TypeError("index must be an integer")
    key = f"homes{homes}"
    with np.load(_resource_path()) as data:
        if key not in data:
            raise ValueError(f"building data has no group {key!r}")
        group = data[key]
        if not 0 <= index < group.shape[0]:
            raise ValueError(f"index must be between 0 and {group.shape[0] - 1} for {key}")
        values = group[index]
    rows = _mapped_rows()
    demand = tuple(float(value) / 100.0 for value in values[list(rows)])
    start_h = (LOCAL_START - EPOCH).total_seconds() / 3600.0
    return BuildingLoad(start_h=start_h, demand_kw=demand)


def check_sessions_in_background(
    sessions: Iterable[Session], background: BuildingLoad
) -> None:
    """Raise ``ValueError`` if a session lies outside the background range."""
    for number, session in enumerate(sessions):
        if (
            session.arrive < background.start_h - _TOLERANCE_H
            or session.leave > background.end_h + _TOLERANCE_H
        ):
            raise ValueError(
                f"session {number} lies outside the background range "
                f"{background.start_h:.6g} h to {background.end_h:.6g} h"
            )
