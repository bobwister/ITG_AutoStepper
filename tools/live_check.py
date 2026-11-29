"""The live robot in headless Edge, driven as the game will drive it: its clock measured, its pages pictured.

    python tools/live_check.py [--song SPIDER] [--out <folder>] [--reseau]

Starts robot_live's server and stands in for the game on /ws/game: a chart of _example, then the clock 30 times
a second, each message late by 0 to 40 ms as over a busy network. The game's clock here is the system's (as
``performance.timeOrigin`` in the page), so the page's second of the music can be checked against the true one:
playing, at another rate, paused, after a seek. Then the simulator page drives the robot in its turn. Pictures of
the robot (with its room, without for OBS, from the front) and of the simulator go to ``--out``.
Exit code 1 if a check fails.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import websockets

from ui_check import EDGE, ROOT, Page, close_browser, free_port

from autostepper import simfile  # noqa: E402  (ui_check puts the project on the path)

# Most the page's second of the music may be off the true one, in seconds: the messages' jitter must not show.
CLOCK_TOLERANCE = 0.012
JITTER = 0.04
# The robot's page with ?idle=hide, for OBS: shown during a song only. Its stage's opacity once faded (robot.css).
SHOWN = "document.documentElement.classList.contains('dancing')"
OPACITY = "getComputedStyle(document.querySelector('.robot')).opacity"
FADED = 1.0
# Seen from the front, the camera turned round the pad, the robot dances the chart as it is, facing the camera: where
# the feet of each key show, in pixels of the pad image, the middle of those that stand on it alone.
FRONT_FEET = """(async () => {
  const { poseAt } = await import('/static/dancer.js');
  const robot = window.__robotLive.robot, steps = window.__robotLive.dance.steps;
  const sums = [[0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0]];
  for (const foot of ['l', 'r']) {
    for (const step of steps[foot]) {
      if (step.cols.length !== 1) continue;
      const pose = poseAt(robot.plan, step.down + 0.001, robot.body).feet[foot];
      const [x, y] = robot.padPixel(pose.x, 0, pose.z);
      const sum = sums[step.cols[0]];
      sum[0] += x; sum[1] += y; sum[2]++;
    }
  }
  return sums.map(([x, y, count]) => (count ? [Math.round(x / count), Math.round(y / count)] : null));
})()"""
# How far each painted key's light is from that of the key of the chart it shows (robot3d.js, paintedCols).
PAINTED_KEYS = """Math.max(...[...document.querySelectorAll('.pip-key')].map((key, index) =>
  Math.abs(parseFloat(key.style.getPropertyValue('--lit') || '0')
    - window.__robotLive.lights[window.__robotLive.robot.paintedCols[index]])))"""
# Keys of the chart lit otherwise than their mirror images across the pad: left and right, or down and up.
LOPSIDED = ("(([left, down, up, right]) => Math.abs(left - right) > 0.5 || Math.abs(down - up) > 0.5)"
            "(window.__robotLive.lights)")


class Game:
    """Stands in for ITGmania: a chart, then the clock, from the second `start` at `rate`, by the system's clock."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.start = 0.0
        self.since = time.time()
        self.rate = 1.0
        self.paused = False
        self.socket = None
        self.task = None

    def music(self, at: float) -> float:
        return self.start if self.paused else self.start + (at - self.since) * self.rate

    def set(self, start: float, rate: float = 1.0, paused: bool = False) -> None:
        self.start, self.since, self.rate, self.paused = start, time.time(), rate, paused

    async def open(self, chart: dict) -> None:
        self.socket = await websockets.connect(self.url, max_size=None)
        await self.socket.send(json.dumps(chart))
        self.task = asyncio.create_task(self._clock())

    async def _clock(self) -> None:
        while True:
            engine = time.time()
            message = json.dumps({"type": "clock", "music": self.music(engine), "engine": engine,
                                  "rate": self.rate, "paused": self.paused})
            # One message in four goes at once, as the game's do on this machine. The others wait: on Windows, an
            # asyncio sleep lasts 15.6 ms at least, the timer's resolution.
            if random.random() < 0.25:
                await self.socket.send(message)
            else:
                asyncio.create_task(self._late(message, random.uniform(0, JITTER)))
            await asyncio.sleep(1 / 30)

    async def _late(self, message: str, delay: float) -> None:
        await asyncio.sleep(delay)
        try:
            await self.socket.send(message)
        except websockets.WebSocketException:
            pass

    async def send(self, message: dict) -> None:
        await self.socket.send(json.dumps(message))

    async def close(self) -> None:
        if self.task:
            self.task.cancel()
        if self.socket:
            await self.socket.close()


