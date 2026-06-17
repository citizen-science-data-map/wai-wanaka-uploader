"""
app.py
======
The WAI Wanaka Data Uploader — main Flask application.

What is Flask?
--------------
Flask is a Python library for building web applications. It creates a small
web server that runs on your own computer at http://127.0.0.1:5000. When you
open that address in a browser, Flask responds with HTML pages — just like a
website, except it only runs locally on your machine, not on the public internet.

How the routes work:
--------------------
A "route" is a URL path that Flask listens for. When you visit a URL, Flask
calls the corresponding Python function and returns whatever that function
produces (usually an HTML page).

    /           →  upload page (main workflow)
    /upload     →  handles the form submission (POST request from the upload page)
    /settings   →  view and save GitHub connection settings
    /map        →  opens the live public map in a new tab

Configuration:
--------------
Settings (GitHub token, repo name, etc.) are stored in config.json, which sits
in the same folder as this file. It is listed in .gitignore so it is NEVER
accidentally committed to the repository — this protects your token.
"""

import os
import json
import tempfile

from flask import Flask, render_template, request, redirect, url_for, flash, session

from converter import DATASETS, convert_dataset
from github_sync import sync_file


# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------

# `__name__` is a Python built-in that gives Flask the name of this file.
# Flask uses it to find the templates/ and static/ folders relative to app.py.
app = Flask(__name__)

# A secret key is required by Flask to sign session cookies securely.
# In production you would use a long random string; for a local tool this is fine.
app.secret_key = "wai-wanaka-uploader-local-key"

# Paths — os.path.dirname gives us the folder that app.py lives in,
# which makes these paths work correctly regardless of where you run the script from.
APP_DIR     = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
UPLOAD_DIR  = os.path.join(APP_DIR, "uploads")

os.makedirs(UPLOAD_DIR, exist_ok=True)  # create uploads/ if it doesn't exist yet


# ---------------------------------------------------------------------------
# Configuration helpers
# ---------------------------------------------------------------------------

def load_config():
    """
    Load settings from config.json.
    Returns an empty dict if the file does not yet exist
    (i.e. first run before settings have been saved).
    """
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "r") as f:
            return json.load(f)
    return {}


def save_config(data):
    """Write settings to config.json."""
    with open(CONFIG_PATH, "w") as f:
        json.dump(data, f, indent=2)


def settings_complete(config):
    """Return True if the minimum required settings are present."""
    return bool(config.get("github_token") and config.get("github_owner") and config.get("github_repo"))


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    """
    The main upload page. Shows the upload form.
    Also shows a warning banner if GitHub settings have not been configured yet.
    """
    config   = load_config()
    ready    = settings_complete(config)
    datasets = list(DATASETS.keys())
    return render_template("upload.html", settings_ok=ready, datasets=datasets)


@app.route("/upload", methods=["POST"])
def upload():
    """
    Handles the file upload form submission.

    What happens here:
    1. Validate that a file was provided and settings are configured.
    2. Save the uploaded Excel file temporarily to disk.
    3. For each selected dataset, run the conversion.
    4. For each resulting GeoJSON, push it to GitHub.
    5. Pass the results to the results template.
    6. Delete the temporary Excel file.
    """
    config = load_config()

    # Guard: stop early if settings are missing
    if not settings_complete(config):
        flash("Please configure your GitHub settings before uploading.", "warning")
        return redirect(url_for("index"))

    # Guard: check a file was actually attached to the form
    if "excel_file" not in request.files:
        flash("No file was attached. Please choose an Excel file.", "error")
        return redirect(url_for("index"))

    uploaded_file = request.files["excel_file"]

    if uploaded_file.filename == "":
        flash("No file selected. Please choose an Excel file.", "error")
        return redirect(url_for("index"))

    if not uploaded_file.filename.lower().endswith(".xlsx"):
        flash("Please upload an Excel file (.xlsx format).", "error")
        return redirect(url_for("index"))

    # Save the file temporarily — we use a temp file so the name can't conflict
    # with any previous uploads, and we always clean it up afterwards.
    temp_path = os.path.join(UPLOAD_DIR, "current_upload.xlsx")
    uploaded_file.save(temp_path)

    # Determine which datasets to process
    selected = request.form.get("dataset", "all")
    if selected == "all":
        datasets_to_run = list(DATASETS.keys())
    elif selected in DATASETS:
        datasets_to_run = [selected]
    else:
        flash(f"Unknown dataset '{selected}'.", "error")
        os.remove(temp_path)
        return redirect(url_for("index"))

    # Run conversions and syncs, collecting results for the results page
    results = []

    for ds_name in datasets_to_run:
        try:
            geojson_outputs = convert_dataset(temp_path, ds_name)
        except Exception as e:
            results.append({
                "dataset":     ds_name.title(),
                "repo_path":   "—",
                "label":       ds_name.title(),
                "success":     False,
                "message":     str(e),
                "commit_url":  None,
            })
            continue

        for output in geojson_outputs:
            sync_result = sync_file(output["geojson"], output["repo_path"], config)
            results.append({
                "dataset":    ds_name.title(),
                "repo_path":  output["repo_path"],
                "label":      output["label"],
                "success":    sync_result["success"],
                "message":    sync_result["message"],
                "commit_url": sync_result.get("commit_url"),
            })

    # Clean up the temporary file
    try:
        os.remove(temp_path)
    except OSError:
        pass  # not critical if this fails

    # Build the map URL so the results page can link to it
    owner   = config.get("github_owner", "citizen-science-data-map")
    repo    = config.get("github_repo",  "MappingProjectData")
    map_url = f"https://{owner}.github.io/{repo}/"

    return render_template(
        "results.html",
        results=results,
        map_url=map_url,
        any_success=any(r["success"] for r in results),
    )


@app.route("/settings", methods=["GET", "POST"])
def settings():
    """
    The settings page, where you configure the GitHub connection.

    GET  — display the current settings (token is masked for security)
    POST — save the submitted settings to config.json
    """
    config = load_config()

    if request.method == "POST":
        new_config = {
            "github_owner":  request.form.get("github_owner",  "").strip(),
            "github_repo":   request.form.get("github_repo",   "").strip(),
            "github_branch": request.form.get("github_branch", "main").strip(),
        }

        # Only update the token if a new one was submitted — this prevents
        # accidentally overwriting an existing token with an empty string.
        submitted_token = request.form.get("github_token", "").strip()
        if submitted_token:
            new_config["github_token"] = submitted_token
        elif config.get("github_token"):
            new_config["github_token"] = config["github_token"]

        save_config(new_config)
        flash("Settings saved successfully.", "success")
        return redirect(url_for("settings"))

    # Mask the token for display — show only the last 4 characters
    # so you can confirm it is set without exposing the full value
    token = config.get("github_token", "")
    masked_token = ("•" * 20 + token[-4:]) if len(token) > 4 else ("•" * len(token))

    return render_template(
        "settings.html",
        config=config,
        masked_token=masked_token,
        settings_ok=settings_complete(config),
    )


@app.route("/map")
def map_view():
    """Redirect to the live GitHub Pages map in the user's default browser."""
    config  = load_config()
    owner   = config.get("github_owner", "citizen-science-data-map")
    repo    = config.get("github_repo",  "MappingProjectData")
    map_url = f"https://{owner}.github.io/{repo}/"
    return redirect(map_url)
