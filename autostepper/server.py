"""Local web server behind the interface.

All work happens on this machine: songs are analyzed in a single worker thread
and the interface polls ``/api/state`` for progress. Nothing is sent anywhere.
"""
from __future__ import annotations

import atexit
import bisect
import contextlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import traceback
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal, Optional

import numpy as np
import soundfile as sf
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field

from . import desktop, generate, library as songs_library, metrics, parity, physics, rating, simfile
from .simfile import Chart, ROWS_PER_MEASURE, Timing

WEB_DIR = Path(__file__).parent / "web"
PROJECT_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = Path(os.environ.get("AUTOSTEPPER_CONFIG", PROJECT_DIR / "autostepper_config.json"))
ACCEPTED_AUDIO = simfile.AUDIO_SUFFIXES
ITGMANIA_SONGS = Path(r"C:\Jeux\ITGmania\Songs")

# Runs in its own process: Tk only behaves on the main thread of a program.
_FILE_PICKER = """
import json
import sys
import tkinter
from tkinter import filedialog

title, patterns, start = json.loads(sys.argv[1])
root = tkinter.Tk()
root.withdraw()
root.attributes("-topmost", True)
print(json.dumps(filedialog.askopenfilenames(
    parent=root, title=title, initialdir=start or None,
    filetypes=[(patterns[0], patterns[1]), ("Tous les fichiers", "*.*")])))
"""

_FOLDER_PICKER = """
import json
import sys
import tkinter
from tkinter import filedialog

title, start = json.loads(sys.argv[1])
root = tkinter.Tk()
root.withdraw()
root.attributes("-topmost", True)
print(json.dumps(filedialog.askdirectory(parent=root, title=title, initialdir=start or None, mustexist=True)))
"""


# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------
@dataclass
class SongEntry:
    id: str
    name: str
    path: Path
    status: str = "pending"   # pending, analyzing, ready, generating, done, error
    progress: float = 0.0
    label: str = "En attente"
    error: str = ""
    analysis: Optional[generate.SongAnalysis] = None
    charts: dict[str, Chart] = field(default_factory=dict)
    reports: dict[str, dict] = field(default_factory=dict)
    title: str = ""
    artist: str = ""
    subtitle: str = ""
    credit: str = "AutoStepper"
    exported_to: str = ""
    # Where the file was loaded from. Unknown for a drop: a browser doesn't give the path.
    source_path: Optional[Path] = None
    # Set when this entry is an existing simfile opened for analysis.
    song: Optional[simfile.Song] = None
    has_audio: bool = True
    edited: bool = False
    skipped_charts: int = 0  # charts of other game modes: kept when saving, not analyzed
    # The voices of an opened simfile come after its charts: "pending" until then.
    separating_voices: bool = False

    @property
    def voices(self) -> str:
        """Whether the music's voices can be shown: "ready", "pending", or "" when there are none."""
        if self.analysis is not None and self.analysis.score is not None:
            return "ready"
        return "pending" if self.separating_voices else ""

    @property
    def exportable(self) -> bool:
        # An opened simfile already exists on disk: only changes are worth writing.
        return bool(self.charts) and (self.song is None or self.edited)

    @property
    def opened_label(self) -> str:
        return "Chart existante" if self.has_audio else "Chart existante, sans audio"


class Session:
    def __init__(self) -> None:
        self.songs: dict[str, SongEntry] = {}
        self.order: list[str] = []
        self.tasks: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self.upload_dir = Path(tempfile.mkdtemp(prefix="autostepper_"))
        self.config = self._load_config()
        self.lock = threading.Lock()
        # The viewer's player profile, as its interface last said: under Physics, the feet of an opened chart are
        # searched in the background.
        self.profile: dict[str, str] = {"profile": "tech", "physics_model": "v2"}
        threading.Thread(target=self._worker, daemon=True).start()

    def _load_config(self) -> dict[str, Any]:
        config = {"output_dir": str(PROJECT_DIR / "output")}
        if CONFIG_PATH.exists():
            try:
                config.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                pass  # a damaged settings file falls back on defaults
        return config

    def save_config(self) -> None:
        CONFIG_PATH.write_text(json.dumps(self.config, indent=2), encoding="utf-8")

    def _worker(self) -> None:
        while True:
            task = self.tasks.get()
            try:
                task()
            except Exception:  # keep the worker alive whatever a task does
                traceback.print_exc()

    def get(self, song_id: str) -> SongEntry:
        entry = self.songs.get(song_id)
        if entry is None:
            raise HTTPException(status_code=404, detail="Chanson inconnue")
        return entry

    def cleanup(self) -> None:
        shutil.rmtree(self.upload_dir, ignore_errors=True)


session = Session()
library = songs_library.Library()
atexit.register(session.cleanup)


@contextlib.asynccontextmanager
async def _lifespan(_: FastAPI):
    # The reference folder is read again at each start: it changes outside the application.
    if session.config.get("songs_dir"):
        library.scan(session.config["songs_dir"])
    yield


app = FastAPI(title="ITG AutoStepper", lifespan=_lifespan)
# Local tool: refuse requests that don't address this machine by name.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


# ---------------------------------------------------------------------------
# Payloads
# ---------------------------------------------------------------------------
class DifficultyPayload(BaseModel):
    slot: str
    meter: Optional[int] = None
    stream: Optional[float] = None
    speed: Optional[float] = None
    tech: Optional[float] = None
    focus: Optional[float] = None
    seed: Optional[int] = None


class GeneratePayload(BaseModel):
    song_ids: list[str]
    difficulties: list[DifficultyPayload]
    seed: int = 1


class TimingPayload(BaseModel):
    bpm: Optional[float] = None
    offset: Optional[float] = None
    bpms: Optional[list[list[float]]] = None


class ChartPayload(BaseModel):
    rows: list[list[Any]]
    meter: Optional[int] = None
    description: Optional[str] = None


class MetadataPayload(BaseModel):
    title: Optional[str] = None
    artist: Optional[str] = None
    subtitle: Optional[str] = None
    credit: Optional[str] = None
    slot: Optional[str] = None  # the credit of this chart only, as opened simfiles have one per chart


