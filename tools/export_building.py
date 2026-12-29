"""Export the compact building demand used by the static browser page.

The output ``web/building.json`` contains the half-hourly electricity demand
of the 40-home sample building at index 12, as integers in units of 0.01 kW.
Times are relative to Monday 2018-11-12 00:00 local time, the same epoch as
``web/garage.json``. Running the script twice produces identical bytes.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from evgarage import EPOCH, load_building  # noqa: E402

WEB_EPOCH = datetime(2018, 11, 12)
HOMES = 40
INDEX = 12
MAX_BYTES = 130_000
CREDIT = (
    "Low Carbon London smart meter data, UK Power Networks, refactored by "
    "S. Tindemans, CC BY 4.0, "
    "https://doi.org/10.4121/fbbe775b-48d8-469f-a39b-b64488bfd6fd"
)
LICENSE = (
    "Derived data: CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/). "
    "Code: MIT."
)


def build_building(homes: int = HOMES, index: int = INDEX) -> dict[str, Any]:
    """Build the browser building payload from the packaged demand data."""
    background = load_building(homes, index)
    start_time = EPOCH + timedelta(hours=background.start_h)
    first_seconds = (start_time - WEB_EPOCH).total_seconds()
    if abs(first_seconds - round(first_seconds)) > 1e-6:
        raise RuntimeError("first half hour is not on a whole second")
    first_half_hour = int(round(first_seconds))

    demand: list[int] = []
    for number, value in enumerate(background.demand_kw):
        hundredths = round(value * 100.0)
        if abs(hundredths / 100.0 - value) > 1e-9:
            raise RuntimeError(f"half hour {number}: demand is not a multiple of 0.01 kW")
        demand.append(int(hundredths))

    meta = {
        "title": "40-home building demand for the browser replay",
        "homes": homes,
        "index": index,
        "half_hours": len(demand),
        "peak_kw": round(background.peak_kw, 2),
        "first_half_hour": first_half_hour,
        "first_half_hour_local": start_time.isoformat(),
        "time_unit": "seconds from Monday 2018-11-12 00:00 local time",
        "demand_unit": "0.01 kW",
        "source": (
            "Tindemans, S. (2023). Low Carbon London smart meter data "
            "(refactored). 4TU.ResearchData. "
            "https://doi.org/10.4121/fbbe775b-48d8-469f-a39b-b64488bfd6fd"
        ),
        "credit": CREDIT,
        "license": LICENSE,
        "changes": (
            "One 40-home sample building (index 12) summed from the refactored "
            "London smart meter data; half-hourly average power in 0.01 kW; "
            "times mapped to garage local time by whole weeks and British "
            "Summer Time."
        ),
    }
    return {
        "meta": meta,
        "first_half_hour": first_half_hour,
        "demand": demand,
        "credit": CREDIT,
        "license": LICENSE,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--out",
        type=Path,
        default=REPO_ROOT / "web" / "building.json",
        help="output JSON path",
    )
    args = parser.parse_args()
    payload = build_building()
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    data = text.encode("utf-8")
    if len(data) >= MAX_BYTES:
        raise RuntimeError(
            f"building.json is {len(data)} bytes; must stay under 130 KB"
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(data)
    print(
        f"wrote {args.out} ({len(data)} bytes, "
        f"{len(payload['demand'])} half hours, "
        f"peak {payload['meta']['peak_kw']} kW)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
