"""The live robot's server: the game says what it plays and where it is in the song, the pages dance it.

Two kinds of WebSocket clients, which can't talk to each other directly:

- the game (``/ws/game``): ITGmania, or the simulator page standing in for it. It sends a ``chart`` message
  when a song starts (the text of its simfile and the chart played, and maybe where the robot is seen from),
  ``clock`` messages all along (the second of the music, the game's own clock, the rate, paused or not), and
  ``stop`` when the song is left.
- the pages that show the robot (``/ws/view``): the robot page, in a window or in OBS. Each gets what the game
  plays at once on arrival, then every message after.

The chart is read here, the Tech profile of the editor (``charts.prepare``): the pages get the notes, the timing
and the feet, and work out the dance themselves (pad.js, dancer.js), the pose at each second of the song. They get
the robot's style too, as set in ``reglages.py`` (``style.read``), again each time that file is saved.
"""
from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import math
import threading
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers

from autostepper import simfile

from . import charts, style

LIVE_DIR = Path(__file__).parent / "web"
AUTOSTEPPER_WEB = Path(simfile.__file__).parent / "web"
EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "_example"
LOCAL_HOSTS = ("127.0.0.1", "localhost")
# With --reseau, the other machines of the network may watch the robot: at these addresses only. Nothing that drives
# it (/ws/game), nor the simulator, which reads files from this machine's disk.
NETWORK = False
SHOWN_TO_NETWORK = ("/", "/robot", "/api/state", "/ws/view")
SHOWN_TO_NETWORK_UNDER = ("/static/", "/live/")
DEFAULT_PLAYER = "P1"
# Messages waiting for a page that reads them too slowly: past that, it is let go, and comes back afresh.
VIEW_BACKLOG = 512
# The robot's style, set by hand: read again this often (seconds) if it changed.
SETTINGS_FILE = Path(__file__).parent / "reglages.py"
SETTINGS_POLL = 0.5


