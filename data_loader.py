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


def _rows(path):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for r in csv.reader(fh):
            yield [c.strip() for c in r]


def _num(v):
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
    idx = {}
    for i, name in enumerate(header):
        if name:
            idx[name] = i
    return idx


def _find_total_row(path, label="Farm Total"):
    for r in _rows(path):
        if any(c == label for c in r):
            return r
    return None


def _find_total_in(rows, label="Farm Total"):
    for r in rows:
        if any(c == label for c in r):
            return r
    return None


def _section_for_farm(rows, farm_id):
    starts = [i for i, r in enumerate(rows) if r and r[0].startswith("Farm #")]
    if len(starts) <= 1:
        return rows
    marker = f"Farm #{farm_id}_"
    for k, i in enumerate(starts):
        if rows[i][0].startswith(marker):
            end = starts[k + 1] if k + 1 < len(starts) else len(rows)
            return rows[:1] + rows[i:end]
    return rows


def discover_farms(data_dir=DATA_DIR):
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
    return max(hits, key=os.path.getmtime)


def _profile_file(farm_id, data_dir=DATA_DIR):
    p = os.path.join(data_dir, f"Farm_{farm_id}_profile.json")
    return p if os.path.exists(p) else None


def _costs_file(farm_id, data_dir=DATA_DIR):
    hits = glob.glob(os.path.join(data_dir, f"Farm_{farm_id}_Costs*.csv"))
    return hits[0] if hits else None


def discover_farm_meta(data_dir=DATA_DIR):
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


CO2E_COLS = {
    "enteric":  "Enteric CH4 (Mg C02e)",
    "manure":   "Manure CH4 (Mg C02e)",
    "dir_n2o":  "Direct N2O (Mg C02e)",
    "ind_n2o":  "Indirect N2O (Mg C02e)",
    "energy":   "Energy CO2 (Mg C02e)",
    "subtotal": "Sub-total (Mg C02e)",
}


def parse_co2e(path, farm_id=None):
    rows = list(_rows(path))
    if farm_id is not None:
        rows = _section_for_farm(rows, farm_id)
    header = rows[0]
    idx = _header_index(header)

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

    return {
        "sources_mg": sources,
        "annual_mg": annual_total,
        "monthly_mg": [monthly[m] for m in MONTHS],
    }


def parse_production(path, farm_id=None):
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
            if len(r) > 3 and r[3] and not (len(r) > month_i and _is_month(r[month_i])):
                current = r[3]
            continue
        if _is_month(r[month_i]) and current:
            groups.setdefault(current, []).append(_num(r[dmi_i]))
    return {g: round(sum(v) / len(v), 2) for g, v in groups.items() if v}


def fpcm_from_milk(milk_kg, fat_pct, protein_pct):
    return milk_kg * (0.1226 * fat_pct + 0.0776 * protein_pct + 0.2534)


def load_profile(farm_id, data_dir=DATA_DIR):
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

    for m in profile.get("metrics", []):
        if isinstance(m, dict) and m.get("label"):
            unit = m.get("unit", "")
            val = m.get("value", "")
            text = f"{val}{(' ' + unit) if unit else ''}"
            cards.append({"icon": m.get("icon", "\U0001F4CA"),
                          "label": m["label"], "value": text})
    return cards


def parse_costs(path):
    items = []
    for r in _rows(path):
        if not r or len(r) < 2:
            continue
        item = (r[0] or "").strip()
        if not item:
            continue
        if item.lower() in ("item", "name", "description") and not _num(r[1]):
            continue
        val = _num(r[1])
        cat_raw = (r[2].strip().lower() if len(r) > 2 and r[2] else "expenditure")
        cat = "income" if cat_raw.startswith("inc") else "expenditure"
        items.append({"item": item, "value": round(val, 2), "category": cat})

    income = sum(i["value"] for i in items if i["category"] == "income")
    expend = sum(i["value"] for i in items if i["category"] == "expenditure")
    return {
        "rows": items,
        "income_total": round(income, 2),
        "expenditure_total": round(expend, 2),
        "net": round(income - expend, 2),
        "has_data": bool(items),
    }


