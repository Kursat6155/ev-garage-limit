"""Run the deterministic study and write ``results/study.json``.

The heavy parts run in at most four worker processes. Every random choice uses
a fixed seed so that the output file is identical on every run and platform
(up to floating-point rounding).
"""

from __future__ import annotations

import json
import math
import os
import random
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import numpy as np  # noqa: E402

from evgarage import (  # noqa: E402
    EPOCH,
    Session,
    best_possible,
    group_by_site,
    load_sessions,
    needed,
    plug_and_charge,
    simulate,
    timestamp_from_hours,
)

CONNECTION_SIZES = (12, 16, 20, 24, 28, 32, 40)
CURVE_SITES = ("ASK", "TRO_R")
WRONG_SIZES = (20, 24, 28)
WRONG_SIGMAS = (0.5, 1.0, 2.0, 4.0)
WRONG_SEEDS = 20
GARAGE_SIZES = (5, 10, 20, 40, 80)
GARAGE_DRAWS = 40
GARAGE_SEED = 0
WINDOW_HOURS = 28 * 24
PROCESSES = min(4, os.cpu_count() or 1)

_STATE: dict = {}


def _build_windows(sessions: list[Session]):
    records: dict[tuple[str, int], list[Session]] = defaultdict(list)
    for session in sessions:
        records[(session.site, session.car)].append(session)
    for items in records.values():
        items.sort(key=lambda s: (s.arrive, s.leave))

    mondays: list[float] = []
    day = datetime(2018, 10, 1)
    last_day = datetime(2021, 1, 31)
    while day <= last_day:
        if day.weekday() == 0:
            mondays.append((day - EPOCH).total_seconds() / 3600.0)
        day += timedelta(days=1)

    windows: dict[tuple[str, int], list[float]] = {}
    for key, items in records.items():
        first = min(s.arrive for s in items)
        last = max(s.leave for s in items)
        available = [m for m in mondays if m >= first - 1e-9 and m + WINDOW_HOURS <= last + 1e-9]
        nonempty = [
            m
            for m in available
            if any(m - 1e-9 <= session.arrive < m + WINDOW_HOURS for session in items)
        ]
        if nonempty:
            windows[key] = nonempty
    return records, windows


def _init_worker() -> None:
    sessions = load_sessions()
    by_site = group_by_site(sessions)
    records, windows = _build_windows(sessions)
    _STATE["by_site"] = by_site
    _STATE["records"] = records
    _STATE["windows"] = windows
    _STATE["keys"] = sorted(windows)


def _task_site_table(site: str) -> dict:
    sessions = _STATE["by_site"][site]
    car_power: dict[int, float] = {}
    for session in sessions:
        car_power.setdefault(session.car, session.power_kw)
    events: list[tuple[float, int]] = []
    for session in sessions:
        events.append((session.arrive, 1))
        events.append((session.leave, -1))
    events.sort(key=lambda item: (item[0], item[1]))
    current = 0
    most_together = 0
    for _, change in events:
        current += change
        if current > most_together:
            most_together = current
    start = min(s.arrive for s in sessions)
    end = max(s.leave for s in sessions)
    energy = sum(s.energy_kwh for s in sessions)
    return {
        "sessions": len(sessions),
        "cars": len(car_power),
        "start_date": timestamp_from_hours(start).date().isoformat(),
        "end_date": timestamp_from_hours(end).date().isoformat(),
        "sum_car_power_kw": sum(car_power.values()),
        "max_cars_together": most_together,
        "mean_draw_kw": energy / (end - start),
        "needed_kw": {
            "plug": plug_and_charge(sessions),
            "share": needed(sessions, "share"),
            "first": needed(sessions, "first"),
            "leaving": needed(sessions, "leaving"),
            "best_possible": best_possible(sessions),
        },
    }


