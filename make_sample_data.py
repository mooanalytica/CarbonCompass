"""
make_sample_data.py
===================
Generates Synthetic mock record farm CSVs in the Holos CLI export layout, so the
dashboard can demonstrate every farm category before you have real Holos runs for
all of them.

These are clearly representative (not real Holos output). The magnitudes and source
mixes follow the Atlantic Canada archetype signatures:
    Dairy     - enteric CH4 dominant
    Poultry   - no enteric; manure + barn energy
    Blueberry - no animal emissions; soil N2O + field energy
    Mixed     - a blend of two enterprises in one file

Run:
    python make_sample_data.py
It writes Farm_3..Farm_9 CO2E + Production files into ./data and leaves the real
Farm_2 (dairy) files untouched.

To add real data instead: just drop real Holos exports into ./data using the same
naming (Farm_<id>_CO2EEmissions_FarmenCA.csv, etc.) and delete the sample ones.
"""
import glob
import json
import os

DATA = os.path.join(os.path.dirname(__file__), "data")

HDR_CO2E = ("Farm Name,Component Category,Component Name ,Group Name,Month,Year,"
            "Enteric CH4 (Mg C02e),Manure CH4 (Mg C02e),Direct N2O (Mg C02e),"
            "Indirect N2O (Mg C02e),Energy CO2 (Mg C02e),CO2 (Mg C02e),"
            "Sub-total (Mg C02e),")
HDR_PROD = ("Farm Name,Component Category,Component Name ,Component Group Name,Month,"
            "Harvest (kg),Area (kg),Land Applied Manure (kg N),Beef (kg),Lamb (kg),"
            "Milk (kg),FPCM (kg),")

MONTHS = ["January", "February", "March", "April", "May", "June",
          "July", "August", "September", "October", "November", "December"]
# mild seasonal weighting (spring/summer slightly higher)
WEIGHTS = [0.07, 0.06, 0.08, 0.09, 0.10, 0.10, 0.10, 0.10, 0.09, 0.08, 0.07, 0.06]

