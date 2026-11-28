import csv
import os
import re
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

import data_loader as dl

DATA = os.path.join(REPO, "data")
BLUEBERRY = os.path.join(REPO, "tests", "fixtures", "blueberry_csv")
GROUND_TRUTH = os.path.join(REPO, "tests", "fixtures", "ground_truth.csv")

SOURCES = ["Enteric CH₄", "Manure CH₄", "Direct N₂O",
           "Indirect N₂O", "Energy CO₂"]

CASES = {
    "dairy": ("2", DATA),
    "poultry": ("4", DATA),
    "blueberry": ("6", BLUEBERRY),
    "mixed": ("8", DATA),
}


def load_case(farm_id, data_dir):
    orig = (dl._farm_file, dl._profile_file, dl._costs_file)
    dl._farm_file = lambda f, t, data_dir=None, _o=orig[0]: _o(f, t, data_dir_)
    dl._profile_file = lambda f, data_dir=None, _o=orig[1]: _o(f, data_dir_)
    dl._costs_file = lambda f, data_dir=None, _o=orig[2]: _o(f, data_dir_)
    data_dir_ = data_dir
    try:
        return dl.load_farm(farm_id)
    finally:
        dl._farm_file, dl._profile_file, dl._costs_file = orig


def flat_record(value=100.0):
    return {s: value for s in SOURCES}


def rec(title):
    return {"title": title}


class TestActionTargeting(unittest.TestCase):
    def test_action_targets_only_named_sources(self):
        for title, effects in dl.ACTION_EFFECTS.items():
            with self.subTest(action=title):
                base = flat_record(100.0)
                after = dl.apply_scenario(base, [rec(title)])
                self.assertEqual(set(after), set(base),
                                 "apply_scenario must not add or drop sources")
                for src in SOURCES:
                    if src in effects:
                        self.assertAlmostEqual(
                            after[src], 100.0 * (1 - effects[src]), places=12,
                            msg=f"{title} should scale {src} by "
                                f"(1-{effects[src]})")
                    else:
                        self.assertEqual(
                            after[src], base[src],
                            f"{title} changed {src}, which it does not name")

    def test_no_unrelated_source_changes(self):
        for case, (fid, ddir) in CASES.items():
            farm = load_case(fid, ddir)
            titles = [r["title"] for r in farm["decision"]["recommendations"]]
            targeted = set()
            for t in titles:
                targeted |= set(dl.ACTION_EFFECTS.get(t, {}))
            baseline = dl.parse_co2e(
                dl._farm_file(fid, "CO2EEmissions", ddir), fid)["sources_mg"]
            scenario = dl.apply_scenario(
                baseline, farm["decision"]["recommendations"])
            for src in SOURCES:
                if src in targeted:
                    continue
                with self.subTest(case=case, source=src):
                    self.assertEqual(
                        scenario[src], baseline[src],
                        f"{case}: {src} moved but no surfaced action names it")

    def test_action_applied_at_most_once(self):
        for case, (fid, ddir) in CASES.items():
            with self.subTest(case=case):
                titles = [r["title"] for r in
                          load_case(fid, ddir)["decision"]["recommendations"]]
                self.assertEqual(len(titles), len(set(titles)),
                                 f"{case} surfaced a duplicate action: {titles}")

    def test_multiplicative_interaction(self):
        a, b = "Right-size nitrogen", "Reduce N losses"
        src = "Indirect N₂O"
        f1 = dl.ACTION_EFFECTS[a][src]
        f2 = dl.ACTION_EFFECTS[b][src]
        expected = 100.0 * (1 - f1) * (1 - f2)

        forward = dl.apply_scenario(flat_record(), [rec(a), rec(b)])
        reverse = dl.apply_scenario(flat_record(), [rec(b), rec(a)])

        self.assertAlmostEqual(forward[src], expected, places=12)
        self.assertEqual(forward[src], reverse[src],
                         "the combined factor must not depend on action order")

        self.assertNotAlmostEqual(forward[src], 100.0 * (1 - f1 - f2), places=6)

    def test_multiplicative_interaction_generalises(self):
        titles = list(dl.ACTION_EFFECTS)
        for i, t1 in enumerate(titles):
            for t2 in titles[i + 1:]:
                shared = set(dl.ACTION_EFFECTS[t1]) & set(dl.ACTION_EFFECTS[t2])
                for src in shared:
                    with self.subTest(a=t1, b=t2, source=src):
                        got = dl.apply_scenario(
                            flat_record(), [rec(t1), rec(t2)])[src]
                        want = (100.0
                                * (1 - dl.ACTION_EFFECTS[t1][src])
                                * (1 - dl.ACTION_EFFECTS[t2][src]))
                        self.assertAlmostEqual(got, want, places=12)


