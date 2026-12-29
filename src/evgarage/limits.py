"""Connection limits: smallest connection for no shortfall and LP lower bound."""

from __future__ import annotations

import math
from typing import Sequence

from .building import BuildingLoad, check_sessions_in_background
from .garage import RULES, simulate
from .sessions import Session

STRICT_MISS_KWH = 1e-6


def needed(
    sessions: Sequence[Session],
    rule: str,
    *,
    six_amp: bool = False,
    stated_departures: Sequence[float] | None = None,
    tolerance_kw: float = 1e-5,
    background: BuildingLoad | None = None,
) -> float:
    """Find the smallest connection with no session missing over 1e-6 kWh.

    The search uses bisection. The strict 1e-6 kWh threshold is set by a few
    rushed sessions in real data: one nearly impossible early departure can
    dominate the result even though most sessions have ample slack. With a
    building background, the connection is at least the peak building demand.

    Args:
        sessions: Charging sessions to replay.
        rule: Scheduling rule passed to :func:`simulate`.
        six_amp: Enforce the 6 A minimum charger power.
        stated_departures: Optional stated departure times for ``"leaving"``.
        tolerance_kw: Width of the final connection interval, in kW.
        background: Optional half-hourly building demand served first.

    Returns:
        The upper end of the final interval, a feasible connection in kW.
    """
    sessions = tuple(sessions)
    if rule not in RULES:
        raise ValueError(f"unknown rule {rule!r}; expected one of {', '.join(RULES)}")
    if background is not None:
        check_sessions_in_background(sessions, background)
    if not sessions:
        return background.peak_kw if background is not None else 0.0
    positive = [session for session in sessions if session.energy_kwh > 0.0]
    if not positive:
        return background.peak_kw if background is not None else 0.0
    max_rate = max(session.energy_kwh / session.stay_h for session in positive)

    def too_much_missing(connection: float) -> bool:
        result = simulate(
            sessions,
            connection,
            rule,
            six_amp=six_amp,
            stated_departures=stated_departures,
            background=background,
        )
        return any(missing > STRICT_MISS_KWH for missing in result.missing_kwh)

    low = max_rate
    if background is not None:
        low = max(low, background.peak_kw)
    high = max(low * 1.5, low + 1e-3, 1e-3)
    while too_much_missing(high):
        high *= 2.0
    while high - low > tolerance_kw:
        middle = 0.5 * (low + high)
        if too_much_missing(middle):
            low = middle
        else:
            high = middle
    return high


def best_possible(
    sessions: Sequence[Session],
    *,
    background: BuildingLoad | None = None,
) -> float:
    """Return the LP lower bound with full knowledge of all future sessions.

    The LP uses intervals between arrival and departure events, and also
    between half-hour borders when a background demand is given. Variables
    are the power of each present car in each interval and the garage
    connection limit. It minimises the connection subject to every car
    receiving its requested energy within its stay and all instantaneous
    limits. With a background, car power in each interval is limited by the
    connection minus the building demand, and the connection is at least the
    peak building demand. No causal scheduling rule can do with less.

    Args:
        sessions: Charging sessions.
        background: Optional half-hourly building demand served first.

    Returns:
        Minimum connection power in kW.

    Raises:
        RuntimeError: If the LP solver does not find an optimal solution.
    """
    sessions = tuple(sessions)
    if background is not None:
        check_sessions_in_background(sessions, background)
        positive = tuple(session for session in sessions if session.energy_kwh > 0.0)
        return _best_possible_background(positive, background)
    sessions = tuple(session for session in sessions if session.energy_kwh > 0.0)
    if not sessions:
        return 0.0
    try:
        import numpy as np
        from scipy.optimize import linprog
        from scipy.sparse import coo_matrix
    except ImportError as exc:  # pragma: no cover - exercised only without scipy
        raise ImportError("best_possible requires scipy") from exc

    times = sorted(
        {session.arrive for session in sessions} | {session.leave for session in sessions}
    )
    time_index = {value: index for index, value in enumerate(times)}
    interval_count = len(times) - 1
    interval_terms: list[list[tuple[int, float]]] = [[] for _ in range(interval_count)]
    energy_rows: list[int] = []
    energy_cols: list[int] = []
    energy_vals: list[float] = []
    upper_bounds: list[float | None] = []
    variable_count = 0

    for row, session in enumerate(sessions):
        first = time_index[session.arrive]
        last = time_index[session.leave]
        for interval in range(first, last):
            dt = times[interval + 1] - times[interval]
            if dt <= 0.0:
                continue
            variable = variable_count
            variable_count += 1
            interval_terms[interval].append((variable, dt))
            energy_rows.append(row)
            energy_cols.append(variable)
            energy_vals.append(dt)
            upper_bounds.append(session.power_kw)

    connection_variable = variable_count
    variable_count += 1
    upper_bounds.append(None)

    rows: list[int] = []
    cols: list[int] = []
    vals: list[float] = []
    for interval, terms in enumerate(interval_terms):
        if not terms:
            continue
        row = len(sessions) + interval
        for variable, _ in terms:
            rows.append(row)
            cols.append(variable)
            vals.append(1.0)
        rows.append(row)
        cols.append(connection_variable)
        vals.append(-1.0)

    constraints = coo_matrix(
        (vals, (rows, cols)), shape=(len(sessions) + interval_count, variable_count)
    ).tocsr()
    energy_matrix = coo_matrix(
        (energy_vals, (energy_rows, energy_cols)),
        shape=(len(sessions), variable_count),
    ).tocsr()
    objective = np.zeros(variable_count)
    objective[connection_variable] = 1.0
    bounds = [(0.0, upper) for upper in upper_bounds]
    solution = linprog(
        objective,
        A_ub=constraints,
        b_ub=np.zeros(len(sessions) + interval_count),
        A_eq=energy_matrix,
        b_eq=np.array([session.energy_kwh for session in sessions]),
        bounds=bounds,
        method="highs",
    )
    if solution.status != 0:
        raise RuntimeError(f"LP solver failed: {solution.message}")
    return float(solution.fun)


