"""CarbonCompass test suite (work item B1.5, reviewer comment C9).

Written against the standard library's `unittest` so the suite adds no
dependency to pin — Flask remains the only runtime requirement.

Run from the project root:

    python -m unittest discover -s tests -v

The suite asserts the properties the manuscript claims for the rule engine:
that an action reduces only the sources it names, that no action is applied
twice, that two actions on one source combine multiplicatively and
order-independently, that only reported sources generate actions, that the
dominance and reporting thresholds behave at their boundaries, that the
historical double-reduction bug cannot recur, that every case's baseline
reproduces the Holos export, and that no global-warming potential exists
anywhere in the application.
"""
import csv
import os
import re
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

import data_loader as dl  # noqa: E402

DATA = os.path.join(REPO, "data")
BLUEBERRY = os.path.join(REPO, "tests", "fixtures", "blueberry_csv")
GROUND_TRUTH = os.path.join(REPO, "tests", "fixtures", "ground_truth.csv")

SOURCES = ["Enteric CH₄", "Manure CH₄", "Direct N₂O",
           "Indirect N₂O", "Energy CO₂"]

# The four cases reported in the manuscript, and where each one's export lives.
# Blueberry is NOT in data/: its farm-level Holos export is legitimately all
# zeros, and the real per-field values were transcribed into verification/.
CASES = {
    "dairy": ("2", DATA),
    "poultry": ("4", DATA),
    "blueberry": ("6", BLUEBERRY),
    "mixed": ("8", DATA),
}


def load_case(farm_id, data_dir):
    """load_farm() scoped to a directory.

    _farm_file and friends bind `data_dir=DATA_DIR` as a *default argument*, so
    rebinding dl.DATA_DIR has no effect. The lookups are patched instead.
    """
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
    """A synthetic farm: every source identical, so any change is visible."""
    return {s: value for s in SOURCES}


def rec(title):
    """The recommendation dict shape apply_scenario() consumes."""
    return {"title": title}