def expect(condition: bool, label: str, failures: list[str]) -> None:
    print(f"  {'ok  ' if condition else 'FAIL'} {label}")
    if not condition:
        failures.append(label)


async def clock_error(page: Page, game: Game, samples: int = 20) -> float:
    """The largest gap between the page's second of the music and the game's, in seconds, over a second or so."""
    worst = 0.0
    for _ in range(samples):
        # The page's estimate and the system's time, read in one go: the true second follows from the latter.
        shown, wall = await page.eval(
            "[window.__robotLive.clock.music(performance.now() / 1000), (performance.timeOrigin + performance.now()) / 1000]")
        worst = max(worst, abs(shown - game.music(wall)))
        await asyncio.sleep(0.05)
    return worst


async def open_page(debug_port: int, url: str):
    version = json.load(urllib.request.urlopen(f"http://127.0.0.1:{debug_port}/json/version", timeout=2))
    async with websockets.connect(version["webSocketDebuggerUrl"], max_size=None) as browser:
        await browser.send(json.dumps({"id": 1, "method": "Target.createTarget", "params": {"url": url}}))
        target = json.loads(await browser.recv())["result"]["targetId"]
    for _ in range(50):
        pages = json.load(urllib.request.urlopen(f"http://127.0.0.1:{debug_port}/json", timeout=1))
        found = next((p for p in pages if p.get("id") == target), None)
        if found:
            return found
        time.sleep(0.1)
    raise RuntimeError(f"no page for {url}")


async def with_page(debug_port: int, url: str):
    target = await open_page(debug_port, url)
    connection = await websockets.connect(target["webSocketDebuggerUrl"], max_size=None)
    page = Page(connection)
    for domain in ("Page", "Runtime", "Log"):
        await page.send(f"{domain}.enable")
    return page, connection


