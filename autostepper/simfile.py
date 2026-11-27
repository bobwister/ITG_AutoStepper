"""Read and write StepMania simfiles (.ssc and .sm).

Rows follow the engine's convention: 48 rows per beat, 192 per measure in 4/4.
A chart stores its note data as ``{row: "1000"}``, one character per column:

    0 empty   1 tap   2 hold head   3 hold/roll tail   4 roll head
    M mine    F fake  L lift        K keysound (ignored by the game logic)

``#OFFSET`` is the engine's value: beat 0 happens at ``-offset`` seconds.
"""
from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Iterator, Optional

ROWS_PER_BEAT = 48
ROWS_PER_MEASURE = 192
MEASURE_DIVISORS = (4, 8, 12, 16, 24, 32, 48, 64, 96, 192)

# Slots of the game, in engine order. "Challenge" is shown as "Expert" in themes.
DIFFICULTIES = ("Beginner", "Easy", "Medium", "Hard", "Challenge", "Edit")
_DIFFICULTY_ALIASES = {
    "beginner": "Beginner", "novice": "Beginner",
    "easy": "Easy", "basic": "Easy", "light": "Easy",
    "medium": "Medium", "another": "Medium", "trick": "Medium", "standard": "Medium", "difficult": "Medium",
    "hard": "Hard", "ssr": "Hard", "maniac": "Hard", "heavy": "Hard",
    "challenge": "Challenge", "expert": "Challenge", "oni": "Challenge", "smaniac": "Challenge",
    "edit": "Edit",
}

_NOTE_SANITIZER = re.compile(r"\{[^}]*\}|\[[^\]]*\]|<[^>]*>")

AUDIO_SUFFIXES = {".ogg", ".oga", ".mp3", ".wav", ".flac"}
SIMFILE_SUFFIXES = {".ssc", ".sm"}

# Free text at the top of a .ssc, where ":;#\" are escaped with a backslash.
_TEXT_TAGS = ("TITLE", "SUBTITLE", "ARTIST", "TITLETRANSLIT", "SUBTITLETRANSLIT", "ARTISTTRANSLIT", "GENRE", "ORIGIN",
              "CREDIT", "BANNER", "BACKGROUND", "PREVIEWVID", "JACKET", "CDIMAGE", "DISCIMAGE", "LYRICSPATH", "CDTITLE",
              "MUSIC")
# Tags of a chart with a field of their own in Chart: anything else goes to extra_tags.
_CHART_TAGS = {"NOTEDATA", "CHARTNAME", "STEPSTYPE", "DESCRIPTION", "CHARTSTYLE", "DIFFICULTY", "METER", "RADARVALUES",
               "CREDIT", "NOTES", "NOTES2"}
# Tags dumps() writes on its own: anything else in Song.tags is written back as it was read.
_SONG_TAGS = {*_TEXT_TAGS, "VERSION", "OFFSET", "SAMPLESTART", "SAMPLELENGTH", "SELECTABLE", "BPMS", "STOPS", "FREEZES",
              "DELAYS", "WARPS", "TIMESIGNATURES", "TICKCOUNTS", "COMBOS", "SPEEDS", "SCROLLS", "FAKES", "LABELS",
              "BGCHANGES", "KEYSOUNDS", "ATTACKS", *_CHART_TAGS}


def normalize_difficulty(name: str) -> str:
    """Map a difficulty string from any simfile to the engine's name."""
    return _DIFFICULTY_ALIASES.get(name.strip().lower(), "Edit")


