"""Connection limits: smallest connection for no shortfall and LP lower bound."""

from __future__ import annotations

import math
from typing import Sequence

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
) -> float:
    """Find the smallest connection with no session missing over 1e-6 kWh.

    The search uses bisection. The strict 1e-6 kWh threshold is set by a few
    rushed sessions in real data: one nearly impossible early departure can
    dominate the result even though most sessions have ample slack.

    Args:
        sessions: Charging sessions to replay.
        rule: Scheduling rule passed to :func:`simulate`.
        six_amp: Enforce the 6 A minimum charger power.
        stated_departures: Optional stated departure times for ``"leaving"``.
        tolerance_kw: Width of the final connection interval, in kW.

    Returns:
        The upper end of the final interval, a feasible connection in kW.
    """
    sessions = tuple(sessions)
    if rule not in RULES:
        raise ValueError(f"unknown rule {rule!r}; expected one of {', '.join(RULES)}")
    if not sessions:
        return 0.0
    positive = [session for session in sessions if session.energy_kwh > 0.0]
    if not positive:
        return 0.0
    max_rate = max(session.energy_kwh / session.stay_h for session in positive)

    def too_much_missing(connection: float) -> bool:
        result = simulate(
            sessions,
            connection,
            rule,
            six_amp=six_amp,
            stated_departures=stated_departures,
        )
        return any(missing > STRICT_MISS_KWH for missing in result.missing_kwh)

    low = max_rate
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


def best_possible(sessions: Sequence[Session]) -> float:
    """Return the LP lower bound with full knowledge of all future sessions.

    The LP uses intervals between arrival and departure events. Variables are
    the power of each present car in each interval and the garage connection
    limit. It minimises the connection subject to every car receiving its
    requested energy within its stay and all instantaneous limits. No causal
    scheduling rule can do with less.

    Args:
        sessions: Charging sessions.

    Returns:
        Minimum connection power in kW.

    Raises:
        RuntimeError: If the LP solver does not find an optimal solution.
    """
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