async def run(args: argparse.Namespace) -> int:
    out = Path(args.out or tempfile.mkdtemp(prefix="live_check_"))
    out.mkdir(parents=True, exist_ok=True)
    songs = sorted(p for p in (ROOT / "_example").iterdir() if p.is_dir() and args.song.lower() in p.name.lower())
    if not songs:
        print(f"no song of _example matches {args.song}")
        return 1
    path = (sorted(songs[0].glob("*.ssc")) or sorted(songs[0].glob("*.sm")))[0]
    song = simfile.load(path)
    chart = max((c for c in song.charts if c.steps_type == "dance-single"), key=lambda c: c.meter)
    message = {"type": "chart", "player": "P1", "simfile": simfile._read_text(path), "kind": path.suffix.lstrip("."),
               "steps_type": "dance-single", "difficulty": chart.difficulty, "description": chart.description,
               "meter": chart.meter}
    print(f"{song.title}, {chart.difficulty} {chart.meter}")

    port, debug_port = free_port(), free_port()
    url = f"http://127.0.0.1:{port}"
    # The robot's pages, as this machine opens them, or with --reseau as another machine of the network does: by
    # this one's address there, which the server takes for another machine's (watch only).
    view_url = url
    if args.reseau:
        from robot_live.__main__ import _network_addresses
        addresses = _network_addresses()
        if not addresses:
            print("--reseau: this machine has no address on a network")
            return 1
        view_url = f"http://{addresses[0]}:{port}"
        print(f"robot pages at {view_url}")
    profile = tempfile.mkdtemp(prefix="live_check_edge_")
    # The robot's style, in a reglages.py of its own: robot_live's is the user's.
    settings = Path(profile) / "reglages.py"
    server = subprocess.Popen([sys.executable, "-m", "robot_live", "--no-window", "--port", str(port),
                               "--reglages", str(settings), *(["--reseau"] if args.reseau else [])], cwd=ROOT)
    browser = None
    failures: list[str] = []
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(url + "/api/state", timeout=1)
                break
            except OSError:
                time.sleep(0.2)
        browser = subprocess.Popen([
            str(EDGE), "--headless=new", f"--remote-debugging-port={debug_port}", f"--user-data-dir={profile}",
            "--window-size=368,514", "--no-first-run", "--mute-audio", "--autoplay-policy=no-user-gesture-required",
            # The robot's page goes on dancing behind the simulator's, as robot_live's window does behind the game.
            "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
            "--disable-background-timer-throttling", "about:blank",
        ])
        for _ in range(100):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{debug_port}/json/version", timeout=1)
                break
            except OSError:
                time.sleep(0.2)

        if args.reseau:
            for address in ("/simulator", "/api/sim/examples"):
                try:
                    status = urllib.request.urlopen(view_url + address, timeout=5).status
                except urllib.error.HTTPError as error:
                    status = error.code
                expect(status == 403, f"from the network, {address} refused: {status}", failures)
        robot, robot_connection = await with_page(debug_port, f"{view_url}/robot")
        # For OBS, during a song only: nothing before it, the room, the pad and the robot with it, nothing after.
        idle, idle_connection = await with_page(debug_port, f"{view_url}/robot?idle=hide")
        await robot.wait("!!window.__robotLive && !!window.__robotLive.robot", 60, "robot 3D loaded")
        await idle.wait("!!window.__robotLive && !!window.__robotLive.robot", 60, "idle=hide: robot 3D loaded")
        hidden = await idle.eval(f"[{OPACITY}, getComputedStyle(document.documentElement).backgroundColor,"
                                 " document.getElementById('hud').textContent]")
        expect(hidden == ["0", "rgba(0, 0, 0, 0)", ""], f"idle=hide, no song: nothing shown {hidden}", failures)
        game = Game(f"ws://127.0.0.1:{port}/ws/game")
        game.set(start=20.0)
        await game.open(message)
        await robot.wait("!!window.__robotLive.dance", 30, "chart received and danced")
        await idle.wait(SHOWN, 30, "idle=hide: shown with the song")
        await asyncio.sleep(FADED)
        shown = await idle.eval(f"[{OPACITY}, getComputedStyle(document.querySelector('.pip-room')).display]")
        expect(shown == ["1", "block"], f"idle=hide, a song: the room and the robot shown {shown}", failures)
        await idle.send("Emulation.setDefaultBackgroundColorOverride", color={"r": 0, "g": 0, "b": 0, "a": 0})
        await idle.screenshot(out / "robot_idle_hide.png")
        # The same chart again, seconds later, with the model's rating: the robot's style follows it.
        await robot.wait("Number.isFinite(window.__robotLive.dance.chart.rated)", 60, "rating received")
        # reglages.py saved while the robot dances: its style follows at once, its flights with a new anticipation.
        steps_before = await robot.eval("window.__robotLive.dance.steps.length")
        await robot.eval("window.__robotLive.stepsBefore = window.__robotLive.dance.steps; true")
        settings.write_text("OPTIMISATION_HAUTEUR_PIEDS = 70\nJEU_AU_CENTRE = 80\nANTICIPATION = 300\n", encoding="utf-8")
        await robot.wait("window.__robotLive.settings.anticipation === 300", 5, "reglages.py saved: taken")
        style = await robot.eval("[window.__robotLive.dance.style.lift, window.__robotLive.dance.style.centre,"
                                 " window.__robotLive.dance.steps !== window.__robotLive.stepsBefore,"
                                 " window.__robotLive.dance.steps.length]")
        expect(abs(style[0] - 0.3) < 1e-9 and abs(style[1] - 0.8) < 1e-9, f"style as set: {style[:2]}", failures)
        expect(style[2] and style[3] == steps_before, "anticipation as set: the dance worked out again", failures)
        hud = await robot.eval("document.getElementById('hud').textContent")
        expect("Jeu au centre 80 %" in hud and "Anticipation 300 ms" in hud, f"said: {hud}", failures)
        settings.write_text("JEU_AU_CENTRE = 180\n", encoding="utf-8")
        await robot.wait("document.getElementById('hud').textContent.includes('reglages.py')", 5, "a wrong value said")
        expect(await robot.eval("window.__robotLive.settings.centre === 80"), "the style from before kept", failures)
        settings.unlink()
        await robot.wait("window.__robotLive.settings.centre === null", 5, "reglages.py gone: AUTO again")
        await asyncio.sleep(1.5)
        error = await clock_error(robot, game)
        expect(error < CLOCK_TOLERANCE, f"playing, messages late by 0 to 40 ms: {1000 * error:.1f} ms off", failures)
        await robot.screenshot(out / "robot.png")
        # Seen from the front: over the painted pad and its room, as from behind, the camera turned round them; its keys
        # lit under the feet. The robot's tab in front: one behind isn't drawn (no requestAnimationFrame there).
        await robot.send("Page.bringToFront")
        settings.write_text('VUE = "FRONT"\n', encoding="utf-8")
        await robot.wait("window.__robotLive.robot.viewpoint === 'front'", 5, "VUE = FRONT: taken")
        seen = await robot.eval("[document.documentElement.classList.contains('pad-3d'),"
                                " getComputedStyle(document.querySelector('.pip-pad')).visibility,"
                                " getComputedStyle(document.querySelector('.pip-room')).visibility]")
        expect(seen == [False, "visible", "visible"], f"from the front: the painted pad and its room {seen}", failures)
        # The robot's right on the left of the picture, its front nearest: a Right arrow played on the left, Up below
        # Down. The painted key lit under the foot, the other way round from behind.
        left, down, up, right = await robot.eval(FRONT_FEET)
        expect(right[0] < 200 < 225 < left[0] and up[1] > down[1],
               f"from the front: Right played on the left of the picture, Up nearest "
               f"(left, down, up, right at {[left, down, up, right]})", failures)
        await robot.wait(LOPSIDED, 10, "from the front: a key lit, not its mirror image")
        off = await robot.eval(PAINTED_KEYS)
        cols = await robot.eval("window.__robotLive.robot.paintedCols")
        expect(cols == [3, 2, 1, 0] and off < 0.006,
               f"from the front: each painted key lit as the key of the chart it shows {cols}, off by {off}", failures)
        await robot.screenshot(out / "robot_front.png")
        # VUE = "TOP" is no longer a view: said in the robot's window, the settings from before kept.
        settings.write_text('VUE = "TOP"\n', encoding="utf-8")
        await robot.wait("document.getElementById('hud').textContent.includes('VUE vaut')", 5, "VUE = TOP: refused")
        expect(await robot.eval("window.__robotLive.robot.viewpoint === 'front'"), "VUE = TOP: still from the front",
               failures)
        settings.unlink()
        await robot.wait("window.__robotLive.robot.viewpoint === 'back'", 5, "reglages.py gone: from behind again")
        back = await robot.eval("[document.documentElement.classList.contains('pad-3d'),"
                                " getComputedStyle(document.querySelector('.pip-pad')).visibility,"
                                " Boolean(window.__robotLive.robot.pad3d?.group.visible)]")  # never built from behind
        expect(back == [False, "visible", False], f"from behind: the painted pad again {back}", failures)
        await robot.wait(LOPSIDED, 10, "from behind: a key lit, not its mirror image")
        off = await robot.eval(PAINTED_KEYS)
        cols = await robot.eval("window.__robotLive.robot.paintedCols")
        expect(cols == [0, 1, 2, 3] and off < 0.006,
               f"from behind: each painted key lit as its own key again {cols}, off by {off}", failures)
        # The view chosen in the game, with its chart (the theme's Tech-Face): ahead of VUE in reglages.py.
        await game.send({**message, "view": "front"})
        await robot.wait("window.__robotLive.robot.viewpoint === 'front'", 10, "the game's view: taken")
        settings.write_text('VUE = "BACK"\n', encoding="utf-8")
        await robot.wait("document.getElementById('hud').textContent.includes('choisie dans le jeu')", 5,
                         "VUE saved, the game's view said")
        expect(await robot.eval("window.__robotLive.robot.viewpoint === 'front'"), "the game's view kept over VUE",
               failures)
        # Tech-Top's view, which the robot no longer has: none, reglages.py's then.
        await game.send({**message, "view": "top"})
        await robot.wait("window.__robotLive.robot.viewpoint === 'back' && window.__robotLive.gameView === null", 10,
                         "the game's top view: not taken, that of reglages.py")
        settings.unlink()
        # A chart that says no view (the simulator): reglages.py's again.
        await game.send(message)
        await robot.wait("window.__robotLive.robot.viewpoint === 'back' && window.__robotLive.gameView === null", 10,
                         "no view from the game: that of reglages.py")
        # The idle=hide tab in front again, as before: its stage fades in and out with the song.
        await idle.send("Page.bringToFront")

        game.set(start=game.music(time.time()), rate=1.5)
        await asyncio.sleep(1.0)
        error = await clock_error(robot, game)
        expect(error < CLOCK_TOLERANCE, f"at 1.5x: {1000 * error:.1f} ms off", failures)

        game.set(start=60.0)
        await asyncio.sleep(0.3)
        error = await clock_error(robot, game, samples=8)
        expect(error < CLOCK_TOLERANCE, f"after a seek to 60 s: {1000 * error:.1f} ms off", failures)

        game.set(start=game.music(time.time()), paused=True)
        await asyncio.sleep(0.3)
        first = await robot.eval("window.__robotLive.clock.music(performance.now() / 1000)")
        await asyncio.sleep(0.5)
        second = await robot.eval("window.__robotLive.clock.music(performance.now() / 1000)")
        expect(first == second and abs(first - game.start) < 1e-6, "paused, the robot stays where the game is", failures)

        await game.send({"type": "stop", "player": "P1"})
        await robot.wait("window.__robotLive.dance === null", 5, "stop: the robot rests")
        await idle.wait(f"!{SHOWN}", 5, "idle=hide: hidden once the song is left")
        await asyncio.sleep(FADED)
        gone = await idle.eval(f"[{OPACITY}, document.getElementById('hud').textContent]")
        expect(gone == ["0", ""], f"idle=hide, the song left: nothing shown {gone}", failures)
        await game.close()
        await robot.wait("document.getElementById('hud').textContent.includes('En attente du jeu')", 5, "game gone, said")

        # Without the room, for OBS.
        bare, bare_connection = await with_page(debug_port, f"{view_url}/robot?bg=transparent")
        await bare.wait("!!window.__robotLive && !!window.__robotLive.robot", 60, "robot 3D loaded, no room")
        # The simulator drives both pages in its turn.
        simulator, simulator_connection = await with_page(debug_port, f"{url}/simulator")
        await simulator.wait("document.querySelectorAll('#examples option').length > 1", 10, "examples listed")
        await simulator.eval(f"""(() => {{
            const select = document.getElementById('examples');
            select.value = {json.dumps(str(path))};
            select.dispatchEvent(new Event('change'));
            return true;
        }})()""")
        await simulator.wait("!document.getElementById('play').disabled", 60, "simulator: song loaded")
        await robot.wait(f"window.__robotLive.dance?.chart.title === {json.dumps(song.title)}", 30, "simulator's chart danced")
        await simulator.eval("document.getElementById('forward').click(); document.getElementById('play').click(); true")
        await asyncio.sleep(2.0)
        # Timed by the page's clock: a page in the background has its timers slowed down.
        music, elapsed = await robot.eval("""(async () => {
            const at = () => window.__robotLive.clock.music(performance.now() / 1000);
            const [music, since] = [at(), performance.now()];
            await new Promise((done) => setTimeout(done, 500));
            return [at() - music, (performance.now() - since) / 1000];
        })()""")
        expect(abs(music - elapsed) < 0.02 and music > 0.3,
               f"simulator playing: the robot's music runs ({music:.3f} s in {elapsed:.3f} s)", failures)
        await bare.wait("!!window.__robotLive.dance", 10, "no room: chart danced")
        clear = await bare.eval("""[document.documentElement, document.body, document.querySelector('.pip-stage')]
            .every((element) => getComputedStyle(element).backgroundColor === 'rgba(0, 0, 0, 0)')""")
        expect(clear, "no room: nothing but the pad and the robot, for OBS", failures)
        # As OBS composes it: the picture keeps the page's transparency.
        await bare.send("Emulation.setDefaultBackgroundColorOverride", color={"r": 0, "g": 0, "b": 0, "a": 0})
        await bare.screenshot(out / "robot_transparent.png")
        await simulator.send("Emulation.setDeviceMetricsOverride", width=760, height=640, deviceScaleFactor=1, mobile=False)
        await simulator.screenshot(out / "simulator.png")
        await idle.wait(SHOWN, 10, "idle=hide: the simulator's song shown")
        pages = (("robot", robot), ("robot?bg=transparent", bare), ("robot?idle=hide", idle), ("simulator", simulator))
        for name, page in pages:
            expect(not page.errors, f"{name}: no error in the page {page.errors[:3]}", failures)
        # The simulator closed in the middle of its song, as the game quitting: it sends no stop.
        await simulator.send("Page.close")
        await idle.wait(f"!{SHOWN}", 10, "idle=hide: hidden once the game is gone in the middle of a song")
        for connection in (robot_connection, bare_connection, idle_connection, simulator_connection):
            await connection.close()
    finally:
        if browser:
            await close_browser(debug_port)
        server.terminate()
    print(f"pictures in {out}")
    print("ALL OK" if not failures else f"{len(failures)} FAILED")
    return 1 if failures else 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--song", default="SPIDER", help="part of the name of a song of _example")
    parser.add_argument("--out", help="folder for the pictures (a temporary one by default)")
    parser.add_argument("--reseau", action="store_true", help="robot_live with --reseau, its pages opened from the network")
    sys.exit(asyncio.run(run(parser.parse_args())))


if __name__ == "__main__":
    main()