class ExportPayload(BaseModel):
    song_ids: Optional[list[str]] = None
    output_dir: Optional[str] = None


class ConfigPayload(BaseModel):
    output_dir: str


class LibraryRootPayload(BaseModel):
    path: str


class LibraryOpenPayload(BaseModel):
    id: str


class EstimatePayload(BaseModel):
    song_id: Optional[str] = None
    difficulties: list[DifficultyPayload]


class ReadingPayload(BaseModel):
    profile: Literal["tech", "double_step", "engine", "physics"] = "tech"
    ds_bpm_min: Optional[float] = Field(default=None, ge=0)  # no limit when absent: the technique at any speed
    ja_bpm_max: Optional[float] = Field(default=None, ge=0)  # no limit when absent: no burst jacked for its speed
    physics_model: Literal["v1", "v2", "v3"] = "v2"


# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------
def _timing_dict(timing: Timing) -> dict:
    return {"offset": timing.offset, "bpms": timing.bpms, "stops": timing.stops,
            "delays": timing.delays, "warps": timing.warps, "fakes": timing.fakes}


def _timing_of(entry: SongEntry, chart: Chart) -> Timing:
    return chart.timing or entry.analysis.timing


def _summary(entry: SongEntry) -> dict:
    analysis = entry.analysis
    return {
        "id": entry.id, "name": entry.name, "status": entry.status,
        "progress": round(entry.progress, 3), "label": entry.label, "error": entry.error,
        "title": entry.title, "subtitle": entry.subtitle, "artist": entry.artist,
        "bpm": analysis.bpm if analysis else None,
        "duration": analysis.duration if analysis else None,
        "charts": [{"slot": slot, "meter": chart.meter} for slot, chart in entry.charts.items()],
        "exported_to": entry.exported_to,
        "source_path": str(entry.source_path) if entry.source_path else "",
        "source": "simfile" if entry.song else "audio",
        "has_audio": entry.has_audio, "edited": entry.edited, "exportable": entry.exportable,
        "voices": entry.voices,
    }


def _reading_dict(chart: Chart, timing: Timing, profile: Optional[parity.DoubleStepProfile] = None,
                  as_the_game: bool = False, physical: bool = False, physics_model: str = "v2") -> dict:
    """What depends on the player: the foot on each note, and the techniques that makes.

    ``as_the_game`` is the reading of ITGmania itself, with none of our corrections (the ENGINE profile)."""
    trajectory = None
    if physical:
        counts, rows, annotations, trajectory = physics.analyze(chart, timing, physics_model)
    elif as_the_game:
        counts, rows, annotations = parity.analyze_as_the_game(chart, timing)
    else:
        counts, rows, annotations = parity.analyze(chart, timing, profile=profile)
    feet = {}
    tech_rows = {}
    hold_switches = []
    for row, notes in zip(rows, annotations):
        feet[row.row] = _feet_of(row)
        if notes:
            tech_rows[row.row] = notes
        if row.ghost_tech:
            # The step back onto the hold, which has no note: its chart row, the held arrow, the foot and its techniques.
            held = next(c for c in range(4) if row.hold_mask & (1 << c))
            foot = "l" if row.columns[held] in (parity.LEFT_HEEL, parity.LEFT_TOE) else "r"
            hold_switches.append([row.ghost_row, held, foot, row.ghost_tech])
        for at, col, part, ghost in row.roll_ghosts:
            # A tap on a roll, which has no note either: the foot on it again, or the other one taking it (FS, SS, HS).
            hold_switches.append([at, col, _foot_of_part(part), ghost])
    hold_switches += _bracketed_hold_taps(rows, chart, hold_switches)
    hold_switches.sort(key=lambda step: step[0])
    return {
        **({"physics": trajectory} if physical else {}),
        "tech": {key: counts[key] for key in
                 ("crossovers", "full_crossovers", "half_crossovers", "footswitches", "sideswitches",
                  "kickswitches", "jacks", "brackets", "bracket_taps", "doublesteps", "holdswitches")},
        "feet": feet,
        "tech_rows": tech_rows,
        "hold_switches": hold_switches,
        "holds_let_go": _holds_let_go(rows, chart),
    }


_PHYSICS_KEPT = 32
_physics_readings: "dict[tuple, dict | physics.NoTrajectory]" = {}  # oldest first
_physics_guard = threading.Lock()
_physics_running: dict[tuple, threading.Lock] = {}


def _physics_reading(chart: Chart, timing: Timing, model: str) -> dict:
    """The Physics reading of a chart, computed once whoever asks: the search in the background or the editor.

    It takes from seconds to minutes. A second request for the same chart waits for the one under way instead
    of starting over, and a search without a solution is kept too: it would find none again."""
    key = (model, tuple(chart.sorted_rows()), chart.steps_type, timing.offset,
           *(tuple(map(tuple, getattr(timing, name))) for name in ("bpms", "stops", "delays", "warps", "fakes")))
    with _physics_guard:
        running = _physics_running.setdefault(key, threading.Lock())
    with running:
        with _physics_guard:
            known = _physics_readings.pop(key, None)
            if known is not None:
                _physics_readings[key] = known  # the most recent last
        if known is None:
            try:
                known = _reading_dict(chart, timing, physical=True, physics_model=model)
            except physics.NoTrajectory as error:
                known = error
            with _physics_guard:
                _physics_readings[key] = known
                while len(_physics_readings) > _PHYSICS_KEPT:
                    del _physics_readings[next(iter(_physics_readings))]
                _physics_running.pop(key, None)
    if isinstance(known, physics.NoTrajectory):
        raise physics.NoTrajectory(str(known))
    return known


# Under Physics, the feet of a song's charts are searched behind its opening, one chart at a time, in a thread of
# their own: the song opens at once, and the queue of the other songs doesn't wait either.
_physics_later: "queue.Queue[tuple[SongEntry, str, Chart]]" = queue.Queue()
_physics_turn = threading.Condition()
_physics_asked = [0]  # readings the editor is waiting for: the search in the background gives way to them