# ---------------------------------------------------------------------------
# Timing
# ---------------------------------------------------------------------------
class Timing:
    """Beat <-> second conversion honouring BPMs, stops, delays and warps."""

    def __init__(
        self,
        offset: float = 0.0,
        bpms: Optional[Iterable[tuple[float, float]]] = None,
        stops: Optional[Iterable[tuple[float, float]]] = None,
        delays: Optional[Iterable[tuple[float, float]]] = None,
        warps: Optional[Iterable[tuple[float, float]]] = None,
        fakes: Optional[Iterable[tuple[float, float]]] = None,
    ) -> None:
        self.offset = float(offset)
        self.bpms = sorted(bpms) if bpms else [(0.0, 120.0)]
        self.stops = sorted(stops or [])
        self.delays = sorted(delays or [])
        self.warps = sorted(warps or [])
        self.fakes = sorted(fakes or [])
        self._build()

    def _build(self) -> None:
        stop_at: dict[float, float] = {}
        for beat, seconds in self.stops:
            stop_at[beat] = stop_at.get(beat, 0.0) + seconds
        delay_at: dict[float, float] = {}
        for beat, seconds in self.delays:
            delay_at[beat] = delay_at.get(beat, 0.0) + seconds

        knots = {0.0}
        knots.update(b for b, _ in self.bpms)
        knots.update(stop_at)
        knots.update(delay_at)
        for beat, length in self.warps:
            knots.add(beat)
            knots.add(beat + length)
        ordered = sorted(knots)

        first_bpm = self.bpms[0][1]
        self._lead_spb = 60.0 / first_bpm if first_bpm > 0 else 0.0

        def spb_at(beat: float) -> float:
            bpm = first_bpm
            for b, value in self.bpms:
                if b <= beat:
                    bpm = value
                else:
                    break
            if bpm <= 0:
                return 0.0  # negative BPM segments behave like warps in the game
            for start, length in self.warps:
                if start <= beat < start + length:
                    return 0.0
            return 60.0 / bpm

        self._beats: list[float] = []
        self._note_time: list[float] = []  # time a note exactly on the knot is hit
        self._post_time: list[float] = []  # time scrolling resumes after the knot
        self._spb: list[float] = []

        now = -self.offset
        previous = 0.0
        for beat in ordered:
            if beat < 0:
                continue
            if self._spb:
                now += (beat - previous) * self._spb[-1]
            note_time = now + delay_at.get(beat, 0.0)
            now = note_time + stop_at.get(beat, 0.0)
            self._beats.append(beat)
            self._note_time.append(note_time)
            self._post_time.append(now)
            self._spb.append(spb_at(beat))
            previous = beat

    def beat_to_sec(self, beat: float) -> float:
        index = bisect_right(self._beats, beat) - 1
        if index < 0:
            return -self.offset + beat * self._lead_spb
        if beat == self._beats[index]:
            return self._note_time[index]
        return self._post_time[index] + (beat - self._beats[index]) * self._spb[index]

    def row_to_sec(self, row: int) -> float:
        return self.beat_to_sec(row / ROWS_PER_BEAT)

    def sec_to_beat(self, seconds: float) -> float:
        if seconds < self._note_time[0]:
            return (seconds + self.offset) / self._lead_spb if self._lead_spb else 0.0
        index = bisect_right(self._note_time, seconds) - 1
        # Inside a stop the scroll is frozen on the knot.
        if seconds <= self._post_time[index]:
            return self._beats[index]
        spb = self._spb[index]
        if spb <= 0:
            return self._beats[index]
        return self._beats[index] + (seconds - self._post_time[index]) / spb

    def is_fake_row(self, row: int) -> bool:
        """True for a row the game doesn't judge: in a #FAKES segment, or warped over (``is_warped_row``)."""
        return self.in_fake_segment(row) or self.is_warped_row(row)

    def in_fake_segment(self, row: int) -> bool:
        """True for a row in a #FAKES segment. The game's step parity leaves only those out: its #TECHCOUNTS
        read the notes of a warp as steps all the same, on the same second (``analyze_as_the_game``)."""
        beat = row / ROWS_PER_BEAT
        return any(start <= beat < start + length for start, length in self.fakes)

    def is_warped_row(self, row: int) -> bool:
        """True for a row a warp skips over, whose notes the game doesn't judge (``TimingData::IsWarpAtRow``).

        A warp covers its own start row, up to its end excluded. A row with a stop or a delay of its own inside
        a warp is still judged (stop, warp, stop... gimmicks). The notes of a warp all fall on the same second,
        which no foot could play: they are decoration, like fakes (APT. #jesusclub Remix, beats 15 to 47)."""
        beat = row / ROWS_PER_BEAT
        if not any(start <= beat < start + length for start, length in self.warps):
            return False
        return not any(at == beat and seconds for at, seconds in (*self.stops, *self.delays))

    def is_constant_bpm(self) -> bool:
        return len({round(b, 3) for _, b in self.bpms}) == 1

    def display_bpm(self) -> tuple[float, float]:
        values = [b for _, b in self.bpms if b > 0] or [120.0]
        return min(values), max(values)

    def has_gimmicks(self) -> bool:
        """True for warps, negative BPMs and stops that act as rhythm tricks."""
        return bool(self.warps) or any(b <= 0 for _, b in self.bpms)


