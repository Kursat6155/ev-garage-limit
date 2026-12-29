"""Event-driven replay of a garage under a connection limit.

The simulation is exact for the model assumptions: cars draw constant power
until full, the garage never draws more than the connection limit, and no car
draws more than its own power.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

from .building import BuildingLoad, check_sessions_in_background
from .sessions import Session

RULES = ("share", "first", "leaving")
SHORT_THRESHOLD_KWH = 0.1
SIX_AMP_KW = 1.38
SIX_AMP_HIGH_KW = 4.14
HIGH_POWER_CUTOFF_KW = 8.0
RENEW_HOURS = 0.25

_TIME_EPS = 1e-12
_REMAIN_EPS = 1e-9
_ENERGY_EPS = 1e-12


@dataclass(frozen=True)
class ReplayResult:
    """Outcome of one event-driven garage replay.

    Attributes:
        delivered_kwh: Energy delivered to each session, in input order.
        missing_kwh: Energy missing at departure for each session.
        short: True when a session misses more than 0.1 kWh at departure.
        peak_total_kw: Highest total garage power drawn at any instant.
        peak_session_kw: Highest power drawn by each session.
        trace: Optional piecewise-constant power segments
            ``(start_h, end_h, total_kw)`` when trace recording was requested.
    """

    delivered_kwh: tuple[float, ...]
    missing_kwh: tuple[float, ...]
    short: tuple[bool, ...]
    peak_total_kw: float
    peak_session_kw: tuple[float, ...]
    trace: tuple[tuple[float, float, float], ...] = ()

    @property
    def short_count(self) -> int:
        """Number of short sessions."""
        return sum(1 for flag in self.short if flag)

    @property
    def missed_energy_kwh(self) -> float:
        """Total missing energy over all sessions, in kWh."""
        return sum(self.missing_kwh)

    @property
    def missed_energy_pct(self) -> float:
        """Missing energy as a percentage of total requested energy."""
        total = sum(self.delivered_kwh) + self.missed_energy_kwh
        if total <= 0.0:
            return 0.0
        return 100.0 * self.missed_energy_kwh / total

    @property
    def worst_missing_kwh(self) -> float:
        """Largest energy missing in any single session, in kWh."""
        return max(self.missing_kwh, default=0.0)


def minimum_power_kw(power_kw: float) -> float:
    """Return the smallest non-zero charger power for a car.

    A charger cannot deliver less than 6 A: 1.38 kW for cars at or below
    8 kW, and 4.14 kW for cars above 8 kW, never more than the car's own
    power.
    """
    threshold = SIX_AMP_HIGH_KW if power_kw > HIGH_POWER_CUTOFF_KW else SIX_AMP_KW
    return min(power_kw, threshold)


def _waterfill(powers: list[float], capacity: float) -> list[float]:
    """Share ``capacity`` equally among cars, capped by each car's power."""
    count = len(powers)
    if count == 0:
        return []
    if count == 1:
        return [min(powers[0], capacity)]
    power_sum = sum(powers)
    if capacity >= power_sum:
        return list(powers)
    total = capacity
    order = sorted(range(count), key=powers.__getitem__)
    allocation = [0.0] * count
    prefix = 0.0
    for k, j in enumerate(order):
        level = (total - prefix) / (count - k)
        if level <= powers[j]:
            for earlier in order[:k]:
                allocation[earlier] = powers[earlier]
            for later in order[k:]:
                allocation[later] = level
            return allocation
        allocation[j] = powers[j]
        prefix += powers[j]
    return allocation


def _demand_events(background: BuildingLoad) -> list[tuple[float, float]]:
    """Return step changes in background demand as ``(time, change)`` pairs."""
    events: list[tuple[float, float]] = []
    previous = 0.0
    for index, value in enumerate(background.demand_kw):
        if index == 0:
            events.append((background.start_h, value))
        elif value != previous:
            events.append((background.start_h + index * 0.5, value - previous))
        previous = value
    if previous != 0.0:
        events.append((background.end_h, -previous))
    return events


def plug_and_charge(
    sessions: Sequence[Session],
    *,
    background: BuildingLoad | None = None,
) -> float:
    """Return the highest total power if every car charges at full power.

    Every car starts charging at its own maximum power on arrival and stops
    when it is full or departs. With ``background``, the building demand is
    added to the uncontrolled car power and the highest sum is returned.

    Args:
        sessions: Charging sessions to replay.
        background: Optional half-hourly building demand.

    Returns:
        Peak total power in kW. With a background and no positive sessions,
        this is the peak building demand.
    """
    if background is not None:
        check_sessions_in_background(sessions, background)
    events: list[tuple[float, float]] = []
    for session in sessions:
        if session.energy_kwh <= 0.0:
            continue
        end = min(session.leave, session.arrive + session.energy_kwh / session.power_kw)
        events.append((session.arrive, session.power_kw))
        events.append((end, -session.power_kw))
    if background is not None:
        events.extend(_demand_events(background))
    if not events:
        return 0.0
    events.sort(key=lambda item: (item[0], item[1]))
    current = 0.0
    peak = 0.0
    for _, change in events:
        current += change
        peak = max(peak, current)
    return peak