def _search_physics_later(entry: SongEntry, charts: dict[str, Chart]) -> None:
    """Under the Physics profile, search the feet of these charts in the background, for when the editor opens them."""
    if session.profile["profile"] == "physics":
        for slot, chart in charts.items():
            if chart.steps_type == "dance-single":
                _physics_later.put((entry, slot, chart))


@contextlib.contextmanager
def _asked_by_the_editor():
    """While the editor waits for a reading, the background search starts no other chart."""
    with _physics_turn:
        _physics_asked[0] += 1
    try:
        yield
    finally:
        with _physics_turn:
            _physics_asked[0] -= 1
            _physics_turn.notify_all()


def _physics_worker() -> None:
    while True:
        entry, slot, chart = _physics_later.get()
        with _physics_turn:
            _physics_turn.wait_for(lambda: not _physics_asked[0])
        # The viewer may have left Physics, removed the song or replaced this chart meanwhile.
        if (session.profile["profile"] != "physics" or session.songs.get(entry.id) is not entry
                or entry.charts.get(slot) is not chart):
            continue
        try:
            _physics_reading(chart, _timing_of(entry, chart), session.profile["physics_model"])
        except physics.NoTrajectory:
            pass  # kept with the reading: the editor shows it
        except Exception:  # the other profiles' readings stand without this one
            traceback.print_exc()


threading.Thread(target=_physics_worker, daemon=True).start()


def _bracketed_hold_taps(rows: list[parity.Row], chart: Chart, taps: list[list]) -> list[list]:
    """The same taps on the hold that the foot tapping a roll brackets with it: ``[row, held column, foot, []]``.

    A foot in a bracket on a hold and a roll presses both again at each tap of the roll: at measure 4 of Mermaid Island
    (Tachyon Alpha, Easy 16), Down held and Right rolled by the right foot from 2.75, its taps of Right are shown on
    Down as well."""
    heads: dict[int, int] = {}
    spans = []
    for at in sorted(chart.rows):
        for col, note in enumerate(chart.rows[at][:4]):
            if note in "24":
                heads[col] = (at, note)
            elif note == "3" and col in heads:
                head, kind = heads.pop(col)
                if kind == "2":
                    spans.append((head, at, col))
    starts = [row.row for row in rows]
    shown = []
    for at, col, foot, _ in taps:
        if not foot:
            continue
        before = rows[max(0, bisect.bisect_right(starts, at) - 1)]
        for head, tail, held in spans:
            if (held != col and head < at < tail and parity.bracketable(col, held)
                    and _foot_of_part(before.columns[held]) == foot):
                shown.append([at, held, foot, []])
    return shown


def _foot_of_part(part: int) -> str:
    """l or r for a heel or a toe, empty for no part."""
    return "l" if part in (parity.LEFT_HEEL, parity.LEFT_TOE) else "r" if part in (parity.RIGHT_HEEL, parity.RIGHT_TOE) else ""


def _holds_let_go(rows: list[parity.Row], chart: Chart) -> list[list[int]]:
    """The notes that the foot on a hold plays by letting go of it before its end: ``[row, held column]``, in order.

    A foot tapping beside its hold keeps it, as in a bracket tap. Not in a hold switch (HS): there it lets go of it
    for the note, and the other foot steps back onto the hold a gap later (``hold_switches``), or nobody does, the
    hold ending before (``parity._mark_hold_switches``). On Paradial Resonator (ITL Online 2026), measure 61, Right
    held by the right foot, Up, then Down with the right foot alone, the left foot stepping back onto Right; Down,
    then Up with the left foot alone, Right ending a 16th later. Read on the reading: the held arrow's part of the
    row before is the foot that plays this note, and on this row nobody holds it, or the other foot steps back onto
    it after the note. Not when the other foot takes the hold on the note's row (a footswitch out of a bracket),
    nor on the hold's tail row, where any foot leaves its hold for its next note."""
    tails = {(row, col) for row, line in chart.rows.items() for col, note in enumerate(line[:4]) if note == "3"}
    let_go = []
    for previous, row in zip(rows, rows[1:]):
        for col in range(4):
            foot = _foot_of_part(previous.columns[col])
            if not row.hold_mask & (1 << col) or not foot or (row.row, col) in tails:
                continue
            steps_back = row.ghost_row >= 0 or (row.roll_let_go and col == row.roll_col)
            if not (row.columns[col] == parity.NONE or (steps_back and _foot_of_part(row.columns[col]) != foot)):
                continue
            if any(row.note_mask & (1 << note) and _foot_of_part(row.columns[note]) == foot for note in range(4)):
                let_go.append([row.row, col])
    return let_go


def _report_dict(chart: Chart, timing: Timing, analysis: generate.SongAnalysis, rated: Optional[float] = None) -> dict:
    stats = metrics.chart_stats(chart, timing)
    if rated is None:
        rated = rating.predict_meter(chart, timing)
    return {
        "rated": round(rated, 2),
        "voice_share": generate.voice_share(analysis, chart),
        "stats": {
            "notes": stats.notes, "steps": stats.steps, "jumps": stats.jumps, "hands": stats.hands,
            "holds": stats.holds, "rolls": stats.rolls, "mines": stats.mines,
            "avg_nps": round(stats.avg_nps, 2), "peak_nps": round(stats.peak_nps, 2),
            "stream_measures": stats.stream_measures, "break_measures": stats.break_measures,
            "breakdown": stats.breakdown, "seconds": round(stats.seconds, 1),
        },
        "nps": [round(value, 2) for value in stats.nps],
        "per_measure": stats.per_measure,
        "theme_tech": metrics.theme_techniques(chart),
        "radar": metrics.radar_values(chart, timing, analysis.duration),
        **_reading_dict(chart, timing),
    }


def _feet_of(row: parity.Row) -> str:
    """One character per column: l/r for the foot on a note of this row."""
    return "".join((_foot_of_part(row.columns[column]) or "-") if row.note_mask & (1 << column) else "-"
                   for column in range(4))