# ---------------------------------------------------------------------------
# Chart and song containers
# ---------------------------------------------------------------------------
@dataclass
class Chart:
    steps_type: str = "dance-single"
    difficulty: str = "Challenge"
    meter: int = 1
    description: str = ""
    chart_name: str = ""
    chart_style: str = ""
    credit: str = ""
    radar: str = ""
    rows: dict[int, str] = field(default_factory=dict)
    timing: Optional[Timing] = None  # split timing, usually None
    extra_tags: dict[str, str] = field(default_factory=dict)  # other tags of the simfile, written back as read
    raw_notes: str = ""  # note data as read, written back as long as ``rows`` is not edited

    @property
    def columns(self) -> int:
        return {"dance-single": 4, "dance-double": 8, "dance-solo": 6}.get(self.steps_type, 4)

    def sorted_rows(self) -> list[tuple[int, str]]:
        return sorted(self.rows.items())

    def last_row(self) -> int:
        return max(self.rows) if self.rows else 0


@dataclass
class Song:
    path: Optional[Path] = None
    tags: dict[str, str] = field(default_factory=dict)
    timing: Timing = field(default_factory=Timing)
    charts: list[Chart] = field(default_factory=list)

    @property
    def title(self) -> str:
        return self.tags.get("TITLE", "")

    @property
    def artist(self) -> str:
        return self.tags.get("ARTIST", "")

    @property
    def music(self) -> str:
        return self.tags.get("MUSIC", "")

    def chart_timing(self, chart: Chart) -> Timing:
        return chart.timing or self.timing


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------
def _read_text(path: Path) -> str:
    return decode_text(path.read_bytes())


def decode_text(raw: bytes) -> str:
    """The text of a simfile from its bytes: UTF-8, else Windows-1252 as in many old ones."""
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _strip_comments(text: str) -> str:
    return re.sub(r"//[^\n]*", "", text)


def _unescape(value: str) -> str:
    return re.sub(r"\\(.)", r"\1", value)


def _song_tag(tag: str, value: str) -> str:
    value = value.strip()
    return _unescape(value) if tag in _TEXT_TAGS else value


_ESCAPE_OR_END = re.compile(r"\\.|;", re.DOTALL)


def _value_end(text: str, start: int) -> int:
    """Position of the ``;`` ending a value, skipping those escaped with a backslash."""
    for match in _ESCAPE_OR_END.finditer(text, start):
        if match.group() == ";":
            return match.start()
    return -1


def iter_tags(text: str) -> Iterator[tuple[str, str]]:
    """Yield ``(TAG, value)`` like the engine's MsdFile.

    A value ends on ``;``. Like the game, a ``#`` starting a line also ends an
    unterminated value, since many hand-edited simfiles forget a semicolon.
    """
    text = _strip_comments(text.replace("\r\n", "\n").replace("\r", "\n"))
    i, n = 0, len(text)
    while i < n:
        start = text.find("#", i)
        if start < 0:
            return
        colon = text.find(":", start)
        if colon < 0:
            return
        semi = _value_end(text, colon)
        newline_tag = text.find("\n#", colon)
        if semi < 0 and newline_tag < 0:
            end, resume = n, n
        elif newline_tag >= 0 and (semi < 0 or newline_tag < semi):
            end, resume = newline_tag, newline_tag + 1
        else:
            end, resume = semi, semi + 1
        yield text[start + 1:colon].strip().upper(), text[colon + 1:end]
        i = resume


def parse_pairs(value: str) -> list[tuple[float, float]]:
    """Parse ``beat=value,beat=value`` lists, tolerating extra ``=`` fields."""
    pairs: list[tuple[float, float]] = []
    for item in value.replace("\n", "").split(","):
        parts = item.strip().split("=")
        if len(parts) >= 2:
            try:
                pairs.append((float(parts[0]), float(parts[1])))
            except ValueError:
                continue
    return pairs


def parse_note_data(data: str, columns: int = 4) -> dict[int, str]:
    rows: dict[int, str] = {}
    empty = "0" * columns
    cleaned = _NOTE_SANITIZER.sub("", data)
    for measure_index, measure in enumerate(cleaned.split(",")):
        lines = [line.strip() for line in measure.split("\n")]
        lines = [line for line in lines if line]
        if not lines:
            continue
        count = len(lines)
        for line_index, line in enumerate(lines):
            line = line.split("&")[0]  # composite charts: player 1 only
            if line == empty or len(line) != columns:
                continue
            row = measure_index * ROWS_PER_MEASURE + round(line_index * ROWS_PER_MEASURE / count)
            rows[row] = line
    return rows


