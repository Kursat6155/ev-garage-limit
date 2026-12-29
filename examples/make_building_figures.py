"""Generate the two building figures in ``docs/img`` at 150 dpi.

Run ``examples/run_building.py`` first: ``building.png`` reads
``results/building.json`` and ``building_week.png`` uses the leaving-first
connection of building index 12 from the same file.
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

from evgarage import (  # noqa: E402
    Session,
    group_by_site,
    hours_from_timestamp,
    load_building,
    load_sessions,
    simulate,
)

BLUE = "#0072B2"
ORANGE = "#E69F00"
GREEN = "#009E73"
VERMILLION = "#D55E00"
PURPLE = "#CC79A7"
GREY = "#B0B0B0"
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
            "lines.linewidth": 1.6,
        }
    )


def _step_points(
    segments: list[tuple[float, float, float]], start: float, end: float
) -> tuple[list[float], list[float]]:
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


def make_building(out: Path) -> None:
    data = json.loads((ROOT / "results" / "building.json").read_text(encoding="utf-8"))
    sizes = ("21", "40", "80")
    counts = {"21": 10, "40": 20, "80": 10}
    styles = {
        "plug_kw": ("Everyone at once", VERMILLION, "o"),
        "share_kw": ("Equal share", BLUE, "s"),
        "first_kw": ("First come, first served", ORANGE, "^"),
        "leaving_kw": ("Leaving time first", GREEN, "D"),
        "bound_kw": ("Best possible (lower bound)", PURPLE, "P"),
    }
    fig, ax = plt.subplots(figsize=(8.8, 5.0))
    positions = np.arange(len(sizes), dtype=float)
    offsets = np.linspace(-0.28, 0.28, len(styles))
    for offset, (key, (label, color, marker)) in zip(offsets, styles.items()):
        medians = []
        lower = []
        upper = []
        for size in sizes:
            stats = data["summary"][size]["multiple_of_own_peak"][key]
            medians.append(stats["median"])
            lower.append(stats["median"] - stats["min"])
            upper.append(stats["max"] - stats["median"])
        ax.errorbar(
            positions + offset,
            medians,
            yerr=[lower, upper],
            color=color,
            marker=marker,
            markersize=6.0,
            capsize=2.5,
            elinewidth=1.0,
            label=label,
        )
    ax.axhline(1.0, color="#555555", linestyle="--", linewidth=1.0, label="Building peak (1.0)")
    ax.set_xticks(positions)
    ax.set_xticklabels([f"{size} homes\n({counts[size]} buildings)" for size in sizes])
    ax.set_xlim(-0.55, len(sizes) - 0.45)
    highest = max(
        data["summary"][size]["multiple_of_own_peak"][key]["max"]
        for size in sizes
        for key in styles
    )
    ax.set_ylim(0.85, highest * 1.06)
    ax.set_xlabel("Homes in the building")
    ax.set_ylabel("Connection / building's own peak")
    ax.set_title("Connection needed with 21 cars and a building behind them")
    handles, labels = ax.get_legend_handles_labels()
    order = list(range(len(styles))) + [len(styles)]
    fig.legend(
        [handles[i] for i in order],
        [labels[i] for i in order],
        loc="lower center",
        ncol=3,
        bbox_to_anchor=(0.5, 0.0),
        fontsize=8.5,
    )
    fig.tight_layout(rect=(0.0, 0.11, 1.0, 1.0))
    fig.savefig(out, dpi=150)
    plt.close(fig)


def _week_series(
    background,
    trace: list[tuple[float, float, float]],
    plug: list[tuple[float, float, float]],
    start: float,
    end: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    step = 0.5
    first = int(np.ceil((start - background.start_h) / step - 1e-9))
    last = int(np.floor((end - background.start_h) / step + 1e-9))
    points = {start, end}
    for index in range(first, last + 1):
        point = background.start_h + index * step
        if start < point < end:
            points.add(point)
    for segments in (trace, plug):
        for seg_start, seg_end, _ in segments:
            left = max(seg_start, start)
            right = min(seg_end, end)
            if right > left:
                points.add(left)
                points.add(right)
    xs = np.array(sorted(points), dtype=float)
    left_x = xs[:-1]
    mid = 0.5 * (xs[:-1] + xs[1:])
    homes = np.array([background.demand_at(float(t)) for t in mid], dtype=float)

    def sample(segments: list[tuple[float, float, float]]) -> np.ndarray:
        clipped = []
        for seg_start, seg_end, power in segments:
            left = max(seg_start, start)
            right = min(seg_end, end)
            if right > left:
                clipped.append((left, right, power))
        clipped.sort()
        values = np.zeros(len(left_x), dtype=float)
        pointer = 0
        for index, point in enumerate(left_x):
            while pointer < len(clipped) and clipped[pointer][1] <= point + 1e-12:
                pointer += 1
            if pointer < len(clipped):
                left, right, power = clipped[pointer]
                if left <= point + 1e-12 and point < right:
                    values[index] = power
        return values

    leave_cars = sample(trace)
    plug_cars = sample(plug)
    return xs, homes, leave_cars, plug_cars


def make_building_week(out: Path) -> None:
    data = json.loads((ROOT / "results" / "building.json").read_text(encoding="utf-8"))
    record = next(
        entry for entry in data["buildings"]["40"] if entry["index"] == 12
    )
    connection = round(record["leaving_kw"], 1)
    background = load_building(40, 12)
    ask = group_by_site(load_sessions())["ASK"]
    week_start = hours_from_timestamp("2019-01-14 00:00:00")
    week_end = week_start + 7.0 * 24.0
    relevant = [s for s in ask if s.leave > week_start and s.arrive < week_end]
    result = simulate(
        relevant,
        connection,
        "leaving",
        record_trace=True,
        background=background,
    )
    trace = list(result.trace)
    plug = _plug_segments(relevant)
    xs, homes, leave_cars, plug_cars = _week_series(
        background, trace, plug, week_start, week_end
    )
    x_hours = xs - week_start
    homes_ext = np.append(homes, homes[-1])
    leave_ext = np.append(leave_cars, leave_cars[-1])
    top_leave = homes_ext + leave_ext
    top_plug = np.append(homes + plug_cars, (homes + plug_cars)[-1])

    fig, ax = plt.subplots(figsize=(8.8, 5.2))
    ax.fill_between(
        x_hours,
        0.0,
        homes_ext,
        step="post",
        color=GREY,
        alpha=0.70,
        linewidth=0.0,
        label="Homes (40-home building)",
    )
    ax.fill_between(
        x_hours,
        homes_ext,
        top_leave,
        step="post",
        color=GREEN,
        alpha=0.65,
        linewidth=0.0,
        label=f"Cars stacked on homes, leaving first at {connection:.1f} kW",
    )
    ax.step(
        x_hours,
        top_plug,
        where="post",
        color=VERMILLION,
        linestyle="--",
        linewidth=1.5,
        label="Homes + everyone at once",
    )
    ax.axhline(
        connection,
        color=BLUE,
        linewidth=1.4,
        label=f"Connection {connection:.1f} kW",
    )
    days = ["Mon 14", "Tue 15", "Wed 16", "Thu 17", "Fri 18", "Sat 19", "Sun 20", "Mon 21"]
    ax.set_xticks([24.0 * index for index in range(8)])
    ax.set_xticklabels(days)
    ax.set_xlim(0.0, 168.0)
    highest = max(float(np.max(top_plug)), connection)
    ax.set_ylim(0.0, highest * 1.12)
    ax.set_xlabel("Local time, week starting Monday 14 January 2019")
    ax.set_ylabel("Power (kW)")
    ax.set_title("40 homes and 21 cars behind one 57.6 kW connection")
    handles, labels = ax.get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="lower center",
        ncol=2,
        bbox_to_anchor=(0.5, 0.0),
        fontsize=8.5,
    )
    fig.tight_layout(rect=(0.0, 0.10, 1.0, 1.0))
    fig.savefig(out, dpi=150)
    plt.close(fig)


def main() -> None:
    _style()
    out_dir = ROOT / "docs" / "img"
    out_dir.mkdir(parents=True, exist_ok=True)
    make_building(out_dir / "building.png")
    make_building_week(out_dir / "building_week.png")
    print("wrote docs/img/building.png, docs/img/building_week.png")


if __name__ == "__main__":
    main()