def _chart_dict(entry: SongEntry, slot: str) -> dict:
    chart = entry.charts[slot]
    return {
        "slot": slot, "name": generate.SLOT_NAMES.get(chart.difficulty, slot), "meter": chart.meter,
        "description": chart.description, "credit": chart.credit,
        "rows": [[row, line] for row, line in chart.sorted_rows()],
        "report": entry.reports.get(slot, {}),
        "timing": _timing_dict(chart.timing) if chart.timing else None,
    }


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------
def _analysis_task(entry: SongEntry) -> Callable[[], None]:
    def run() -> None:
        entry.status, entry.label, entry.progress = "analyzing", "Analyse audio", 0.0

        def report(fraction: float, label: str) -> None:
            entry.progress, entry.label = fraction, label

        try:
            entry.analysis = generate.analyze_song(entry.path, report)
            entry.title = entry.title or entry.analysis.title
            entry.artist = entry.artist or entry.analysis.artist
            entry.status, entry.label, entry.progress = "ready", "Prête", 1.0
        except sf.LibsndfileError:
            entry.status, entry.label = "error", "Erreur d'analyse"
            entry.error = "Fichier audio illisible ou corrompu"
        except Exception as error:  # surface the failure in the queue
            traceback.print_exc()
            entry.status, entry.label, entry.error = "error", "Erreur d'analyse", str(error)

    return run


def _generation_task(entry: SongEntry, difficulties: list[DifficultyPayload], seed: int) -> Callable[[], None]:
    def run() -> None:
        if entry.analysis is None:
            entry.status, entry.label, entry.error = "error", "Analyse manquante", "Analyse manquante"
            return
        entry.status, entry.error = "generating", ""
        total = max(len(difficulties), 1)
        try:
            for index, wanted in enumerate(difficulties):
                def report(fraction: float, label: str, position: int = index, slot: str = wanted.slot) -> None:
                    entry.progress = (position + fraction) / total
                    entry.label = f"{generate.SLOT_NAMES.get(slot, slot)} : {label}"

                request = generate.ChartRequest(
                    slot=wanted.slot, meter=wanted.meter, stream=wanted.stream, speed=wanted.speed,
                    tech=wanted.tech, focus=wanted.focus,
                    seed=(wanted.seed if wanted.seed is not None else seed) + index * 101,
                    credit=entry.credit,
                )
                chart, report_data = generate.generate_chart(entry.analysis, request, report)
                entry.charts[wanted.slot] = chart
                entry.reports[wanted.slot] = _report_dict(chart, entry.analysis.timing, entry.analysis, report_data.rated)
                entry.reports[wanted.slot]["stream_flags"] = report_data.stream_flags
                _search_physics_later(entry, {wanted.slot: chart})
            entry.status, entry.label, entry.progress = "done", "Terminé", 1.0
        except Exception as error:  # surface the failure in the queue
            traceback.print_exc()
            entry.status, entry.label, entry.error = "error", "Erreur de génération", str(error)

    return run


def _simfile_task(entry: SongEntry, song: simfile.Song, audio_path: Optional[Path]) -> Callable[[], None]:
    def run() -> None:
        entry.status, entry.label, entry.progress = "analyzing", "Lecture de la chart", 0.0
        try:
            if not song.charts:
                if song.path is not None and song.path.is_file() and song.path.stat().st_size == 0:
                    raise ValueError(f"{song.path.name} est un fichier vide (0 octet) : il n'y a aucune chart à lire")
                raise ValueError("Ce fichier ne contient aucune chart")
            entry.analysis = generate.simfile_analysis(song, audio_path)
            # The analysis of the feet only knows the four panels of dance-single.
            singles = [chart for chart in song.charts if chart.steps_type == "dance-single"]
            if not singles:
                raise ValueError("Aucune chart dance-single dans ce fichier")
            charts: dict[str, Chart] = {}
            reports: dict[str, dict] = {}
            for index, chart in enumerate(singles):
                # A simfile can hold several charts of one difficulty, usually Edits.
                slot, number = chart.difficulty, 1
                while slot in charts:
                    number += 1
                    slot = f"{chart.difficulty}-{number}"
                entry.label = f"Analyse des pieds : {generate.SLOT_NAMES.get(chart.difficulty, slot)}"
                entry.progress = index / len(singles)
                reports[slot] = _report_dict(chart, song.chart_timing(chart), entry.analysis)
                charts[slot] = chart
            entry.charts, entry.reports = charts, reports
            _search_physics_later(entry, charts)
            entry.skipped_charts = len(song.charts) - len(singles)
            entry.status, entry.label, entry.progress = "done", entry.opened_label, 1.0
            if audio_path is not None and entry.analysis.waveform.size:
                # Behind whatever else was queued meanwhile: the charts of other songs come first.
                entry.separating_voices = True
                session.tasks.put(_voices_task(entry, audio_path))
        except Exception as error:  # surface the failure in the queue
            traceback.print_exc()
            entry.status, entry.label, entry.error = "error", "Chart illisible", str(error)

    return run


def _voices_task(entry: SongEntry, audio_path: Path) -> Callable[[], None]:
    """Separate the voices of an opened simfile: they only serve the display, so its charts don't wait for them."""
    def run() -> None:
        try:
            if session.songs.get(entry.id) is entry:  # not if the song was removed meanwhile
                generate.add_voices(entry.analysis, audio_path)
        except Exception:  # the charts stand without the voices
            traceback.print_exc()
        finally:
            entry.separating_voices = False

    return run


def _open_simfile(path: Path, source: Optional[Path] = None) -> SongEntry:
    """Queue a simfile for analysis.

    Its audio is copied to the session folder like any upload, so that originals are
    only ever read, and removing the song from the queue can't touch them.
    ``source`` is its real location, when known: uploads pass through a temporary folder.
    """
    song_id = uuid.uuid4().hex[:12]
    folder = session.upload_dir / song_id
    folder.mkdir(parents=True)
    entry = SongEntry(id=song_id, name=path.name, path=folder / path.name, credit="", source_path=source)
    session.songs[song_id] = entry
    session.order.append(song_id)
    try:
        song = simfile.load(path)
        music = simfile.find_music(song)
        if music is not None:
            entry.path = folder / music.name
            shutil.copy2(music, entry.path)
    except (OSError, ValueError) as error:
        entry.status, entry.label, entry.error = "error", "Chart illisible", str(error)
        return entry
    entry.song = song
    entry.has_audio = music is not None
    entry.title = song.title or path.stem
    entry.artist = song.artist
    entry.subtitle = song.tags.get("SUBTITLE", "")
    entry.credit = song.tags.get("CREDIT", "")
    session.tasks.put(_simfile_task(entry, song, entry.path if entry.has_audio else None))
    return entry


