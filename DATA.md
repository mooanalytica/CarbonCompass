# Data in this repository

CarbonCompass reads Holos CSV **exports** (not the Holos model itself) from `data/`.
Everything shared here is deidentified. This document states exactly what is and is not
included, and the deidentification applied.

## What is included

- **`data/Farm_2..5_*`** — the **real** Atlantic Canadian farm exports from the regional
  survey project. Farms are anonymized to `Farm_N`; the only location retained is the
  **province** (Nova Scotia). The paper's worked examples are the dairy farm (`Farm_2`) and
  the poultry farm (`Farm_4`). No farm names, addresses, postal codes, or coordinates.
- **`data/Farm_6..9_*`** — **synthetic** sample farms, used only to demonstrate the
  dashboard. They are produced by `make_sample_data.py` and correspond to no real operation.
- **`publish/`** — a deidentified reproducibility store (per-source totals, scenario
  results, the rule library, Holos run parameters, herd structure, blueberry field inputs).
  It reproduces every value reported in the paper; the test suite asserts this.
- **`tests/fixtures/`** — the wild-blueberry per-field export (the paper's 152.23 kg CO2e/ha
  case) and the ground-truth table used by the tests.

## What is NOT included, and why

- The original **Holos project files**. These contain full-precision farm coordinates
  (map polygons) and are therefore **not** shared; they remain only on the authors' machines.
  `make_publishable_store.py` documents how the deidentified `publish/` store was generated
  from them — its `STORE` path is a non-functional placeholder in this repository.

## Deidentification applied

- Farm identifiers replaced with `Farm_N`.
- Location reduced to **province only** (Nova Scotia).
- No names, addresses, postal codes, coordinates, or polygon identifiers appear in any shared
  file. `tests/test_carboncompass.py` asserts that the `publish/` store contains none of the
  fields `Latitude`, `Longitude`, `PolygonId`, or `Polygon Number`.

## Real vs synthetic convention

| Farm IDs | Type | Basis |
|---|---|---|
| 2–5 | real | anonymized Holos exports from the regional survey project |
| 6–9 | synthetic | generated demonstration data; no real farm behind them |
