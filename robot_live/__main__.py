"""Launcher: ``python -m robot_live`` starts the server and opens the robot in its own window.

``--simulator`` opens the simulator too, which plays a simfile from disk and drives the robot as the game will.
The robot's style is set in ``robot_live/reglages.py`` (``--reglages`` for another file), taken as soon as saved.
``--reseau`` lets the other machines of the network watch the robot (a browser, OBS): watch only, the game and the
simulator stay this machine's.
"""
from __future__ import annotations

import argparse
import os
import socket
import subprocess
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

from autostepper.__main__ import _app_browser, _free_port, _set_window_icon, _wait_until_ready

ROBOT_TITLE = "Robot danseur"
# The robot's stage, as in the editor's picture in picture: taller than wide. The window adds its title bar.
ROBOT_WINDOW = "380,600"
SIMULATOR_WINDOW = "760,640"


def _network_addresses() -> list[str]:
    """This machine's IPv4 addresses on the network: first the one toward the box, then any other."""
    found: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            # No packet goes: connecting a UDP socket only looks up the way out (192.0.2.1: an address for examples).
            probe.connect(("192.0.2.1", 9))
            found.append(probe.getsockname()[0])
    except OSError:
        pass
    try:
        for *_, (address, _port) in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            if address not in found and not address.startswith(("127.", "169.254.")):
                found.append(address)
    except OSError:
        pass
    return [address for address in found if address != "0.0.0.0"]


def main() -> None:
    parser = argparse.ArgumentParser(description="ITG Robot Live")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--simulator", action="store_true", help="open the simulator as well")
    parser.add_argument("--no-window", action="store_true", help="start the server only")
    parser.add_argument("--reglages", type=Path, help="the robot's style (robot_live/reglages.py by default)")
    parser.add_argument("--reseau", action="store_true",
                        help="let the other machines of the network watch the robot (the game stays this machine's)")
    args = parser.parse_args()

    import uvicorn

    from . import server as live
    from .server import app

    if args.reglages:
        live.hub = live.Hub(args.reglages.resolve())
    live.NETWORK = args.reseau

    port = _free_port(args.port)
    url = f"http://127.0.0.1:{port}"
    # On the network, every interface: the robot is asked by the address the other machine knows this one by.
    host = "0.0.0.0" if args.reseau else "127.0.0.1"
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    _wait_until_ready(url)
    if port != args.port:
        print(f"Port {args.port} occupé : le jeu devra se connecter sur le port {port}.")
    print(f"Robot danseur : {url}/robot")
    print(f"OBS           : {url}/robot?idle=hide   (source Navigateur : rien hors des chansons)")
    print(f"Simulateur    : {url}/simulator")
    print(f"Jeu (WebSocket) : ws://127.0.0.1:{port}/ws/game")
    print(f"Réglages        : {live.hub.settings_file}")
    if args.reseau:
        addresses = _network_addresses()
        print("Sur le réseau   : " + ", ".join(f"http://{address}:{port}/robot" for address in addresses))
        print(f"                  ou par le nom de ce PC : http://{socket.gethostname()}:{port}/robot")
        print("                  (le robot seulement : le jeu et le simulateur restent réservés à ce PC)")
    print(live.settings_said(live.hub))

    browser = None if args.no_window else _app_browser()
    if browser:
        # Its own profile: the call then lasts as long as the robot's window, and the server closes with it.
        profile = Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "AutoStepper" / "robot_profile"
        profile.mkdir(parents=True, exist_ok=True)
        # The robot dances on under the game's window: a hidden window isn't slowed down, for a window capture.
        common = [f"--user-data-dir={profile}", "--no-first-run",
                  "--disable-features=Translate,CalculateNativeWinOcclusion", "--disable-backgrounding-occluded-windows",
                  "--disable-renderer-backgrounding", "--disable-background-timer-throttling"]
        if os.name == "nt":
            threading.Thread(target=_set_window_icon, args=(ROBOT_TITLE,), daemon=True).start()
        robot = subprocess.Popen([browser, f"--app={url}/robot", f"--window-size={ROBOT_WINDOW}", *common])
        if args.simulator:
            time.sleep(1.0)  # the robot's window first: the simulator's opens in the same browser
            subprocess.Popen([browser, f"--app={url}/simulator", f"--window-size={SIMULATOR_WINDOW}", *common])
        opened_at = time.time()
        robot.wait()
        if time.time() - opened_at > 4.0:
            server.should_exit = True
            thread.join(timeout=3)
            os._exit(0)
        # The browser handed the window to an instance already running: its closing can't be seen from here.
        print("Fenêtre ouverte dans une instance existante. Ctrl+C pour quitter.")
    elif not args.no_window:
        webbrowser.open(f"{url}/robot")
        if args.simulator:
            webbrowser.open(f"{url}/simulator")
        print("Ctrl+C pour quitter.")
    try:
        thread.join()
    except KeyboardInterrupt:
        pass
    server.should_exit = True
    thread.join(timeout=3)
    os._exit(0)


if __name__ == "__main__":
    main()