def _queue_audio(song_id: str, path: Path, source: Optional[Path] = None) -> SongEntry:
    entry = SongEntry(id=song_id, name=path.name, path=path, source_path=source)
    session.songs[song_id] = entry
    session.order.append(song_id)
    session.tasks.put(_analysis_task(entry))
    return entry


def _open_audio(source: Path) -> SongEntry:
    """Queue an audio file from disk, copied like an upload: originals are only ever read."""
    song_id = uuid.uuid4().hex[:12]
    folder = session.upload_dir / song_id
    folder.mkdir(parents=True)
    try:
        shutil.copy2(source, folder / source.name)
    except OSError as error:
        raise HTTPException(status_code=400, detail=f"{source.name} : {error}") from error
    return _queue_audio(song_id, folder / source.name, source)


def _preferred_simfiles(paths: list[Path]) -> list[Path]:
    """Folders often hold the same song twice: like the game, prefer the .ssc."""
    newer = {path.stem.lower() for path in paths if path.suffix.lower() == ".ssc"}
    return [path for path in paths if path.suffix.lower() == ".ssc"
            or (path.suffix.lower() == ".sm" and path.stem.lower() not in newer)]


def _opened(entries: list[SongEntry]) -> dict:
    return {"created": [entry.id for entry in entries],
            "without_audio": [entry.title or entry.name for entry in entries if not entry.has_audio]}


def _safe_name(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name).strip(" .")
    return cleaned or "Song"


def _export_target(entry: SongEntry, output_dir: Path) -> Path:
    name = _safe_name(entry.title or entry.path.stem)
    return output_dir / name / f"{name}.ssc"


def _export(entry: SongEntry, output_dir: Path) -> Path:
    if entry.analysis is None or not entry.charts:
        raise HTTPException(status_code=400, detail=f"{entry.name} : aucune chart à exporter")
    target = _export_target(entry, output_dir)
    folder = target.parent
    folder.mkdir(parents=True, exist_ok=True)
    music_name = _safe_name(entry.path.name)
    target_music = folder / music_name
    if entry.has_audio and entry.path.resolve() != target_music.resolve():
        shutil.copy2(entry.path, target_music)
    if entry.song is not None:
        song = entry.song
        song.tags["TITLE"] = entry.title
        song.tags["ARTIST"] = entry.artist
        song.tags["SUBTITLE"] = entry.subtitle
        if entry.has_audio:
            song.tags["MUSIC"] = music_name
        # Saving over a simfile can replace someone's work: the first version stays
        # next to it, under the extension the game itself uses for its backups.
        backup = target.with_name(f"{target.name}.old")
        if target.exists() and not backup.exists():
            shutil.copy2(target, backup)
    else:
        order = {name: i for i, name in enumerate(simfile.DIFFICULTIES)}
        charts = [entry.charts[slot] for slot in sorted(entry.charts, key=lambda s: order.get(s, 9))]
        song = generate.build_song(entry.analysis, charts)
        song.tags["TITLE"] = entry.title
        song.tags["ARTIST"] = entry.artist
        song.tags["SUBTITLE"] = entry.subtitle
        song.tags["MUSIC"] = music_name
        song.tags["CREDIT"] = entry.credit
    simfile.save(song, target)
    entry.exported_to = str(target)
    return target


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    return HTMLResponse((WEB_DIR / "index.html").read_text(encoding="utf-8"))


@app.get("/api/state")
def state() -> dict:
    return {"songs": [_summary(session.songs[i]) for i in session.order], "config": session.config,
            "itgmania_songs": str(ITGMANIA_SONGS) if ITGMANIA_SONGS.exists() else "",
            "library": library.summary()}


@app.post("/api/songs")
async def upload(files: list[UploadFile] = File(...)) -> dict:
    created, refused = [], []
    for upload_file in files:
        filename = Path(upload_file.filename or "song.ogg").name
        if Path(filename).suffix.lower() not in ACCEPTED_AUDIO:
            refused.append(filename)
            continue
        song_id = uuid.uuid4().hex[:12]
        folder = session.upload_dir / song_id
        folder.mkdir(parents=True)
        path = folder / filename
        await _save_upload(upload_file, path)
        _queue_audio(song_id, path)
        created.append(song_id)
    return {"created": created, "refused": refused}


async def _save_upload(upload_file: UploadFile, path: Path) -> None:
    with path.open("wb") as handle:
        while chunk := await upload_file.read(1 << 20):
            handle.write(chunk)


@app.post("/api/charts")
async def upload_charts(files: list[UploadFile] = File(...)) -> dict:
    """Open existing simfiles, sent along with the audio files of the same folder."""
    batch = session.upload_dir / f"batch_{uuid.uuid4().hex[:12]}"
    batch.mkdir(parents=True)
    try:
        saved: list[Path] = []
        refused: list[str] = []
        for upload_file in files:
            filename = Path(upload_file.filename or "").name
            if Path(filename).suffix.lower() not in ACCEPTED_AUDIO | simfile.SIMFILE_SUFFIXES or filename.startswith("._"):
                refused.append(filename)
                continue
            saved.append(batch / filename)
            await _save_upload(upload_file, saved[-1])
        simfiles = _preferred_simfiles(saved)
        if not simfiles:
            raise HTTPException(status_code=400, detail="Aucun fichier .ssc ou .sm reçu")
        return _opened([_open_simfile(path) for path in simfiles]) | {"refused": refused}
    finally:
        shutil.rmtree(batch, ignore_errors=True)


def _pick_files(title: str, patterns: tuple[str, str], start: str) -> list[Path]:
    """Ask for files with the system's file dialog.

    Unlike a browser, it gives their real location, so a simfile's audio comes with it.
    """
    output = _run_picker(_FILE_PICKER, [title, patterns, start], "déposez le dossier de la chanson")
    return [Path(name) for name in json.loads(output)]  # a dialog that was cancelled can give ""