class Hub:
    """What the game plays, and the pages that show it."""

    def __init__(self, settings_file: Optional[Path] = None) -> None:
        self.views: dict[WebSocket, asyncio.Queue] = {}
        self.games = 0
        # Per player, the chart the pages dance: the message they got.
        self.charts: dict[str, dict] = {}
        self.clock: Optional[dict] = None
        # Per player, the last chart asked for: a reading finished after a newer request is dropped.
        self._asked: dict[str, int] = {}
        self._readings: set[asyncio.Task] = set()
        # The robot's style, and what was wrong with reglages.py when last read (the style from before stays).
        self.settings_file = settings_file or SETTINGS_FILE
        self.settings = dict(style.DEFAULTS)
        self.settings_error: Optional[str] = None
        self._settings_stamp: Any = ()
        self.check_settings()

    def check_settings(self) -> Optional[dict]:
        """reglages.py read again if it changed since: then the message for the pages, else None."""
        try:
            stat = self.settings_file.stat()
            stamp: Any = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            stamp = None
        if stamp == self._settings_stamp:
            return None
        self._settings_stamp = stamp
        try:
            self.settings, self.settings_error = style.read(self.settings_file), None
        except style.SettingsError as error:
            self.settings_error = str(error)
        return self.settings_message()

    def settings_message(self) -> dict:
        return {"type": "settings", **self.settings, "error": self.settings_error}

    def welcome(self) -> list[dict]:
        """What a page gets on arrival: whether a game is there, the robot's style, what it plays, where it is."""
        messages: list[dict] = [{"type": "game", "connected": self.games > 0}, self.settings_message()]
        messages += self.charts.values()
        if self.clock:
            messages.append(self.clock)
        return messages

    def state(self) -> dict:
        return {
            "games": self.games, "views": len(self.views), "clock": self.clock,
            "settings": self.settings, "settings_error": self.settings_error,
            "players": {player: {key: chart[key] for key in ("title", "artist", "difficulty", "meter", "view")}
                        for player, chart in self.charts.items()},
        }

    def broadcast(self, message: dict) -> None:
        text = json.dumps(message, separators=(",", ":"))
        for socket, queue in list(self.views.items()):
            try:
                queue.put_nowait(text)
            except asyncio.QueueFull:
                # A page that reads too slowly is let go: it connects again and gets the state afresh.
                self.views.pop(socket, None)
                asyncio.ensure_future(_close(socket))

    async def from_game(self, message: Any) -> None:
        if not isinstance(message, dict):
            return
        kind = message.get("type")
        if kind == "clock":
            clock = _clock_of(message)
            if clock is not None:
                self.clock = clock
                self.broadcast(clock)
        elif kind == "chart":
            # Read in a thread (up to a second for a long chart): the clock goes on meanwhile.
            task = asyncio.create_task(self._read(message))
            self._readings.add(task)
            task.add_done_callback(self._readings.discard)
        elif kind == "stop":
            player = _player_of(message)
            self._asked[player] = self._asked.get(player, 0) + 1
            self.charts.pop(player, None)
            self.broadcast({"type": "stop", "player": player})

    async def _read(self, message: dict) -> None:
        player = _player_of(message)
        view = _view_of(message)
        turn = self._asked[player] = self._asked.get(player, 0) + 1
        self.broadcast({"type": "loading", "player": player})
        # The chart goes to the pages as soon as it is read, then again with the model's rating, seconds later:
        # the robot dances from the first note, its style set by the chart's level until the rating comes.
        try:
            prepared = await asyncio.to_thread(charts.prepare, message, False)
        except charts.ChartError as error:
            failure: Optional[str] = str(error)
        except Exception as error:  # a simfile the parser trips on: said to the pages, the server goes on
            failure = f"Chart illisible : {error}"
        else:
            failure = None
        if self._asked.get(player) != turn:
            return
        if failure is not None:
            # In the console too: a page that shows the robot only during a song (?idle=hide) shows nothing.
            print(f"{player} : {failure}", flush=True)
            self.charts.pop(player, None)
            self.broadcast({"type": "error", "player": player, "message": failure})
            return
        self._show(player, prepared, view)
        try:
            rated = await asyncio.to_thread(charts.prepare, message)
        except Exception:  # read once already: the robot dances it as it is
            return
        if self._asked.get(player) == turn and rated["rated"] != prepared["rated"]:
            self._show(player, rated, view)

    def _show(self, player: str, prepared: dict, view: Optional[str]) -> None:
        # The view goes with the message, not with the reading kept for the next time (charts.prepare): the same
        # chart may be played again seen from elsewhere.
        chart = {"type": "chart", "player": player, **prepared, "view": view}
        self.charts[player] = chart
        self.broadcast(chart)

    def game_left(self) -> None:
        self.games -= 1
        if self.games == 0:
            # The game gone, it plays nothing: closed in the middle of a song, it sent no stop. On its return it says
            # again what it plays (the theme and the simulator send their chart on connecting): the chart from before
            # would show the robot outside a song, to the pages that show it only during one (?idle=hide).
            for player in self._asked:
                self._asked[player] += 1  # a reading under way is dropped
            for player in list(self.charts):
                del self.charts[player]
                self.broadcast({"type": "stop", "player": player})
            if self.clock is not None:
                self.clock = {**self.clock, "paused": True}
            self.broadcast({"type": "game", "connected": False})


def _player_of(message: dict) -> str:
    player = message.get("player")
    return player if isinstance(player, str) and player else DEFAULT_PLAYER


def _view_of(message: dict) -> Optional[str]:
    """Where the game asks for the robot to be seen from: "back" or "front", as VUE in reglages.py (the theme's
    Tech-Back and Tech-Face). None when it doesn't say, or asks for a view the robot no longer has (Tech-Top's "top"):
    the pages then follow reglages.py."""
    view = message.get("view")
    if isinstance(view, str) and view.strip().lower() in style.SETTINGS["VUE"].said:
        return view.strip().lower()
    return None


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _clock_of(message: dict) -> Optional[dict]:
    """A clock message as the pages read it, None if it lacks the music's second or the game's own clock."""
    music, engine = _number(message.get("music")), _number(message.get("engine"))
    if music is None or engine is None:
        return None
    rate = _number(message.get("rate"))
    return {"type": "clock", "music": music, "engine": engine,
            "rate": rate if rate is not None and rate > 0 else 1.0, "paused": bool(message.get("paused", False))}


