"""
data_loader.py
==============
Reads Holos CLI CSV exports from the ./data folder and turns them into a clean
dictionary the dashboard pages can render.

Holos exports are awkward: a UTF-8 BOM, \\r\\n line endings, an indented
hierarchy (Category -> Component -> Group -> monthly rows) made of leading empty
cells, and 'Totals' / 'Farm Total' summary rows. This module walks that layout
by column position and extracts (a) the Farm Total row and (b) the monthly
series, then computes farm-profile metrics and a rule-based, knowledge-based
decision layer on top. Nothing here is trained or inferred: every output is a
documented rule applied to a parsed Holos value.

File naming convention (all live in ./data):
    Farm_<id>_CO2EEmissions_FarmenCA.csv      <- emissions in Mg CO2e (primary)
    Farm_<id>_GHGEmissions_FarmenCA.csv       <- raw gas masses (kg)
    Farm_<id>_EstimatesOfProduction_FarmenCA.csv
    Farm_<id>_FeedEstimates_FarmenCA.csv

To add a new scenario/farm: drop its four CSVs in ./data using the same naming
(e.g. Farm_5_CO2EEmissions_FarmenCA.csv) and it appears automatically.
"""

import csv
import glob
import json
import os
import re

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")

MONTHS = ["January", "February", "March", "April", "May", "June",
          "July", "August", "September", "October", "November", "December"]
MONTHS_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


# ---------------------------------------------------------------- helpers
def _rows(path):
    """Yield rows as lists of stripped strings; tolerates BOM and \\r\\n."""
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for r in csv.reader(fh):
            yield [c.strip() for c in r]


def _num(v):
    """Parse a Holos numeric cell. '---', 'N/A', '' -> 0.0."""
    if v is None:
        return 0.0
    v = v.strip()
    if v in ("", "---", "N/A", "n/a"):
        return 0.0
    try:
        return float(v)
    except ValueError:
        return 0.0


def _is_month(cell):
    return cell in MONTHS


def _header_index(header):
    """Map a clean column-name -> index, ignoring trailing blank columns."""
    idx = {}
    for i, name in enumerate(header):
        if name:
            idx[name] = i
    return idx


def _find_total_row(path, label="Farm Total"):
    """Return the row (list) whose any cell == label, else None."""
    for r in _rows(path):
        if any(c == label for c in r):
            return r
    return None


def _find_total_in(rows, label="Farm Total"):
    """Like _find_total_row but searches an already-read list of rows."""
    for r in rows:
        if any(c == label for c in r):
            return r
    return None


def _section_for_farm(rows, farm_id):
    """Scope rows to a single farm's block.

    Some Holos exports concatenate several 'Farm #<id>_...' blocks (each with its
    own 'Farm Total') into one file. When that happens, return only the block whose
    marker matches farm_id, with the header row kept on front. Single-farm files —
    the common case — are returned unchanged so existing behaviour is preserved.
    """
    starts = [i for i, r in enumerate(rows) if r and r[0].startswith("Farm #")]
    if len(starts) <= 1:
        return rows
    marker = f"Farm #{farm_id}_"
    for k, i in enumerate(starts):
        if rows[i][0].startswith(marker):
            end = starts[k + 1] if k + 1 < len(starts) else len(rows)
            return rows[:1] + rows[i:end]
    return rows  # id not present as its own block -> leave unchanged


def discover_farms(data_dir=DATA_DIR):
    """Return sorted list of farm ids present in the data folder."""
    ids = set()
    for p in glob.glob(os.path.join(data_dir, "Farm_*_*.csv")):
        m = re.match(r"Farm_([^_]+)_", os.path.basename(p))
        if m:
            ids.add(m.group(1))
    return sorted(ids, key=lambda x: (len(x), x))


def _farm_file(farm_id, token, data_dir=DATA_DIR):
    hits = glob.glob(os.path.join(data_dir, f"Farm_{farm_id}_{token}_*.csv"))
    if not hits:
        return None
    # If several files match the same id+token (e.g. a freshly dropped real
    # Holos export sitting next to an older sample), prefer the newest one so
    # real data wins as soon as it lands.
    return max(hits, key=os.path.getmtime)