def _run_picker(script: str, arguments: list, fallback: str) -> str:
    try:
        result = subprocess.run(
            [sys.executable, "-c", script, json.dumps(arguments)],
            capture_output=True, encoding="utf-8", check=True,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"}, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.CalledProcessError) as error:
        traceback.print_exc()
        raise HTTPException(status_code=501, detail=f"Sélecteur indisponible : {fallback}") from error
    return result.stdout


def _pick_folder(title: str, start: str) -> Optional[Path]:
    """Ask for a folder with the system's dialog; ``None`` if it was cancelled."""
    chosen = json.loads(_run_picker(_FOLDER_PICKER, [title, start], "saisissez le chemin du dossier"))
    return Path(chosen) if chosen else None


@app.post("/api/charts/browse")
def browse_chart() -> dict:
    """The button that opens existing simfiles."""
    start = session.config.get("chart_dir") or (str(ITGMANIA_SONGS) if ITGMANIA_SONGS.exists() else "")
    chosen = _pick_files("Ouvrir une chart à analyser", ("Simfiles", "*.ssc *.sm"), start)
    for path in chosen:
        if path.suffix.lower() not in simfile.SIMFILE_SUFFIXES:
            raise HTTPException(status_code=400, detail=f"{path.name} n'est pas un fichier .ssc ou .sm")
    if not chosen:
        return _opened([])
    session.config["chart_dir"] = str(chosen[0].parent.parent)  # next time, open on the same pack
    session.save_config()
    return _opened([_open_simfile(path, source=path) for path in _preferred_simfiles(chosen)])


@app.post("/api/songs/browse")
def browse_songs() -> dict:
    """The click on the drop zone: the same files as a drop, but with their location."""
    suffixes = sorted(ACCEPTED_AUDIO | simfile.SIMFILE_SUFFIXES)
    patterns = ("Chansons et charts", " ".join(f"*{suffix}" for suffix in suffixes))
    chosen = _pick_files("Ouvrir des chansons", patterns, session.config.get("song_dir") or session.config.get("chart_dir") or "")
    if not chosen:
        return _opened([])
    session.config["song_dir"] = str(chosen[0].parent)
    session.save_config()
    # As with an upload, a simfile's audio is found with it.
    simfiles = _preferred_simfiles(chosen)
    if simfiles:
        return _opened([_open_simfile(path, source=path) for path in simfiles])
    for path in chosen:
        if path.suffix.lower() not in ACCEPTED_AUDIO:
            raise HTTPException(status_code=400, detail=f"{path.name} n'est ni un fichier audio, ni un .ssc, ni un .sm")
    return _opened([_open_audio(path) for path in chosen])


# ---------------------------------------------------------------------------
# Library: the reference Songs folder
# ---------------------------------------------------------------------------
def _use_library(path: Path) -> dict:
    if not path.is_dir():
        raise HTTPException(status_code=400, detail=f"Dossier introuvable : {path}")
    session.config["songs_dir"] = str(path)
    session.save_config()
    library.scan(path)
    return library.summary()


@app.get("/api/library")
def library_listing() -> dict:
    return library.listing()


@app.post("/api/library/root")
def library_set_root(payload: LibraryRootPayload) -> dict:
    """Choose the reference folder (an empty path forgets it) and read it in the background."""
    wanted = payload.path.strip().strip('"')
    if not wanted:
        session.config.pop("songs_dir", None)
        session.save_config()
        library.scan("")
        return library.summary()
    return _use_library(Path(wanted))


@app.post("/api/library/browse")
def library_browse() -> dict:
    start = session.config.get("songs_dir") or (str(ITGMANIA_SONGS) if ITGMANIA_SONGS.exists() else "")
    chosen = _pick_folder("Choisir le dossier SONGS de référence", start)
    return _use_library(chosen) if chosen else library.summary()


@app.post("/api/library/rescan")
def library_rescan() -> dict:
    if not session.config.get("songs_dir"):
        raise HTTPException(status_code=400, detail="Aucun dossier SONGS choisi")
    return _use_library(Path(session.config["songs_dir"]))


@app.post("/api/library/open")
def library_open(payload: LibraryOpenPayload) -> dict:
    """Bring a song of the library into the work zone, once: asking again selects it."""
    item = library.get(payload.id)
    if item is None:
        raise HTTPException(status_code=404, detail="Chanson inconnue de la bibliothèque : relancez la lecture du dossier")
    path = Path(item["simfile"])
    for entry in session.songs.values():
        if entry.source_path is not None and os.path.normcase(str(entry.source_path)) == os.path.normcase(str(path)):
            return {**_opened([]), "created": [entry.id], "existing": True}
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"{path.name} n'est plus à cet endroit : relancez la lecture du dossier")
    if not item["charts"]:
        raise HTTPException(status_code=400, detail=f"{item['title']} n'a aucune chart dance-single")
    return _opened([_open_simfile(path, source=path)]) | {"existing": False}


@app.delete("/api/songs/{song_id}")
def delete_song(song_id: str) -> dict:
    session.get(song_id)
    session.order.remove(song_id)
    del session.songs[song_id]
    shutil.rmtree(session.upload_dir / song_id, ignore_errors=True)
    return {"ok": True}


@app.get("/api/songs/{song_id}")
def song_detail(song_id: str) -> dict:
    entry = session.get(song_id)
    analysis = entry.analysis
    result = _summary(entry)
    if analysis is not None:
        result["analysis"] = {
            "timing": _timing_dict(analysis.timing),
            "confidence": round(analysis.tempo_confidence, 3),
            "candidates": analysis.tempo_candidates[:5],
            "silences": analysis.silences,
            "first_sound": analysis.first_sound,
            "last_sound": analysis.last_sound,
            "sample_start": analysis.sample_start,
            "natural_meter": round(analysis.natural_meter, 1),
            "sections": [asdict(section) for section in analysis.sections],
            "waveform": [round(float(v), 3) for v in analysis.waveform],
            "flux": [round(float(v), 3) for v in analysis.flux_curve],
            "repeat_of": [int(v) for v in analysis.repeat_of],
            "voices": generate.voice_summary(analysis),
        }
        result["credit"] = entry.credit
        result["chart_data"] = {slot: _chart_dict(entry, slot) for slot in entry.charts}
    if entry.song is not None:
        result["music"] = entry.song.music
        result["skipped_charts"] = entry.skipped_charts
    return result