async def _close(socket: WebSocket) -> None:
    try:
        await socket.close()
    except Exception:  # already gone
        pass


def _origin_allowed(socket: WebSocket) -> bool:
    """The game sends no Origin; a page must come from this server, at the address it was asked by (another machine
    of the network with --reseau), or from this machine. A web page elsewhere can neither drive nor watch the robot."""
    origin = socket.headers.get("origin")
    if origin is None:
        return True
    parts = urlsplit(origin)
    return parts.hostname in LOCAL_HOSTS or parts.netloc == socket.headers.get("host")


def _is_loopback(address: str) -> bool:
    try:
        return ipaddress.ip_address(address).is_loopback
    except ValueError:
        return False


def _allowed(scope: dict) -> bool:
    """This machine may ask anything, addressing the server as 127.0.0.1 or localhost: a web page making the browser
    address it by another name (a domain of its own pointed at 127.0.0.1) is refused. Another machine may only watch
    the robot, and only with --reseau."""
    client = (scope.get("client") or ("", 0))[0]
    if _is_loopback(client):
        return urlsplit(f"//{Headers(scope=scope).get('host', '')}").hostname in LOCAL_HOSTS
    path = scope.get("path", "")
    return NETWORK and (path in SHOWN_TO_NETWORK or path.startswith(SHOWN_TO_NETWORK_UNDER))


class _Guard:
    """Who may ask what, of the pages and the WebSockets alike: see _allowed."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] in ("http", "websocket") and not _allowed(scope):
            if scope["type"] == "websocket" and "websocket.http.response" not in scope.get("extensions", {}):
                await receive()
                await send({"type": "websocket.close", "code": 1008})
                return
            await PlainTextResponse("Réservé au PC du robot.", status_code=403)(scope, receive, send)
            return
        await self.app(scope, receive, send)


def settings_said(hub: Hub) -> str:
    """The robot's style, or what is wrong with reglages.py, for the console."""
    if hub.settings_error:
        return f"reglages.py : {hub.settings_error}. Le robot garde ses réglages d'avant."
    return f"Réglages du robot : {style.describe(hub.settings)}."


async def _watch_settings() -> None:
    while True:
        await asyncio.sleep(SETTINGS_POLL)
        message = hub.check_settings()
        if message is not None:
            hub.broadcast(message)
            print(settings_said(hub), flush=True)


@contextlib.asynccontextmanager
async def _lifespan(_: FastAPI):
    threading.Thread(target=charts.warm_up, daemon=True).start()
    watcher = asyncio.create_task(_watch_settings())
    yield
    watcher.cancel()


class _Revalidated(StaticFiles):
    """Files the browser asks for again at each load: a few bytes when unchanged (304, by their ETag). Without this, a
    browser keeps a file for a tenth of its age without asking: OBS showed the robot of before an update for hours."""

    def file_response(self, *args: Any, **kwargs: Any):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


hub = Hub()
app = FastAPI(title="ITG Robot Live", lifespan=_lifespan)
# A tool of this machine, which the network may watch with --reseau.
app.add_middleware(_Guard)
# The editor's own modules and pictures, at the same addresses: the robot's models are fetched from /static/pip.
app.mount("/static", _Revalidated(directory=AUTOSTEPPER_WEB), name="static")
app.mount("/live", _Revalidated(directory=LIVE_DIR), name="live")


@app.get("/")
def home() -> RedirectResponse:
    return RedirectResponse("/robot")


@app.get("/robot")
def robot_page() -> FileResponse:
    return FileResponse(LIVE_DIR / "robot.html", headers={"Cache-Control": "no-store"})


@app.get("/simulator")
def simulator_page() -> FileResponse:
    return FileResponse(LIVE_DIR / "simulator.html", headers={"Cache-Control": "no-store"})