def _profile_file(farm_id, data_dir=DATA_DIR):
    """Optional Farm_<id>_profile.json (herd size, breed, system, ...)."""
    p = os.path.join(data_dir, f"Farm_{farm_id}_profile.json")
    return p if os.path.exists(p) else None


def _costs_file(farm_id, data_dir=DATA_DIR):
    """Optional Farm_<id>_Costs.csv (item, monthly_value, income/expenditure)."""
    hits = glob.glob(os.path.join(data_dir, f"Farm_{farm_id}_Costs*.csv"))
    return hits[0] if hits else None


def discover_farm_meta(data_dir=DATA_DIR):
    """Lightweight id/type/name for every farm — used to label the topbar
    scenario dropdown without parsing each farm in full on every request."""
    out = []
    for fid in discover_farms(data_dir):
        co2e = _farm_file(fid, "CO2EEmissions", data_dir)
        ftype = infer_farm_type(co2e, fid) if co2e else "Mixed"
        prof = load_profile(fid, data_dir)
        out.append({
            "id": fid,
            "type": ftype,
            "name": prof.get("name") or f"Farm #{fid}",
        })
    return out


# ---------------------------------------------------------------- parsers
# CO2E emission columns (clean names as they appear in the header)
CO2E_COLS = {
    "enteric":  "Enteric CH4 (Mg C02e)",
    "manure":   "Manure CH4 (Mg C02e)",
    "dir_n2o":  "Direct N2O (Mg C02e)",
    "ind_n2o":  "Indirect N2O (Mg C02e)",
    "energy":   "Energy CO2 (Mg C02e)",
    "subtotal": "Sub-total (Mg C02e)",
}


def parse_co2e(path, farm_id=None):
    """Parse the CO2E emissions file -> annual sources + monthly subtotal."""
    rows = list(_rows(path))
    if farm_id is not None:
        rows = _section_for_farm(rows, farm_id)
    header = rows[0]
    idx = _header_index(header)

    # column indices (fall back to fixed positions if header text drifts)
    def col(key, default):
        name = CO2E_COLS[key]
        return idx.get(name, default)

    c_sub = col("subtotal", 12)
    month_i = idx.get("Month", 4)

    monthly = {m: 0.0 for m in MONTHS}
    for r in rows:
        if len(r) <= c_sub:
            continue
        if month_i < len(r) and _is_month(r[month_i]):
            monthly[r[month_i]] += _num(r[c_sub])

    total_row = _find_total_in(rows, "Farm Total")
    sources = {}
    annual_total = 0.0
    if total_row:
        sources = {
            "Enteric CH\u2084":  _num(total_row[col("enteric", 6)]),
            "Manure CH\u2084":   _num(total_row[col("manure", 7)]),
            "Direct N\u2082O":   _num(total_row[col("dir_n2o", 8)]),
            "Indirect N\u2082O": _num(total_row[col("ind_n2o", 9)]),
            "Energy CO\u2082":   _num(total_row[col("energy", 10)]),
        }
        annual_total = _num(total_row[c_sub])
    if not annual_total:
        annual_total = sum(monthly.values())

    # No rounding here. Values are carried at full precision and rounded only
    # where they are formatted for display, so nothing compounds. Rounding to a
    # fixed number of Mg decimals costs real precision on a per-hectare crop
    # case, whose whole footprint is a fraction of one Mg.
    return {
        "sources_mg": sources,
        "annual_mg": annual_total,
        "monthly_mg": [monthly[m] for m in MONTHS],
    }


def parse_production(path, farm_id=None):
    """Pull annual milk, FPCM, land-applied manure N from the Farm Total row."""
    rows = list(_rows(path))
    if farm_id is not None:
        rows = _section_for_farm(rows, farm_id)
    idx = _header_index(rows[0])
    tr = _find_total_in(rows, "Farm Total")
    out = {"milk_kg": 0.0, "fpcm_kg": 0.0, "land_manure_n_kg": 0.0,
           "beef_kg": 0.0, "harvest_kg": 0.0}
    if tr:
        def g(name, default):
            i = idx.get(name, default)
            return _num(tr[i]) if i < len(tr) else 0.0
        out["milk_kg"] = g("Milk (kg)", 10)
        out["fpcm_kg"] = g("FPCM (kg)", 11)
        out["land_manure_n_kg"] = g("Land Applied Manure (kg N)", 7)
        out["beef_kg"] = g("Beef (kg)", 8)
        out["harvest_kg"] = g("Harvest (kg)", 5)
    return out


