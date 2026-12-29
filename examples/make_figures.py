"""Generate the three README figures in ``docs/img`` at 150 dpi.

Run ``examples/run_study.py`` first: the size figure reads
``results/study.json``. The other two figures replay the bundled data.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.ticker import NullLocator  # noqa: E402

from evgarage import (  # noqa: E402
    Session,
    group_by_site,
    hours_from_timestamp,
    load_sessions,
    simulate,
)

BLUE = "#0072B2"
ORANGE = "#E69F00"
GREEN = "#009E73"
VERMILLION = "#D55E00"
INK = "#222222"
GRID = "#D9D9D9"


def _style() -> None:
    plt.rcParams.update(
        {
            "font.size": 10,
            "axes.edgecolor": INK,
            "axes.labelcolor": INK,
            "axes.titlesize": 12,
            "xtick.color": INK,
            "ytick.color": INK,
            "text.color": INK,
            "figure.facecolor": "white",
            "axes.facecolor": "white",
            "savefig.facecolor": "white",
            "axes.grid": True,
            "grid.color": GRID,
            "grid.linewidth": 0.6,
            "grid.alpha": 0.8,
            "legend.frameon": True,
            "legend.facecolor": "white",
            "legend.framealpha": 0.95,
            "legend.edgecolor": "#CCCCCC",
            "lines.linewidth": 1.8,
        }
    )


def _short_counts(sessions: list[Session], connection: float, rule: str) -> int:
    return simulate(sessions, connection, rule).short_count


def make_hero(ask: list[Session], out: Path) -> None:
    sizes = np.linspace(7.0, 48.0, 83)
    sizes = np.unique(np.round(np.append(sizes, 24.0), 4))
    series = {
        "share": [(_short_counts(ask, float(c), "share")) for c in sizes],
        "first": [(_short_counts(ask, float(c), "first")) for c in sizes],
        "leaving": [(_short_counts(ask, float(c), "leaving")) for c in sizes],
    }
    fig, ax = plt.subplots(figsize=(7.4, 4.6))
    ax.plot(sizes, series["share"], color=BLUE, label="Equal share")
    ax.plot(sizes, series["first"], color=ORANGE, label="First come, first served")
    ax.plot(sizes, series["leaving"], color=GREEN, label="Leaving time first")
    ax.axvline(24.0, color="#555555", linestyle="--", linewidth=1.1)
    ax.set_yscale("symlog", linthresh=1.0, linscale=0.75)
    ax.set_ylim(0.0, max(series["share"]) * 1.6)
    ax.set_xlim(float(sizes[0]), float(sizes[-1]))
    ax.set_yticks([0, 1, 10, 100, 1000])
    ax.set_yticklabels(["0", "1", "10", "100", "1000"])
    index = int(np.argmin(np.abs(sizes - 24.0)))
    at_24 = {rule: series[rule][index] for rule in series}
    for rule, color in (("share", BLUE), ("first", ORANGE), ("leaving", GREEN)):
        ax.plot([24.0], [at_24[rule]], marker="o", color=color, markersize=5.5, zorder=5)
    ax.annotate(
        str(at_24["share"]),
        xy=(24.0, at_24["share"]),
        xytext=(-7, -14),
        textcoords="offset points",
        color=BLUE,
        fontweight="bold",
        ha="right",
    )
    ax.annotate(
        str(at_24["first"]),
        xy=(24.0, at_24["first"]),
        xytext=(7, 7),
        textcoords="offset points",
        color="#9A6700",
        fontweight="bold",
    )
    ax.annotate(
        str(at_24["leaving"]),
        xy=(24.0, at_24["leaving"]),
        xytext=(7, 9),
        textcoords="offset points",
        color=GREEN,
        fontweight="bold",
    )
    ax.set_xlabel("Connection size (kW)")
    ax.set_ylabel("Sessions short of energy (count)")
    ax.set_title("6,371 real charging sessions: how many end short of energy?")
    ax.legend(loc="upper right")
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    plt.close(fig)


def _step_points(segments: list[tuple[float, float, float]], start: float, end: float):
    clipped = []
    for seg_start, seg_end, power in segments:
        left = max(seg_start, start)
        right = min(seg_end, end)
        if right > left:
            clipped.append((left, right, power))
    clipped.sort()
    xs: list[float] = []
    ys: list[float] = []
    cursor = start
    for left, right, power in clipped:
        if left > cursor + 1e-12:
            xs.extend([cursor, left])
            ys.extend([0.0, 0.0])
        xs.extend([left, right])
        ys.extend([power, power])
        cursor = right
    if cursor < end - 1e-12:
        xs.extend([cursor, end])
        ys.extend([0.0, 0.0])
    return xs, ys


def _plug_segments(sessions: list[Session]) -> list[tuple[float, float, float]]:
    events: list[tuple[float, float]] = []
    for session in sessions:
        if session.energy_kwh <= 0.0:
            continue
        end = min(session.leave, session.arrive + session.energy_kwh / session.power_kw)
        events.append((session.arrive, session.power_kw))
        events.append((end, -session.power_kw))
    events.sort(key=lambda item: (item[0], item[1]))
    segments: list[tuple[float, float, float]] = []
    current = 0.0
    previous = events[0][0] if events else 0.0
    for time, change in events:
        if time > previous:
            segments.append((previous, time, current))
        current += change
        previous = time
    return segments


def make_week(ask: list[Session], out: Path) -> None:
    week_start = hours_from_timestamp("2019-01-14 00:00:00")
    week_end = week_start + 7.0 * 24.0
    relevant = [s for s in ask if s.leave > week_start and s.arrive < week_end]
    plug_segments = _plug_segments(relevant)
    result = simulate(relevant, 24.0, "leaving", record_trace=True)
    leaving_segments = list(result.trace)

    fig, ax = plt.subplots(figsize=(7.6, 4.4))
    px, py = _step_points(plug_segments, week_start, week_end)
    lx, ly = _step_points(leaving_segments, week_start, week_end)
    ax.plot(
        np.array(px) - week_start,
        py,
        color=VERMILLION,
        linewidth=1.4,
        label="Plug-and-charge (each car at its own maximum)",
    )
    ax.plot(
        np.array(lx) - week_start,
        ly,
        color=GREEN,
        linewidth=1.6,
        label="Leaving time first at 24 kW",
    )
    ax.axhline(24.0, color="#555555", linestyle="--", linewidth=1.1, label="24 kW limit")
    days = ["Mon 14", "Tue 15", "Wed 16", "Thu 17", "Fri 18", "Sat 19", "Sun 20", "Mon 21"]
    ax.set_xticks([24.0 * i for i in range(8)])
    ax.set_xticklabels(days)
    ax.set_xlim(0.0, 168.0)
    top = max(max(py, default=0.0), 24.0)
    ax.set_ylim(0.0, top * 1.18)
    ax.set_xlabel("Local time, week starting Monday 14 January 2019")
    ax.set_ylabel("Total garage power (kW)")
    ax.set_title("ASK garage: one week at 24 kW")
    ax.legend(loc="upper right")
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    plt.close(fig)


def make_size(out: Path) -> None:
    data = json.loads((ROOT / "results" / "study.json").read_text(encoding="utf-8"))
    section = data["garage_size"]["by_size"]
    sizes = [int(value) for value in data["garage_size"]["sizes_cars"]]
    styles = {
        "plug": ("Plug-and-charge", VERMILLION, "o"),
        "share": ("Equal share", BLUE, "s"),
        "first": ("First come, first served", ORANGE, "^"),
        "leaving": ("Leaving time first", GREEN, "D"),
    }
    fig, ax = plt.subplots(figsize=(7.4, 4.6))
    for rule, (label, color, marker) in styles.items():
        medians = [section[str(n)][rule]["median_kw_per_car"] for n in sizes]
        p95 = [section[str(n)][rule]["p95_kw_per_car"] for n in sizes]
        upper = [high - mid for high, mid in zip(p95, medians)]
        lower = [0.0 for _ in medians]
        ax.errorbar(
            sizes,
            medians,
            yerr=[lower, upper],
            color=color,
            marker=marker,
            markersize=5.5,
            capsize=3.0,
            elinewidth=1.0,
            label=label,
        )
    ax.set_xscale("log")
    ax.set_xticks(sizes)
    ax.set_xticklabels([str(n) for n in sizes])
    ax.xaxis.set_minor_locator(NullLocator())
    ax.set_xlim(4.3, 92.0)
    highest = max(section[str(n)][rule]["p95_kw_per_car"] for n in sizes for rule in styles)
    ax.set_ylim(0.0, highest * 1.08)
    ax.set_xlabel("Cars in the garage")
    ax.set_ylabel("Connection per car (kW)")
    ax.set_title("Synthetic garages: connection needed per car")
    ax.legend(loc="upper right")
    ax.text(
        0.01,
        0.02,
        "Line: median of 40 draws. Bar: 95th percentile.",
        transform=ax.transAxes,
        fontsize=8.5,
        color="#555555",
    )
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    plt.close(fig)


def main() -> None:
    _style()
    out_dir = ROOT / "docs" / "img"
    out_dir.mkdir(parents=True, exist_ok=True)
    sessions = load_sessions()
    by_site = group_by_site(sessions)
    ask = by_site["ASK"]
    make_hero(ask, out_dir / "hero.png")
    make_week(ask, out_dir / "week.png")
    make_size(out_dir / "size.png")
    print("wrote docs/img/hero.png, docs/img/week.png, docs/img/size.png")


if __name__ == "__main__":
    main()
