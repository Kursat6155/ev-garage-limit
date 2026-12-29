from __future__ import annotations

from datetime import datetime

import pytest

from evgarage import (
    BuildingLoad,
    Session,
    best_possible,
    group_by_site,
    load_building,
    load_sessions,
    local_to_gmt,
    needed,
    plug_and_charge,
    simulate,
    table_row,
    windowed_bound,
)


def test_hand_case_background_by_hand() -> None:
    # One car for two half hours, 2 kWh, 3 kW car limit. Homes draw 3 kW
    # then 1 kW. At 4 kW the car gets 1 kW for 0.5 h and 3 kW for 0.5 h:
    # 0.5 + 1.5 = 2 kWh.
    car = Session("X", 0, 0.0, 1.0, 2.0, 3.0)
    background = BuildingLoad(0.0, (3.0, 1.0))
    result = simulate([car], 4.0, "share", background=background, record_trace=True)
    assert result.delivered_kwh == pytest.approx((2.0,), abs=1e-9)
    assert result.missing_kwh == pytest.approx((0.0,), abs=1e-9)
    assert result.short == (False,)
    assert result.peak_total_kw == pytest.approx(3.0, abs=1e-9)
    for start, _, power in result.trace:
        assert background.demand_at(start) + power <= 4.0 + 1e-9

    # Below 4 kW the available energy is 0.5 * (C - 3) + 0.5 * (C - 1),
    # which reaches 2 kWh only at C = 4 kW.
    assert needed([car], "share", background=background, tolerance_kw=1e-6) == pytest.approx(
        4.0, abs=1e-4
    )
    assert best_possible([car], background=background) == pytest.approx(4.0, abs=1e-6)
    # Uncontrolled: 3 kW car plus 3 kW homes at hour 0, before the car fills.
    assert plug_and_charge([car], background=background) == pytest.approx(6.0, abs=1e-9)
    assert plug_and_charge([car]) == pytest.approx(3.0, abs=1e-9)


def test_zero_background_equals_no_background() -> None:
    a = Session("X", 0, 0.0, 2.0, 4.0, 2.0)
    b = Session("X", 1, 0.0, 4.0, 6.0, 3.0)
    zero = BuildingLoad(0.0, (0.0,) * 8)
    for rule in ("share", "first", "leaving"):
        for six_amp in (False, True):
            plain = simulate([a, b], 2.5, rule, six_amp=six_amp)
            with_zero = simulate([a, b], 2.5, rule, six_amp=six_amp, background=zero)
            assert with_zero.delivered_kwh == pytest.approx(plain.delivered_kwh, abs=1e-9)
            assert with_zero.missing_kwh == pytest.approx(plain.missing_kwh, abs=1e-9)
            assert with_zero.short == plain.short
            assert with_zero.peak_total_kw == pytest.approx(plain.peak_total_kw, abs=1e-9)
            assert with_zero.peak_session_kw == pytest.approx(
                plain.peak_session_kw, abs=1e-9
            )
    assert plug_and_charge([a, b], background=zero) == pytest.approx(
        plug_and_charge([a, b])
    )
    assert needed([a, b], "leaving", background=zero, tolerance_kw=1e-4) == pytest.approx(
        needed([a, b], "leaving", tolerance_kw=1e-4), abs=1e-9
    )
    assert best_possible([a, b], background=zero) == pytest.approx(
        best_possible([a, b]), abs=1e-6
    )


def test_homes_plus_cars_never_exceed_connection_unless_homes_alone_do() -> None:
    ask = group_by_site(load_sessions())["ASK"]
    background = load_building(40, 0)
    connection = background.peak_kw
    result = simulate(ask, connection, "leaving", background=background, record_trace=True)
    assert result.trace
    for start, _, power in result.trace:
        demand = background.demand_at(start)
        assert demand <= connection + 1e-9
        assert demand + power <= connection + 1e-9

    # When homes alone exceed the connection, the car receives zero then.
    home_peak = BuildingLoad(0.0, (3.0, 1.0))
    car = Session("X", 0, 0.0, 1.0, 2.0, 3.0)
    limited = simulate([car], 2.0, "share", background=home_peak, record_trace=True)
    assert home_peak.demand_at(0.0) > 2.0
    assert limited.delivered_kwh == pytest.approx((0.5,), abs=1e-9)
    for start, _, power in limited.trace:
        assert home_peak.demand_at(start) + power <= 2.0 + 1e-9


