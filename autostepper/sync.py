"""The timing written in an existing simfile, against the one heard in its audio.

Nothing here changes a timing: it only says how far apart the two are. The BPM comes from
``audio.estimate_tempo``, which knows nothing of the file. The offset is measured on the file's
own grid instead: the detected beat 1 can be any beat of the song, so two offsets only compare
within a beat, and a gap only means something while both grids run at the same speed.
"""
from __future__ import annotations

from typing import Optional

from . import audio
from .simfile import Timing

BPM_TOLERANCE = 0.05            # the detection is either within 0.02 BPM of the stepartists', or far off
VARIABLE_TOLERANCE = 0.003      # same, as a share of the BPM, when one of the two has several
# Beats are heard within 3 ms three times out of four, 11 ms nine times out of ten. The two habits of
# the game's packs, offset +9 ms or none, are also under this.
OFFSET_TOLERANCE = 0.015
MIN_STRETCH = 8.0               # seconds of constant BPM needed to place a beat


def _stretches(timing: Timing, duration: float) -> list[tuple[float, float, float, float]]:
    """``(start, end, bpm, start beat)`` of the parts between two changes or stops, in seconds."""
    result = []
    for i, spb in enumerate(timing._spb):
        # The first part also covers what comes before beat 0: the beats go on backwards there.
        start = 0.0 if i == 0 else max(0.0, timing._post_time[i])
        end = timing._note_time[i + 1] if i + 1 < len(timing._spb) else duration
        if spb > 0 and min(end, duration) > start:
            result.append((start, min(end, duration), 60.0 / spb, timing._beats[i] + (start - timing._post_time[i]) / spb))
    return result


def main_bpm(timing: Timing, duration: float) -> float:
    """The BPM heard for most of the song, whatever the spikes of a gimmick chart."""
    seconds: dict[float, float] = {}
    for start, end, bpm, _ in _stretches(timing, duration):
        seconds[round(bpm, 3)] = seconds.get(round(bpm, 3), 0.0) + end - start
    return max(seconds, key=seconds.get) if seconds else timing.display_bpm()[1]


def offset_gap(timing: Timing, spectral: audio.Spectral) -> Optional[float]:
    """Seconds the beats of the music come after the file's, within half a beat either way.

    Measured on the longest part at a constant BPM; None when there is none long enough.
    """
    stretches = _stretches(timing, spectral.duration)
    if not stretches:
        return None
    start, end, bpm, first_beat = max(stretches, key=lambda s: s[1] - s[0])
    if end - start < MIN_STRETCH:
        return None
    beat = 60.0 / bpm
    written = start - first_beat * beat
    heard = audio.beat_phase(spectral, bpm, start, end)
    return float((heard - written + beat / 2.0) % beat - beat / 2.0)


def compare(timing: Timing, spectral: audio.Spectral, tempo: audio.TempoResult) -> dict:
    """What the interface shows: both BPMs and offsets, and which of them disagree."""
    duration = spectral.duration
    heard = Timing(offset=tempo.offset, bpms=tempo.bpms)
    file_bpm, bpm = main_bpm(timing, duration), main_bpm(heard, duration)
    variable = not (timing.is_constant_bpm() and heard.is_constant_bpm())
    tempo_is = "other"
    for name, factor in (("same", 1.0), ("double", 2.0), ("half", 0.5)):
        tolerance = VARIABLE_TOLERANCE * file_bpm * factor if variable else BPM_TOLERANCE * max(factor, 1.0)
        if abs(bpm - file_bpm * factor) <= tolerance:
            tempo_is = name
    if tempo_is == "other" and not timing.is_constant_bpm() and any(
            end - start >= MIN_STRETCH and abs(bpm - other * factor) <= VARIABLE_TOLERANCE * bpm
            for start, end, other, _ in _stretches(timing, duration) for factor in (1.0, 2.0, 0.5)):
        tempo_is = "part"  # the file changes BPM, and the detection kept another of its tempos than the main one
    gap = offset_gap(timing, spectral) if tempo_is != "other" else None
    beat = 60.0 / file_bpm
    return {
        "file_bpm": round(float(file_bpm), 3), "bpm": round(float(bpm), 3),
        "file_variable": not timing.is_constant_bpm(), "variable": not heard.is_constant_bpm(),
        "tempo": tempo_is,
        "file_offset": round(timing.offset, 4),
        # A later beat is a lower #OFFSET.
        "offset": None if gap is None else round(timing.offset - gap, 4),
        "offset_gap_ms": None if gap is None else round(-1000.0 * gap, 1),
        "offset_ok": None if gap is None else abs(gap) <= OFFSET_TOLERANCE,
        # Half a beat or a quarter off is the detection's own usual mistake: it took an offbeat for the beat.
        "offbeat": gap is not None and any(abs(abs(gap) - part * beat) <= OFFSET_TOLERANCE for part in (0.25, 0.5)),
    }
