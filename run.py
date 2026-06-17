"""
run.py
======
The launcher for the WAI Wanaka Data Uploader.

HOW TO START THE APP
--------------------
Open Terminal (on Mac: Applications > Utilities > Terminal), navigate to this
folder, and run:

    python3 run.py        ← use this on Mac and Linux
    python  run.py        ← use this on Windows

The script will:
  1. Check that the required Python packages are installed.
  2. Install any that are missing automatically.
  3. Start the Flask web server.
  4. Open your web browser to http://127.0.0.1:5000 automatically.

To stop the app, press Ctrl+C in the Terminal window.

UNDERSTANDING THE ADDRESS
--------------------------
http://127.0.0.1:5000 means:
  - 127.0.0.1 = "localhost" — your own computer, not the internet
  - 5000       = the port number the server listens on (like a channel on a radio)

The app only runs while this Terminal window is open. It is not accessible
from outside your computer — your data and token remain private.
"""

import subprocess
import sys
import os
import time
import webbrowser
import threading


APP_DIR = os.path.dirname(os.path.abspath(__file__))
APP_URL = "http://127.0.0.1:5000"


def install_requirements():
    """
    Install the Python packages listed in requirements.txt.

    `subprocess.check_call` runs a command in the terminal, exactly as if
    you had typed it yourself. Here we run:
        python -m pip install -r requirements.txt -q
    The `-q` flag means "quiet" — it suppresses verbose output.
    """
    req_path = os.path.join(APP_DIR, "requirements.txt")
    print("Checking required packages...")
    try:
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "-r", req_path, "-q"],
            cwd=APP_DIR,
        )
        print("All packages ready.\n")
    except subprocess.CalledProcessError:
        print("\nERROR: Could not install required packages.")
        print("Please run this command manually in Terminal:")
        print(f"    pip install -r {req_path}")
        sys.exit(1)


def open_browser():
    """
    Open the web browser after a short delay, giving Flask time to start.
    This runs in a background thread so it does not block the server.
    """
    time.sleep(1.8)
    webbrowser.open(APP_URL)


def main():
    install_requirements()

    # We import Flask here (after install_requirements) to avoid an ImportError
    # if Flask was not yet installed when the script started.
    # Changing directory to APP_DIR ensures Flask can find the templates/ and static/ folders.
    os.chdir(APP_DIR)

    from app import app  # noqa: import after sys.path setup

    print("=" * 55)
    print("  WAI Wānaka Data Uploader")
    print(f"  Open your browser at: {APP_URL}")
    print("  Press Ctrl+C to stop the server.")
    print("=" * 55 + "\n")

    # Start the browser-opening thread before the server blocks the main thread
    threading.Thread(target=open_browser, daemon=True).start()

    # `debug=False` is important for security — debug mode exposes internal
    # information and should only be used during active development.
    app.run(debug=False, host="127.0.0.1", port=5000)


if __name__ == "__main__":
    main()