def test_calendar_mapping() -> None:
    monday = datetime(2019, 1, 14)
    mapped = local_to_gmt(monday)
    assert monday.weekday() == 0
    assert mapped == datetime(2013, 1, 14)
    assert mapped.weekday() == 0
    assert table_row(monday) == 13 * 48

    summer = datetime(2019, 7, 1, 18)
    assert local_to_gmt(summer) == datetime(2013, 7, 1, 17)
    assert table_row(summer) == (181 * 24 + 17) * 2

    year_2018 = datetime(2018, 11, 12)
    assert local_to_gmt(year_2018) == datetime(2013, 11, 11)
    assert table_row(year_2018) == 314 * 48

    year_2020 = datetime(2020, 1, 1)
    assert local_to_gmt(year_2020) == datetime(2013, 1, 2)
    assert year_2020.weekday() == local_to_gmt(year_2020).weekday()
    assert table_row(year_2020) == 48

    background = load_building(40, 0)
    assert len(background.demand_kw) == 21744
    assert background.start_h == 7560.0
    assert background.end_h == 18432.0
    assert background.demand_at(7560.0) == background.demand_kw[0]
    assert background.demand_at(18431.9) == background.demand_kw[-1]


@pytest.mark.parametrize(
    ("homes", "index", "values"),
    [
        (40, 0, (48.8, 101.8, 81.8, 85.7, 55.8, 52.6)),
        (40, 12, (50.8, 103.8, 85.2, 80.9, 57.6, 57.2)),
        (40, 16, (50.0, 103.3, 88.9, 93.0, 64.9, 53.4)),
    ],
)
def test_known_results_of_three_buildings(homes, index, values) -> None:
    ask = group_by_site(load_sessions())["ASK"]
    background = load_building(homes, index)
    own, plug, share, first, leaving, bound = values
    assert background.peak_kw == pytest.approx(own, abs=0.06)
    assert plug_and_charge(ask, background=background) == pytest.approx(plug, abs=0.06)
    assert needed(ask, "share", background=background, tolerance_kw=0.01) == pytest.approx(
        share, abs=0.07
    )
    assert needed(ask, "first", background=background, tolerance_kw=0.01) == pytest.approx(
        first, abs=0.07
    )
    leaving_kw = needed(ask, "leaving", background=background, tolerance_kw=0.01)
    assert leaving_kw == pytest.approx(leaving, abs=0.07)
    assert windowed_bound(ask, background, leaving_kw) == pytest.approx(bound, abs=0.06)


def test_clear_errors_for_times_outside_covered_range() -> None:
    with pytest.raises(ValueError, match="covered"):
        local_to_gmt(datetime(2018, 11, 11, 23, 30))
    with pytest.raises(ValueError, match="covered"):
        local_to_gmt(datetime(2020, 2, 8, 0, 0))
    with pytest.raises(ValueError, match="covered"):
        table_row(datetime(2021, 1, 1))

    background = load_building(40, 0)
    with pytest.raises(ValueError, match="covered"):
        background.demand_at(background.start_h - 0.1)
    with pytest.raises(ValueError, match="covered"):
        background.demand_at(background.end_h)
    session = Session("X", 0, 0.0, 1.0, 1.0, 1.0)
    with pytest.raises(ValueError, match="outside the background"):
        simulate([session], 5.0, background=background)
    with pytest.raises(ValueError, match="homes"):
        load_building(50)
    with pytest.raises(ValueError, match="index"):
        load_building(40, 99)
    with pytest.raises(ValueError, match="demand_kw"):
        BuildingLoad(0.0, (1.0, -1.0))