@app.get("/api/songs/{song_id}/audio")
def song_audio(song_id: str) -> FileResponse:
    entry = session.get(song_id)
    if not entry.has_audio:
        raise HTTPException(status_code=404, detail="Pas d'audio pour cette chart")
    return FileResponse(entry.path)


@app.post("/api/generate")
def start_generation(payload: GeneratePayload) -> dict:
    if not payload.difficulties:
        raise HTTPException(status_code=400, detail="Aucune difficulté sélectionnée")
    started = []
    for song_id in payload.song_ids:
        entry = session.get(song_id)
        if entry.status in ("error",) and entry.analysis is None:
            continue
        if entry.song is not None:
            continue  # an opened chart is there to be inspected, not replaced
        entry.status, entry.label, entry.progress = "pending", "En file d'attente", 0.0
        session.tasks.put(_generation_task(entry, payload.difficulties, payload.seed))
        started.append(song_id)
    return {"started": started}


@app.post("/api/songs/{song_id}/timing")
def change_timing(song_id: str, payload: TimingPayload) -> dict:
    entry = session.get(song_id)
    if entry.analysis is None:
        raise HTTPException(status_code=400, detail="Analyse en cours")
    current = entry.analysis.timing
    if payload.bpm is not None and payload.bpm <= 0:
        raise HTTPException(status_code=400, detail="BPM invalide")
    bpms = current.bpms
    if payload.bpms:
        bpms = [(float(a), float(b)) for a, b in payload.bpms]
    elif payload.bpm is not None:
        bpms = [(0.0, float(payload.bpm))]
    offset = current.offset if payload.offset is None else float(payload.offset)
    timing = Timing(offset=offset, bpms=bpms, stops=current.stops, delays=current.delays, warps=current.warps,
                    fakes=current.fakes)

    only_offset = bpms == current.bpms
    opened = entry.song is not None
    changed = not only_offset or offset != current.offset
    entry.status, entry.label = "analyzing", "Recalage de la grille"

    def run() -> None:
        try:
            if opened:
                # Nothing was derived from this timing but the voices: the file's grid simply moves.
                entry.analysis.timing = entry.song.timing = timing
                generate.rescore(entry.analysis)
                entry.edited = entry.edited or changed
            else:
                entry.analysis = generate.reanalyze_with_timing(entry.analysis, timing)
            if only_offset or opened:
                # Notes keep their rows: only their timing moved.
                for slot, chart in entry.charts.items():
                    entry.reports[slot] = _report_dict(chart, _timing_of(entry, chart), entry.analysis) | {
                        "stream_flags": entry.reports.get(slot, {}).get("stream_flags", [])}
                _search_physics_later(entry, entry.charts)
            else:
                # Rows no longer mean the same thing: charts must be regenerated.
                entry.charts.clear()
                entry.reports.clear()
            entry.status = "done" if entry.charts else "ready"
            entry.label = entry.opened_label if opened else "Grille recalée"
        except Exception as error:  # surface the failure in the queue
            traceback.print_exc()
            entry.status, entry.label, entry.error = "error", "Erreur de recalage", str(error)

    session.tasks.put(run)
    return {"ok": True, "charts_kept": only_offset or opened}


@app.put("/api/songs/{song_id}/charts/{slot}")
def update_chart(song_id: str, slot: str, payload: ChartPayload) -> dict:
    entry = session.get(song_id)
    if entry.analysis is None:
        raise HTTPException(status_code=400, detail="Analyse manquante")
    chart = entry.charts.get(slot)
    if chart is None:
        if entry.song is not None:
            raise HTTPException(status_code=404, detail="Chart inconnue")
        chart = Chart(difficulty=slot, credit=entry.credit)
        entry.charts[slot] = chart
    rows: dict[int, str] = {}
    for row, line in payload.rows:
        line = str(line)
        if len(line) == 4 and set(line) <= set("01234MFLK") and line != "0000":
            rows[int(row)] = line
    chart.rows = rows
    chart.raw_notes = ""  # the notes as read no longer stand
    entry.edited = True
    if payload.meter is not None:
        chart.meter = int(payload.meter)
    if payload.description is not None:
        chart.description = payload.description
    timing = _timing_of(entry, chart)
    chart.radar = metrics.format_radar(metrics.radar_values(chart, timing, entry.analysis.duration))
    previous = entry.reports.get(slot, {})
    entry.reports[slot] = _report_dict(chart, timing, entry.analysis) | {
        "stream_flags": previous.get("stream_flags", [])}
    return {"report": entry.reports[slot], "meter": chart.meter}


@app.post("/api/songs/{song_id}/charts/{slot}/reading")
def chart_reading(song_id: str, slot: str, payload: ReadingPayload) -> dict:
    """The feet and techniques of a chart for a player profile. Saved reports keep the reference one."""
    entry = session.get(song_id)
    chart = entry.charts.get(slot)
    if chart is None or entry.analysis is None:
        raise HTTPException(status_code=404, detail="Chart inconnue")
    _remember_profile(payload)
    if payload.profile == "physics":
        try:
            with _asked_by_the_editor():
                return _physics_reading(chart, _timing_of(entry, chart), payload.physics_model)
        except physics.NoTrajectory as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
    profile = parity.DoubleStepProfile(payload.ds_bpm_min, payload.ja_bpm_max) if payload.profile == "double_step" else None
    return _reading_dict(chart, _timing_of(entry, chart), profile, as_the_game=payload.profile == "engine")


def _remember_profile(payload: ReadingPayload) -> None:
    session.profile = {"profile": payload.profile, "physics_model": payload.physics_model}


@app.post("/api/profile")
def set_profile(payload: ReadingPayload) -> dict:
    """The viewer's player profile: under Physics, the feet of the charts opened from now on are searched behind them."""
    _remember_profile(payload)
    return session.profile