class TestSurfacing(unittest.TestCase):
    def test_only_reported_sources_generate_actions(self):
        for case, (fid, ddir) in CASES.items():
            farm = load_case(fid, ddir)
            layer = farm["decision"]
            reported = {h["name"] for h in layer["hotspots"][:3]
                        if h["pct"] >= 5}
            for r in layer["recommendations"]:
                owners = {s for s, lib in dl.REC_LIBRARY.items()
                          if any(e[1] == r["title"] for e in lib)}
                with self.subTest(case=case, action=r["title"]):
                    self.assertTrue(
                        owners & reported,
                        f"{case}: '{r['title']}' surfaced from {owners}, "
                        f"none of which is a reported source {reported}")

    def test_action_from_unreported_top_three_source_is_suppressed(self):
        sources = {"Enteric CH₄": 94.0, "Manure CH₄": 4.0,
                   "Direct N₂O": 2.0, "Indirect N₂O": 0.0,
                   "Energy CO₂": 0.0}
        layer = dl.build_decision_layer(sources, 100.0)

        self.assertEqual(len(layer["source_statements"]), 1,
                         "only the 94% source clears the 5% threshold")
        titles = [r["title"] for r in layer["recommendations"]]
        self.assertEqual(titles, ["Improve feed digestibility"])
        for banned in ("Cover manure storage", "Biogas recovery",
                       "Right-size nitrogen"):
            self.assertNotIn(banned, titles,
                             f"{banned} came from a source below 5%")

    def test_manure_action_requires_liquid_storage(self):
        solid = dl.farm_characteristics({"Manure CH₄": 50.0}, {})
        for gated in ("Cover manure storage", "Biogas recovery"):
            self.assertFalse(dl.action_eligible(gated, solid),
                             f"{gated} must be ineligible without liquid storage")

        liquid = dl.farm_characteristics(
            {"Manure CH₄": 50.0}, {"manure_storage": "liquid"})
        self.assertTrue(dl.action_eligible("Cover manure storage", liquid))
        slurry = dl.farm_characteristics(
            {"Manure CH₄": 50.0}, {"manure_storage": "slurry"})
        self.assertTrue(dl.action_eligible("Biogas recovery", slurry))

        crusted = dl.farm_characteristics(
            {"Manure CH₄": 50.0}, {"manure_storage": "liquid", "manure_surface": "crust"})
        self.assertFalse(dl.action_eligible("Cover manure storage", crusted))
        self.assertTrue(dl.action_eligible("Biogas recovery", crusted))

        self.assertTrue(dl.action_eligible("Improve feed digestibility", solid))
        self.assertTrue(dl.action_eligible("Barn energy efficiency", solid))

    def test_poultry_does_not_surface_a_manure_action(self):
        farm = load_case("4", DATA)
        titles = [r["title"] for r in farm["decision"]["recommendations"]]
        self.assertIn("Barn energy efficiency", titles)
        self.assertIn("Reduce N losses", titles)
        for banned in ("Cover manure storage", "Biogas recovery"):
            self.assertNotIn(banned, titles,
                             f"poultry must not surface {banned}")
        base = dl.parse_co2e(
            dl._farm_file("4", "CO2EEmissions", DATA), "4")["sources_mg"]
        scen = dl.apply_scenario(base, farm["decision"]["recommendations"])
        self.assertEqual(scen["Manure CH₄"], base["Manure CH₄"],
                         "gated manure source must be unchanged in the scenario")

    def test_barn_energy_requires_animal_housing(self):
        crop = dl.farm_characteristics({"Energy CO₂": 100.0}, {})
        self.assertFalse(dl.action_eligible("Barn energy efficiency", crop))
        animal = dl.farm_characteristics(
            {"Manure CH₄": 5.0, "Energy CO₂": 100.0}, {})
        self.assertTrue(dl.action_eligible("Barn energy efficiency", animal))

    def test_nitrogen_actions_require_manageable_nitrogen(self):
        none = dl.farm_characteristics(
            {"Direct N₂O": 10.0}, {}, land_manure_n_kg=0.0)
        for a in ("Right-size nitrogen", "Reduce N losses"):
            self.assertFalse(dl.action_eligible(a, none))
        manure = dl.farm_characteristics(
            {"Direct N₂O": 10.0}, {}, land_manure_n_kg=5000.0)
        for a in ("Right-size nitrogen", "Reduce N losses"):
            self.assertTrue(dl.action_eligible(a, manure))
        declared = dl.farm_characteristics(
            {"Direct N₂O": 10.0}, {"n_above_crop_requirement": True})
        self.assertTrue(dl.action_eligible("Right-size nitrogen", declared))

    def test_blueberry_surfaces_no_action(self):
        farm = load_case("6", BLUEBERRY)
        self.assertEqual(farm["decision"]["recommendations"], [],
                         "blueberry must surface no action")
        texts = " ".join(s["text"] for s in farm["decision"]["source_statements"])
        self.assertIn("Energy", texts, "energy is still reported as a hotspot")
        self.assertEqual(farm["scenario_reduction_pct"], 0,
                         "no action, so no quantified reduction")
        self.assertEqual(farm["scenario_sources_mg"], farm["sources_mg"],
                         "scenario sources must equal baseline sources")

    def test_thresholds(self):
        at = dl.build_decision_layer(
            {"Enteric CH₄": 95.0, "Manure CH₄": 5.0}, 100.0)
        self.assertEqual(len(at["source_statements"]), 2,
                         "a source at exactly 5.0% is reported")

        under = dl.build_decision_layer(
            {"Enteric CH₄": 95.1, "Manure CH₄": 4.9}, 100.0)
        self.assertEqual(len(under["source_statements"]), 1,
                         "a source at 4.9% is not reported")

        rounds_up = dl.build_decision_layer(
            {"Enteric CH₄": 95.04, "Manure CH₄": 4.96}, 100.0)
        self.assertEqual(len(rounds_up["source_statements"]), 2,
                         "4.96% rounds to 5.0% and is reported")

        at_25 = dl.build_decision_layer(
            {"Enteric CH₄": 26.0, "Manure CH₄": 26.0,
             "Direct N₂O": 26.0, "Indirect N₂O": 26.0}, 104.0)
        self.assertAlmostEqual(at_25["hotspots"][0]["pct"], 25.0, places=6)
        self.assertTrue(at_25["hotspots"][0]["primary"],
                        "a leader at exactly 25.0% clears the flag")

        above = dl.build_decision_layer(
            {"Enteric CH₄": 25.1, "Manure CH₄": 24.9,
             "Direct N₂O": 25.0, "Indirect N₂O": 25.0}, 100.0)
        self.assertAlmostEqual(above["hotspots"][0]["pct"], 25.1, places=6)
        self.assertTrue(above["hotspots"][0]["primary"])

        below = dl.build_decision_layer(
            {"Enteric CH₄": 24.0, "Manure CH₄": 23.0, "Direct N₂O": 23.0,
             "Indirect N₂O": 23.0, "Energy CO₂": 23.0}, 116.0)
        leader = below["hotspots"][0]
        self.assertEqual(leader["name"], "Enteric CH₄")
        self.assertAlmostEqual(leader["pct"], 20.7, places=6)
        self.assertFalse(leader["primary"],
                         "a leader at 20.7% is below the dominance flag")
        self.assertTrue(below["source_statements"],
                        "it is still reported, just not emphasised")
        self.assertEqual(below["source_statements"][0]["level"], "amber",
                         "an unflagged leader is amber, not red")

        edge = dl.build_decision_layer(
            {"Enteric CH₄": 24.96, "Manure CH₄": 75.04}, 100.0)
        second = [h for h in edge["hotspots"] if h["name"] == "Enteric CH₄"][0]
        self.assertAlmostEqual(second["pct"], 25.0, places=6,
                               msg="24.96% is displayed as 25.0%")
        self.assertFalse(second["primary"],
                         "rank two is never flagged, whatever its share")

        for h in below["hotspots"][1:]:
            self.assertFalse(h["primary"],
                             "only rank one may be flagged as dominant")


