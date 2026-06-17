"""
github_sync.py
==============
Publishes GeoJSON files to the WAI Wanaka GitHub repository.

How GitHub file updates work:
------------------------------
GitHub provides a REST API (an Application Programming Interface — a way for
programs to talk to GitHub without a web browser). To update a file, we send
an HTTP PUT request containing:

  1. The new file content, encoded in Base64
     (Base64 is a way of converting any data into plain text characters,
      so it can be safely transmitted over the internet as part of a JSON message)
  2. A commit message (just like a git commit message)
  3. The SHA of the current file version (if we are updating, not creating)
     (SHA is a unique fingerprint of a file's contents — GitHub uses it to
      detect conflicts when multiple people edit the same file)

Authentication:
---------------
We use a Personal Access Token (PAT) in the request header. This is like a
password that says "I am authorised to write to this repository". It is stored
in config.json and never sent to anyone other than GitHub's API.
"""

import json
import base64
import requests


# The GitHub API base URL — all requests start here
GITHUB_API = "https://api.github.com"


def sync_file(geojson_dict, repo_path, config):
    """
    Upload or update a GeoJSON file in the GitHub repository.

    Parameters
    ----------
    geojson_dict : dict  — the GeoJSON FeatureCollection as a Python dictionary
    repo_path    : str   — the file path within the repo, e.g. "Data/geoJSONs/waiwanaka-secchi.geojson"
    config       : dict  — the app configuration, containing github_token, github_owner,
                           github_repo, and github_branch

    Returns
    -------
    dict with keys:
        success    : bool   — True if the upload succeeded
        message    : str    — a human-readable description of what happened
        commit_url : str    — URL to view the commit on GitHub (if successful)
    """
    token  = config.get("github_token", "")
    owner  = config.get("github_owner", "citizen-science-data-map")
    repo   = config.get("github_repo",  "MappingProjectData")
    branch = config.get("github_branch", "main")

    if not token:
        return {
            "success":    False,
            "message":    "No GitHub token configured. Please go to Settings and enter your Personal Access Token.",
            "commit_url": None,
        }

    # Convert the GeoJSON dict to a JSON string, then encode it as Base64.
    # `indent=2` makes the JSON human-readable with indentation.
    content_str     = json.dumps(geojson_dict, indent=2)
    content_bytes   = content_str.encode("utf-8")        # string → bytes
    content_base64  = base64.b64encode(content_bytes).decode("utf-8")  # bytes → base64 string

    headers = {
        "Authorization": f"token {token}",
        "Accept":        "application/vnd.github.v3+json",
        "User-Agent":    "WAIWanakaUploader/2.0",
    }

    api_url = f"{GITHUB_API}/repos/{owner}/{repo}/contents/{repo_path}"

    # Step 1: Check whether the file already exists in the repository.
    # If it does, we need its SHA to perform an update (not a create).
    sha = _get_existing_sha(api_url, headers)

    # Step 2: Build the request body
    payload = {
        "message": f"Update {repo_path} via WAI Wanaka Uploader",
        "content": content_base64,
        "branch":  branch,
    }
    if sha:
        payload["sha"] = sha  # required when updating an existing file

    # Step 3: Send the PUT request to GitHub
    response = requests.put(api_url, headers=headers, data=json.dumps(payload), timeout=30)

    if response.status_code in (200, 201):
        # 200 = file updated, 201 = file created
        try:
            commit_sha = response.json()["commit"]["sha"]
            commit_url = f"https://github.com/{owner}/{repo}/commit/{commit_sha}"
        except (KeyError, ValueError):
            commit_url = f"https://github.com/{owner}/{repo}"

        action = "Created" if response.status_code == 201 else "Updated"
        return {
            "success":    True,
            "message":    f"{action} successfully.",
            "commit_url": commit_url,
        }

    # If we reach here, something went wrong — return a helpful error message
    return {
        "success":    False,
        "message":    _interpret_error(response),
        "commit_url": None,
    }


def _get_existing_sha(api_url, headers):
    """
    Retrieve the SHA of an existing file in the repository.
    Returns None if the file does not yet exist.
    """
    response = requests.get(api_url, headers=headers, timeout=15)
    if response.status_code == 200:
        return response.json().get("sha")
    return None  # 404 means file does not exist yet — that is fine


def _interpret_error(response):
    """
    Turn a GitHub API error response into a plain-English message
    that non-technical users can act on.
    """
    code = response.status_code
    try:
        body = response.json()
        message = body.get("message", "")
    except ValueError:
        message = response.text

    if code == 401:
        return ("Authentication failed. Your GitHub token may be invalid or expired. "
                "Please go to Settings and enter a new token.")
    if code == 403:
        return ("Permission denied. Your GitHub token does not have write access to this repository. "
                "Please create a new token with 'Contents: Read and write' permission.")
    if code == 404:
        return ("Repository not found. Please check the owner and repository name in Settings.")
    if code == 422:
        return f"GitHub rejected the request: {message}. This sometimes happens if the branch name is wrong."
    if code == 429:
        return "GitHub rate limit reached. Please wait a few minutes and try again."

    return f"Unexpected error from GitHub (HTTP {code}): {message}"
