"""Export the compact ASK garage data used by the static browser page.

The output ``web/garage.json`` contains the 6,371 charging sessions of the
ASK garage in compact parallel arrays. Times are integer seconds from Monday
2018-11-12 00:00 local time, energy is integer hundredths of a kWh, and car
power is stored once per car plus an override for each raised session. Running
the script twice produces identical bytes.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from evgarage import EPOCH, load_sessions  # noqa: E402

WEB_EPOCH = datetime(2018, 11, 12)
WEB_EPOCH_HOURS = (WEB_EPOCH - EPOCH).total_seconds() / 3600.0


def build_garage(site: str = "ASK") -> dict[str, Any]:
    """Build the complete browser payload from the packaged session data."""
    sessions = load_sessions(site=site)
    if not sessions:
        raise RuntimeError(f"no sessions found for site {site!r}")

    car_numbers = sorted({session.car for session in sessions})
    if car_numbers != list(range(1, max(car_numbers) + 1)):
        raise RuntimeError("car numbers must be consecutive starting at 1")

    car_power: list[float] = []
    for car in car_numbers:
        values = [session.power_kw for session in sessions if session.car == car]
        car_power.append(Counter(values).most_common(1)[0][0])

    cars: list[int] = []
    arrive: list[int] = []
    leave: list[int] = []
    energy: list[int] = []
    raised: list[list[float | int]] = []

    for index, session in enumerate(sessions):
        arrive_seconds = (session.arrive - WEB_EPOCH_HOURS) * 3600.0
        leave_seconds = (session.leave - WEB_EPOCH_HOURS) * 3600.0
        if abs(arrive_seconds - round(arrive_seconds)) > 1e-4:
            raise RuntimeError(f"session {index}: arrival is not a whole second")
        if abs(leave_seconds - round(leave_seconds)) > 1e-4:
            raise RuntimeError(f"session {index}: departure is not a whole second")
        energy_hundredths = session.energy_kwh * 100.0
        if abs(energy_hundredths - round(energy_hundredths)) > 1e-6:
            raise RuntimeError(f"session {index}: energy is not a multiple of 0.01 kWh")
        cars.append(int(session.car))
        arrive.append(int(round(arrive_seconds)))
        leave.append(int(round(leave_seconds)))
        energy.append(int(round(energy_hundredths)))
        base_power = car_power[session.car - 1]
        if abs(session.power_kw - base_power) > 1e-12:
            raised.append([index, float(session.power_kw)])

    payload = {
        "meta": {
            "title": "ASK garage charging sessions for the browser replay",
            "site": site,
            "sessions": len(sessions),
            "cars": len(car_numbers),
            "epoch_local": "2018-11-12T00:00:00",
            "time_unit": "seconds from Monday 2018-11-12 00:00 local time",
            "energy_unit": "0.01 kWh",
            "power_unit": "kW",
            "short_threshold_kwh": 0.1,
            "source": (
                "Sørensen, Å. L., Sartori, I., Lindberg, K. B., Andresen, I. "
                "(2024). Electric vehicle charging dataset with 35,000 charging "
                "sessions from 12 residential locations in Norway. Data in Brief "
                "57, 110883. https://doi.org/10.1016/j.dib.2024.110883. Files: "
                "https://doi.org/10.5281/zenodo.13896176"
            ),
            "license": (
                "Derived data: CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/). "
                "Code: MIT."
            ),
            "changes": (
                "Dataset 1 (charging reports) joined with the predicted charging "
                "power per user from Dataset 2; sessions without a departure time "
                "or predicted power removed (34,499 of 35,377 remain); user names "
                "replaced by car numbers per site; columns renamed. This file "
                "keeps the ASK site only, shifts times to Monday 2018-11-12 00:00, "
                "stores energy in 0.01 kWh, gives car power once per car and a "
                "raised power for the rushed sessions that need it."
            ),
        },
        "cars": len(car_numbers),
        "carPowerKw": car_power,
        "raised": raised,
        "sessions": {
            "car": cars,
            "arrive": arrive,
            "leave": leave,
            "energy": energy,
        },
    }
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--site",
        default="ASK",
        help="site name to export (default ASK)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=REPO_ROOT / "web" / "garage.json",
        help="output JSON path",
    )
    args = parser.parse_args()
    payload = build_garage(args.site)
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    data = text.encode("utf-8")
    if len(data) >= 200_000:
        raise RuntimeError(f"garage.json is {len(data)} bytes; must stay under 200 KB")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(data)
    print(
        f"wrote {args.out} ({len(data)} bytes, "
        f"{payload['meta']['sessions']} sessions, {len(payload['raised'])} raised powers)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
