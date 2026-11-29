"""The robot's style as set by hand in ``reglages.py``: the sliders of the editor's "Style du robot 3D" panel.

``reglages.py`` holds plain assignments, read without being run: each a number in the slider's range, or the word
of its pill (AUTO for the feet's height and the play on the centre: from the chart; DÉFAUT for the anticipation).
The pages get them as the editor keeps them (app.js, ``danceStyle``): ``low``, ``centre`` in percent and
``anticipation`` in milliseconds, each None when not set by hand. And where the robot is seen from, which the editor
doesn't have: ``view``, ``back`` by default (from behind, over the painted pad), ``front`` or ``top``. The game may
choose the view with its chart instead (server._view_of): the pages then follow the game's.
"""
from __future__ import annotations

import ast
import unicodedata
from pathlib import Path
from typing import Any, NamedTuple

from autostepper import simfile


class Setting(NamedTuple):
    key: str
    least: float
    most: float
    word: str  # not set by hand
    unit: str
    label: str


class Choice(NamedTuple):
    key: str
    words: dict[str, str]  # word in reglages.py → value for the pages
    said: dict[str, str]  # value → how it is said
    default: str
    label: str


# By their names in reglages.py, with the editor's ranges.
SETTINGS = {
    "OPTIMISATION_HAUTEUR_PIEDS": Setting("low", 0, 100, "AUTO", "%", "hauteur des pieds"),
    "JEU_AU_CENTRE": Setting("centre", 0, 100, "AUTO", "%", "jeu au centre"),
    "ANTICIPATION": Setting("anticipation", 50, 400, "DÉFAUT", "ms", "anticipation"),
    "VUE": Choice("view", {"BACK": "back", "FRONT": "front", "TOP": "top"},
                  {"back": "de dos", "front": "de face", "top": "de dessus"}, "back", "vue"),
}
DEFAULTS = {setting.key: setting.default if isinstance(setting, Choice) else None for setting in SETTINGS.values()}


class SettingsError(ValueError):
    """reglages.py can't be read: what is wrong, and on which line."""


def _word(value: str) -> str:
    """"défaut", " Defaut " → "DEFAUT": neither accents nor case matter."""
    return unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().strip().upper()


def _value_of(node: ast.expr) -> Any:
    # AUTO without quotes is meant as "AUTO".
    if isinstance(node, ast.Name):
        return node.id
    return ast.literal_eval(node)


def read(path: Path) -> dict:
    """The settings in this file; DEFAULTS without the file. Raises SettingsError for a file that's wrong."""
    try:
        text = simfile.decode_text(path.read_bytes())
    except FileNotFoundError:
        return dict(DEFAULTS)
    except OSError as error:
        raise SettingsError(f"illisible ({error.strerror})") from error
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        raise SettingsError(f"ligne {error.lineno} : {error.msg}") from error
    settings = dict(DEFAULTS)
    for node in tree.body:
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)):
            raise SettingsError(f"ligne {node.lineno} : seulement des lignes NOM = valeur")
        name = node.targets[0].id
        setting = SETTINGS.get(name)
        if setting is None:
            raise SettingsError(f"ligne {node.lineno} : {name} inconnu ; les réglages sont {', '.join(SETTINGS)}")
        try:
            value = _value_of(node.value)
        except ValueError:
            value = None
        if isinstance(setting, Choice):
            settings[setting.key] = _choice(setting, name, value, node.lineno)
        elif isinstance(value, str) and _word(value) in (_word(setting.word), "AUTO"):
            settings[setting.key] = None
        elif isinstance(value, (int, float)) and not isinstance(value, bool) and setting.least <= value <= setting.most:
            settings[setting.key] = value
        else:
            raise SettingsError(f"ligne {node.lineno} : {name} va de {setting.least:g} à {setting.most:g} "
                                f"{setting.unit}, ou vaut \"{setting.word}\"")
    return settings


def _choice(setting: Choice, name: str, value: Any, line: int) -> str:
    """The value for the pages of a word of reglages.py: "top", " Top ", TOP → "top"."""
    if isinstance(value, str) and _word(value) in setting.words:
        return setting.words[_word(value)]
    *words, last = (f'"{word}"' for word in setting.words)
    raise SettingsError(f"ligne {line} : {name} vaut {', '.join(words)} ou {last}")


def describe(settings: dict) -> str:
    """"hauteur des pieds AUTO, jeu au centre 40 %, anticipation DÉFAUT, vue de dos"."""
    parts = []
    for setting in SETTINGS.values():
        value = settings.get(setting.key)
        if isinstance(setting, Choice):
            parts.append(f"{setting.label} {setting.said.get(value, setting.said[setting.default])}")
        else:
            parts.append(f"{setting.label} {setting.word if value is None else f'{value:g} {setting.unit}'}")
    return ", ".join(parts)
