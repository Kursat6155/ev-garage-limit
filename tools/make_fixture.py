"""Write reference missing energy for comparing the JavaScript and Python replay.

The fixture covers every ASK session at 24 kW with equal sharing and no 6 A
minimum, matching the default view of the browser page.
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

from evgarage import load_sessions, simulate  # noqa: E402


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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--out",
        type=Path,
        default=REPO_ROOT / "tests_web" / "fixture.json",
        help="output fixture path",
    )
    args = parser.parse_args()
    fixture = build_fixture()
    text = json.dumps(fixture, sort_keys=True, separators=(",", ":")) + "\n"
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    print(
        f"wrote {args.out} ({fixture['session_count']} sessions, "
        f"{fixture['short_count']} short, {len(text.encode('utf-8'))} bytes)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
