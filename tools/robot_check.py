"""The 3D robot on every chart of a folder: its feet on the lit keys, and only there.

    python tools/robot_check.py [--charts _example] [--only SPIDER] [--model v3] [--anticipation 0.4]

Opens each .ssc or .sm of the folder in the app (headless Edge, as tools/ui_check.py), and each of its
dance-single charts in the editor, with the 3D robot. On each chart, ``robot_on_keys`` checks every
10 ms that a key is lit when, and only when, a foot of the robot stands on it, never both feet at once, and that
on each note its foot is down on its key as painted, and ``robot_ankles`` that the legs of the model
(``--model``, the v1 by default) bring its ankle there. ``--anticipation``: how early a foot sets off, in seconds, as
the dance style's slider sets it (pad.js's padMotion), the default otherwise. Exit code 1 if a chart fails.

Real charts have what a generated one rarely has: holds a foot taps beside, holds the analysis has a foot
let go of, fakes, 32nds at speed. That is where pad.js and dancer.js went wrong before.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import websockets

from ui_check import EDGE, OPENED_AND_READY, ROOT, Page, close_browser, free_port, robot_ankles, robot_on_keys, send_files

BUTTONS = {"v1": "pip-3d", "v3": "pip-3d-v3"}


async def check(page: Page, folder: Path, only: str | None, model: str, anticipation: float | None) -> int:
    failed = 0
    robot_on = False
    for song in sorted(path for path in folder.iterdir() if path.is_dir()):
        simfiles = sorted(song.glob("*.ssc")) or sorted(song.glob("*.sm"))
        if not simfiles or (only and only.lower() not in song.name.lower()):
            continue
        await page.eval("window.__autostepper.setView('generate'); true")
        count = await page.eval("window.__autostepper.state.songs.length")
        await send_files(page, simfiles[0])
        await page.wait(f"window.__autostepper.state.songs.length > {count} && {OPENED_AND_READY}", 90, song.name)
        await asyncio.sleep(0.5)
        for index in range(await page.eval("document.querySelectorAll('.result-card .open').length")):
            await page.eval("window.__autostepper.setView('generate'); true")
            await asyncio.sleep(0.2)
            await page.eval(f"document.querySelectorAll('.result-card .open')[{index}].click(); true")
            await page.wait("window.__autostepper.field.active && !!window.__autostepper.field.report?.feet", 30, "editor")
            if not robot_on:
                await page.eval(f"document.getElementById('{BUTTONS[model]}').click(); true")
                await page.wait(f"window.__autostepper.robot3d?.modelName === '{model}'", 60, f"3D robot {model}")
                robot_on = True
            if anticipation is not None:
                field = "window.__autostepper.field"
                await page.eval(f"{field}.setAnticipation({anticipation}); true")
                await page.wait(f"{field}.anticipation === {anticipation} && window.__autostepper.robot3d.steps === {field}.padSteps",
                                5, f"anticipation {anticipation}")
            await asyncio.sleep(0.3)
            slot = await page.eval("window.__autostepper.state.editSlot")
            found = await robot_on_keys(page)
            ankles = await robot_ankles(page)
            bad = bool(found["mismatches"] or found["shared"] or found["offKey"] or ankles["off"])
            failed += bad
            print(f"{'FAILED' if bad else 'ok'}: {song.name} / {slot}: {found['notes']} notes, {found['brackets']} on brackets, "
                  f"{found['samples']} samples, {found['holdsLetGo']} under holds let go, {found['unplayed']} under notes with no foot, "
                  f"{found['msPerPicture']} ms per picture, ankles {ankles['worstMm']} mm off at most")
            for miss in found["mismatches"]:
                print("    lit without foot, or foot on an unlit key:", json.dumps(miss))
            for miss in found["shared"]:
                print("    both feet on one key:", json.dumps(miss))
            for miss in found["offKey"]:
                print("    note with its foot off its key:", json.dumps(miss))
            for miss in ankles["off"]:
                print("    note with the ankle away from where the foot needs it:", json.dumps(miss))
    if page.errors:
        print("page errors:", page.errors)
    return 1 if failed or page.errors else 0


async def run(args: argparse.Namespace) -> int:
    port, debug_port = free_port(), free_port()
    profile = tempfile.mkdtemp(prefix="robot_check_")
    # Settings changed here must not reach the user's own configuration.
    environment = {**os.environ, "AUTOSTEPPER_CONFIG": str(Path(profile) / "config.json")}
    server = subprocess.Popen([sys.executable, "-m", "autostepper", "--no-window", "--port", str(port)], cwd=ROOT, env=environment)
    browser = None
    try:
        url = f"http://127.0.0.1:{port}"
        for _ in range(100):
            try:
                urllib.request.urlopen(url + "/api/state", timeout=1)
                break
            except OSError:
                time.sleep(0.2)
        browser = subprocess.Popen([str(EDGE), "--headless=new", f"--remote-debugging-port={debug_port}", f"--user-data-dir={profile}",
                                    "--window-size=1600,950", "--no-first-run", "--mute-audio", url])
        target = None
        for _ in range(100):
            try:
                pages = json.load(urllib.request.urlopen(f"http://127.0.0.1:{debug_port}/json", timeout=1))
                target = next((p for p in pages if p.get("type") == "page" and "127.0.0.1" in p.get("url", "")), None)
                if target:
                    break
            except OSError:
                pass
            time.sleep(0.2)
        if not target:
            raise RuntimeError("no browser page")
        async with websockets.connect(target["webSocketDebuggerUrl"], max_size=None) as connection:
            page = Page(connection)
            for domain in ("Page", "Runtime", "Log", "DOM"):
                await page.send(f"{domain}.enable")
            await page.wait("document.readyState === 'complete' && !!window.__autostepper", 20, "app loaded")
            code = await check(page, (ROOT / args.charts).resolve(), args.only, args.model, args.anticipation)
            page.reader.cancel()
            return code
    finally:
        if browser:
            await close_browser(debug_port)
            browser.terminate()
        server.terminate()
        time.sleep(0.5)
        shutil.rmtree(profile, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--charts", default="_example", help="a folder of song folders, as a pack")
    parser.add_argument("--only", help="only the songs whose folder name holds this")
    parser.add_argument("--model", choices=sorted(BUTTONS), default="v1", help="the model of the robot (robot3d.js's MODELS)")
    parser.add_argument("--anticipation", type=float, help="how early a foot sets off, in seconds (the default otherwise)")
    sys.exit(asyncio.run(run(parser.parse_args())))


if __name__ == "__main__":
    main()