def _timing_from(tags: dict[str, str], fallback: Optional[Timing] = None) -> Timing:
    offset = fallback.offset if fallback else 0.0
    if tags.get("OFFSET", "").strip():
        try:
            offset = float(tags["OFFSET"])
        except ValueError:
            pass
    pick = lambda key, default: parse_pairs(tags[key]) if key in tags else default
    return Timing(
        offset=offset,
        bpms=pick("BPMS", fallback.bpms if fallback else None),
        stops=pick("STOPS", fallback.stops if fallback else None) or pick("FREEZES", None),
        delays=pick("DELAYS", fallback.delays if fallback else None),
        warps=pick("WARPS", fallback.warps if fallback else None),
        fakes=pick("FAKES", fallback.fakes if fallback else None),
    )


def load(path: str | Path) -> Song:
    path = Path(path)
    text = _read_text(path)
    return _load_sm(text, path) if path.suffix.lower() == ".sm" else _load_ssc(text, path)


def _load_ssc(text: str, path: Optional[Path]) -> Song:
    song = Song(path=path)
    current: Optional[dict[str, str]] = None
    pending: list[dict[str, str]] = []
    for tag, value in iter_tags(text):
        if tag == "NOTEDATA":
            current = {}
            pending.append(current)
        elif current is None:
            song.tags[tag] = _song_tag(tag, value)
        elif tag not in current or not current[tag].strip():
            current[tag] = value
    song.timing = _timing_from(song.tags)
    for tags in pending:
        steps_type = tags.get("STEPSTYPE", "dance-single").strip().lower()
        chart = Chart(
            steps_type=steps_type,
            difficulty=normalize_difficulty(tags.get("DIFFICULTY", "Edit")),
            meter=_to_int(tags.get("METER", "1")),
            description=_unescape(tags.get("DESCRIPTION", "").strip()),
            chart_name=_unescape(tags.get("CHARTNAME", "").strip()),
            chart_style=_unescape(tags.get("CHARTSTYLE", "").strip()),
            credit=_unescape(tags.get("CREDIT", "").strip()),
            radar=tags.get("RADARVALUES", "").strip(),
            extra_tags={k: v.strip() for k, v in tags.items() if k not in _CHART_TAGS and v.strip()},
            raw_notes=tags.get("NOTES", tags.get("NOTES2", "")),
        )
        chart.rows = parse_note_data(chart.raw_notes, chart.columns)
        # Like the engine: a chart's timing starts empty but for the song's offset,
        # and a chart without BPMs simply uses the song's timing.
        if tags.get("BPMS", "").strip():
            chart.timing = _timing_from(tags, Timing(offset=song.timing.offset))
        song.charts.append(chart)
    return song


def _load_sm(text: str, path: Optional[Path]) -> Song:
    song = Song(path=path)
    for tag, value in iter_tags(text):
        if tag in ("NOTES", "NOTES2"):
            parts = re.split(r"(?<!\\):", value)
            if len(parts) < 6:
                continue
            steps_type = parts[0].strip().lower()
            description = _unescape(parts[1].strip())
            chart = Chart(
                steps_type=steps_type,
                description=description,
                credit=description,  # the game reads this one field as the credit too
                difficulty=normalize_difficulty(parts[2]),
                meter=_to_int(parts[3]),
                radar=parts[4].strip(),
                raw_notes=parts[5],
            )
            chart.rows = parse_note_data(parts[5], chart.columns)
            song.charts.append(chart)
        else:
            song.tags[tag] = _song_tag(tag, value)
    song.timing = _timing_from(song.tags)
    return song


def _to_int(value: str) -> int:
    try:
        return int(float(value.strip()))
    except ValueError:
        return 1


def _to_float(value: Optional[str], default: float) -> float:
    try:
        return float(value or default)
    except ValueError:
        return default


def find_music(song: Song) -> Optional[Path]:
    """The audio file of a simfile, looked up like the game does.

    ``#MUSIC`` first. Many simfiles have a wrong or empty tag, so then a file named
    like the simfile, then the only audio file of its folder.
    """
    if song.path is None:
        return None
    folder = song.path.parent
    # Names starting with "._" are macOS metadata files, not audio.
    audio = sorted(p for p in folder.iterdir() if p.suffix.lower() in AUDIO_SUFFIXES
                   and p.is_file() and not p.name.startswith("._"))
    named = song.music.replace("\\", "/")
    if named:
        candidate = folder / named
        if candidate.suffix.lower() in AUDIO_SUFFIXES and candidate.is_file():
            return candidate
    for path in audio:
        if path.name.lower() == Path(named).name.lower():
            return path
    for path in audio:
        if path.stem.lower() == song.path.stem.lower():
            return path
    return audio[0] if len(audio) == 1 else None


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------
def _escape(value: str) -> str:
    return re.sub(r"([:;#\\])", r"\\\1", value or "")


