# `data/` — what is real vs representative

The dashboard reads every farm whose CSVs live in this folder. To keep the report
honest, this file records **which farm ids are real Holos exports and which are
Synthetic mock records**. Update it whenever you add or replace data.

## Status (snapshot)

Real data is being dropped in progressively to replace the samples. **You don't
have to maintain this table for the app to work** — the loader always prefers the
newest file, and `make_sample_data.py` auto-skips any id that already has a real
export. This is just the current snapshot for the report.

| Farm id | Category  | Source            | Tell |
|:-------:|-----------|-------------------|------|
| **2**   | Dairy     | **Real Holos export** | Original real run (`FarmenCA` naming) — do **not** modify. |
| **3**   | Dairy     | **Real Holos export** | Real four-CSV drop (`Farm-en-CA`). |
| **4**   | Poultry   | **Real Holos export** | Real four-CSV drop (`Farm-en-CA`). |
| **5**   | Poultry   | **Real Holos export** | Real four-CSV drop (`Farm-en-CA`). |
| 6       | Blueberry | Synthetic mock record | `FarmenCA` + `profile.json` + `Costs.csv`. |
| 7       | Blueberry | Synthetic mock record | `FarmenCA` + `profile.json` + `Costs.csv`. |
| 8       | Mixed (dairy + blueberry) | Synthetic mock record | `FarmenCA` + `profile.json` + `Costs.csv`. |
| 9       | Mixed (dairy + poultry)   | Synthetic mock record | `FarmenCA` + `profile.json` + `Costs.csv`. |

> Note: Farm 2 (real) happens to use the `FarmenCA` suffix, so suffix alone is not a
> reliable real/sample marker. The dependable tell is that **samples carry a
> `profile.json` + `Costs.csv`** and real drops do not.

**How to tell them apart:** the real exports are the four-file Holos sets (CO2E +
Production + Feed + GHG, here named `..._Farm-en-CA.csv`); the samples are the
`..._FarmenCA.csv` files that travel with a `profile.json` and a `Costs.csv`. As real
farms land, their sample files and side-files are removed (so real farms correctly
show the inferred "System" card and an empty cost state, just like Farm 2).

> Synthetic mock records follow the Atlantic-Canada archetype **signatures**
> (dairy = enteric-CH₄-dominant; poultry/blueberry = no enteric, energy-led;
> mixed = a blend) but the magnitudes are illustrative, **not** real Holos output.

## File naming

Each farm is keyed by the `<id>` in its filename. Holos may export with either the
`Farm-en-CA` (hyphenated) or `FarmenCA` suffix — the loader matches both, and if
two files match the same id+token it uses the **most recently modified** one, so a
freshly dropped real export wins over an old sample automatically.

```
Farm_<id>_CO2EEmissions_*.csv          (required — Mg CO₂e, primary)
Farm_<id>_EstimatesOfProduction_*.csv  (optional — milk / FPCM / harvest / manure-N)
Farm_<id>_FeedEstimates_*.csv          (optional — dry-matter intake)
Farm_<id>_GHGEmissions_*.csv           (optional — raw gas masses)
Farm_<id>_profile.json                 (optional — herd size, breed, system, location)
Farm_<id>_Costs.csv                    (optional — item, monthly_value, income/expenditure)
```

The last two are **not** produced by Holos. They are small side-files that enrich
the dashboard (the Farm-Profile cards and the Home Cost-Analysis card). They are
ignored gracefully when absent — which is why the **real** farms (2 and 3) show the
inferred "System" card and an empty cost state, while the **sample** farms carry
representative `profile.json` + `Costs.csv` so those features can be demonstrated.

### `Farm_<id>_profile.json`
```json
{ "system": "Dairy", "breed": "Holstein", "herd_size": 180,
  "location": "Annapolis Valley, NS", "established": 2004 }
```
Recognised keys: `system`, `breed`, `herd_size`, `flock_size`, `hectares`,
`location` (or `region`), `established`, `operator`, `name`, `notes`, plus an
optional `metrics: [{label, value, unit, icon}]` list for anything else.

### `Farm_<id>_Costs.csv`
```
item,monthly_value,category
Milk sales,41000,income
Feed,14500,expenditure
```

## Adding / replacing data (the workflow)

1. **New real farm:** drop the four Holos CSVs in here with a new `<id>`. It appears
   automatically in *All Assessments* and the top-bar farm selector — no code change.
2. **Real data replacing a sample:** drop the real CSVs in, then **delete the old
   sample files for that id** and **remove that id from the `FARMS` dict in
   `make_sample_data.py`** so re-running the generator never recreates them. (That is
   exactly what was done for Farm 3.)
3. **Tuning samples:** edit the `FARMS` dict in `make_sample_data.py` and rerun
   `python make_sample_data.py`. Do **not** hand-edit the generated CSVs.