def parse_feed(path, farm_id=None):
    """Average dry-matter intake per group (kg/head/day)."""
    rows = list(_rows(path))
    if farm_id is not None:
        rows = _section_for_farm(rows, farm_id)
    idx = _header_index(rows[0])
    month_i = idx.get("Month", 4)
    dmi_i = idx.get("Dry Matter Intake (kg head^-1 day^-1)", 6)
    groups = {}
    current = None
    for r in rows:
        if len(r) <= max(month_i, dmi_i):
            # could be a group header (group name at index 3)
            if len(r) > 3 and r[3] and not (len(r) > month_i and _is_month(r[month_i])):
                current = r[3]
            continue
        if _is_month(r[month_i]) and current:
            groups.setdefault(current, []).append(_num(r[dmi_i]))
    return {g: round(sum(v) / len(v), 2) for g, v in groups.items() if v}


def fpcm_from_milk(milk_kg, fat_pct, protein_pct):
    """Fat-and-protein-corrected milk from the documented correction equation.

    FPCM = milk x (0.1226 * fat% + 0.0776 * true protein% + 0.2534)

    Holos exports an FPCM column, but on these runs it reflects only the fat term
    and so implies a milk-to-FPCM ratio near 0.45 - well outside the physically
    expected 0.95-1.15. Where the farm's milk composition is available the value
    is recomputed here. Composition is not in the Holos CSV, so it is read from
    the optional profile side-file:
        {"milk_fat_pct": 3.71, "milk_protein_pct": 3.5}
    """
    return milk_kg * (0.1226 * fat_pct + 0.0776 * protein_pct + 0.2534)


def load_profile(farm_id, data_dir=DATA_DIR):
    """Read the optional Farm_<id>_profile.json. Returns {} when absent or bad.

    Holos does not export farm metadata such as herd size or breed, so this
    small side-file lets the profile page show those cards when available.
    Example: {"system": "Dairy", "breed": "Holstein", "herd_size": 180}
    """
    p = _profile_file(farm_id, data_dir)
    if not p:
        return {}
    try:
        with open(p, encoding="utf-8-sig") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def _profile_cards(profile, ftype):
    """Turn the profile dict into a list of display cards for the profile page.

    Always emits a System card (from the profile or the inferred farm type) so
    the section never looks empty; everything else is shown only when present.
    """
    cards = []

    def add(icon, label, val, unit=""):
        if val in (None, "", 0):
            return
        text = f"{val}{(' ' + unit) if unit else ''}"
        cards.append({"icon": icon, "label": label, "value": text})

    add("\U0001F404", "Herd Size", profile.get("herd_size"), "head")
    add("\U0001F414", "Flock Size", profile.get("flock_size"), "birds")
    add("\U0001FAD0", "Cultivated Area", profile.get("hectares"), "ha")
    add("\U0001F9EC", "Breed / Variety", profile.get("breed"))
    add("\U0001F33E", "System",
        profile.get("system") or (ftype if ftype else None))
    add("\U0001F4CD", "Location", profile.get("location") or profile.get("region"))
    add("\U0001F4C5", "Established", profile.get("established"))
    add("\U0001F69C", "Operator", profile.get("operator"))

    # arbitrary extra metrics: [{"label":..,"value":..,"unit":..,"icon":..}]
    for m in profile.get("metrics", []):
        if isinstance(m, dict) and m.get("label"):
            unit = m.get("unit", "")
            val = m.get("value", "")
            text = f"{val}{(' ' + unit) if unit else ''}"
            cards.append({"icon": m.get("icon", "\U0001F4CA"),
                          "label": m["label"], "value": text})
    return cards


