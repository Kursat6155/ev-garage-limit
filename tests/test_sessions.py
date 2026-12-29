from __future__ import annotations

import gzip
from datetime import datetime
from pathlib import Path

import pytest

from evgarage import (
    EPOCH,
    Session,
    group_by_site,
    hours_from_timestamp,
    load_sessions,
    timestamp_from_hours,
)


def test_bundled_data_counts_and_sites() -> None:
    sessions = load_sessions()
    assert len(sessions) == 34499
    by_site = group_by_site(sessions)
    assert len(by_site) == 12
    ask = by_site["ASK"]
    assert len(ask) == 6371
    assert len({session.car for session in ask}) == 21
    car_power: dict[int, float] = {}
    for session in ask:
        car_power.setdefault(session.car, session.power_kw)
    assert sum(car_power.values()) == pytest.approx(122.9263, abs=1e-4)
    span = max(s.leave for s in ask) - min(s.arrive for s in ask)
    mean_draw = sum(s.energy_kwh for s in ask) / span
    assert mean_draw == pytest.approx(6.05, abs=0.01)


def test_site_filter_and_timestamps() -> None:
    ber = load_sessions(site="BER")
    assert len(ber) == 308
    assert all(session.site == "BER" for session in ber)
    assert EPOCH == datetime(2018, 1, 1)
    assert EPOCH.weekday() == 0
    assert hours_from_timestamp("2018-01-08 00:00:00") == pytest.approx(168.0)
    assert timestamp_from_hours(168.0) == datetime(2018, 1, 8)


def test_power_is_raised_when_stay_is_too_short(tmp_path: Path) -> None:
    path = tmp_path / "sessions.csv.gz"
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        handle.write("site,car,arrive,leave,energy_kwh,power_kw\n")
        handle.write("X,1,2018-01-01 00:00:00,2018-01-01 02:00:00,5.0,1.0\n")
        handle.write("X,2,2018-01-01 00:00:00,2018-01-01 02:00:00,4.0,3.0\n")
    sessions = load_sessions(path)
    assert sessions[0].power_kw == pytest.approx(2.5 * 1.000001, rel=0, abs=1e-9)
    assert sessions[1].power_kw == pytest.approx(3.0)


def test_invalid_rows_raise_clear_errors(tmp_path: Path) -> None:
    bad_header = tmp_path / "bad_header.csv"
    bad_header.write_text("site,car,arrive\nX,1,2018-01-01\n", encoding="utf-8")
    with pytest.raises(ValueError, match="must contain"):
        load_sessions(bad_header)

    bad_time = tmp_path / "bad_time.csv"
    bad_time.write_text(
        "site,car,arrive,leave,energy_kwh,power_kw\n"
        "X,1,2018-01-01 02:00:00,2018-01-01 01:00:00,1.0,3.0\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="departure"):
        load_sessions(bad_time)

    bad_energy = tmp_path / "bad_energy.csv"
    bad_energy.write_text(
        "site,car,arrive,leave,energy_kwh,power_kw\n"
        "X,1,2018-01-01 00:00:00,2018-01-01 02:00:00,0.0,3.0\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="positive"):
        load_sessions(bad_energy)

    with pytest.raises(FileNotFoundError):
        load_sessions(tmp_path / "missing.csv")


def test_session_properties() -> None:
    session = Session("X", 1, 10.0, 14.0, 8.0, 4.0)
    assert session.stay_h == pytest.approx(4.0)
    assert session.required_kw == pytest.approx(2.0)
    assert session.slack_h == pytest.approx(2.0)