# ---- farm definitions: id -> profile ------------------------------------
# sources are ANNUAL Mg CO2e: enteric, manure, dir_n2o, ind_n2o, energy
FARMS = {
    # Sample archetype catalog (ids 3-9). Any id that has acquired a REAL Holos
    # export is skipped automatically at write time by _has_real_export(), so this
    # dict can stay complete without ever overwriting real data the user drops in.
    "3": dict(category="Dairy cattle", group="Dairycattle", type="Dairy",
              src=(110.0, 6.5, 16.0, 6.0, 15.0),
              prod=dict(milk=250000, fpcm=115000, land_n=360000, harvest=0, beef=0),
              profile=dict(system="Dairy cattle", breed="Holstein", herd_size=95,
                           location="Annapolis Valley, NS", established=2004),
              costs=[("Milk sales", 41000, "income"),
                     ("Livestock sales", 3500, "income"),
                     ("Feed", 14500, "expenditure"),
                     ("Labour", 7000, "expenditure"),
                     ("Energy", 2600, "expenditure"),
                     ("Vet & breeding", 1800, "expenditure"),
                     ("Fertiliser", 1500, "expenditure"),
                     ("Maintenance", 1600, "expenditure")]),
    "4": dict(category="Poultry - Layers", group="Layers", type="Poultry",
              src=(0.0, 5.0, 3.0, 1.0, 14.0),
              prod=dict(milk=0, fpcm=0, land_n=42000, harvest=0, beef=0),
              profile=dict(system="Poultry – Layers", breed="Lohmann Brown",
                           flock_size=18000, location="Kings County, NS", established=2011),
              costs=[("Egg sales", 32000, "income"),
                     ("Spent hen sales", 1200, "income"),
                     ("Feed", 13000, "expenditure"),
                     ("Pullet replacement", 3500, "expenditure"),
                     ("Labour", 4200, "expenditure"),
                     ("Energy", 2300, "expenditure"),
                     ("Maintenance", 1100, "expenditure")]),
    "5": dict(category="Poultry - Broilers", group="Broilers", type="Poultry",
              src=(0.0, 3.0, 2.0, 0.8, 18.0),
              prod=dict(milk=0, fpcm=0, land_n=31000, harvest=0, beef=0),
              profile=dict(system="Poultry – Broilers", breed="Ross 308",
                           flock_size=42000, location="Colchester County, NS", established=2015),
              costs=[("Broiler sales", 38000, "income"),
                     ("Feed", 17000, "expenditure"),
                     ("Chick placement", 4800, "expenditure"),
                     ("Labour", 3800, "expenditure"),
                     ("Energy", 2600, "expenditure"),
                     ("Maintenance", 1200, "expenditure")]),
    "6": dict(category="Blueberry", group="WildBlueberry", type="Blueberry",
              src=(0.0, 0.0, 7.0, 2.5, 16.0),
              prod=dict(milk=0, fpcm=0, land_n=0, harvest=480000, beef=0),
              profile=dict(system="Wild blueberry", breed="Wild lowbush", hectares=120,
                           location="Cumberland County, NS", established=1998),
              costs=[("Berry sales", 21000, "income"),
                     ("Fertiliser", 2600, "expenditure"),
                     ("Energy / fuel", 2400, "expenditure"),
                     ("Labour", 3200, "expenditure"),
                     ("Pollination (hives)", 1800, "expenditure"),
                     ("Equipment", 1500, "expenditure")]),
    "7": dict(category="Blueberry", group="WildBlueberry", type="Blueberry",
              src=(0.0, 0.0, 4.5, 1.6, 11.0),
              prod=dict(milk=0, fpcm=0, land_n=0, harvest=305000, beef=0),
              profile=dict(system="Wild blueberry", breed="Wild lowbush", hectares=70,
                           location="Colchester County, NS", established=2007),
              costs=[("Berry sales", 13500, "income"),
                     ("Fertiliser", 1700, "expenditure"),
                     ("Energy / fuel", 1600, "expenditure"),
                     ("Labour", 2100, "expenditure"),
                     ("Pollination (hives)", 1100, "expenditure"),
                     ("Equipment", 900, "expenditure")]),
    "8": dict(category="Dairy cattle + Blueberry", group="Mixed", type="Mixed",
              src=(60.0, 4.0, 12.0, 5.0, 14.0),
              prod=dict(milk=140000, fpcm=64000, land_n=210000, harvest=190000, beef=0),
              profile=dict(system="Mixed — dairy + blueberry", breed="Holstein / lowbush",
                           herd_size=55, hectares=40,
                           location="Hants County, NS", established=2001),
              costs=[("Milk sales", 24000, "income"),
                     ("Berry sales", 7000, "income"),
                     ("Feed", 8200, "expenditure"),
                     ("Labour", 5200, "expenditure"),
                     ("Energy", 2400, "expenditure"),
                     ("Fertiliser", 1900, "expenditure"),
                     ("Vet", 1100, "expenditure"),
                     ("Equipment", 1400, "expenditure")]),
    "9": dict(category="Dairy cattle + Poultry", group="Mixed", type="Mixed",
              src=(50.0, 7.0, 10.0, 4.0, 16.0),
              prod=dict(milk=120000, fpcm=55000, land_n=240000, harvest=0, beef=0),
              profile=dict(system="Mixed — dairy + poultry", breed="Holstein / Ross",
                           herd_size=48, flock_size=6000,
                           location="Pictou County, NS", established=2009),
              costs=[("Milk sales", 21000, "income"),
                     ("Egg sales", 6500, "income"),
                     ("Feed", 9500, "expenditure"),
                     ("Labour", 5400, "expenditure"),
                     ("Energy", 2600, "expenditure"),
                     ("Vet", 1000, "expenditure"),
                     ("Maintenance", 1300, "expenditure")]),
}


def _row(cells):
    return ",".join(str(c) for c in cells)