def parse_costs(path):
    """Parse the optional Farm_<id>_Costs.csv -> items + income/expenditure totals.

    Expected columns (header row optional): item, monthly_value, category
    where category is 'income' or 'expenditure' (anything starting 'inc' counts
    as income). Returns a dict the Home page renders as the Cost Analysis card.
    """
    items = []
    for r in _rows(path):
        if not r or len(r) < 2:
            continue
        item = (r[0] or "").strip()
        if not item:
            continue
        # skip a header row if present
        if item.lower() in ("item", "name", "description") and not _num(r[1]):
            continue
        val = _num(r[1])
        cat_raw = (r[2].strip().lower() if len(r) > 2 and r[2] else "expenditure")
        cat = "income" if cat_raw.startswith("inc") else "expenditure"
        items.append({"item": item, "value": round(val, 2), "category": cat})

    income = sum(i["value"] for i in items if i["category"] == "income")
    expend = sum(i["value"] for i in items if i["category"] == "expenditure")
    return {
        # NB: key is "rows" (not "items") so templates can use farm.costs.rows
        # without colliding with the dict's built-in .items method in Jinja.
        "rows": items,
        "income_total": round(income, 2),
        "expenditure_total": round(expend, 2),
        "net": round(income - expend, 2),
        "has_data": bool(items),
    }


def infer_farm_type(co2e_path, farm_id=None):
    """Infer a friendly farm type from the component categories present.

    Returns 'Mixed' when two or more distinct enterprises appear in one file.
    """
    rows = list(_rows(co2e_path))
    if farm_id is not None:
        rows = _section_for_farm(rows, farm_id)
    text = " ".join(" ".join(r) for r in rows).lower()
    cats = []
    if "dairy" in text:
        cats.append("Dairy")
    if any(k in text for k in ("broiler", "layer", "poultry", "turkey", "chicken")):
        cats.append("Poultry")
    if "blueberry" in text or "berry" in text:
        cats.append("Blueberry")
    if "beef" in text:
        cats.append("Beef")
    if "sheep" in text or "lamb" in text:
        cats.append("Sheep")
    if len(cats) >= 2:
        return "Mixed"
    if cats:
        return cats[0]
    return "Mixed"


# ------------------------------------------------- knowledge-based decision layer
# Rule-based decision support computed FROM the parsed Holos output. Nothing is
# trained, fitted or inferred; each output traces to a rule stated in this module.
REC_LIBRARY = {
    "Enteric CH\u2084": [
        ("\U0001F331", "Improve feed digestibility",
         "Higher-quality forage and an approved feed additive lower enteric "
         "methane without changing herd size.", 14, "Methane"),
    ],
    "Manure CH\u2084": [
        ("\u267B\uFE0F", "Cover manure storage",
         "Covering storage or shortening storage time cuts methane released "
         "from stored manure.", 9, "GHG"),
        ("\u26A1", "Biogas recovery",
         "Capturing biogas from manure offsets energy use and reduces overall "
         "emissions.", 18, "GHG"),
    ],
    "Direct N\u2082O": [
        ("\U0001F9EA", "Right-size nitrogen",
         "Match fertiliser and manure-N application to crop need and timing to "
         "lower direct soil N\u2082O.", 7, "N\u2082O"),
    ],
    "Indirect N\u2082O": [
        ("\U0001F4A7", "Reduce N losses",
         "Better application timing reduces leaching and volatilisation that "
         "drive indirect N\u2082O.", 5, "N\u2082O"),
    ],
    "Energy CO\u2082": [
        ("\U0001F50C", "Barn energy efficiency",
         "Efficient lighting, ventilation and milk cooling reduce energy CO\u2082, "
         "the clearest win in Atlantic winters.", 11, "GHG"),
    ],
}

# Display names used to describe what each source contributes to the footprint.
# The statements built from these are COMPOSITIONAL, not exceedance warnings: the
# framework holds no validated benchmark against which a farm could be judged
# high or low, so no wording here may imply one.
SOURCE_LABELS = {
    "Enteric CH\u2084":  "Enteric methane",
    "Manure CH\u2084":   "Manure methane",
    "Direct N\u2082O":   "Direct soil N\u2082O",
    "Indirect N\u2082O": "Indirect N\u2082O",
    "Energy CO\u2082":   "Energy CO\u2082",
}