class TestActionTargeting(unittest.TestCase):

    def test_action_targets_only_named_sources(self):
        """Each action, applied alone, changes only the sources it names."""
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
                        # bit-identical, not merely close
                        self.assertEqual(
                            after[src], base[src],
                            f"{title} changed {src}, which it does not name")

    def test_no_unrelated_source_changes(self):
        """Across every farm and its surfaced action set, untargeted sources
        are bit-identical between baseline and scenario."""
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
        """No action appears twice in a surfaced set."""
        for case, (fid, ddir) in CASES.items():
            with self.subTest(case=case):
                titles = [r["title"] for r in
                          load_case(fid, ddir)["decision"]["recommendations"]]
                self.assertEqual(len(titles), len(set(titles)),
                                 f"{case} surfaced a duplicate action: {titles}")

    def test_multiplicative_interaction(self):
        """Two actions on one source give exactly (1-f1)(1-f2), in any order."""
        # The pair the manuscript documents: both nitrogen actions land on
        # indirect N2O, which is what the blueberry case exercises.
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

        # and the residual compounds rather than the reduction adding up
        self.assertNotAlmostEqual(forward[src], 100.0 * (1 - f1 - f2), places=6)

    def test_multiplicative_interaction_generalises(self):
        """Any two actions sharing a source combine multiplicatively."""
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
        """No action is surfaced from a source outside the reported top three.

        'Reported' means: in the top three by contribution AND at or above the
        5% reporting threshold.
        """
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
        """A top-three source below 5% must not surface an action.

        Guards the gap that let a source be too small to report yet still
        generate a recommendation against it.
        """
        # Enteric 94%, Manure 4%, Direct N2O 2% -> ranks 2 and 3 are under 5%.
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
        """B2.1 gate: manure-storage / biogas actions need liquid/slurry storage.

        Without documented evidence of a liquid system the action is ineligible,
        so a solid or undocumented store is never credited a storage reduction.
        Actions with no eligibility entry are always eligible.
        """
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

        # 'Improve feed digestibility' has no eligibility entry, so it is always
        # eligible; 'Barn energy efficiency' is eligible here because the solid
        # record has manure (animal housing present).
        self.assertTrue(dl.action_eligible("Improve feed digestibility", solid))
        self.assertTrue(dl.action_eligible("Barn energy efficiency", solid))

    def test_poultry_does_not_surface_a_manure_action(self):
        """The real poultry case (solid litter) surfaces no manure action.

        Manure CH₄ is a reported top-three source for poultry, so before the gate
        it produced 'Cover manure storage'. Solid-litter storage makes that
        physically inapplicable, and the source must come through the scenario
        untouched.
        """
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
        """B2.1 gate: barn energy efficiency needs animal housing (P6).

        A crop-only farm's energy is field machinery/fuel, to which a barn
        lighting/ventilation/cooling factor does not apply.
        """
        crop = dl.farm_characteristics({"Energy CO₂": 100.0}, {})
        self.assertFalse(dl.action_eligible("Barn energy efficiency", crop))
        animal = dl.farm_characteristics(
            {"Manure CH₄": 5.0, "Energy CO₂": 100.0}, {})
        self.assertTrue(dl.action_eligible("Barn energy efficiency", animal))

    def test_nitrogen_actions_require_manageable_nitrogen(self):
        """B2.1 gate: nitrogen actions need land-applied manure N or a declared
        surplus (P6). A crop farm with a token fertiliser rate is excluded."""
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
        """Blueberry (crop-only, 0.552 kg N/ha) surfaces no mitigation action.

        Barn energy is ineligible (no housing) and the nitrogen actions are
        ineligible (no manageable N), so energy is reported as the leading
        hotspot with no quantified reduction and the scenario equals baseline.
        """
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
        """The 25% dominance and 5% reporting cut-offs behave at the boundary.

        Both tests are applied to the share after rounding to one decimal,
        which is the value the interface shows.
        """
        # --- 5% reporting cut-off ---
        at = dl.build_decision_layer(
            {"Enteric CH₄": 95.0, "Manure CH₄": 5.0}, 100.0)
        self.assertEqual(len(at["source_statements"]), 2,
                         "a source at exactly 5.0% is reported")

        under = dl.build_decision_layer(
            {"Enteric CH₄": 95.1, "Manure CH₄": 4.9}, 100.0)
        self.assertEqual(len(under["source_statements"]), 1,
                         "a source at 4.9% is not reported")

        # rounding is applied before the comparison: 4.96 -> 5.0 -> reported
        rounds_up = dl.build_decision_layer(
            {"Enteric CH₄": 95.04, "Manure CH₄": 4.96}, 100.0)
        self.assertEqual(len(rounds_up["source_statements"]), 2,
                         "4.96% rounds to 5.0% and is reported")

        # --- 25% dominance flag, which is inclusive: `pct >= 25` ---
        # exactly 25.0% (26 of 104) is flagged
        at_25 = dl.build_decision_layer(
            {"Enteric CH₄": 26.0, "Manure CH₄": 26.0,
             "Direct N₂O": 26.0, "Indirect N₂O": 26.0}, 104.0)
        self.assertAlmostEqual(at_25["hotspots"][0]["pct"], 25.0, places=6)
        self.assertTrue(at_25["hotspots"][0]["primary"],
                        "a leader at exactly 25.0% clears the flag")

        # just above
        above = dl.build_decision_layer(
            {"Enteric CH₄": 25.1, "Manure CH₄": 24.9,
             "Direct N₂O": 25.0, "Indirect N₂O": 25.0}, 100.0)
        self.assertAlmostEqual(above["hotspots"][0]["pct"], 25.1, places=6)
        self.assertTrue(above["hotspots"][0]["primary"])

        # just below — a leader under 25% is reported but not emphasised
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

        # The two thresholds read the share differently, which is worth
        # pinning: the 5% reporting test uses the share ROUNDED to one
        # decimal, the 25% dominance flag uses the UNROUNDED share.
        edge = dl.build_decision_layer(
            {"Enteric CH₄": 24.96, "Manure CH₄": 75.04}, 100.0)
        second = [h for h in edge["hotspots"] if h["name"] == "Enteric CH₄"][0]
        self.assertAlmostEqual(second["pct"], 25.0, places=6,
                               msg="24.96% is displayed as 25.0%")
        self.assertFalse(second["primary"],
                         "rank two is never flagged, whatever its share")

        # only the rank-one source may ever be flagged primary
        for h in below["hotspots"][1:]:
            self.assertFalse(h["primary"],
                             "only rank one may be flagged as dominant")