def _task_site_curves(site: str) -> dict:
    sessions = _STATE["by_site"][site]
    rules: dict[str, dict] = {}
    for rule in ("share", "first", "leaving"):
        rules[rule] = {}
        for six_amp in (False, True):
            key = "with_six_amp" if six_amp else "without_six_amp"
            short_sessions: list[int] = []
            missed_pct: list[float] = []
            worst_kwh: list[float] = []
            for size in CONNECTION_SIZES:
                result = simulate(sessions, float(size), rule, six_amp=six_amp)
                short_sessions.append(result.short_count)
                missed_pct.append(result.missed_energy_pct)
                worst_kwh.append(result.worst_missing_kwh)
            rules[rule][key] = {
                "short_sessions": short_sessions,
                "missed_energy_pct": missed_pct,
                "worst_missing_kwh": worst_kwh,
            }
    return {
        "sizes_kw": list(CONNECTION_SIZES),
        "rules": rules,
    }


def _task_wrong_group(args: tuple[int, float]) -> list[int]:
    size, sigma = args
    sessions = _STATE["by_site"]["ASK"]
    counts: list[int] = []
    for seed in range(WRONG_SEEDS):
        rng = np.random.default_rng(seed)
        noise = rng.normal(0.0, sigma, len(sessions))
        stated = [session.leave + float(offset) for session, offset in zip(sessions, noise)]
        result = simulate(sessions, float(size), "leaving", stated_departures=stated)
        counts.append(result.short_count)
    return counts


def _task_garage_draw(draw: int) -> dict:
    keys = _STATE["keys"]
    windows = _STATE["windows"]
    records = _STATE["records"]
    rng = random.Random(GARAGE_SEED + draw)
    chosen = rng.sample(keys, max(GARAGE_SIZES))
    chosen_windows = {key: rng.choice(windows[key]) for key in chosen}
    result: dict[str, dict[str, float]] = {}
    for size in GARAGE_SIZES:
        garage: list[Session] = []
        for key in chosen[:size]:
            start = chosen_windows[key]
            for session in records[key]:
                if start - 1e-9 <= session.arrive < start + WINDOW_HOURS:
                    garage.append(
                        Session(
                            site=session.site,
                            car=session.car,
                            arrive=session.arrive - start,
                            leave=session.leave - start,
                            energy_kwh=session.energy_kwh,
                            power_kw=session.power_kw,
                        )
                    )
        values = {"plug": plug_and_charge(garage) / size}
        for rule in ("share", "first", "leaving"):
            values[rule] = needed(garage, rule) / size
        result[str(size)] = values
    return result


def _task_whatif(args: tuple[str, str]) -> dict:
    site, scenario = args
    sessions = _STATE["by_site"][site]
    if scenario == "baseline":
        changed = list(sessions)
    elif scenario == "every_car_11_kw":
        changed = [
            Session(
                site=s.site,
                car=s.car,
                arrive=s.arrive,
                leave=s.leave,
                energy_kwh=s.energy_kwh,
                power_kw=11.0,
            )
            for s in sessions
        ]
    elif scenario == "energy_1_5x":
        changed = [
            Session(
                site=s.site,
                car=s.car,
                arrive=s.arrive,
                leave=s.leave,
                energy_kwh=min(1.5 * s.energy_kwh, s.power_kw * s.stay_h),
                power_kw=s.power_kw,
            )
            for s in sessions
        ]
    else:  # pragma: no cover - internal misuse
        raise ValueError(f"unknown scenario {scenario!r}")
    return {
        "plug": plug_and_charge(changed),
        "share": needed(changed, "share"),
        "first": needed(changed, "first"),
        "leaving": needed(changed, "leaving"),
        "best_possible": best_possible(changed),
    }


def _rounded(value, digits: int = 4):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        number = round(float(value), digits)
        return 0.0 if number == 0.0 else number
    if isinstance(value, dict):
        return {str(key): _rounded(item, digits) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_rounded(item, digits) for item in value]
    return value


def _slack_summary(ask: list[Session]) -> dict:
    slack = np.array([session.slack_h for session in ask], dtype=float)
    thresholds = (0.1, 0.5, 1.0, 2.0, 4.0, 8.0, 16.0, 24.0)
    lt_hours = {str(t): int(np.sum(slack < t)) for t in thresholds}
    edges = (0.0, 0.1, 1.0, 2.0, 4.0, 8.0, 16.0, math.inf)
    bins = []
    for low, high in zip(edges[:-1], edges[1:]):
        if math.isinf(high):
            count = int(np.sum(slack >= low))
            label = f">={low:g}"
        else:
            count = int(np.sum((slack >= low) & (slack < high)))
            label = f"{low:g}-{high:g}"
        bins.append({"range_h": label, "count": count})
    return {
        "sessions": len(ask),
        "definition": "stay_h - energy_kwh / power_kw",
        "lt_hours": lt_hours,
        "bins_h": bins,
        "min_h": float(np.min(slack)),
        "mean_h": float(np.mean(slack)),
        "median_h": float(np.median(slack)),
        "p90_h": float(np.percentile(slack, 90)),
        "p95_h": float(np.percentile(slack, 95)),
        "p99_h": float(np.percentile(slack, 99)),
        "max_h": float(np.max(slack)),
    }


