# Contributing

Thank you for considering a contribution.

## Setup

Use Python 3.10 or newer:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
```

The `dev` extra includes pytest, ruff and SciPy. Matplotlib is only needed for the figure script (`pip install ".[study]"`).

## Checks

Run both checks before opening a pull request:

```bash
ruff check .
pytest -q
```

## Guidelines

- Keep public code, comments and documentation in clear English.
- Keep functions typed, small and documented; the model in `src/evgarage` should stay pure.
- Do not edit the measured data in `data/`. The bundled copy in `src/evgarage/data/` must match it.
- New numbers in the documentation must come from `results/study.json` or `results/building.json` produced by the study scripts; do not add invented results or statistics.
- Add a test for every behaviour change, with hand-computed or textbook reference values where possible.
- If a change alters the model or study, rerun `PYTHONPATH=src python examples/run_study.py`, `examples/run_building.py`, `examples/make_figures.py` and `examples/make_building_figures.py` and include the updated files.
- Keep pull requests focused and describe what changed and why.
