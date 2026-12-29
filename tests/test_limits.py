from __future__ import annotations

import pytest

from evgarage import (
    best_possible,
    feasible_connection,
    group_by_site,
    load_sessions,
    needed,
    plug_and_charge,
    simulate,
)

KNOWN = {
    "ASK": (63.7, 47.5, 46.2, 21.0, 19.20),
    "TRO_R": (102.5, 93.2, 83.5, 55.4, 40.04),
    "OSL_S": (38.6, 31.7, 32.6, 25.5, 16.95),
    "BER": (13.5, 12.9, 12.0, 7.5, 7.03),
}


@pytest.fixture(scope="module")
def known_results() -> dict[str, tuple[float, float, float, float, float]]:
    by_site = group_by_site(load_sessions())
    computed = {}
    for site in KNOWN:
        sessions = by_site[site]
        computed[site] = (
            plug_and_charge(sessions),
            needed(sessions, "share"),
            needed(sessions, "first"),
            needed(sessions, "leaving"),
            best_possible(sessions),
        )
    return computed


def test_known_results_for_four_garages(known_results) -> None:
    for site, expected in KNOWN.items():
        values = known_results[site]
        for index in range(4):
            assert values[index] == pytest.approx(expected[index], abs=0.06)
        assert values[4] == pytest.approx(expected[4], abs=0.01)


def test_best_possible_is_never_above_a_rule(known_results) -> None:
    for values in known_results.values():
        plug, share, first, leaving, best = values
        assert best <= min(share, first, leaving) + 1e-4
        assert best <= plug + 1e-6


def test_needed_is_feasible_at_the_returned_connection() -> None:
    by_site = group_by_site(load_sessions())
    ber = by_site["BER"]
    value = needed(ber, "share", tolerance_kw=1e-4)
    assert feasible_connection(ber, value, "share")
    result = simulate(ber, value, "share")
    assert max(result.missing_kwh) <= 1e-6 + 1e-9