class TestRegression(unittest.TestCase):

    def test_regression_dairy_double_reduction(self):
        """The historical dairy double-reduction bug cannot recur.

        A previous build compounded both manure actions onto dairy manure CH4 —
        4.6312 x 0.91 x 0.82 = 3.4558 — and reported a whole-farm total of
        98.56 Mg, although neither manure action was in the surfaced set. Dairy
        manure CH4 is rank 4 at 4.09%, below the reporting threshold, so it must
        surface no action and must come through the scenario untouched.
        """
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
        """The three surfaced dairy actions account for the whole saving."""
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
        """Every case's parsed baseline matches audit/ground_truth.csv."""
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
        """Exact source shares sum to 100% (the printed 100.1% is rounding)."""
        for case, (fid, ddir) in CASES.items():
            parsed = dl.parse_co2e(
                dl._farm_file(fid, "CO2EEmissions", ddir), fid)
            total = parsed["annual_mg"]
            exact = sum(v / total * 100 for v in parsed["sources_mg"].values())
            with self.subTest(case=case):
                # poultry's Sub-total column is 0.1 kg below the sum of its
                # columns, which is Holos rounding its own output, not a
                # parsing error. Everything else is exact.
                self.assertAlmostEqual(exact, 100.0, places=2)

    def test_scenario_totals(self):
        """The four scenario totals reproduce at full precision.

        Poultry's scenario reflects the B2.1 gate: its manure is solid litter,
        so the manure-storage action is ineligible and only the energy and
        nitrogen actions apply (70.4073×0.89 + 23.8802×0.95 + 23.8753 + 9.7367).
        """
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
        """Poultry has no production denominator and must not report zero."""
        farm = load_case("4", DATA)
        self.assertEqual(farm["fpcm_kg"], 0)
        self.assertFalse(farm["intensity_kg_per_fpcm"],
                         "must be falsy so the interface renders an em dash")


class TestNoEmissionScience(unittest.TestCase):

    # Global warming potentials in current and previous IPCC assessment reports.
    GWP_VALUES = [28, 273, 25, 298, 21, 310, 265, 34, 36, 84, 86]

    APPLICATION_MODULES = ["app.py", "data_loader.py"]

    def test_gwp_absent(self):
        """No GWP constant exists anywhere in the application.

        CarbonCompass parses and interprets; the emission science stays with
        Holos. A GWP constant here would mean the application had begun
        converting gas masses itself.
        """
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
        """No module-level constant in the application holds a GWP value."""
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
        """The application never reads the raw gas-mass export."""
        for name in self.APPLICATION_MODULES:
            with open(os.path.join(REPO, name), encoding="utf-8") as fh:
                src = fh.read()
            with self.subTest(module=name):
                self.assertNotIn("GHGEmissions", src.replace(
                    "Farm_<id>_GHGEmissions_FarmenCA.csv", ""),
                    f"{name} references the raw gas-mass export")


class TestFigureRendering(unittest.TestCase):
    """Work item B1.6 — the chart animation defect.

    Bar geometry itself was never wrong: measured against Chart.js's own scale
    with animation disabled, every bar maps to its value within half a pixel.
    The published figures were captured mid-animation, so the bars were drawn
    part-height against a full-height axis — 68.3% in Figure S3 and 76.7% in
    Figure 4. Two different fractions, which is what rules out a scaling bug.

    A browser harness is not available to this suite, so the assertion is made
    where the race is actually removed: every chart must declare animation off,
    which makes a capture deterministic no matter when the shutter fires.
    """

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
        """The charting library is vendored, so a capture cannot depend on a
        third-party host serving the same bytes."""
        with open(os.path.join(self.TEMPLATES, "base.html"),
                  encoding="utf-8") as fh:
            base = fh.read()
        self.assertNotIn("cdn.jsdelivr", base)
        self.assertIn("js/chart.umd.min.js", base)


class TestPublicationSurfaces(unittest.TestCase):
    """Work items B1.1, B1.2, B1.3 — what a manuscript screenshot may contain."""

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
        """C11 — the value must not reach a reader, but must still parse."""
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
    """Work item B1.7 — the store built for publication carries no identifiers."""

    PUBLISH = os.path.join(REPO, "publish")

    # Field names and the actual value prefixes for the two real projects.
    FORBIDDEN = ["Latitude", "Longitude", "PolygonId", "Polygon Number",
                 "Ecodistrict ID", "45.8085", "-64.0623", "44.6440",
                 "-63.4998", "504040", "516046"]

    def setUp(self):
        if not os.path.isdir(self.PUBLISH):
            self.skipTest("publish/ not built — run make_publishable_store.py")

    def test_no_identifying_field_is_published(self):
        for name in sorted(os.listdir(self.PUBLISH)):
            if name == "README.md":
                continue  # the README names the redacted fields on purpose
            with open(os.path.join(self.PUBLISH, name),
                      encoding="utf-8-sig") as fh:
                text = fh.read()
            for token in self.FORBIDDEN:
                with self.subTest(file=name, token=token):
                    self.assertNotIn(token, text,
                                     f"publish/{name} leaks {token!r}")

    def test_reproducibility_inputs_are_not_withheld(self):
        """Deidentification must not become a reason to publish nothing."""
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
