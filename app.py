"""
app.py — CarbonCompass dashboard
Reads Holos CLI CSV exports from ./data and renders the dashboard pages.

Run:
    pip install -r requirements.txt
    python app.py
    # open http://127.0.0.1:5000
"""
from flask import Flask, render_template, request, abort, redirect, url_for
import data_loader as dl

app = Flask(__name__)

DEFAULT_FARM = None  # resolved on first request


def _current_farm_id(default_first=True):
    farms = dl.discover_farms()
    if not farms:
        abort(500, "No farm CSVs found in ./data")
    fid = request.args.get("farm")
    if fid in farms:
        return fid
    return farms[0] if default_first else None


@app.context_processor
def inject_globals():
    farms = dl.discover_farms()
    meta = dl.discover_farm_meta()
    sel = request.args.get("farm")
    current = sel if sel in farms else (farms[0] if farms else None)
    return {"all_farms": farms, "farm_meta": meta, "current_farm": current}


@app.route("/")
def home():
    farm = dl.load_farm(_current_farm_id())
    avg_monthly = round(farm["annual_kg"] / 12)
    return render_template("home.html", title="Home", active="home",
                           farm=farm, avg_monthly=avg_monthly)


@app.route("/farm-profile")
def farm_profile():
    farm = dl.load_farm(_current_farm_id())
    return render_template("farm_profile.html", title="My Farm Profile",
                           active="profile", farm=farm)


@app.route("/all-assessments")
def all_assessments():
    farms = [dl.load_farm(f) for f in dl.discover_farms()]
    return render_template("all_assessments.html", title="All Assessments",
                           active="all", farms=farms)


@app.route("/new-assessment")
def new_assessment():
    # map farm-type label -> an available farm id (if any) for the deep link
    avail = {}
    for fid in dl.discover_farms():
        t = dl.load_farm(fid)["farm_type"]
        avail.setdefault(t, fid)
    return render_template("new_assessment.html", title="New Assessment",
                           active="new", available=avail)


@app.route("/get-suggestions")
def get_suggestions():
    farm = dl.load_farm(_current_farm_id())
    return render_template("get_suggestions.html", title="Get Suggestions",
                           active="suggest", farm=farm)


@app.route("/what-if-scenario")
def what_if_scenario():
    farm = dl.load_farm(_current_farm_id())
    return render_template("what_if_scenario.html",
                           title="What-if Scenario Assessment",
                           active="scenario", farm=farm)


@app.route("/try-predictions")
def try_predictions():
    """Retained so links published before the rename keep working."""
    return redirect(url_for("what_if_scenario", **request.args), code=301)


@app.route("/compare")
def compare():
    """Side-by-side comparison of two farms' emission sources and totals."""
    farms = dl.discover_farms()
    if not farms:
        abort(500, "No farm CSVs found in ./data")
    a_id = request.args.get("a")
    b_id = request.args.get("b")
    if a_id not in farms:
        a_id = farms[0]
    if b_id not in farms:
        b_id = farms[1] if len(farms) > 1 else farms[0]
    farm_a = dl.load_farm(a_id)
    farm_b = dl.load_farm(b_id)
    return render_template("compare.html", title="Compare Assessment",
                           active="scenario", farm=farm_a,
                           farm_a=farm_a, farm_b=farm_b)


# ---- informational pages (sidebar) ----
@app.route("/about")
def about():
    return render_template("about.html", title="About Us", active="about", farm=None)


@app.route("/features")
def features():
    return render_template("features.html", title="Features",
                           active="features", farm=None)


@app.route("/getting-started")
def getting_started():
    return render_template("getting_started.html", title="Getting Started",
                           active="started", farm=None)


@app.route("/contact")
def contact():
    return render_template("contact.html", title="Contact Us",
                           active="contact", farm=None)


@app.route("/faqs")
def faqs():
    return render_template("faqs.html", title="FAQs", active="faqs", farm=None)


@app.route("/feedbacks")
def feedbacks():
    return render_template("feedbacks.html", title="Feedbacks",
                           active="feedbacks", farm=None)


@app.route("/page/<name>")
def page(name):
    # generic fallback for any not-yet-built section
    return render_template("page.html", title=name, active="", farm=None)


if __name__ == "__main__":
    import os
    debug = os.environ.get("FLASK_DEBUG", "1") == "1"
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=debug)
