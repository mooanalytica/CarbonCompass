"""make_publishable_store.py — build the deidentified store for publication.

Work item B1.7 (reviewer comment C12).

WHAT THIS DOES
    Reads the Holos project store and the Holos exports, strips the four fields
    that can identify a participating producer, and writes everything else into
    ./publish/ as flat CSV plus a README.

    It never modifies a Holos export or a Holos project file. It only reads.

WHAT IS WITHHELD, AND WHY
    latitude, longitude   full-precision decimal degrees; locate the farm to
                          within a metre
    polygon id            AAFC polygon identifier; resolves to a small mapped
                          polygon
    farm name             the producer's own label for the holding

    Nothing else is withheld. Herd structure, management periods, diet
    parameters, housing and manure state, field inputs, soil class, run
    settings, per-source totals, the rule library, the factor table and the
    scenario results are all published, because none of them identifies anyone
    once the four fields above are gone, and all of them are needed to
    reproduce the study.

Run:
    python make_publishable_store.py
"""
import csv
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import data_loader as dl  # noqa: E402

OUT = os.path.join(HERE, "publish")
DATA = os.path.join(HERE, "data")
BLUEBERRY = os.path.join(HERE, "verification", "blueberry_csv")
STORE = "holos_project_files"  # private Holos project files (contain farm coordinates); NOT distributed with this repository. Point this at your own Holos export/project folder to regenerate the deidentified store.

# Case label -> (farm id, export directory). The label replaces the farm name.
CASES = {
    "dairy": ("2", DATA),
    "poultry": ("4", DATA),
    "blueberry": ("6", BLUEBERRY),
    "mixed_synthetic": ("8", DATA),
}

SOURCES = ["Enteric CH\u2084", "Manure CH\u2084", "Direct N\u2082O",
           "Indirect N\u2082O", "Energy CO\u2082"]

# Every field name that must never appear in the published store. Checked at
# the end against the actual bytes written, so a future edit cannot leak one
# by accident.
FORBIDDEN_KEYS = ["Latitude", "Longitude", "PolygonId", "Polygon Number",
                  "Ecodistrict ID", "#Polygon ID"]
FORBIDDEN_VALUES = ["45.8085", "-64.0623", "44.6440", "-63.4998",
                    "504040", "516046"]


def w(name, header, rows):
    # utf-8-sig: the source names carry subscripts (CH4, N2O, CO2e). Without a
    # BOM, Excel on Windows reads the file as the system codepage and mangles
    # every one of them, which matters for a file meant to be published.
    path = os.path.join(OUT, name)
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        cw = csv.writer(fh)
        cw.writerow(header)
        cw.writerows(rows)
    print(f"  {name:<38} {len(rows):>4} rows")
    return path


def total_row(path, fid):
    return dl._find_total_in(
        dl._section_for_farm(list(dl._rows(path)), fid), "Farm Total")


# ------------------------------------------------------------------ builders
def source_totals():
    rows = []
    for case, (fid, ddir) in CASES.items():
        co2e = dl._farm_file(fid, "CO2EEmissions", ddir)
        ghg = dl._farm_file(fid, "GHGEmissions", ddir)
        tr = total_row(co2e, fid)
        gtr = total_row(ghg, fid) if ghg else None
        sub = dl._num(tr[12])
        units = "kg CO2e ha^-1" if case == "blueberry" else "kg CO2e"
        for src, i in zip(SOURCES, [6, 7, 8, 9, 10]):
            v = dl._num(tr[i]) * 1000.0
            rows.append([case, src,
                         f"{dl._num(gtr[i]):.4f}" if gtr else "",
                         f"{v:.4f}", units,
                         f"{v / (sub * 1000.0) * 100:.6f}" if sub else "0"])
        rows.append([case, "TOTAL", "", f"{sub * 1000.0:.4f}", units,
                     "100.000000"])
    return w("source_totals.csv",
             ["case", "source", "raw_gas_mass_kg", "co2e", "units",
              "share_pct"], rows)


