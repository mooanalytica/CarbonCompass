# CarbonCompass — Knowledge-Based Decision-Support Dashboard

A Flask dashboard that reads **Holos CLI CSV exports** from the `data/` folder and
renders them as the CarbonCompass interface: emission overview, hotspot detection,
farmer-friendly recommendations, cross-enterprise comparison and a what-if scenario
assessment.

The decision layer is a **rule-based analytics engine** computed from the parsed
Holos output — hotspot ranking, share-based source statements, a recommendation
library and an illustrative what-if. It learns nothing and infers nothing: every
number on screen traces back to a Holos figure through an explicit rule, and the
emission science stays with Holos. CarbonCompass holds no global-warming potential
and never converts a gas mass; `tests/` asserts both.

---

## Run it (Docker — isolated, nothing installs on your machine)

You only need Docker Desktop installed. Everything else lives inside the container,
so it never touches your system Python or your other projects.

```bash
docker compose up --build
```

Then open http://localhost:5000.

Day-to-day:

```bash
docker compose up              # start
docker compose down            # stop
docker compose up --build      # rebuild after changing requirements.lock.txt
```

The project folder is mounted into the container, so:
- **dropping new CSVs into `data/`** shows up on a browser refresh — no rebuild,
- **editing code/templates** reloads automatically.

To remove everything later: `docker compose down --rmi all` and delete the folder.
Nothing remains on your host.

> **Why a container and not a double-click HTML file?** Browsers block local pages
> (`file://`) from reading sibling CSV files for security, so the CSVs must be
> *served*. The container does that in an isolated way — no host Python, no stray
> dependency folders in your other projects.

### Run without Docker (optional)

```bash
pip install -r requirements.txt
python app.py
```

---

## Reproducibility

Every dependency is pinned exactly, because the manuscript figures are screenshots
of pages this code renders.

| Component | Pin |
|---|---|
| Python | `3.12.14` via the base-image digest below |
| Base image | `python:3.12-slim@sha256:dd29372629…` — pinned by **digest**, not tag |
| Flask and its transitive set | exact `==` pins in `requirements.txt` |
| Hash-verified install | `requirements.lock.txt` (`pip install --require-hashes`) |
| Chart.js 4.4.1 | **vendored** at `static/js/chart.umd.min.js`, SHA-256 recorded in `static/js/VENDOR.md` |

The one remaining external dependency is Google Fonts, which is unversioned by
design at that endpoint; see `static/js/VENDOR.md`.

### Tests

```bash
python -m unittest discover -s tests -v
```

Standard library only — the suite adds no dependency. It reproduces every case
baseline from the Holos exports and asserts the rule-engine properties the
manuscript claims: an action reduces only the sources it names, no action is
applied twice, two actions on one source combine multiplicatively and
order-independently, only reported sources generate actions, the 25 % dominance
and 5 % reporting thresholds behave at their boundaries, the historical
double-reduction bug cannot recur, and no global-warming potential exists in the
application.

### Deidentified store for publication

```bash
python make_publishable_store.py
```

Writes `publish/` — per-source totals, scenario results, the rule library and
factor table, Holos run parameters, herd structure and field inputs — with the
four fields that could identify a producer removed (latitude, longitude, polygon
identifier, farm name). The script fails loudly if any of them leaks.

---

## How the data is read

All farm data lives in `data/` as Holos CLI exports, named by **farm id**:

```
data/
  Farm_<id>_CO2EEmissions_*.csv          # emissions in Mg CO2e  (primary, required)
  Farm_<id>_GHGEmissions_*.csv           # raw gas masses (kg) — not read by the app
  Farm_<id>_EstimatesOfProduction_*.csv
  Farm_<id>_FeedEstimates_*.csv
  Farm_<id>_profile.json                 # optional — herd size, breed, system
  Farm_<id>_Costs.csv                    # optional — item, monthly_value, category
```

Holos may name exports `..._FarmenCA.csv` or `..._Farm-en-CA.csv`; both are matched.
The two optional side-files are not produced by Holos and are ignored gracefully when
absent. Files whose names do not begin `Farm_<id>_` are not discovered. See
[`data/README.md`](data/README.md) for which farm ids are real vs representative.

`data_loader.py` walks the Holos hierarchy (Category → Component → Group → monthly
rows), reads the **Farm Total** row for annual source totals, aggregates the monthly
sub-totals, and computes farm-profile metrics (intensity, methane share) plus the
decision layer. Then `app.py` renders the pages.

Values are carried at full precision and rounded only where they are formatted for
display, so nothing compounds.

### Add a new scenario / farm
Drop four CSVs into `data/` using the same naming with a new id, e.g.
`Farm_5_CO2EEmissions_FarmenCA.csv` … and it appears automatically in
**All Assessments** and is selectable via `?farm=5` on any page.

---

## Pages

| Route | Page |
|---|---|
| `/` | Home — stat cards, emission overview line, sources donut, share + production bars, Cost Analysis |
| `/farm-profile` | Profile — metric cards, Farm Profile cards, Leading Emission Sources, Reduction Potential, recommendations, My Farm Data |
| `/all-assessments` | Every farm found in `data/` |
| `/new-assessment` | Farm-type chooser (links to available farms) |
| `/get-suggestions` | Hotspot-driven recommendations + suggestion categories |
| `/what-if-scenario` | Baseline vs improved-practices scenario chart |
| `/compare?a=<id>&b=<id>` | Side-by-side comparison of two farms (grouped bar chart + table) |
| `/about`, `/features`, `/getting-started`, `/contact`, `/faqs`, `/feedbacks` | Informational pages |

`/try-predictions` redirects permanently to `/what-if-scenario`, so links published
before the rename keep working.

Switch farms with the **farm/scenario selector in the top bar**, or add `?farm=<id>`
to any page directly.

---

## Project layout

```
carboncompass/
├── Dockerfile              # base image pinned by digest
├── docker-compose.yml
├── .dockerignore
├── app.py                  # Flask routes
├── data_loader.py          # Holos CSV parser + rule-based decision layer
├── make_publishable_store.py
├── requirements.txt        # exact pins
├── requirements.lock.txt   # exact pins + wheel hashes
├── data/                   # Holos CLI CSV exports
├── templates/              # base + one HTML file per page
├── static/css/style.css
├── static/js/              # vendored Chart.js + provenance
├── tests/                  # unittest suite
├── audit/                  # forensic audit artefacts
└── publish/                # deidentified store (generated)
```

## Possible next steps
- Vendor the two web-font families so the figure pipeline has no network dependency.
- Render per-hectare crop cases in kg rather than Mg, so the displayed total carries
  the same precision as the reported one.
- Persist the contact / feedback forms to a real backend (currently prototype-only).
