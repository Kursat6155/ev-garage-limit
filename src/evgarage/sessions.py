"""Charging session records and loading utilities.

Times are hours counted from 2018-01-01 00:00 in local clock time. Energy and
times in the source data are measured. Car power is a prediction made by the
authors of the source dataset, not a measurement.
"""

from __future__ import annotations

import csv
import gzip
from dataclasses import dataclass
from datetime import datetime, timedelta
from importlib import resources
from pathlib import Path
from typing import Iterable

EPOCH = datetime(2018, 1, 1)
CORRECTION_FACTOR = 1.000001


@dataclass(frozen=True)
class Session:
    """One charging session at a garage.

    Attributes:
        site: Name of the location.
        car: Car identifier within the site.
        arrive: Arrival time in hours from 2018-01-01 00:00 local clock time.
        leave: Departure time in the same unit.
        energy_kwh: Energy requested by the session, in kWh.
        power_kw: Maximum charging power of the car, in kW. For source data
            this is a predicted value.
    """

    site: str
    car: int
    arrive: float
    leave: float
    energy_kwh: float
    power_kw: float

    @property
    def stay_h(self) -> float:
        """Length of the stay in hours."""
        return self.leave - self.arrive

    @property
    def required_kw(self) -> float:
        """Average power needed to deliver the energy during the stay."""
        return self.energy_kwh / self.stay_h

    @property
    def slack_h(self) -> float:
        """Free time after charging at full car power, in hours."""
        return self.stay_h - self.energy_kwh / self.power_kw


def hours_from_timestamp(value: str | datetime) -> float:
    """Convert a local timestamp or datetime to hours from the epoch."""
    if isinstance(value, str):
        value = datetime.fromisoformat(value.strip())
    return (value - EPOCH).total_seconds() / 3600.0


def timestamp_from_hours(hours: float) -> datetime:
    """Convert hours from the epoch back to a local datetime."""
    return EPOCH + timedelta(hours=hours)


def _resource_path() -> Path:
    """Return a filesystem path for the bundled session file."""
    resource = resources.files("evgarage").joinpath("data", "sessions.csv.gz")
    with resources.as_file(resource) as path:
        return Path(path)


def _open_text(path: Path):
    if path.suffix == ".gz":
        return gzip.open(path, "rt", encoding="utf-8", newline="")
    return path.open("rt", encoding="utf-8", newline="")


def load_sessions(
    path: str | Path | None = None,
    site: str | None = None,
) -> list[Session]:
    """Load charging sessions from a CSV or gzipped CSV file.

    If ``path`` is omitted, the copy bundled with the package is used. A
    session whose energy divided by its predicted power is longer than its
    stay has its power raised to ``energy / stay * 1.000001`` so that the
    request is physically possible at the stated car power.

    Args:
        path: Optional path to a CSV or ``.csv.gz`` file.
        site: Optional site name to keep.

    Returns:
        A list of :class:`Session` objects in file order.

    Raises:
        FileNotFoundError: If an explicit path does not exist.
        ValueError: If a row is malformed or violates physical bounds.
    """
    source = Path(path) if path is not None else _resource_path()
    rows: list[Session] = []
    with _open_text(source) as handle:
        reader = csv.DictReader(handle)
        required = {"site", "car", "arrive", "leave", "energy_kwh", "power_kw"}
        if reader.fieldnames is None or not required.issubset(reader.fieldnames):
            raise ValueError(
                "sessions file must contain site, car, arrive, leave, energy_kwh, power_kw"
            )
        for line_number, row in enumerate(reader, start=2):
            try:
                row_site = row["site"].strip()
                car = int(row["car"])
                arrive = hours_from_timestamp(row["arrive"])
                leave = hours_from_timestamp(row["leave"])
                energy = float(row["energy_kwh"])
                power = float(row["power_kw"])
            except (TypeError, ValueError, KeyError) as exc:
                raise ValueError(f"invalid session row on line {line_number}") from exc
            stay = leave - arrive
            if stay <= 0.0:
                raise ValueError(f"line {line_number}: departure must be after arrival")
            if energy <= 0.0 or power <= 0.0:
                raise ValueError(f"line {line_number}: energy and power must be positive")
            if energy > power * stay:
                power = energy / stay * CORRECTION_FACTOR
            if site is None or row_site == site:
                rows.append(
                    Session(
                        site=row_site,
                        car=car,
                        arrive=arrive,
                        leave=leave,
                        energy_kwh=energy,
                        power_kw=power,
                    )
                )
    return rows


def group_by_site(sessions: Iterable[Session]) -> dict[str, list[Session]]:
    """Group sessions by site, keeping their order."""
    grouped: dict[str, list[Session]] = {}
    for session in sessions:
        grouped.setdefault(session.site, []).append(session)
    return grouped