def main() -> None:
    all_sessions = load_sessions()
    by_site = group_by_site(all_sessions)
    sites = sorted(by_site)

    with Pool(processes=PROCESSES, initializer=_init_worker) as pool:
        site_jobs = {site: pool.apply_async(_task_site_table, (site,)) for site in sites}
        curve_jobs = {site: pool.apply_async(_task_site_curves, (site,)) for site in CURVE_SITES}
        wrong_jobs = {}
        for size in WRONG_SIZES:
            for sigma in WRONG_SIGMAS:
                wrong_jobs[(size, sigma)] = pool.apply_async(_task_wrong_group, ((size, sigma),))
        draw_jobs = [pool.apply_async(_task_garage_draw, (draw,)) for draw in range(GARAGE_DRAWS)]
        whatif_scenarios = ("baseline", "every_car_11_kw", "energy_1_5x")
        whatif_jobs = {
            (site, scenario): pool.apply_async(_task_whatif, ((site, scenario),))
            for site in CURVE_SITES
            for scenario in whatif_scenarios
        }

        garages = {site: site_jobs[site].get() for site in sites}
        curves = {site: curve_jobs[site].get() for site in CURVE_SITES}

        wrong: dict[str, dict[str, dict]] = {}
        for size in WRONG_SIZES:
            for sigma in WRONG_SIGMAS:
                counts = wrong_jobs[(size, sigma)].get()
                wrong.setdefault(str(size), {})[str(sigma)] = {
                    "mean_short": float(np.mean(counts)),
                    "min_short": int(min(counts)),
                    "max_short": int(max(counts)),
                }

        draws = [job.get() for job in draw_jobs]
        garage_size: dict[str, dict] = {}
        for size in GARAGE_SIZES:
            key = str(size)
            entry: dict[str, dict[str, float]] = {}
            for rule in ("plug", "share", "first", "leaving"):
                values = np.array([draw[key][rule] for draw in draws], dtype=float)
                entry[rule] = {
                    "median_kw_per_car": float(np.median(values)),
                    "p95_kw_per_car": float(np.percentile(values, 95)),
                }
            garage_size[key] = entry

        whatif = {
            site: {scenario: whatif_jobs[(site, scenario)].get() for scenario in whatif_scenarios}
            for site in CURVE_SITES
        }

    study = {
        "meta": {
            "title": "ev-garage-limit study results",
            "package": "evgarage",
            "version": "0.1.0",
            "date": "2026-12-29",
            "data": "data/sessions.csv.gz",
            "sessions": len(all_sessions),
            "sites": len(sites),
            "script": "examples/run_study.py",
        },
        "garages": garages,
        "connection_sizes": curves,
        "wrong_leaving_times": {
            "site": "ASK",
            "sizes_kw": list(WRONG_SIZES),
            "sigmas_h": list(WRONG_SIGMAS),
            "seeds": WRONG_SEEDS,
            "rule": "leaving",
            "note": "Stated departure = real departure + normal(0, sigma); "
            "cars leave at real time.",
            "by_size_kw": wrong,
        },
        "garage_size": {
            "sizes_cars": list(GARAGE_SIZES),
            "draws": GARAGE_DRAWS,
            "seed": GARAGE_SEED,
            "window": "four weeks, Monday aligned, October to January, "
            "inside each car's record, at least one session",
            "note": "Each selected car's window is shifted to start at hour 0; 40 draws.",
            "by_size": garage_size,
        },
        "what_if": whatif,
        "slack_ask": _slack_summary(by_site["ASK"]),
    }
    output = ROOT / "results" / "study.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(_rounded(study), indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"wrote {output.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