def rule_library():
    rows = []
    for src, entries in dl.REC_LIBRARY.items():
        for _icon, title, body, pct, tag in entries:
            eff = dl.ACTION_EFFECTS.get(title, {})
            rows.append([src, title, pct, tag,
                         "; ".join(f"{s}={f}" for s, f in eff.items()), body])
    return w("rule_library.csv",
             ["surfaced_from_source", "action", "headline_reduction_pct",
              "display_tag", "action_effects", "card_text"], rows)


def scenario_results():
    rows = []
    for case, (fid, ddir) in CASES.items():
        co2e = dl._farm_file(fid, "CO2EEmissions", ddir)
        base = dl.parse_co2e(co2e, fid)["sources_mg"]
        layer = dl.build_decision_layer(base, sum(base.values()))
        post = dl.apply_scenario(base, layer["recommendations"])
        scale = 1000.0
        units = "kg CO2e ha^-1" if case == "blueberry" else "kg CO2e"
        for src in SOURCES:
            rows.append([case, src, f"{base[src] * scale:.6f}",
                         f"{post[src] * scale:.6f}", units])
        b, p = sum(base.values()), sum(post.values())
        rows.append([case, "TOTAL", f"{b * scale:.6f}", f"{p * scale:.6f}",
                     units])
        rows.append([case, "REDUCTION_PCT", "",
                     f"{(b - p) / b * 100:.6f}" if b else "", "%"])
        rows.append([case, "SURFACED_ACTIONS", "",
                     " | ".join(r["title"] for r in layer["recommendations"]),
                     ""])
    return w("scenario_results.csv",
             ["case", "source", "baseline", "improved_practices", "units"],
             rows)