def effect_label(title):
    """'↓ 7% Direct N₂O · ↓ 5% Indirect N₂O' — names the sources an action reduces.

    The card used to show the action's mitigation tag ("Methane", "GHG", "N₂O").
    Those tags grouped actions into broad gas categories that were then applied to
    every source in the category, which is the behaviour ACTION_EFFECTS replaced, so
    naming the tag on the interface would keep the superseded vocabulary alive.
    """
    return " · ".join(f"↓ {frac * 100:.0f}% {src}"
                      for src, frac in ACTION_EFFECTS.get(title, {}).items())


def source_statement(name, pct, leading):
    """'Energy CO\u2082 is the leading source, accounting for 33% of the footprint.'"""
    label = SOURCE_LABELS.get(name, name)
    if leading:
        return f"{label} is the leading source, accounting for {pct:.0f}% of the footprint"
    return f"{label} accounts for {pct:.0f}% of the footprint"


def build_decision_layer(sources_mg, annual_mg, characteristics=None):
    """Return hotspots, source statements, reduction potential and recommendations.

    `characteristics` gates which actions are eligible for this farm (see
    ACTION_ELIGIBILITY). When omitted, every action is eligible - the behaviour
    used by the synthetic-record unit tests.
    """
    characteristics = characteristics or {}
    items = [(k, v) for k, v in sources_mg.items() if v > 0]
    items.sort(key=lambda kv: kv[1], reverse=True)

    hotspots = []
    for i, (name, val) in enumerate(items):
        pct = (val / annual_mg * 100) if annual_mg else 0
        hotspots.append({
            "rank": i + 1,
            "name": name,
            "value_mg": round(val, 3),
            "pct": round(pct, 1),
            "primary": i == 0 and pct >= 25,
        })

    # reported sources: the top three that each contribute at least 5%.
    # The rank-one source is described as leading; it is emphasised (red) only
    # when it also clears the 25% dominance threshold.
    reported = [h for h in hotspots[:3] if h["pct"] >= 5]

    source_statements = [{
        "text": source_statement(h["name"], h["pct"], h["rank"] == 1),
        "level": "red" if h["primary"] else "amber",
    } for h in reported]

    # Recommendations come from the REPORTED sources only. Iterating hotspots[:3]
    # without the 5% test would let a top-three source that is too small to be
    # reported still surface an action, so the interface would offer a reduction
    # against a driver it never told the reader about. None of the four cases in
    # the study reaches that state, but nothing prevented it.
    recs = []
    for h in reported:
        for icon, title, body, pct, unit in REC_LIBRARY.get(h["name"], []):
            if not action_eligible(title, characteristics):
                continue
            recs.append({"icon": icon, "title": title, "body": body,
                         "reduction_pct": pct, "reduction_unit": unit,
                         "effect_label": effect_label(title)})

    # The former "reduction potential" headline R = min(35, 0.6 x sum r_k) was
    # removed: it was not weighted by the size of the affected sources and had no
    # empirical basis, so it sat inconsistently beside the source-weighted
    # scenario result. Only the scenario reduction is reported now.
    return {
        "hotspots": hotspots,
        "source_statements": source_statements,
        "recommendations": recs[:3],
    }


# Action-specific mitigation factors: each action reduces only the source it
# physically targets. Keyed by the action title in REC_LIBRARY, so the mapping
# is one action -> one effect. The tag carried by a recommendation is now a
# display label only and no longer drives the simulation.
ACTION_EFFECTS = {
    "Improve feed digestibility": {"Enteric CH\u2084": 0.14},
    "Cover manure storage":       {"Manure CH\u2084": 0.09},
    "Biogas recovery":            {"Manure CH\u2084": 0.18},
    "Right-size nitrogen":        {"Direct N\u2082O": 0.07,
                                   "Indirect N\u2082O": 0.05},
    "Reduce N losses":            {"Indirect N\u2082O": 0.05},
    "Barn energy efficiency":     {"Energy CO\u2082": 0.11},
}


