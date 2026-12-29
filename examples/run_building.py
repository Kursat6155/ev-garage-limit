"""Run the building study and write ``results/building.json``.

The study joins the ASK garage sessions (21 cars, 6,371 sessions) with
half-hourly London building demand mapped by calendar. The LP bound uses time
windows around the sessions that fall short when leaving-first gets 0.3 kW
less than it needs; every window gives a valid lower bound for the whole
record. The heavy parts use at most four worker processes.
"""

from __future__ import annotations

import json
import os
import sys
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import numpy as np  # noqa: E402

from evgarage import (  # noqa: E402
    group_by_site,
    load_building,
    load_sessions,
    needed,
    plug_and_charge,
    simulate,
    windowed_bound,
)

HOMES_GROUPS = ((21, 10), (40, 20), (80, 10))
MULTIPLIERS = (1.0, 1.1, 1.25)
RULES = ("share", "first", "leaving")
FIXED_CAR_RESERVE_KW = 21.0
INDEX12_SCALES = (0.75, 1.25)
NEEDED_TOLERANCE_KW = 0.01
PROCESSES = min(4, os.cpu_count() or 1)

_STATE: dict = {}


def _init_worker() -> None:
    sessions = load_sessions()
    _STATE["ask"] = tuple(group_by_site(sessions)["ASK"])


def _six_numbers(background) -> dict[str, float]:
    ask = _STATE["ask"]
    own = background.peak_kw
    plug = plug_and_charge(ask, background=background)
    share = needed(ask, "share", background=background, tolerance_kw=NEEDED_TOLERANCE_KW)
    first = needed(ask, "first", background=background, tolerance_kw=NEEDED_TOLERANCE_KW)
    leaving = needed(ask, "leaving", background=background, tolerance_kw=NEEDED_TOLERANCE_KW)
    bound = windowed_bound(ask, background, leaving)
    return {
        "own_peak_kw": own,
        "plug_kw": plug,
        "share_kw": share,
        "first_kw": first,
        "leaving_kw": leaving,
        "bound_kw": bound,
    }


def _task_building(args: tuple[int, int]) -> dict:
    homes, index = args
    background = load_building(homes, index)
    record = {"homes": homes, "index": index}
    record.update(_six_numbers(background))
    shortfall = None
    if homes == 40:
        ask = _STATE["ask"]
        shortfall = {}
        for multiplier in MULTIPLIERS:
            connection = background.peak_kw * multiplier
            by_rule = {}
            for rule in RULES:
                result = simulate(ask, connection, rule, background=background)
                by_rule[rule] = {
                    "short_sessions": result.short_count,
                    "missed_energy_kwh": result.missed_energy_kwh,
                    "missed_energy_pct": result.missed_energy_pct,
                }
            shortfall[multiplier] = by_rule
    return {"record": record, "shortfall": shortfall}


def _task_scale(scale: float) -> tuple[float, dict[str, float]]:
    background = load_building(40, 12).scaled(scale)
    return scale, _six_numbers(background)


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


def _stats(values: list[float]) -> dict[str, float]:
    array = np.array(values, dtype=float)
    return {
        "min": float(np.min(array)),
        "median": float(np.median(array)),
        "max": float(np.max(array)),
    }


def _summary(records: list[dict]) -> dict:
    entries = sorted(records, key=lambda item: item["index"])
    keys = ("own_peak_kw", "plug_kw", "share_kw", "first_kw", "leaving_kw", "bound_kw")
    output: dict = {"buildings": len(entries)}
    for key in keys:
        output[key] = _stats([entry[key] for entry in entries])
    multiples = {}
    for key in ("plug_kw", "share_kw", "first_kw", "leaving_kw", "bound_kw"):
        values = [entry[key] / entry["own_peak_kw"] for entry in entries]
        multiples[key] = _stats(values)
    output["multiple_of_own_peak"] = multiples
    return output