@app.delete("/api/songs/{song_id}/charts/{slot}")
def delete_chart(song_id: str, slot: str) -> dict:
    entry = session.get(song_id)
    chart = entry.charts.pop(slot, None)
    entry.reports.pop(slot, None)
    if entry.song is not None and chart is not None:
        entry.song.charts = [other for other in entry.song.charts if other is not chart]
        entry.edited = True
    return {"ok": True}


@app.post("/api/songs/{song_id}/metadata")
def change_metadata(song_id: str, payload: MetadataPayload) -> dict:
    entry = session.get(song_id)
    if payload.title is not None:
        entry.title = payload.title
    if payload.artist is not None:
        entry.artist = payload.artist
    if payload.subtitle is not None:
        entry.subtitle = payload.subtitle
    if payload.credit is not None:
        if payload.slot is not None:
            if payload.slot not in entry.charts:
                raise HTTPException(status_code=404, detail="Chart inconnue")
            entry.charts[payload.slot].credit = payload.credit
        else:
            entry.credit = payload.credit
            for chart in entry.charts.values():
                chart.credit = payload.credit
    if entry.song is not None:
        entry.edited = True
    return {"ok": True}


@app.post("/api/export")
def export_songs(payload: ExportPayload) -> dict:
    output = Path(payload.output_dir or session.config["output_dir"])
    ids = payload.song_ids or [i for i in session.order if session.songs[i].exportable]
    written = []
    errors = []
    targets = set()
    for song_id in ids:
        entry = session.get(song_id)
        # A generated song and the existing chart of that song easily share a title.
        target = _export_target(entry, output)
        if target in targets:
            errors.append(f"{entry.name} : non enregistrée, une autre chanson de la liste porte le même titre. Changez son titre.")
            continue
        targets.add(target)
        try:
            written.append(str(_export(entry, output)))
            if not entry.has_audio:
                errors.append(f"{entry.name} : enregistrée sans audio, à placer à côté du .ssc")
        except (OSError, HTTPException) as error:
            errors.append(f"{entry.name} : {getattr(error, 'detail', error)}")
    return {"written": written, "errors": errors}


@app.post("/api/estimate")
def estimate(payload: EstimatePayload) -> dict:
    """What each setting will mean for this song: live feedback for the sliders."""
    analysis = None
    if payload.song_id and payload.song_id in session.songs and session.songs[payload.song_id].song is None:
        analysis = session.songs[payload.song_id].analysis
    natural = analysis.natural_meter if analysis else 11.0
    bpm = analysis.bpm if analysis else 140.0
    results = {}
    for wanted in payload.difficulties:
        meter = wanted.meter if wanted.meter is not None else generate.auto_meter_for_slot(wanted.slot, natural)
        request = generate.ChartRequest(slot=wanted.slot, meter=meter, stream=wanted.stream,
                                        speed=wanted.speed, tech=wanted.tech)
        limits = generate.compute_limits(meter, request, bpm)
        tech = generate.tech_targets(meter, wanted.tech)
        stream_percent = round(limits.stream_share * 100)
        calm_percent = None
        if analysis is not None and analysis.measure_x is not None:
            # With a song loaded, this is what the music itself allows.
            plan = generate.plan_measures(analysis, meter, request, 1.0, limits)
            played = plan.budget > 0
            if played.any():
                stream_percent = round(100.0 * float(plan.stream[played].mean()))
                calm = np.resize(analysis.calm, played.size)
                calm_percent = round(100.0 * float(calm[played].mean()))
        results[wanted.slot] = {
            "meter": meter,
            "target_nps": round(limits.target_nps, 1),
            "max_nps": round(limits.max_nps, 1),
            "stream_percent": stream_percent,
            "calm_percent": calm_percent,
            "stream_note": {1: "noires", 2: "croches", 4: "doubles"}.get(limits.unit, ""),
            "tech_per_100": round(tech.crossovers + tech.footswitches + tech.sideswitches
                                  + tech.jacks + tech.brackets + tech.doublesteps, 1),
            "bursts": meter >= 8 and (wanted.speed is None or wanted.speed > 0.2),
            "focus": wanted.focus,
        }
    return {"natural_meter": round(natural, 1), "bpm": bpm, "results": results}


def _nearest_folder(path: Path) -> Path:
    """The folder itself, or the closest parent that exists."""
    for candidate in (path, *path.parents):
        if candidate.is_dir():
            return candidate
    raise HTTPException(status_code=404, detail=f"Dossier introuvable : {path}")


def _show(path: Path) -> None:
    try:
        desktop.show(path)
    except OSError as error:
        raise HTTPException(status_code=500, detail=f"Impossible d'ouvrir l'Explorateur : {error}") from error


@app.post("/api/open_folder")
def open_folder(payload: ConfigPayload) -> dict:
    """Show the output folder, or where it will go if nothing was saved there yet."""
    wanted = Path(payload.output_dir or session.config["output_dir"])
    folder = _nearest_folder(wanted)
    _show(folder)
    return {"opened": str(folder), "exists": folder == wanted}


@app.post("/api/songs/{song_id}/reveal")
def reveal_source(song_id: str) -> dict:
    """Show the file a song was loaded from, or what's left of its folder if it moved."""
    source = session.get(song_id).source_path
    if source is None:
        raise HTTPException(status_code=404, detail="Emplacement inconnu : ce fichier a été déposé dans la fenêtre")
    if source.is_file():
        _show(source)
        return {"opened": str(source), "exists": True}
    folder = _nearest_folder(source.parent)
    _show(folder)
    return {"opened": str(folder), "exists": False}


@app.post("/api/config")
def set_config(payload: ConfigPayload) -> dict:
    session.config["output_dir"] = payload.output_dir
    session.save_config()
    return session.config


class _RevalidatedStaticFiles(StaticFiles):
    """The interface's files, which the browser must check with the server before each use.

    Without a Cache-Control header the browser guesses how long a file stays fresh from its age, and the app
    window keeps its profile from one launch to the next: after an edit, an old module could be reused next to
    a new one that imports a name the old one lacks (robot3d.js's STYLE from dancer.js). With ``no-cache``, an
    unchanged file costs a 304.
    """

    def file_response(self, *args: Any, **kwargs: Any):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/static", _RevalidatedStaticFiles(directory=str(WEB_DIR)), name="static")