# --------------------------------------------- action eligibility gate (B2.1)
# Some actions are only physically applicable to some farms. Eligibility is
# declared here as a condition attached to the action, evaluated against the
# farm's characteristics - not branched in code. An action absent from this
# map is always eligible. Each value names a characteristic that must be truthy.
#
# - Barn energy efficiency (lighting, ventilation, milk cooling) presupposes
#   animal housing. A crop-only farm's energy is field machinery, fuel and
#   herbicide, to which a barn factor does not apply, so it is excluded there and
#   the energy source is reported as a hotspot without a quantified reduction.
# - Manure-storage and biogas actions reduce methane from manure held in liquid
#   or slurry STORAGE. A farm must document a liquid/slurry system; the poultry
#   case uses solid storage with litter, so it is correctly excluded.
# - Nitrogen actions presuppose nitrogen applied in excess of crop requirement.
#   A farm qualifies if it land-applies manure nitrogen, or explicitly declares a
#   surplus; the blueberry case applies 0.552 kg N/ha with no manure, so it is
#   excluded rather than credited a nitrogen reduction it has no basis for.
ACTION_ELIGIBILITY = {
    "Barn energy efficiency": "has_animal_housing",
    "Cover manure storage":   "manure_liquid",
    "Biogas recovery":        "manure_liquid",
    "Right-size nitrogen":    "nitrogen_manageable",
    "Reduce N losses":        "nitrogen_manageable",
}


def farm_characteristics(sources_mg, profile, land_manure_n_kg=0.0):
    """Declarative farm traits the eligibility gate reads.

    Derived from the parsed Holos output where possible, otherwise declared in
    the farm-profile side-file:
      - has_animal_housing: the farm has an animal source (enteric or manure CH4).
      - manure_liquid: manure is a liquid/slurry system. Not carried in the CO2e
        export, so read from the profile ("manure_storage": "liquid"|"slurry"|
        "solid"); default not-liquid, so a storage action is never credited
        without documented evidence.
      - nitrogen_manageable: the farm land-applies manure nitrogen, or the profile
        declares nitrogen applied above crop requirement. A crop farm with no
        manure and a token fertiliser rate is excluded.
    """
    enteric = sources_mg.get("Enteric CH₄", 0)
    manure = sources_mg.get("Manure CH₄", 0)
    system = str(profile.get("manure_storage", "")).lower()
    return {
        "has_animal_housing": (enteric > 0 or manure > 0),
        "manure_liquid": system in ("liquid", "slurry"),
        "nitrogen_manageable": (land_manure_n_kg > 0
                                or bool(profile.get("n_above_crop_requirement"))),
    }


def action_eligible(title, characteristics):
    """True unless the action declares a characteristic the farm does not have."""
    required = ACTION_ELIGIBILITY.get(title)
    return required is None or bool(characteristics.get(required))


def apply_scenario(sources_mg, recommendations):
    """Illustrative what-if: apply each action to the source it actually targets.

    Where two selected actions target the same source their factors combine
    multiplicatively - (1-f1)(1-f2) - so the residual compounds rather than the
    reduction. That is the explicit interaction rule; a source is never reduced
    by an action that does not name it.
    """
    hits = {}
    for r in recommendations:
        for src, frac in ACTION_EFFECTS.get(r["title"], {}).items():
            hits.setdefault(src, []).append(frac)

    reduced = dict(sources_mg)
    for src, fracs in hits.items():
        if src not in reduced:
            continue
        keep = 1.0
        for frac in fracs:
            keep *= (1 - frac)
        reduced[src] = reduced[src] * keep
    return reduced