@app.get("/api/state")
def state() -> dict:
    return hub.state()


@app.websocket("/ws/game")
async def game_socket(socket: WebSocket) -> None:
    if not _origin_allowed(socket):
        await socket.close(code=1008)
        return
    await socket.accept()
    hub.games += 1
    hub.broadcast({"type": "game", "connected": True})
    try:
        while True:
            received = await socket.receive()
            if received["type"] == "websocket.disconnect":
                break
            message = _message_of(received)
            if message is not None:
                await hub.from_game(message)
    except WebSocketDisconnect:
        pass
    finally:
        hub.game_left()


def _message_of(received: dict) -> Any:
    """A message of the game, None if unreadable: JSON in a text message, or a chart in a binary one.

    The theme sends a chart as a line of JSON followed by the simfile's bytes as they are on disk, in a binary
    message: a simfile's text may not be UTF-8 (Windows-1252 in many old ones), which a text message must be."""
    text = received.get("text")
    if text is None:
        head, _, body = (received.get("bytes") or b"").partition(b"\n")
        try:
            message = json.loads(head.decode("utf-8", errors="replace"))
        except ValueError:
            return None
        if isinstance(message, dict) and "simfile" not in message:
            message["simfile"] = simfile.decode_text(body)
        return message
    try:
        return json.loads(text)
    except ValueError:
        return None


@app.websocket("/ws/view")
async def view_socket(socket: WebSocket) -> None:
    if not _origin_allowed(socket):
        await socket.close(code=1008)
        return
    await socket.accept()
    queue: asyncio.Queue = asyncio.Queue(maxsize=VIEW_BACKLOG)
    for message in hub.welcome():
        queue.put_nowait(json.dumps(message, separators=(",", ":")))
    hub.views[socket] = queue

    async def write() -> None:
        while True:
            await socket.send_text(await queue.get())

    writer = asyncio.create_task(write())
    try:
        while True:
            # A page says nothing: this only sees it leave.
            await socket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        writer.cancel()
        hub.views.pop(socket, None)


# ---------------------------------------------------------------------------
# The simulator: a page that plays a simfile from disk and talks to /ws/game as the game will.
# ---------------------------------------------------------------------------
def _simfile_at(path: str) -> Path:
    found = Path(path.strip().strip('"'))
    if found.suffix.lower() not in simfile.SIMFILE_SUFFIXES or not found.is_file():
        raise HTTPException(status_code=404, detail="Pas de .ssc ni de .sm à cet endroit")
    return found


@app.get("/api/sim/examples")
def examples() -> list[dict]:
    """The songs of _example, a .ssc rather than a .sm when a folder has both."""
    found = []
    if EXAMPLES_DIR.is_dir():
        for folder in sorted(EXAMPLES_DIR.iterdir()):
            files = sorted(p for p in folder.glob("*") if p.suffix.lower() in simfile.SIMFILE_SUFFIXES)
            files.sort(key=lambda p: p.suffix.lower() != ".ssc")
            if files:
                found.append({"path": str(files[0]), "name": folder.name})
    return found


@app.get("/api/sim/simfile")
def simfile_of(path: str) -> dict:
    """A simfile's text, as the game will send it, and its dance-single charts to choose from."""
    found = _simfile_at(path)
    text = simfile._read_text(found)
    song = simfile.load(found)
    return {
        "path": str(found), "kind": found.suffix.lower().lstrip("."), "text": text,
        "title": song.title, "artist": song.artist, "has_audio": simfile.find_music(song) is not None,
        # `end`: the second of its last row, for a song without audio.
        "charts": [{"difficulty": c.difficulty, "meter": c.meter, "description": c.description,
                    "end": song.chart_timing(c).row_to_sec(c.last_row())}
                   for c in song.charts if c.steps_type == charts.STEPS_TYPE],
    }


@app.get("/api/sim/audio")
def audio_of(path: str) -> FileResponse:
    music = simfile.find_music(simfile.load(_simfile_at(path)))
    if music is None:
        raise HTTPException(status_code=404, detail="Pas d'audio pour ce simfile")
    return FileResponse(music)