class TestRegression(unittest.TestCase):
    def test_regression_dairy_double_reduction(self):
        farm = load_case("2", DATA)
        baseline = dl.parse_co2e(
            dl._farm_file("2", "CO2EEmissions", DATA), "2")["sources_mg"]
        scenario = dl.apply_scenario(
            baseline, farm["decision"]["recommendations"])

        manure = "Manure CH₄"
        self.assertAlmostEqual(baseline[manure], 4.6312, places=10)
        self.assertEqual(scenario[manure], baseline[manure],
                         "dairy manure CH4 must be untouched by the scenario")
        self.assertNotAlmostEqual(scenario[manure], 3.4558, places=3)
        self.assertNotAlmostEqual(scenario[manure], 3.46, places=2)

        total = sum(scenario.values())
        self.assertAlmostEqual(total, 99.7390860, places=6)
        self.assertNotAlmostEqual(total, 98.56, places=1)

        titles = [r["title"] for r in farm["decision"]["recommendations"]]
        for banned in ("Cover manure storage", "Biogas recovery"):
            self.assertNotIn(banned, titles,
                             "no manure action may be surfaced for dairy")

    def test_dairy_saving_attribution(self):
        baseline = dl.parse_co2e(
            dl._farm_file("2", "CO2EEmissions", DATA), "2")["sources_mg"]
        farm = load_case("2", DATA)
        scenario = dl.apply_scenario(
            baseline, farm["decision"]["recommendations"])
        saving = sum(baseline.values()) - sum(scenario.values())
        self.assertAlmostEqual(saving, 13.6135140, places=6)

        per_action = {
            "Improve feed digestibility": 80.6566 * 0.14,
            "Right-size nitrogen": 12.2359 * 0.07 + 4.6017 * 0.05,
            "Barn energy efficiency": 11.2272 * 0.11,
        }
        self.assertAlmostEqual(sum(per_action.values()), saving, places=6,
                               msg="attribution must exhaust the saving")