def infer_farm_type(co2e_path, farm_id=None):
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

SOURCE_LABELS = {
    "Enteric CH\u2084":  "Enteric methane",
    "Manure CH\u2084":   "Manure methane",
    "Direct N\u2082O":   "Direct soil N\u2082O",
    "Indirect N\u2082O": "Indirect N\u2082O",
    "Energy CO\u2082":   "Energy CO\u2082",
}


def effect_label(title):
    return " · ".join(f"↓ {frac * 100:.0f}% {src}"
                      for src, frac in ACTION_EFFECTS.get(title, {}).items())


def source_statement(name, pct, leading):
    label = SOURCE_LABELS.get(name, name)
    if leading:
        return f"{label} is the leading source, accounting for {pct:.0f}% of the footprint"
    return f"{label} accounts for {pct:.0f}% of the footprint"


def build_decision_layer(sources_mg, annual_mg, characteristics=None):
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

    reported = [h for h in hotspots[:3] if h["pct"] >= 5]

    source_statements = [{
        "text": source_statement(h["name"], h["pct"], h["rank"] == 1),
        "level": "red" if h["primary"] else "amber",
    } for h in reported]

    recs = []
    for h in reported:
        for icon, title, body, pct, unit in REC_LIBRARY.get(h["name"], []):
            if not action_eligible(title, characteristics):
                continue
            recs.append({"icon": icon, "title": title, "body": body,
                         "reduction_pct": pct, "reduction_unit": unit,
                         "effect_label": effect_label(title)})

    return {
        "hotspots": hotspots,
        "source_statements": source_statements,
        "recommendations": recs[:3],
    }


ACTION_EFFECTS = {
    "Improve feed digestibility": {"Enteric CH\u2084": 0.14},
    "Cover manure storage":       {"Manure CH\u2084": 0.09},
    "Biogas recovery":            {"Manure CH\u2084": 0.18},
    "Right-size nitrogen":        {"Direct N\u2082O": 0.07,
                                   "Indirect N\u2082O": 0.05},
    "Reduce N losses":            {"Indirect N\u2082O": 0.05},
    "Barn energy efficiency":     {"Energy CO\u2082": 0.11},
}


ACTION_ELIGIBILITY = {
    "Barn energy efficiency": "has_animal_housing",
    "Cover manure storage":   "manure_liquid_open",
    "Biogas recovery":        "manure_liquid",
    "Right-size nitrogen":    "nitrogen_manageable",
    "Reduce N losses":        "nitrogen_manageable",
}


def farm_characteristics(sources_mg, profile, land_manure_n_kg=0.0):
    enteric = sources_mg.get("Enteric CH₄", 0)
    manure = sources_mg.get("Manure CH₄", 0)
    system = str(profile.get("manure_storage", "")).lower()
    return {
        "has_animal_housing": (enteric > 0 or manure > 0),
        "manure_liquid": system in ("liquid", "slurry"),
        "manure_liquid_open": (system in ("liquid", "slurry")
                               and str(profile.get("manure_surface", "open")).lower() == "open"),
        "nitrogen_manageable": (land_manure_n_kg > 0
                                or bool(profile.get("n_above_crop_requirement"))),
    }


def action_eligible(title, characteristics):
    required = ACTION_ELIGIBILITY.get(title)
    return required is None or bool(characteristics.get(required))


def apply_scenario(sources_mg, recommendations):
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


def load_farm(farm_id):
    co2e_p = _farm_file(farm_id, "CO2EEmissions")
    prod_p = _farm_file(farm_id, "EstimatesOfProduction")
    feed_p = _farm_file(farm_id, "FeedEstimates")

    if not co2e_p:
        raise FileNotFoundError(f"No CO2E emissions file for farm {farm_id}")

    co2e = parse_co2e(co2e_p, farm_id)
    prod = parse_production(prod_p, farm_id) if prod_p else {}
    feed = parse_feed(feed_p, farm_id) if feed_p else {}
    ftype = infer_farm_type(co2e_p, farm_id)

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