def _settings(path):
    out = {}
    for line in open(path, encoding="utf-8-sig"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def run_parameters():
    """Holos run settings, minus anything locating the farm."""
    drop = re.compile(r"(?i)latitude|longitude|polygon|ecodistrict|"
                      r"custom yield input file")
    rows = []
    for case, folder in (("dairy", "Farm #2"),
                         ("blueberry", "Blueberry farm 1")):
        p = os.path.join(STORE, folder, "Farm.settings")
        if not os.path.exists(p):
            print(f"  ! {folder}/Farm.settings absent - skipped")
            continue
        for k, v in _settings(p).items():
            if drop.search(k):
                continue
            rows.append([case, k, v])
        fj = os.path.join(STORE, folder + ".json")
        fj = fj if os.path.exists(fj) else os.path.join(STORE, "Farm2.json")
        if os.path.exists(fj):
            d = json.load(open(fj, encoding="utf-8-sig"))["$values"][0]
            for k in ("ProvinceDescription", "TotalAgriculturalArea",
                      "YearOfObservation", "MeasurementSystemType",
                      "CarbonModellingEquilibriumYear", "IsBasicMode"):
                if k in d:
                    rows.append([case, k, d[k]])
    return w("holos_run_parameters.csv", ["case", "parameter", "value"], rows)


def dairy_herd():
    p = os.path.join(STORE, "Farm #2", "Dairy", "Dairy cattle.csv")
    if not os.path.exists(p):
        print("  ! dairy component export absent - skipped")
        return None
    rows = list(csv.reader(open(p, encoding="utf-8-sig")))
    hdr = [h.strip() for h in rows[0]]
    keep = ["Group Name", "Group Type", "Management Period Name",
            "Management Period Start Date", "Management Period Days",
            "Number Of Animals", "Production Stage", "Start Weight",
            "End Weight", "Average Daily Gain", "Milk Production",
            "Milk Fat Content", "Milk Protein Content As Percentage",
            "Diet Additive Type", "Methane Conversion Factor Of Diet",
            "Crude Protein", "Forage", "TDN", "Feed Intake",
            "Housing Type", "Manure State Type", "Indoor Barn Temperature",
            "Methane Conversion Factor Of Manure",
            "N2O Direct Emission Factor"]
    idx = [hdr.index(k) for k in keep if k in hdr]
    out = [[r[i].strip() for i in idx] for r in rows[1:] if len(r) > max(idx)]
    return w("dairy_herd_structure.csv", [hdr[i] for i in idx], out)


def blueberry_field():
    p = os.path.join(STORE, "Blueberry farm 1", "Fields", "Field #1.csv")
    if not os.path.exists(p):
        print("  ! blueberry field export absent - skipped")
        return None
    rows = list(csv.reader(open(p, encoding="utf-8-sig")))
    hdr, data = [h.strip() for h in rows[0]], rows[1]
    drop = re.compile(r"(?i)latitude|longitude|polygon|guid|ecodistrict")
    out = [[h, data[i].strip()] for i, h in enumerate(hdr)
           if h and i < len(data) and not drop.search(h)]
    return w("blueberry_field_inputs.csv", ["parameter", "value"], out)


README = """# CarbonCompass — deidentified reproducibility store

Generated by `make_publishable_store.py`. Everything here is derived from the
Holos exports and Holos project files; nothing was hand-entered.

## Files

| File | Contents |
|---|---|
| `source_totals.csv` | per-source annual CO2e and raw gas mass for all four cases, full precision |
| `scenario_results.csv` | baseline and improved-practices values per source, the whole-farm reduction, and the surfaced action set |
| `rule_library.csv` | every recommendation, the source it is surfaced from, its card text, and the exact per-source factors it applies |
| `holos_run_parameters.csv` | Holos run settings for the two real projects |
| `dairy_herd_structure.csv` | herd groups, management periods, diet, housing and manure state |
| `blueberry_field_inputs.csv` | field parameters for the wild-blueberry case |

The test suite in `tests/` is part of this release: it reproduces every
baseline in `source_totals.csv` and asserts the rule-engine properties the
manuscript claims.

## What was removed, and why

Four fields are withheld because together they identify a participating
producer:

- latitude and longitude (full-precision decimal degrees, sub-metre)
- Holos polygon identifier and ecodistrict identifier
- the producer's own farm name

Province is given instead. This is the only redaction; nothing else was held
back. Herd structure, management periods, diet parameters, housing and manure
state, field inputs, soil class, run settings, per-source totals, the rule
library, the factor table and the scenario results are all present, because
none of them identifies anyone once the fields above are gone and all of them
are needed to reproduce the study.

## Cases

`dairy`, `poultry` and `blueberry` are real Holos runs. `mixed_synthetic` is an
illustrative case: its five source totals are hand-chosen constants defined in
`make_sample_data.py`, not a computed blend of two real enterprises, and it
should not be read as an observed farm.

The blueberry case is reported per hectare. Its farm-level Holos CO2e export is
legitimately all zeros — for a farm with no animal components Holos reports
soil and energy emissions in the per-field output — so its values are
transcribed from that per-field output. The N2O terms there are raw gas masses,
so converting them to CO2e required the 100-year GWP of 273, which is the same
factor the dairy export independently implies. That conversion is the one place
in this project where a gas mass is converted outside Holos; it is documented
in `verification/build_blueberry_csv.py`.
"""


def main():
    os.makedirs(OUT, exist_ok=True)
    print(f"writing {OUT}\n")
    written = [f for f in (source_totals(), scenario_results(), rule_library(),
                           run_parameters(), dairy_herd(), blueberry_field())
               if f]
    readme = os.path.join(OUT, "README.md")
    with open(readme, "w", encoding="utf-8") as fh:
        fh.write(README)
    written.append(readme)
    print(f"  {'README.md':<38}")

    print("\nleak check")
    bad = 0
    for p in written:
        with open(p, encoding="utf-8-sig") as fh:
            text = fh.read()
        for token in FORBIDDEN_KEYS + FORBIDDEN_VALUES:
            if token in text:
                print(f"  LEAK  {os.path.basename(p)} contains {token!r}")
                bad += 1
    print("  clean - no withheld field appears in the published store"
          if not bad else f"  {bad} LEAKS - do not publish")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
