from __future__ import annotations

import math

import pytest

from evgarage import (
    Session,
    best_possible,
    group_by_site,
    load_sessions,
    minimum_power_kw,
    needed,
    plug_and_charge,
    simulate,
)


def test_hand_example_share_fails_and_leaving_works() -> None:
    # Car A: 4 kWh in 2 h, 2 kW car. Car B: 6 kWh in 4 h, 3 kW car.
    # With 2.5 kW, equal share gives each 1.25 kW for 2 h: A gets 2.5 kWh,
    # leaving first gives A 2 kW for 2 h (4 kWh) and B the rest (6 kWh).
    a = Session("X", 0, 0.0, 2.0, 4.0, 2.0)
    b = Session("X", 1, 0.0, 4.0, 6.0, 3.0)
    shared = simulate([a, b], 2.5, "share")
    assert shared.delivered_kwh == pytest.approx((2.5, 6.0), abs=1e-6)
    assert shared.short == (True, False)
    assert shared.missing_kwh[0] == pytest.approx(1.5, abs=1e-6)

    leaving = simulate([a, b], 2.5, "leaving")
    assert leaving.short == (False, False)
    assert leaving.missing_kwh == pytest.approx((0.0, 0.0), abs=1e-6)

    assert needed([a, b], "leaving") == pytest.approx(2.5, abs=1e-3)
    assert needed([a, b], "share") == pytest.approx(4.0, abs=1e-3)
    assert best_possible([a, b]) == pytest.approx(2.5, abs=1e-6)


def test_hand_example_ten_kwh_in_two_and_ten_hours() -> None:
    short_stay = Session("X", 0, 0.0, 2.0, 10.0, 11.0)
    long_stay = Session("X", 1, 0.0, 10.0, 10.0, 11.0)
    assert best_possible([short_stay, long_stay]) == pytest.approx(5.0, abs=1e-6)


def test_hand_example_eight_and_twelve_kwh_in_four_hours() -> None:
    first = Session("X", 0, 0.0, 4.0, 8.0, 11.0)
    second = Session("X", 1, 0.0, 4.0, 12.0, 11.0)
    assert best_possible([first, second]) == pytest.approx(5.0, abs=1e-6)


def test_leaving_first_is_not_always_best_possible() -> None:
    # Fast car A (11 kW) needs 20 kWh within 2 h, so it needs 10 kW average.
    # Slow car B (3 kW) needs 11 kWh within 4 h. Leaving first charges A at
    # 11 kW and finishes it early, starving B; best possible uses 10 kW for A
    # and 2.5 kW plus 3 kW for B at 12.5 kW.
    a = Session("Z", 0, 0.0, 2.0, 20.0, 11.0)
    b = Session("Z", 1, 0.0, 4.0, 11.0, 3.0)
    assert best_possible([a, b]) == pytest.approx(12.5, abs=1e-6)
    assert needed([a, b], "leaving") == pytest.approx(13.45, abs=0.01)


def test_energy_conservation_and_limits() -> None:
    ber = group_by_site(load_sessions())["BER"]
    for rule in ("share", "first", "leaving"):
        for six_amp in (False, True):
            result = simulate(ber, 18.0, rule, six_amp=six_amp)
            for index, session in enumerate(ber):
                delivered = result.delivered_kwh[index]
                missing = result.missing_kwh[index]
                assert delivered >= 0.0
                assert missing >= 0.0
                assert delivered <= session.energy_kwh + 1e-8
                assert delivered + missing == pytest.approx(session.energy_kwh, abs=1e-6)
                assert result.short[index] == (missing > 0.1)
                assert result.peak_session_kw[index] <= session.power_kw + 1e-9
            assert result.peak_total_kw <= 18.0 + 1e-9
            assert result.peak_total_kw > 0.0


def test_six_amp_minimum_and_waiting() -> None:
    assert minimum_power_kw(11.0) == pytest.approx(4.14)
    assert minimum_power_kw(8.0) == pytest.approx(1.38)
    assert minimum_power_kw(7.0) == pytest.approx(1.38)
    assert minimum_power_kw(1.0) == pytest.approx(1.0)

    session = Session("X", 0, 0.0, 10.0, 10.0, 3.5)
    without = simulate([session], 1.0, "share", six_amp=False)
    with_six = simulate([session], 1.0, "share", six_amp=True)
    assert without.missing_kwh == pytest.approx((0.0,), abs=1e-6)
    assert with_six.delivered_kwh == pytest.approx((0.0,), abs=1e-9)
    assert with_six.short == (True,)


def test_six_counts_at_24_kw_on_ask() -> None:
    ask = group_by_site(load_sessions())["ASK"]
    counts = []
    for six_amp in (False, True):
        for rule in ("share", "first", "leaving"):
            counts.append(simulate(ask, 24.0, rule, six_amp=six_amp).short_count)
    assert counts == [64, 152, 0, 80, 149, 0]


def test_share_at_24_kw_energy_and_worst_session() -> None:
    ask = group_by_site(load_sessions())["ASK"]
    result = simulate(ask, 24.0, "share")
    assert result.short_count == 64
    assert result.missed_energy_pct == pytest.approx(0.211, abs=0.001)
    assert result.worst_missing_kwh == pytest.approx(10.28, abs=0.02)


def test_plug_and_charge_and_trace() -> None:
    a = Session("X", 0, 0.0, 4.0, 10.0, 5.0)
    b = Session("X", 1, 1.0, 3.0, 20.0, 5.0)
    assert plug_and_charge([a, b]) == pytest.approx(10.0)
    traced = simulate([a, b], 6.0, "leaving", record_trace=True)
    assert traced.trace
    assert all(end > start for start, end, _ in traced.trace)
    assert all(power <= 6.0 + 1e-9 for _, _, power in traced.trace)


def test_clear_errors() -> None:
    session = Session("X", 0, 0.0, 2.0, 4.0, 2.0)
    with pytest.raises(ValueError, match="unknown rule"):
        simulate([session], 5.0, "other")
    for bad in (0.0, -1.0, math.nan, math.inf):
        with pytest.raises(ValueError, match="connection_kw"):
            simulate([session], bad)
    with pytest.raises(ValueError, match="stated_departures"):
        simulate([session], 5.0, "leaving", stated_departures=[1.0, 2.0])
    with pytest.raises(ValueError, match="departure"):
        simulate([Session("X", 0, 2.0, 2.0, 1.0, 2.0)], 5.0)
    with pytest.raises(ValueError, match="power"):
        simulate([Session("X", 0, 0.0, 2.0, 1.0, 0.0)], 5.0)
    with pytest.raises(ValueError, match="unknown rule"):
        needed([session], "other")
    assert needed([], "share") == 0.0
    assert best_possible([]) == 0.0