def _validate(
    sessions: Sequence[Session],
    connection_kw: float,
    rule: str,
    stated_departures: Sequence[float] | None,
) -> None:
    if rule not in RULES:
        raise ValueError(f"unknown rule {rule!r}; expected one of {', '.join(RULES)}")
    if not math.isfinite(connection_kw) or connection_kw <= 0.0:
        raise ValueError("connection_kw must be a finite positive number")
    if stated_departures is not None and len(stated_departures) != len(sessions):
        raise ValueError("stated_departures must have the same length as sessions")
    for index, session in enumerate(sessions):
        if session.stay_h <= 0.0:
            raise ValueError(f"session {index}: departure must be after arrival")
        if session.energy_kwh < 0.0:
            raise ValueError(f"session {index}: energy must not be negative")
        if session.power_kw <= 0.0:
            raise ValueError(f"session {index}: power must be positive")


def _allocate_priority(
    order: list[int],
    capacity: float,
    powers: list[float],
    six_amp: bool,
) -> dict[int, float]:
    allocation: dict[int, float] = {}
    remaining = capacity
    for i in order:
        if six_amp:
            minimum = minimum_power_kw(powers[i])
            if remaining < minimum - _ENERGY_EPS:
                allocation[i] = 0.0
                continue
            draw = min(powers[i], remaining)
        else:
            draw = min(powers[i], remaining)
            if draw <= _ENERGY_EPS:
                allocation[i] = 0.0
                continue
        allocation[i] = draw
        remaining -= draw
        if remaining <= _ENERGY_EPS and not six_amp:
            break
    return allocation


def _allocate_share_six(
    active: list[int],
    capacity: float,
    powers: list[float],
    arrive: list[float],
    leave: list[float],
    received: list[float],
) -> dict[int, float]:
    """Least-received cars are admitted first, then remaining power is shared."""
    order = sorted(active, key=lambda i: (received[i], arrive[i], leave[i], i))
    allocation: dict[int, float] = {}
    remaining = capacity
    admitted: list[int] = []
    for i in order:
        minimum = minimum_power_kw(powers[i])
        if remaining >= minimum - _ENERGY_EPS:
            allocation[i] = minimum
            remaining -= minimum
            admitted.append(i)
        else:
            allocation[i] = 0.0
    while remaining > _ENERGY_EPS and admitted:
        open_cars = [i for i in admitted if allocation[i] < powers[i] - _ENERGY_EPS]
        if not open_cars:
            break
        share = remaining / len(open_cars)
        used = 0.0
        for i in open_cars:
            addition = min(share, powers[i] - allocation[i])
            if addition > 0.0:
                allocation[i] += addition
                remaining -= addition
                used += addition
        if used <= _ENERGY_EPS:
            break
    if remaining < 0.0:
        remaining = 0.0
    return allocation