def main() -> None:
    building_jobs = []
    with Pool(processes=PROCESSES, initializer=_init_worker) as pool:
        for homes, count in HOMES_GROUPS:
            for index in range(count):
                building_jobs.append(
                    ((homes, index), pool.apply_async(_task_building, ((homes, index),)))
                )
        scale_jobs = {
            scale: pool.apply_async(_task_scale, (scale,)) for scale in INDEX12_SCALES
        }
        building_results = {
            (homes, index): job.get() for (homes, index), job in building_jobs
        }
        scale_results = {scale: job.get()[1] for scale, job in scale_jobs.items()}

    records_by_homes: dict[int, list[dict]] = {}
    for (homes, _), result in sorted(building_results.items()):
        records_by_homes.setdefault(homes, []).append(result["record"])

    buildings = {
        str(homes): sorted(records, key=lambda item: item["index"])
        for homes, records in sorted(records_by_homes.items())
    }
    summary = {
        str(homes): _summary(records)
        for homes, records in sorted(records_by_homes.items())
    }

    forty = buildings["40"]
    indices = list(range(len(forty)))
    shortfall: dict[str, dict[str, dict[str, list]]] = {}
    for multiplier in MULTIPLIERS:
        by_rule = {}
        for rule in RULES:
            items = [
                building_results[(40, index)]["shortfall"][multiplier][rule]
                for index in indices
            ]
            short_list = [item["short_sessions"] for item in items]
            missed_kwh = [item["missed_energy_kwh"] for item in items]
            missed_pct = [item["missed_energy_pct"] for item in items]
            by_rule[rule] = {
                "short_sessions": short_list,
                "missed_energy_kwh": missed_kwh,
                "missed_energy_pct": missed_pct,
                "total_short_sessions": int(sum(short_list)),
                "total_missed_energy_kwh": float(sum(missed_kwh)),
                "median_short_sessions": float(np.median(short_list)),
                "median_missed_energy_pct": float(np.median(missed_pct)),
            }
        shortfall[str(multiplier)] = by_rule

    own_peaks = [entry["own_peak_kw"] for entry in forty]
    live = [entry["leaving_kw"] for entry in forty]
    fixed = [peak + FIXED_CAR_RESERVE_KW for peak in own_peaks]
    saving = [fixed_value - live_value for fixed_value, live_value in zip(fixed, live)]
    saving_pct = [
        100.0 * save / fixed_value for save, fixed_value in zip(saving, fixed)
    ]
    fixed_split = {
        "homes": 40,
        "building_indices": indices,
        "unmeasured_car_reserve_kw": FIXED_CAR_RESERVE_KW,
        "own_peak_kw": own_peaks,
        "fixed_connection_kw": fixed,
        "live_connection_kw": live,
        "saving_kw": saving,
        "saving_pct": saving_pct,
        "fixed_multiple": [value / peak for value, peak in zip(fixed, own_peaks)],
        "live_multiple": [value / peak for value, peak in zip(live, own_peaks)],
        "median_fixed_multiple": float(np.median(np.array(fixed) / np.array(own_peaks))),
        "median_live_multiple": float(np.median(np.array(live) / np.array(own_peaks))),
        "median_saving_kw": float(np.median(saving)),
        "median_saving_pct": float(np.median(saving_pct)),
    }

    index12_baseline = next(entry for entry in forty if entry["index"] == 12)
    baseline_six = {
        key: index12_baseline[key]
        for key in (
            "own_peak_kw",
            "plug_kw",
            "share_kw",
            "first_kw",
            "leaving_kw",
            "bound_kw",
        )
    }
    scales = {"1.0": baseline_six}
    for scale, values in scale_results.items():
        scales[str(scale)] = values
    home_power_change = {
        "homes": 40,
        "index": 12,
        "scales": scales,
    }

    ask_size = len(load_sessions(site="ASK"))
    payload = {
        "meta": {
            "title": "ev-garage-limit building study results",
            "package": "evgarage",
            "version": "0.2.0",
            "date": "2026-12-29",
            "data": "data/buildings.npz, data/sessions.csv.gz",
            "site": "ASK",
            "cars": 21,
            "sessions": ask_size,
            "script": "examples/run_building.py",
            "needed_tolerance_kw": NEEDED_TOLERANCE_KW,
            "bound_note": "Time-window LP around sessions missing energy at "
            "leaving-first needed - 0.3 kW; sessions arriving within 60 h; "
            "every window is a valid lower bound for the whole record.",
        },
        "buildings": buildings,
        "summary": summary,
        "at_own_peak_multiples": {
            "homes": 40,
            "building_indices": indices,
            "own_peak_kw": own_peaks,
            "multiples": list(MULTIPLIERS),
            "rules": shortfall,
        },
        "fixed_split": fixed_split,
        "home_power_change": home_power_change,
    }
    output = ROOT / "results" / "building.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(_rounded(payload), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {output.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