def build_co2e(fid, f):
    lines = [HDR_CO2E, f"Farm #{fid}_Farm",
             _row(["", f.get("category", "Farm"), ""]),
             _row(["", "", f["group"], ""]),
             _row(["", "", "", f["group"], ""])]
    ent, man, dn, ind, en = f["src"]
    tot = [0.0] * 6
    for m, w in zip(MONTHS, WEIGHTS):
        vals = [round(ent * w, 4), round(man * w, 4), round(dn * w, 4),
                round(ind * w, 4), round(en * w, 4)]
        sub = round(sum(vals), 4)
        for i, v in enumerate(vals):
            tot[i] += v
        tot[5] += sub
        lines.append(_row(["", "", "", "", m, 2025] + vals + ["---", sub, ""]))
    annual = [round(t, 4) for t in tot]
    lines.append("")
    lines.append(_row(["", "", "", "", "", f"{f['group']} Totals"] +
                      annual[:5] + ["---", annual[5], ""]))
    lines.append("")
    lines.append(_row(["", "", "", "", "", "Farm Total"] +
                      annual[:5] + ["---", annual[5], ""]))
    return "\r\n".join(lines) + "\r\n"


def build_prod(fid, f):
    p = f["prod"]
    lines = [HDR_PROD, f"Farm #{fid}_Farm",
             _row(["", f.get("category", "Farm"), ""]),
             _row(["", "", f["group"], ""]),
             _row(["", "", "", f["group"], ""]),
             _row(["", "", "", "", "All Months", p["harvest"] or "N/A", "N/A",
                   p["land_n"] or "N/A", p["beef"] or "N/A", "N/A",
                   p["milk"], p["fpcm"], ""]),
             "",
             # NB: two N/A cells after "Farm Total" (Component-Group + Month
             # columns) so Harvest/Manure/Milk/FPCM line up with the header,
             # exactly like the real Holos Farm Total row.
             _row(["", "", "Farm Total", "N/A", "N/A", p["harvest"] or "N/A", "N/A",
                   p["land_n"] or "N/A", p["beef"] or 0, 0, p["milk"], p["fpcm"], ""])]
    return "\r\n".join(lines) + "\r\n"


def build_profile(fid, f):
    """Representative profile.json (herd size, breed, system) for the sample farm."""
    p = dict(f.get("profile", {}))
    p["notes"] = ""
    return json.dumps(p, indent=2) + "\n"


def build_costs(fid, f):
    """Representative monthly Costs.csv (item, monthly_value, income/expenditure)."""
    lines = ["item,monthly_value,category"]
    for item, value, cat in f.get("costs", []):
        lines.append(_row([item, value, cat]))
    return "\r\n".join(lines) + "\r\n"


def write(path, text):
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        fh.write(text)


def _has_real_export(fid):
    """True if a CO2E export exists for this id that this script did NOT write
    (i.e. a real Holos drop under a different suffix, e.g. ..._Farm-en-CA.csv).

    Lets the generator coexist with real data: as soon as a real export lands for
    an id, this script skips it so it can never overwrite real data — no need to
    hand-edit the FARMS dict every time a category goes live.
    """
    target = os.path.abspath(
        os.path.join(DATA, f"Farm_{fid}_CO2EEmissions_FarmenCA.csv"))
    for p in glob.glob(os.path.join(DATA, f"Farm_{fid}_CO2EEmissions_*.csv")):
        if os.path.abspath(p) != target:
            return True
    return False


def main():
    for fid, f in FARMS.items():
        if _has_real_export(fid):
            print(f"skip Farm_{fid}: real Holos export present (not overwriting)")
            continue
        write(os.path.join(DATA, f"Farm_{fid}_CO2EEmissions_FarmenCA.csv"),
              build_co2e(fid, f))
        write(os.path.join(DATA, f"Farm_{fid}_EstimatesOfProduction_FarmenCA.csv"),
              build_prod(fid, f))
        if f.get("profile"):
            write(os.path.join(DATA, f"Farm_{fid}_profile.json"),
                  build_profile(fid, f))
        if f.get("costs"):
            write(os.path.join(DATA, f"Farm_{fid}_Costs.csv"),
                  build_costs(fid, f))
        print(f"wrote Farm_{fid} ({f['type']})")
    print("Done. Real Farm_2 (dairy) left untouched.")


if __name__ == "__main__":
    main()