def simulate(
    sessions: Sequence[Session],
    connection_kw: float,
    rule: str = "share",
    *,
    six_amp: bool = False,
    stated_departures: Sequence[float] | None = None,
    record_trace: bool = False,
    background: BuildingLoad | None = None,
) -> ReplayResult:
    """Replay a set of sessions against a garage connection limit.

    The replay is event-driven: allocations are constant between arrivals,
    departures, moments when a car becomes full, and (for equal sharing with
    ``six_amp``) 15-minute renewal points while a car waits.

    Args:
        sessions: Charging sessions to replay.
        connection_kw: Maximum total garage power, in kW.
        rule: ``"share"`` for equal shares with water-filling, ``"first"``
            for first come first served, or ``"leaving"`` for earliest
            departure first.
        six_amp: Enforce the 6 A minimum charger power. Cars that cannot get
            their minimum wait. With ``"share"``, cars that have received
            least energy are admitted first, the rest of the power is shared
            equally, and the choice is renewed at every event and at least
            every 15 minutes while a car waits.
        stated_departures: Optional departure times used only for ordering
            under the ``"leaving"`` rule. Cars still depart at their real
            ``leave`` time. Length must equal ``len(sessions)``.
        record_trace: Also store piecewise-constant total power segments.
        background: Optional half-hourly building demand. Homes are served
            first; cars share ``max(0, connection_kw - demand)``, which is
            constant within each half hour. Half-hour borders become events.

    Returns:
        A :class:`ReplayResult`.

    Raises:
        ValueError: If the rule, connection limit, sessions, or stated
            departure times are invalid.
    """
    sessions = tuple(sessions)
    _validate(sessions, connection_kw, rule, stated_departures)
    if background is not None:
        check_sessions_in_background(sessions, background)
    count = len(sessions)
    if count == 0:
        return ReplayResult((), (), (), 0.0, ())

    arrive = [session.arrive for session in sessions]
    leave = [session.leave for session in sessions]
    energy = [session.energy_kwh for session in sessions]
    power = [session.power_kw for session in sessions]
    if rule == "leaving" and stated_departures is not None:
        order_leave = [float(value) for value in stated_departures]
    else:
        order_leave = leave

    remain = list(energy)
    delivered = [0.0] * count
    received = [0.0] * count
    peak_session = [0.0] * count
    peak_total = 0.0
    trace: list[tuple[float, float, float]] = []

    arrivals = sorted(range(count), key=lambda i: (arrive[i], leave[i], i))
    active: set[int] = set()
    next_arrival = 0
    time = arrive[arrivals[0]]
    bg_start = background.start_h if background is not None else 0.0
    bg_values = background.demand_kw if background is not None else ()

    while next_arrival < count or active:
        while next_arrival < count and arrive[arrivals[next_arrival]] <= time + _TIME_EPS:
            index = arrivals[next_arrival]
            if remain[index] > _REMAIN_EPS:
                active.add(index)
            next_arrival += 1

        if active:
            expired = [
                index
                for index in active
                if leave[index] <= time + _TIME_EPS or remain[index] <= _REMAIN_EPS
            ]
            for index in expired:
                active.discard(index)

        allocation: dict[int, float] = {}
        if active:
            capacity = connection_kw
            if background is not None:
                slot = math.floor((time - bg_start) * 2.0 + 1e-9)
                capacity = connection_kw - bg_values[slot]
                if capacity < 0.0:
                    capacity = 0.0
            active_list = list(active)
            if len(active_list) == 1:
                index = active_list[0]
                if six_amp and capacity < minimum_power_kw(power[index]) - _ENERGY_EPS:
                    allocation = {index: 0.0}
                else:
                    allocation = {index: min(power[index], capacity)}
            elif rule == "share":
                if six_amp:
                    allocation = _allocate_share_six(
                        active_list, capacity, power, arrive, leave, received
                    )
                else:
                    shared = _waterfill([power[i] for i in active_list], capacity)
                    allocation = {index: shared[j] for j, index in enumerate(active_list)}
            elif rule == "first":
                order = sorted(active_list, key=lambda i: (arrive[i], leave[i], i))
                allocation = _allocate_priority(order, capacity, power, six_amp)
            else:
                order = sorted(active_list, key=lambda i: (order_leave[i], arrive[i], leave[i], i))
                allocation = _allocate_priority(order, capacity, power, six_amp)

        total_now = sum(allocation.values())
        if total_now > peak_total:
            peak_total = total_now
        for index, draw in allocation.items():
            if draw > peak_session[index]:
                peak_session[index] = draw

        waiting = (
            rule == "share"
            and six_amp
            and bool(active)
            and any(allocation.get(i, 0.0) <= _ENERGY_EPS for i in active)
        )

        next_time = arrive[arrivals[next_arrival]] if next_arrival < count else math.inf
        allocation_get = allocation.get
        for index in active:
            if leave[index] < next_time:
                next_time = leave[index]
            draw = allocation_get(index, 0.0)
            if draw > 0.0:
                fill_time = time + remain[index] / draw
                if fill_time < next_time:
                    next_time = fill_time
        if waiting:
            renewal = time + RENEW_HOURS
            if renewal < next_time:
                next_time = renewal
        if background is not None and active:
            step = (time - bg_start) * 2.0
            border = bg_start + (math.floor(step + 1e-9) + 1) * 0.5
            if border < next_time:
                next_time = border

        if not math.isfinite(next_time):
            break
        if next_time <= time:
            next_time = math.nextafter(time, math.inf)
        delta = next_time - time
        if delta > 0.0:
            if record_trace and total_now > 0.0:
                trace.append((time, next_time, total_now))
            for index in active:
                draw = allocation.get(index, 0.0)
                if draw > 0.0:
                    amount = min(remain[index], draw * delta)
                    remain[index] -= amount
                    delivered[index] += amount
                    received[index] += amount
        time = next_time

    missing = tuple(max(0.0, energy[i] - delivered[i]) for i in range(count))
    return ReplayResult(
        delivered_kwh=tuple(delivered),
        missing_kwh=missing,
        short=tuple(value > SHORT_THRESHOLD_KWH for value in missing),
        peak_total_kw=peak_total,
        peak_session_kw=tuple(peak_session),
        trace=tuple(trace),
    )
