# How much grid does a garage full of electric cars need?

Event-driven replay and exact limits for electric-car charging in residential garages, using 34,499 real sessions from 12 Norwegian sites.

[![CI](https://github.com/Kursat6155/ev-garage-limit/actions/workflows/ci.yml/badge.svg)](https://github.com/Kursat6155/ev-garage-limit/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)

Try it in the browser: https://kursat6155.github.io/ev-garage-limit/

![Short sessions against connection size in the ASK garage](docs/img/hero.png)

*ASK garage, 21 cars, 6,371 sessions. A session is short when more than 0.1 kWh is missing at departure.*

## The answer

**In one real garage, 24 kW was enough for all 6,371 charging sessions of 21 cars over 14 months, if the garage knows when each car leaves. Sharing the same 24 kW equally left 64 sessions short.**

The 21 cars in the ASK garage could draw 123 kW together. When every car starts on arrival, the real peak is 63.7 kW. A controller that knew the whole future could manage with 19.2 kW. Knowing only when the parked cars will leave, and serving the earliest departure first, needs 21.0 kW. Without that information, first come first served needs 46.2 kW and equal sharing 47.5 kW to complete every session.

Connection needed so that no session ends short, in kW (*Plug*: everyone at once; *Best*: perfect knowledge of the future):

| Garage | Sessions | Cars | Plug | Share equally | First come | Leaving first | Best |
|---|---:|---:|---:|---:|---:|---:|---:|
| ASK | 6371 | 21 | 63.7 | 47.5 | 46.2 | 21.0 | 19.20 |
| BAR | 1969 | 8 | 21.0 | 16.8 | 15.5 | 14.5 | 10.87 |
| BAR_2 | 1027 | 6 | 27.8 | 15.2 | 18.8 | 14.5 | 12.28 |
| BER | 308 | 8 | 13.5 | 12.9 | 12.0 | 7.5 | 7.03 |
| BOD | 508 | 6 | 25.7 | 15.7 | 17.4 | 12.8 | 11.00 |
| KRO | 476 | 8 | 42.6 | 37.7 | 34.0 | 21.5 | 21.14 |
| OSL_1 | 449 | 14 | 34.4 | 28.3 | 26.7 | 19.7 | 16.16 |
| OSL_2 | 123 | 4 | 24.8 | 20.9 | 21.0 | 10.8 | 10.78 |
| OSL_S | 9155 | 27 | 38.6 | 31.7 | 32.6 | 25.5 | 16.95 |
| OSL_T | 5298 | 60 | 60.1 | 57.6 | 57.8 | 34.7 | 31.27 |
| TRO | 2166 | 23 | 49.2 | 42.0 | 38.3 | 24.3 | 23.81 |
| TRO_R | 6649 | 76 | 102.5 | 93.2 | 83.5 | 55.4 | 40.04 |

Equal sharing at 24 kW still delivers 99.8 % of the energy: it misses 0.211 %, with a worst session of 10.28 kWh. Of the 6,371 ASK sessions, 640 have less than 6 minutes of slack and 1,443 have less than one hour. The case for asking the leaving time rests on those rushed sessions, not on average energy.

## What it means for a building

For this garage and these drivers, 24 kW is 38 % of the peak without control and 20 % of what the cars could draw together. Controllers that share power equally already avoid most of the peak; asking for the leaving time protects the drivers in a hurry. The gain differs between garages: in the largest one (TRO_R, 76 cars) leaving first needs 55.4 kW, well above the 40.0 kW floor. The numbers describe past sessions. They leave no margin for more cars, longer trips or colder winters, and they are not an electrical design.

## Install

```bash
pip install git+https://github.com/Kursat6155/ev-garage-limit
```

For the study and figures, install the extras: `pip install ".[study]"` (adds SciPy and Matplotlib) and `pip install ".[dev]"` for tests.

## Quickstart

```python
from evgarage import load_sessions, plug_and_charge, simulate

ask = load_sessions(site="ASK")
print(len(ask), "sessions,", len({s.car for s in ask}), "cars")
print("plug-and-charge peak (kW):", round(plug_and_charge(ask), 1))
for rule in ("share", "first", "leaving"):
    result = simulate(ask, 24.0, rule)
    print(rule, "short at 24 kW:", result.short_count)
```

## Features

- Exact event-driven replay of `share`, `first` and `leaving` rules at any connection size.
- Options for a 6 A minimum charger current and wrong stated departure times.
- `needed` finds the smallest connection with no session missing over 1e-6 kWh by bisection.
- `plug_and_charge` and the exact full-future LP `best_possible` as references.
- Deterministic study script (`examples/run_study.py`) and three figure generators (`examples/make_figures.py`).
- Bundled copy of the 34,499-session dataset as package data.

## Measured, predicted, assumed, not included

- **Measured:** arrival, departure and energy of 34,499 real sessions from 12 Norwegian residential sites, 2018-2021.
- **Predicted:** each car's charging power comes from the dataset authors, not from measurements.
- **Assumed:** past sessions are replayed as they happened; drivers behave the same and state their leaving time truthfully; a battery takes constant power until full with no slowing near full; no building load, no phase balance and no losses.
- **Not included:** electrical design, tariffs, thermal limits, degradation, random future arrivals, and validation outside Norwegian homes in 2018-2021.

## Method and reading path

Start with the worked example in [docs/METHOD.md](docs/METHOD.md): 4 kWh in 2 h beside 6 kWh in 4 h shows why sharing can fail where leaving-first works. Then read the equations, the LP bound, and the four exercises with answers. Prerequisites: basic algebra, integrals and Python. Reproduce every number with `PYTHONPATH=src python examples/run_study.py`.

The strict 1e-6 kWh zero-shortfall connection is set by a few rushed sessions; at 24 kW equal sharing still delivers 99.8 % of the energy. Wrong stated departure times matter most at tight connections: at 24 kW the mean short count with 0.5 h error is 0.5 sessions, and with 4 h error it is 5.0.

## Related work

- ACN-Sim and the Adaptive Charging Network, arXiv:2012.02636, for data-driven EV charging simulation.
- Smoothed least-laxity-first charging, arXiv:2102.08610, for online scheduling related to earliest-departure priority.
- Sørensen, Sartori, Lindberg and Andresen (2024), *Data in Brief* 57, 110883, doi:10.1016/j.dib.2024.110883, for the source dataset (CC BY 4.0).

## Project structure

```text
src/evgarage/    sessions.py, garage.py, limits.py, data/
examples/        run_study.py, make_figures.py
results/         study.json
docs/            METHOD.md, img/
tests/           pytest suite
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Run `ruff check .` and `pytest -q` before opening a pull request.

## Citation

```bibtex
@software{deniz_ev_garage_limit_2026,
  author = {Deniz, Kürşat},
  title = {ev-garage-limit: How much grid does a garage full of electric cars need?},
  version = {0.1.0},
  date = {2026-12-29},
  url = {https://github.com/Kursat6155/ev-garage-limit}
}
```

Metadata is also in [CITATION.cff](CITATION.cff).

## Author

Kürşat Deniz: [GitHub](https://github.com/Kursat6155) and [kursatdeniz.me](https://kursatdeniz.me). Code is MIT licensed; the derived data file is CC BY 4.0, see [data/README.md](data/README.md).

Built with AI assistance (Claude and DeepSeek). More interactive science: [Eigenarium](https://eigenarium.com/en/).
