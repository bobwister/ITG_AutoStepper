"""Launcher: ``python -m autostepper`` opens the interface in its own window."""
from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path


def _free_port(preferred: int) -> int:
    for port in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            try:
                probe.bind(("127.0.0.1", port))
                return probe.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("Aucun port local disponible")


def _app_browser() -> str | None:
    """Edge or Chrome can show a page as a standalone app window."""
    candidates = [
        shutil.which("msedge"), shutil.which("chrome"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    ]
    return next((c for c in candidates if c and Path(c).exists()), None)


def _wait_until_ready(url: str, timeout: float = 20.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            urllib.request.urlopen(url + "/api/state", timeout=1)
            return
        except OSError:
            time.sleep(0.1)


def main() -> None:
    parser = argparse.ArgumentParser(description="ITG AutoStepper")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-window", action="store_true", help="start the server only")
    args = parser.parse_args()

    import uvicorn  # imported late: this pulls the audio stack through the app

    from .server import app, session

    port = _free_port(args.port)
    url = f"http://127.0.0.1:{port}"
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    _wait_until_ready(url)
    print(f"ITG AutoStepper : {url}")

    if args.no_window:
        try:
            thread.join()
        except KeyboardInterrupt:
            pass
    else:
        browser = _app_browser()
        if browser:
            # A dedicated profile makes the call block until the window closes,
            # and keeps the interface's settings from one launch to the next.
            profile = Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "AutoStepper" / "ui_profile"
            profile.mkdir(parents=True, exist_ok=True)
            opened_at = time.time()
            subprocess.run([browser, f"--app={url}", f"--user-data-dir={profile}",
                            "--window-size=1600,950", "--no-first-run", "--disable-features=Translate"], check=False)
            if time.time() - opened_at < 4.0:
                # The browser handed the window to an instance already running, so
                # its closing can't be seen from here: keep serving it.
                print("Fenêtre ouverte dans une instance existante. Ctrl+C pour quitter.")
                try:
                    thread.join()
                except KeyboardInterrupt:
                    pass
        else:
            webbrowser.open(url)
            print("Ctrl+C pour quitter.")
            try:
                thread.join()
            except KeyboardInterrupt:
                pass
    server.should_exit = True
    thread.join(timeout=3)
    session.cleanup()
    os._exit(0)


if __name__ == "__main__":
    main()