# ---------------------------------------------------------------- public API
def load_farm(farm_id):
    """Load and assemble everything the dashboard needs for one farm."""
    co2e_p = _farm_file(farm_id, "CO2EEmissions")
    prod_p = _farm_file(farm_id, "EstimatesOfProduction")
    feed_p = _farm_file(farm_id, "FeedEstimates")

    if not co2e_p:
        raise FileNotFoundError(f"No CO2E emissions file for farm {farm_id}")

    co2e = parse_co2e(co2e_p, farm_id)
    prod = parse_production(prod_p, farm_id) if prod_p else {}
    feed = parse_feed(feed_p, farm_id) if feed_p else {}
    ftype = infer_farm_type(co2e_p, farm_id)

    # optional side-files (Holos doesn't export these)
    profile = load_profile(farm_id)
    costs_p = _costs_file(farm_id)
    costs = parse_costs(costs_p) if costs_p else {
        "rows": [], "income_total": 0, "expenditure_total": 0,
        "net": 0, "has_data": False,
    }

    annual_mg = co2e["annual_mg"]
    annual_kg = annual_mg * 1000.0
    sources_mg = co2e["sources_mg"]

    fpcm = prod.get("fpcm_kg", 0.0)
    milk = prod.get("milk_kg", 0.0)
    fat_pct = profile.get("milk_fat_pct")
    protein_pct = profile.get("milk_protein_pct")
    if milk and fat_pct and protein_pct:
        fpcm = round(fpcm_from_milk(milk, fat_pct, protein_pct), 3)
    intensity = (annual_kg / fpcm) if fpcm else 0.0
    ch4_co2e = sources_mg.get("Enteric CH\u2084", 0) + sources_mg.get("Manure CH\u2084", 0)
    methane_share = (ch4_co2e / annual_mg * 100) if annual_mg else 0.0

    characteristics = farm_characteristics(
        sources_mg, profile, prod.get("land_manure_n_kg", 0.0))
    decision = build_decision_layer(sources_mg, annual_mg, characteristics)
    scenario_sources = apply_scenario(sources_mg, decision["recommendations"])
    scenario_total_mg = round(sum(scenario_sources.values()), 3)

    # group the 5 Holos categories into 4 dashboard slices for the donut
    donut = {
        "Enteric": round(sources_mg.get("Enteric CH\u2084", 0), 3),
        "Manure": round(sources_mg.get("Manure CH\u2084", 0), 3),
        "Soil N\u2082O": round(sources_mg.get("Direct N\u2082O", 0)
                              + sources_mg.get("Indirect N\u2082O", 0), 3),
        "Energy": round(sources_mg.get("Energy CO\u2082", 0), 3),
    }
    monthly_peak = max(co2e["monthly_mg"]) if co2e["monthly_mg"] else 0

    return {
        "farm_id": farm_id,
        "farm_name": profile.get("name") or f"Farm #{farm_id}",
        "farm_type": ftype,
        "annual_mg": round(annual_mg, 2),
        "annual_kg": round(annual_kg),
        "monthly_kg_peak": round(monthly_peak * 1000),
        "monthly_labels": MONTHS_SHORT,
        "monthly_mg": co2e["monthly_mg"],
        "monthly_kg": [round(v * 1000) for v in co2e["monthly_mg"]],
        "sources_mg": {k: round(v, 3) for k, v in sources_mg.items()},
        "donut": donut,
        "production": prod,
        "feed_dmi": feed,
        "profile": profile,
        "profile_cards": _profile_cards(profile, ftype),
        "costs": costs,
        "milk_kg": round(milk),
        "fpcm_kg": round(fpcm),
        "intensity_kg_per_fpcm": round(intensity, 2),
        "methane_share_pct": round(methane_share),
        "decision": decision,
        "scenario_sources_mg": {k: round(v, 3) for k, v in scenario_sources.items()},
        "scenario_total_mg": scenario_total_mg,
        "scenario_reduction_pct": round((annual_mg - scenario_total_mg)
                                        / annual_mg * 100) if annual_mg else 0,
    }


if __name__ == "__main__":
    for fid in discover_farms():
        d = load_farm(fid)
        print(f"\n=== Farm {fid} ({d['farm_type']}) ===")
        print("Annual:", d["annual_mg"], "Mg CO2e =", d["annual_kg"], "kg")
        print("Sources (Mg):", d["sources_mg"])
        print("Donut:", d["donut"])
        print("Monthly (Mg):", d["monthly_mg"])
        print("Milk:", d["milk_kg"], "FPCM:", d["fpcm_kg"],
              "Intensity:", d["intensity_kg_per_fpcm"], "kg CO2e/kg FPCM")
        print("Methane share:", d["methane_share_pct"], "%")
        print("Hotspots:", [(h["name"], h["pct"]) for h in d["decision"]["hotspots"]])
        print("Source statements:", d["decision"]["source_statements"])
        print("Recommendations:",
              [r["title"] for r in d["decision"]["recommendations"]])
        print("Scenario total:", d["scenario_total_mg"], "Mg  (-",
              d["scenario_reduction_pct"], "%)")