class TestBaselines(unittest.TestCase):
    def test_baseline_reproduction(self):
        self.assertTrue(os.path.exists(GROUND_TRUTH),
                        "audit/ground_truth.csv is the reference for this test")
        expected = {}
        with open(GROUND_TRUTH, encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                expected.setdefault(row["case"], {})[row["source"]] = (
                    float(row["co2e_kg"]))

        for case, (fid, ddir) in CASES.items():
            parsed = dl.parse_co2e(
                dl._farm_file(fid, "CO2EEmissions", ddir), fid)
            for src in SOURCES:
                with self.subTest(case=case, source=src):
                    self.assertAlmostEqual(
                        parsed["sources_mg"][src] * 1000.0,
                        expected[case][src], places=6,
                        msg=f"{case}/{src} does not match ground truth")
            with self.subTest(case=case, source="TOTAL"):
                self.assertAlmostEqual(
                    parsed["annual_mg"] * 1000.0,
                    expected[case]["TOTAL (Sub-total column)"], places=6)

    def test_shares_sum_to_one_hundred(self):
        for case, (fid, ddir) in CASES.items():
            parsed = dl.parse_co2e(
                dl._farm_file(fid, "CO2EEmissions", ddir), fid)
            total = parsed["annual_mg"]
            exact = sum(v / total * 100 for v in parsed["sources_mg"].values())
            with self.subTest(case=case):
                self.assertAlmostEqual(exact, 100.0, places=2)

    def test_scenario_totals(self):
        want = {"dairy": 99.7390860, "poultry": 118.960687,
                "blueberry": 0.1522252, "mixed": 83.97}
        for case, (fid, ddir) in CASES.items():
            farm = load_case(fid, ddir)
            baseline = dl.parse_co2e(
                dl._farm_file(fid, "CO2EEmissions", ddir), fid)["sources_mg"]
            got = sum(dl.apply_scenario(
                baseline, farm["decision"]["recommendations"]).values())
            with self.subTest(case=case):
                self.assertAlmostEqual(got, want[case], places=5)

    def test_poultry_reports_no_product_intensity(self):
        farm = load_case("4", DATA)
        self.assertEqual(farm["fpcm_kg"], 0)
        self.assertFalse(farm["intensity_kg_per_fpcm"],
                         "must be falsy so the interface renders an em dash")


class TestNoEmissionScience(unittest.TestCase):
    GWP_VALUES = [28, 273, 25, 298, 21, 310, 265, 34, 36, 84, 86]

    APPLICATION_MODULES = ["app.py", "data_loader.py"]

    def test_gwp_absent(self):
        pattern = re.compile(
            r"(?i)\b(gwp|global[_ ]warming[_ ]potential|co2_?eq_?factor)\b")
        for name in self.APPLICATION_MODULES:
            path = os.path.join(REPO, name)
            with open(path, encoding="utf-8") as fh:
                src = fh.read()
            with self.subTest(module=name):
                self.assertIsNone(
                    pattern.search(src),
                    f"{name} names a global warming potential")

    def test_no_gwp_valued_constant(self):
        for name in self.APPLICATION_MODULES:
            path = os.path.join(REPO, name)
            with open(path, encoding="utf-8") as fh:
                lines = list(fh)
            for lineno, line in enumerate(lines, start=1):
                code = line.split("#", 1)[0]
                m = re.match(r"\s*([A-Z_][A-Z0-9_]*)\s*=\s*(\d+(?:\.\d+)?)\s*$",
                             code)
                if not m:
                    continue
                with self.subTest(module=name, line=lineno):
                    self.assertNotIn(
                        float(m.group(2)),
                        [float(v) for v in self.GWP_VALUES],
                        f"{name}:{lineno} binds {m.group(1)} to a GWP value")

    def test_no_gas_mass_conversion(self):
        for name in self.APPLICATION_MODULES:
            with open(os.path.join(REPO, name), encoding="utf-8") as fh:
                src = fh.read()
            with self.subTest(module=name):
                self.assertNotIn("GHGEmissions", src.replace(
                    "Farm_<id>_GHGEmissions_FarmenCA.csv", ""),
                    f"{name} references the raw gas-mass export")


class TestFigureRendering(unittest.TestCase):
    TEMPLATES = os.path.join(REPO, "templates")

    def test_every_chart_disables_animation(self):
        for name in sorted(os.listdir(self.TEMPLATES)):
            if not name.endswith(".html"):
                continue
            with open(os.path.join(self.TEMPLATES, name),
                      encoding="utf-8") as fh:
                src = fh.read()
            charts = src.count("new Chart(")
            if not charts:
                continue
            disabled = len(re.findall(r"animation\s*:\s*false", src))
            with self.subTest(template=name):
                self.assertEqual(
                    disabled, charts,
                    f"{name}: {charts} chart(s) but {disabled} with "
                    f"animation disabled — a screenshot could catch a "
                    f"partially grown bar")

    def test_no_chart_loads_from_a_cdn(self):
        with open(os.path.join(self.TEMPLATES, "base.html"),
                  encoding="utf-8") as fh:
            base = fh.read()
        self.assertNotIn("cdn.jsdelivr", base)
        self.assertIn("js/chart.umd.min.js", base)


class TestPublicationSurfaces(unittest.TestCase):
    BANNED = ["Try Predictions", "Predictive", "Forecast", "MooAnalytica",
              "Copyright", "Benchmark", "benchmarking", "alarming areas",
              "machine-learning model", "AI layer"]

    def setUp(self):
        from app import app
        app.config["TESTING"] = True
        self.client = app.test_client()

    def test_no_superseded_vocabulary_renders(self):
        paths = ["/", "/farm-profile", "/all-assessments", "/new-assessment",
                 "/get-suggestions", "/what-if-scenario", "/compare",
                 "/about", "/features", "/getting-started", "/contact",
                 "/faqs", "/feedbacks"]
        for path in paths:
            body = self.client.get(
                path, query_string={"farm": "2"}).get_data(as_text=True)
            for term in self.BANNED:
                with self.subTest(path=path, term=term):
                    self.assertNotIn(term, body)

    def test_land_applied_manure_nitrogen_is_not_displayed(self):
        farm = load_case("2", DATA)
        self.assertAlmostEqual(
            farm["production"]["land_manure_n_kg"], 285352.6945, places=4,
            msg="the parsing path must be retained")

        for path in ("/farm-profile", "/", "/compare", "/all-assessments"):
            body = self.client.get(
                path, query_string={"farm": "2", "a": "2", "b": "4"}
            ).get_data(as_text=True)
            for rendering in ("285,353", "285352", "285,352",
                              "Land-Applied Manure", "Land-applied manure"):
                with self.subTest(path=path, text=rendering):
                    self.assertNotIn(rendering, body)

    def test_legacy_route_still_resolves(self):
        r = self.client.get("/try-predictions?farm=2")
        self.assertEqual(r.status_code, 301)
        self.assertIn("/what-if-scenario", r.headers["Location"])


class TestDeidentifiedStore(unittest.TestCase):
    PUBLISH = os.path.join(REPO, "publish")

    FORBIDDEN = ["Latitude", "Longitude", "PolygonId", "Polygon Number",
                 "Ecodistrict ID", "45.8085", "-64.0623", "44.6440",
                 "-63.4998", "504040", "516046"]

    def setUp(self):
        if not os.path.isdir(self.PUBLISH):
            self.skipTest("publish/ not built — run make_publishable_store.py")

    def test_no_identifying_field_is_published(self):
        for name in sorted(os.listdir(self.PUBLISH)):
            if name == "README.md":
                continue
            with open(os.path.join(self.PUBLISH, name),
                      encoding="utf-8-sig") as fh:
                text = fh.read()
            for token in self.FORBIDDEN:
                with self.subTest(file=name, token=token):
                    self.assertNotIn(token, text,
                                     f"publish/{name} leaks {token!r}")

    def test_reproducibility_inputs_are_not_withheld(self):
        for required in ("source_totals.csv", "scenario_results.csv",
                         "rule_library.csv", "holos_run_parameters.csv",
                         "dairy_herd_structure.csv",
                         "blueberry_field_inputs.csv", "README.md"):
            with self.subTest(file=required):
                self.assertTrue(
                    os.path.exists(os.path.join(self.PUBLISH, required)),
                    f"publish/{required} is missing")

    def test_published_totals_match_ground_truth(self):
        path = os.path.join(self.PUBLISH, "source_totals.csv")
        with open(path, encoding="utf-8-sig") as fh:
            published = {(r["case"], r["source"]): float(r["co2e"])
                         for r in csv.DictReader(fh)}
        for case, (fid, ddir) in CASES.items():
            key = "mixed_synthetic" if case == "mixed" else case
            parsed = dl.parse_co2e(
                dl._farm_file(fid, "CO2EEmissions", ddir), fid)
            for src in SOURCES:
                with self.subTest(case=key, source=src):
                    self.assertAlmostEqual(
                        published[(key, src)],
                        parsed["sources_mg"][src] * 1000.0, places=4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