def _best_possible_background(
    sessions: tuple[Session, ...], background: BuildingLoad
) -> float:
    if not sessions:
        return background.peak_kw
    try:
        import numpy as np
        from scipy.optimize import linprog
        from scipy.sparse import coo_matrix
    except ImportError as exc:  # pragma: no cover - exercised only without scipy
        raise ImportError("best_possible requires scipy") from exc

    first_time = min(session.arrive for session in sessions)
    last_time = max(session.leave for session in sessions)
    times_set = {session.arrive for session in sessions} | {
        session.leave for session in sessions
    }
    first_border = math.ceil((first_time - background.start_h) / 0.5 - 1e-9)
    last_border = math.floor((last_time - background.start_h) / 0.5 + 1e-9)
    for step in range(first_border, last_border + 1):
        border = background.start_h + step * 0.5
        if first_time < border < last_time:
            times_set.add(border)
    times = sorted(times_set)
    time_index = {value: index for index, value in enumerate(times)}
    interval_count = len(times) - 1
    interval_terms: list[list[int]] = [[] for _ in range(interval_count)]
    energy_rows: list[int] = []
    energy_cols: list[int] = []
    energy_vals: list[float] = []
    upper_bounds: list[float | None] = []
    variable_count = 0

    for row, session in enumerate(sessions):
        first = time_index[session.arrive]
        last = time_index[session.leave]
        for interval in range(first, last):
            dt = times[interval + 1] - times[interval]
            if dt <= 0.0:
                continue
            variable = variable_count
            variable_count += 1
            interval_terms[interval].append(variable)
            energy_rows.append(row)
            energy_cols.append(variable)
            energy_vals.append(dt)
            upper_bounds.append(session.power_kw)

    connection_variable = variable_count
    variable_count += 1
    upper_bounds.append(None)

    rows: list[int] = []
    cols: list[int] = []
    vals: list[float] = []
    b_ub = np.zeros(len(sessions) + interval_count)
    for interval, variables in enumerate(interval_terms):
        if not variables:
            continue
        row = len(sessions) + interval
        for variable in variables:
            rows.append(row)
            cols.append(variable)
            vals.append(1.0)
        rows.append(row)
        cols.append(connection_variable)
        vals.append(-1.0)
        b_ub[row] = -background.demand_at(times[interval])

    constraints = coo_matrix(
        (vals, (rows, cols)), shape=(len(sessions) + interval_count, variable_count)
    ).tocsr()
    energy_matrix = coo_matrix(
        (energy_vals, (energy_rows, energy_cols)),
        shape=(len(sessions), variable_count),
    ).tocsr()
    objective = np.zeros(variable_count)
    objective[connection_variable] = 1.0
    bounds = [(0.0, upper) for upper in upper_bounds]
    bounds[connection_variable] = (background.peak_kw, None)
    solution = linprog(
        objective,
        A_ub=constraints,
        b_ub=b_ub,
        A_eq=energy_matrix,
        b_eq=np.array([session.energy_kwh for session in sessions]),
        bounds=bounds,
        method="highs",
    )
    if solution.status != 0:
        raise RuntimeError(f"LP solver failed: {solution.message}")
    return float(solution.fun)


def windowed_bound(
    sessions: Sequence[Session],
    background: BuildingLoad,
    leaving_kw: float,
    *,
    margin_kw: float = 0.3,
    window_h: float = 60.0,
) -> float:
    """Return a lower bound from LP windows around leaving-first shortfalls.

    The leaving-first rule is replayed at ``leaving_kw - margin_kw``. For
    every session that then misses more than 1e-6 kWh, all sessions arriving
    within ``window_h`` hours of it are solved with :func:`best_possible` and
    the largest window value is returned. A window contains a subset of the
    record; any schedule for the whole record is feasible for the subset, so
    each window LP is a valid lower bound for the whole record. If no session
    misses energy, the peak background demand is returned.

    Args:
        sessions: Charging sessions.
        background: Half-hourly building demand served first.
        leaving_kw: Leaving-first connection used for the shortfall check.
        margin_kw: Amount subtracted from ``leaving_kw`` for the check.
        window_h: Maximum arrival-time distance covered by a window, in hours.

    Returns:
        The highest window LP bound in kW.
    """
    sessions = tuple(sessions)
    check_sessions_in_background(sessions, background)
    result = simulate(
        sessions,
        leaving_kw - margin_kw,
        "leaving",
        background=background,
    )
    short_indices = [
        index
        for index, missing in enumerate(result.missing_kwh)
        if missing > STRICT_MISS_KWH
    ]
    bounds = []
    for index in short_indices:
        reference = sessions[index].arrive
        window = [
            session for session in sessions if abs(session.arrive - reference) <= window_h
        ]
        bounds.append(best_possible(window, background=background))
    return max(bounds) if bounds else background.peak_kw


def feasible_connection(
    sessions: Sequence[Session],
    connection_kw: float,
    rule: str,
    *,
    six_amp: bool = False,
    stated_departures: Sequence[float] | None = None,
) -> bool:
    """Return True when no session misses more than 1e-6 kWh."""
    if not math.isfinite(connection_kw):
        return False
    result = simulate(
        sessions,
        connection_kw,
        rule,
        six_amp=six_amp,
        stated_departures=stated_departures,
    )
    return all(missing <= STRICT_MISS_KWH for missing in result.missing_kwh)
