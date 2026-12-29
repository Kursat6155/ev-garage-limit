"""Write reference missing energy for comparing the JavaScript and Python replay.

The garage fixture covers every ASK session at 24 kW with equal sharing and no
6 A minimum, matching the default view of the browser page. The building
fixture adds the 40-home background of building index 12: short session counts
at 1.0 and 1.1 times the building's own peak for the three rules, and per
session missing energy at 50.8 kW with equal sharing.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from evgarage import load_building, load_sessions, simulate  # noqa: E402

RULES = ("share", "first", "leaving")
MULTIPLIERS = (1.0, 1.1)


def build_fixture(connection_kw: float = 24.0, rule: str = "share") -> dict[str, Any]:
    sessions = load_sessions(site="ASK")
    result = simulate(sessions, connection_kw, rule)
    return {
        "site": "ASK",
        "connection_kw": connection_kw,
        "rule": rule,
        "six_amp": False,
        "short_threshold_kwh": 0.1,
        "session_count": len(sessions),
        "short_count": result.short_count,
        "worst_missing_kwh": round(result.worst_missing_kwh, 6),
        "missing_kwh": [round(value, 6) for value in result.missing_kwh],
    }


def build_building_fixture() -> dict[str, Any]:
    sessions = load_sessions(site="ASK")
    background = load_building(40, 12)
    own_peak_kw = background.peak_kw
    multiples: dict[str, Any] = {}
    for multiplier in MULTIPLIERS:
        connection_kw = own_peak_kw * multiplier
        rules: dict[str, Any] = {}
        for rule in RULES:
            result = simulate(sessions, connection_kw, rule, background=background)
            rules[rule] = {
                "short_count": result.short_count,
                "worst_missing_kwh": round(result.worst_missing_kwh, 6),
                "missed_energy_kwh": round(result.missed_energy_kwh, 6),
            }
        multiples[str(multiplier)] = {
            "connection_kw": round(connection_kw, 6),
            "rules": rules,
        }
    share = simulate(sessions, 50.8, "share", background=background)
    return {
        "site": "ASK",
        "building": {"homes": 40, "index": 12},
        "own_peak_kw": round(own_peak_kw, 6),
        "multiples": multiples,
        "at_50_8_share": {
            "connection_kw": 50.8,
            "rule": "share",
            "six_amp": False,
            "session_count": len(sessions),
            "short_count": share.short_count,
            "worst_missing_kwh": round(share.worst_missing_kwh, 6),
            "missing_kwh": [round(value, 6) for value in share.missing_kwh],
        },
    }


def write_json(path: Path, payload: dict[str, Any]) -> int:
    text = json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return len(text.encode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--out",
        type=Path,
        default=REPO_ROOT / "tests_web" / "fixture.json",
        help="garage fixture path",
    )
    parser.add_argument(
        "--building-out",
        type=Path,
        default=REPO_ROOT / "tests_web" / "building_fixture.json",
        help="building fixture path",
    )
    args = parser.parse_args()
    fixture = build_fixture()
    size = write_json(args.out, fixture)
    print(
        f"wrote {args.out} ({fixture['session_count']} sessions, "
        f"{fixture['short_count']} short, {size} bytes)"
    )
    building = build_building_fixture()
    building_size = write_json(args.building_out, building)
    print(
        f"wrote {args.building_out} ({building['building']['homes']} homes, "
        f"peak {building['own_peak_kw']} kW, {building_size} bytes)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
