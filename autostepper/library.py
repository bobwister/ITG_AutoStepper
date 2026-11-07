"""The song library: a reference ``Songs`` folder, scanned for its packs and songs.

Only the header of each simfile is read (titles, artist, the list of charts), never
the notes, so that a folder of thousands of songs is listed in seconds. Nothing in
the folder is modified: a song is only opened from here, copied like any other file.
"""
from __future__ import annotations

import hashlib
import os
import re
import threading
from pathlib import Path
from typing import Optional

from . import simfile

ROOT_PACK = "(racine)"
SINGLES = "dance-single"

_COMMENT = re.compile(r"//[^\n]*")
_FIRST_CHART = re.compile(r"#NOTEDATA\s*:|#NOTES\s*:", re.IGNORECASE)
_SM_CHART = re.compile(r"#NOTES\s*:\s*([^:;]*):([^:;]*):([^:;]*):([^:;]*):", re.IGNORECASE)
_SSC_CHART = re.compile(r"#NOTEDATA\s*:", re.IGNORECASE)
_HEADER_TAGS = ("TITLE", "SUBTITLE", "ARTIST", "TITLETRANSLIT", "SUBTITLETRANSLIT", "ARTISTTRANSLIT")


def _tag(text: str, name: str) -> str:
    match = re.search(rf"#{name}\s*:((?:\\.|[^;\\])*);", text, re.IGNORECASE | re.DOTALL)
    return re.sub(r"\\(.)", r"\1", match.group(1)).strip() if match else ""


def _meter(value: str) -> int:
    try:
        return int(float(value.strip()))
    except ValueError:
        return 0


def read_header(path: Path) -> dict:
    """Titles and charts of a simfile, without parsing its notes."""
    text = _COMMENT.sub("", simfile._read_text(path))
    first = _FIRST_CHART.search(text)
    header = text[:first.start()] if first else text
    result = {name.lower(): _tag(header, name) for name in _HEADER_TAGS}
    charts: list[dict] = []
    if path.suffix.lower() == ".ssc":
        parts = _SSC_CHART.split(text)[1:]
        for part in parts:
            if _tag(part, "STEPSTYPE").lower() == SINGLES:
                charts.append({"difficulty": simfile.normalize_difficulty(_tag(part, "DIFFICULTY")),
                               "meter": _meter(_tag(part, "METER"))})
    else:
        for steps_type, _, difficulty, meter in _SM_CHART.findall(text):
            if steps_type.strip().lower() == SINGLES:
                charts.append({"difficulty": simfile.normalize_difficulty(difficulty), "meter": _meter(meter)})
    order = {name: index for index, name in enumerate(simfile.DIFFICULTIES)}
    charts.sort(key=lambda chart: (order.get(chart["difficulty"], 9), chart["meter"]))
    result["charts"] = charts
    return result


def song_id(root: Path, folder: Path) -> str:
    """Stable from one scan to the next, so that the interface keeps its place."""
    relative = folder.relative_to(root).as_posix().casefold()
    return hashlib.sha1(relative.encode("utf-8")).hexdigest()[:12]


def preferred_simfile(names: list[str]) -> Optional[str]:
    """Like the game, a folder holding a .ssc and a .sm of one song uses the .ssc."""
    usable = sorted(name for name in names
                    if Path(name).suffix.lower() in simfile.SIMFILE_SUFFIXES and not name.startswith("._"))
    for suffix in (".ssc", ".sm"):
        for name in usable:
            if name.lower().endswith(suffix):
                return name
    return None


def _skipped(name: str) -> bool:
    return name.startswith((".", "$"))


class Library:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.root = ""
        self.status = "idle"      # idle, scanning, ready, error
        self.error = ""
        self.scanned = 0
        self.version = 0          # changes whenever the list does: the interface fetches it then
        self.songs: list[dict] = []
        self._by_id: dict[str, dict] = {}
        self._token = 0

    # ------------------------------------------------------------------ state
    def summary(self) -> dict:
        with self.lock:
            return {"root": self.root, "status": self.status, "error": self.error,
                    "scanned": self.scanned, "count": len(self.songs), "version": self.version}

    def listing(self) -> dict:
        with self.lock:
            return {**{"root": self.root, "version": self.version}, "songs": list(self.songs)}

    def get(self, key: str) -> Optional[dict]:
        with self.lock:
            return self._by_id.get(key)

    # ------------------------------------------------------------------ scanning
    def scan(self, root: str | Path) -> None:
        """Start reading a folder in the background. A scan under way is abandoned."""
        with self.lock:
            self._token += 1
            token = self._token
            self.root, self.status, self.error, self.scanned = str(root), "scanning", "", 0
            if not str(root):
                self.status = "idle"
                self.songs, self._by_id = [], {}
                self.version += 1
                return
        threading.Thread(target=self.scan_now, args=(root, token), daemon=True).start()

    def scan_now(self, root: str | Path, token: Optional[int] = None) -> None:
        """Read a folder in this thread. ``token`` ties it to a ``scan`` it may be replaced by."""
        base = Path(root)
        if token is None:
            with self.lock:
                self._token += 1
                token = self._token
                self.root, self.status, self.error, self.scanned = str(base), "scanning", "", 0
        songs: list[dict] = []

        def current() -> bool:
            return token == self._token

        if not base.is_dir():
            self._finish(token, [], f"Dossier introuvable : {base}")
            return
        try:
            for folder, names in self._song_folders(base, current):
                header = self._read(base, folder, names)
                if header is not None:
                    songs.append(header)
                    self.scanned = len(songs)
        except OSError as error:
            self._finish(token, songs, str(error))
            return
        if current():
            self._finish(token, songs, "")

    def _finish(self, token: int, songs: list[dict], error: str) -> None:
        with self.lock:
            if token != self._token:
                return  # another scan took over
            self.songs = sorted(songs, key=lambda s: (s["pack"].casefold(), s["title"].casefold()))
            self._by_id = {song["id"]: song for song in self.songs}
            self.status, self.error = ("error" if error else "ready"), error
            self.version += 1

    @staticmethod
    def _song_folders(base: Path, current):
        for dirpath, dirnames, filenames in os.walk(base):
            if not current():
                return
            dirnames[:] = sorted(name for name in dirnames if not _skipped(name))
            name = preferred_simfile(filenames)
            if name is not None:
                dirnames[:] = []  # a song folder holds no further songs
                yield Path(dirpath), [name]

    @staticmethod
    def _read(base: Path, folder: Path, names: list[str]) -> Optional[dict]:
        path = folder / names[0]
        try:
            header = read_header(path)
            modified = path.stat().st_mtime
        except OSError:
            return None  # unreadable now, and it wouldn't open later either
        parents = folder.relative_to(base).parts[:-1]
        return {
            "id": song_id(base, folder),
            "title": header["title"] or folder.name,
            "subtitle": header["subtitle"],
            "artist": header["artist"],
            "alt": " ".join(filter(None, (header["titletranslit"], header["subtitletranslit"], header["artisttranslit"]))),
            "pack": " / ".join(parents) or ROOT_PACK,
            "folder": folder.name,
            "simfile": str(path),
            "format": path.suffix.lower().lstrip("."),
            "charts": header["charts"],
            "modified": modified,
        }
