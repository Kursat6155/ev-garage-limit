# Changelog

## [0.2.0] - 2026-12-29

### Added

- Building study: bundled `buildings.npz` package data, `load_building`, and the calendar mapping from 2018-2020 local time to the 2013 London table.
- Optional half-hourly background demand for `simulate`, `needed`, `plug_and_charge` and `best_possible`, plus the time-window lower bound `windowed_bound`.
- Deterministic building study `examples/run_building.py` producing `results/building.json`, two figures in `examples/make_building_figures.py`, tests and documentation.
- Browser page: "Behind a building of 40 homes" puts the homes and the cars on one connection, with its own challenge.

## [0.1.0] - 2026-12-29

### Added

- Event-driven replay of `share`, `first` and `leaving` charging rules with optional 6 A minimum current and stated departure times.
- `plug_and_charge`, `needed` bisection and `best_possible` linear-programming bound.
- Bundled 34,499-session dataset copy from 12 Norwegian sites with CC BY 4.0 attribution.
- Deterministic study script producing `results/study.json` and three README figures.
- pytest suite, ruff configuration, CI workflow and documentation.