def _format_pairs(pairs: Iterable[tuple[float, float]]) -> str:
    return ",".join(f"{a:.6f}={b:.6f}" for a, b in pairs)


def format_note_data(rows: dict[int, str], columns: int = 4) -> str:
    """Serialize rows as measures, each using its smallest valid subdivision."""
    if not rows:
        empty = "0" * columns
        return "\n".join([empty] * 4)
    empty = "0" * columns
    last_measure = max(rows) // ROWS_PER_MEASURE
    by_measure: dict[int, dict[int, str]] = {}
    for row, line in rows.items():
        by_measure.setdefault(row // ROWS_PER_MEASURE, {})[row % ROWS_PER_MEASURE] = line
    blocks = []
    for measure in range(last_measure + 1):
        content = by_measure.get(measure, {})
        divisor = next(
            (d for d in MEASURE_DIVISORS if all(o % (ROWS_PER_MEASURE // d) == 0 for o in content)),
            ROWS_PER_MEASURE,
        )
        step = ROWS_PER_MEASURE // divisor
        lines = [content.get(i * step, empty) for i in range(divisor)]
        blocks.append("\n".join(lines))
    return "\n,\n".join(blocks)


def dumps(song: Song) -> str:
    """Serialize a song to .ssc text using the tag order the game writes.

    What was read from a simfile and isn't handled here goes back as it was, so
    that saving an opened simfile only changes what was edited.
    """
    t = song.tags
    timing = song.timing
    kept = lambda key, default="": t.get(key) or default
    lines = [
        "#VERSION:0.83;",
        *[f"#{key}:{_escape(t.get(key, ''))};" for key in _TEXT_TAGS],
        f"#OFFSET:{timing.offset:.6f};",
        f"#SAMPLESTART:{_to_float(t.get('SAMPLESTART'), 0.0):.6f};",
        f"#SAMPLELENGTH:{_to_float(t.get('SAMPLELENGTH'), 12.0):.6f};",
        f"#SELECTABLE:{kept('SELECTABLE', 'YES')};",
        f"#BPMS:{_format_pairs(timing.bpms)};",
        f"#STOPS:{_format_pairs(timing.stops)};",
        f"#DELAYS:{_format_pairs(timing.delays)};",
        f"#WARPS:{_format_pairs(timing.warps)};",
        f"#TIMESIGNATURES:{kept('TIMESIGNATURES', '0.000=4=4')};",
        f"#TICKCOUNTS:{kept('TICKCOUNTS', '0.000=4')};",
        f"#COMBOS:{kept('COMBOS', '0.000=1')};",
        f"#SPEEDS:{kept('SPEEDS', '0.000=1.000=0.000=0')};",
        f"#SCROLLS:{kept('SCROLLS', '0.000=1.000')};",
        f"#FAKES:{_format_pairs(timing.fakes)};",
        f"#LABELS:{kept('LABELS', '0.000=Song Start')};",
        f"#BGCHANGES:{kept('BGCHANGES')};",
        f"#KEYSOUNDS:{kept('KEYSOUNDS')};",
        *[f"#{key}:{value};" for key, value in t.items() if key not in _SONG_TAGS and value],
        "#ATTACKS:",
        *([t["ATTACKS"]] if t.get("ATTACKS") else []),
        ";",
        "",
    ]
    for chart in song.charts:
        lines += [
            f"//---------------{chart.steps_type} - {chart.description}----------------",
            "#NOTEDATA:;",
            f"#CHARTNAME:{_escape(chart.chart_name)};",
            f"#STEPSTYPE:{chart.steps_type};",
            f"#DESCRIPTION:{_escape(chart.description)};",
            f"#CHARTSTYLE:{_escape(chart.chart_style)};",
            f"#DIFFICULTY:{chart.difficulty};",
            f"#METER:{chart.meter};",
            f"#RADARVALUES:{chart.radar};",
            f"#CREDIT:{_escape(chart.credit)};",
            *[f"#{key}:{value};" for key, value in chart.extra_tags.items()],
            "#NOTES:",
            chart.raw_notes.strip() or format_note_data(chart.rows, chart.columns),
            ";",
            "",
        ]
    return "\n".join(lines)


def save(song: Song, path: str | Path) -> Path:
    path = Path(path)
    path.write_text(dumps(song), encoding="utf-8", newline="\n")
    return path
