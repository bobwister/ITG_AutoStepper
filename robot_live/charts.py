"""The chart the game plays, read for the robot: its notes, its timing, and the feet of the Tech profile.

The game sends the text of its simfile and says which chart of it is played: the robot needs no path to the
song, wherever the game found it. The reading is that of the Tech profile, the editor's reference one.
"""
from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict
from typing import Any, Optional

from autostepper import metrics, simfile
from autostepper.reading import reading_dict
from autostepper.simfile import Chart, Song, Timing

STEPS_TYPE = "dance-single"
# Charts read lately, the most recent last: a restart, or the next round of a course, needs no new reading.
_KEPT = 16
# Per chart, what the pages get of it, and whether the model's rating was worked out (it may be None even so).
_known: "OrderedDict[tuple, tuple[dict, bool]]" = OrderedDict()
_guard = threading.Lock()


class ChartError(ValueError):
    """The chart the game plays can't be danced: missing from its simfile, or not a dance-single chart."""


def steps_type_of(name: Any) -> str:
    """``dance-single`` for "dance-single" as in a simfile, or "StepsType_Dance_Single" as the game's Lua names it."""
    name = str(name or STEPS_TYPE).strip().lower()
    if name.startswith("stepstype_"):
        name = name[len("stepstype_"):].replace("_", "-")
    return name


def difficulty_of(name: Any) -> str:
    """The engine's name of a difficulty, from "Challenge" as in a simfile or "Difficulty_Challenge" as in Lua."""
    name = str(name or "").strip()
    if name.lower().startswith("difficulty_"):
        name = name[len("difficulty_"):]
    return simfile.normalize_difficulty(name)


def find_chart(song: Song, steps_type: Any = STEPS_TYPE, difficulty: Any = "", description: Any = "",
               meter: Optional[int] = None) -> Chart:
    """The chart of ``song`` the game plays: its steps type and difficulty.

    A song may have several Edits: the one with this description, else with this meter, else the first one."""
    wanted = steps_type_of(steps_type)
    if wanted != STEPS_TYPE:
        raise ChartError(f"Le robot ne danse que le dance-single, pas le {wanted}.")
    slot = difficulty_of(difficulty)
    candidates = [chart for chart in song.charts if chart.steps_type == STEPS_TYPE and chart.difficulty == slot]
    if not candidates:
        raise ChartError(f"Pas de chart {slot} en dance-single dans ce simfile.")
    description = str(description or "").strip().casefold()
    for chart in candidates:
        if description and chart.description.strip().casefold() == description:
            return chart
    for chart in candidates:
        if meter is not None and chart.meter == meter:
            return chart
    return candidates[0]


def _song_of(text: str, kind: str) -> Song:
    # As simfile.load reads a file, from its text: the game sends the file's contents, not its path.
    return simfile._load_sm(text, None) if kind == "sm" else simfile._load_ssc(text, None)


def _timing_dict(timing: Timing) -> dict:
    return {"offset": timing.offset, "bpms": timing.bpms, "stops": timing.stops,
            "delays": timing.delays, "warps": timing.warps, "fakes": timing.fakes}


def warm_up() -> None:
    """Loads the rating model ahead (2 s): the first chart the game plays is then read as fast as the next ones."""
    try:
        from autostepper import rating

        rating._load_model()
    except Exception:  # read without it: _rated says so
        pass


def _rated(chart: Chart, timing: Timing) -> Optional[float]:
    """The model's rating of the chart, which the robot's AUTO style follows; None if the model can't be read."""
    try:
        from autostepper import rating  # numpy and the model: only once a chart is played

        return round(rating.predict_meter(chart, timing), 2)
    except Exception:  # an unreadable model leaves the chart's own level to the style
        return None


def prepare(message: dict, rated: bool = True) -> dict:
    """What the robot needs of the chart a ``chart`` message from the game names, for the pages that show it.

    ``message``: ``simfile`` (its text), ``kind`` ("ssc" or "sm"), ``steps_type``, ``difficulty``, and for an
    Edit ``description`` or ``meter``. Raises ChartError for a chart the robot can't dance.

    The model's rating, which the robot's AUTO style follows, takes seconds where the rest takes a fraction of one:
    ``rated=False`` leaves it None, unless already known, for the robot to dance at once (its style then follows
    the chart's own level). A later call with ``rated=True`` adds it, without reading the chart again."""
    kind = str(message.get("kind") or "ssc").strip().lower().lstrip(".")
    if kind not in ("sm", "ssc"):
        raise ChartError(f"Le robot ne lit que les simfiles .sm et .ssc, pas les .{kind}.")
    text = message.get("simfile")
    if not isinstance(text, str) or not text.strip():
        raise ChartError("Le jeu n'a pas envoyé le simfile.")
    meter = message.get("meter")
    meter = int(meter) if isinstance(meter, (int, float)) and not isinstance(meter, bool) else None
    digest = hashlib.sha1(text.encode("utf-8", "surrogatepass")).hexdigest()
    key = (digest, kind, steps_type_of(message.get("steps_type")), difficulty_of(message.get("difficulty")),
           str(message.get("description") or "").strip().casefold(), meter)
    with _guard:
        known, has_rating = _known.get(key, (None, False))
        if known is not None:
            _known.move_to_end(key)
            if has_rating or not rated:
                return known
    song = _song_of(text, kind)
    chart = find_chart(song, message.get("steps_type"), message.get("difficulty"), message.get("description"), meter)
    timing = song.chart_timing(chart)
    if known is None:
        reading = reading_dict(chart, timing)
        prepared = {
            "id": hashlib.sha1(repr(key).encode()).hexdigest()[:16],
            "title": song.title, "subtitle": song.tags.get("SUBTITLE", ""), "artist": song.artist,
            "difficulty": chart.difficulty, "meter": chart.meter, "description": chart.description,
            "rows": [[row, line] for row, line in chart.sorted_rows()],
            "timing": _timing_dict(timing),
            "reading": {name: reading[name] for name in ("feet", "hold_switches", "holds_let_go", "tech")},
            "steps": metrics.chart_stats(chart, timing).steps,
            "rated": None,
        }
    else:
        prepared = dict(known)
    if rated:
        prepared["rated"] = _rated(chart, timing)
    with _guard:
        _known[key] = (prepared, rated)
        while len(_known) > _KEPT:
            _known.popitem(last=False)
    return prepared
