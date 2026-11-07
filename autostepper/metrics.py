"""Chart statistics: NPS, stream breakdown, radar values and theme tech counts.

Ports the logic of Simply Love's ``SL-ChartParser.lua`` and
``SL-ChartParserHelpers.lua`` so numbers match what the player sees in the game,
plus the engine's ``NoteDataUtil::CalculateRadarValues``.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .simfile import Chart, ROWS_PER_BEAT, ROWS_PER_MEASURE, Timing


def is_step(ch: str) -> bool:
    return ch in "124"


def measures_of(chart: Chart) -> int:
    return chart.last_row() // ROWS_PER_MEASURE + 1 if chart.rows else 0


def notes_per_measure(chart: Chart) -> list[int]:
    """Rows containing at least one tap, hold head or roll head, per measure."""
    counts = [0] * measures_of(chart)
    for row, line in chart.rows.items():
        if any(is_step(ch) for ch in line):
            counts[row // ROWS_PER_MEASURE] += 1
    return counts


def nps_per_measure(chart: Chart, timing: Timing) -> list[float]:
    """Notes per second per measure, as drawn by the game's density graph."""
    result = []
    for measure, count in enumerate(notes_per_measure(chart)):
        duration = timing.beat_to_sec((measure + 1) * 4) - timing.beat_to_sec(measure * 4)
        # Warps report (almost) zero duration: the theme treats those as empty.
        result.append(count / duration if duration > 0.12 else 0.0)
    return result


# ---------------------------------------------------------------------------
# Stream breakdown
# ---------------------------------------------------------------------------
@dataclass
class Segment:
    start: int
    end: int
    is_break: bool


def stream_sequences(per_measure: list[int], threshold: int) -> list[Segment]:
    """Port of ``GetStreamSequences``."""
    stream_measures = [i + 1 for i, n in enumerate(per_measure) if n >= threshold]
    segments: list[Segment] = []
    if not stream_measures:
        return segments
    first = stream_measures[0]
    if first - 1 >= 2:
        segments.append(Segment(0, first - 1, True))
    counter = 1
    stream_end = None
    for k, value in enumerate(stream_measures):
        following = stream_measures[k + 1] if k + 1 < len(stream_measures) else -1
        if value + 1 == following:
            counter += 1
            stream_end = value + 1
        else:
            if stream_end is None:
                stream_end = value
            segments.append(Segment(stream_end - counter, stream_end, False))
            break_start = value
            break_end = following - 1 if following != -1 else len(per_measure)
            if break_end - break_start >= 2:
                segments.append(Segment(break_start, break_end, True))
            counter = 1
            stream_end = None
    return segments


def _density(segments: list[Segment], multiplier: float) -> float:
    total_stream = total = 0
    for segment in segments:
        size = int((segment.end - segment.start) * multiplier)
        if not segment.is_break:
            total_stream += size
        total += size
    return total_stream / total if total else 0.0


def _pick_stream_scale(per_measure: list[int], constant_bpm: bool, thresholds) -> tuple[list[Segment], float]:
    segments: list[Segment] = []
    multiplier = 2.0
    if constant_bpm:
        for threshold, scale in thresholds[:-1]:
            multiplier = scale
            segments = stream_sequences(per_measure, threshold)
            if segments and _density(segments, multiplier) >= 0.2:
                return segments, multiplier
    threshold, multiplier = thresholds[-1]
    return stream_sequences(per_measure, threshold), multiplier


def breakdown_text(per_measure: list[int], constant_bpm: bool, bpm: float, level: int = 1) -> str:
    """Port of ``GenerateBreakdownText``. Level 1 is the usual ``20-30/16|8``."""
    thresholds = ((32, 2.0), (24, 1.5), (20, 1.25), (16, 1.0))
    segments, multiplier = _pick_stream_scale(per_measure, constant_bpm, thresholds)
    parts: list[str] = []
    segment_sum = 0
    is_broken = False
    total_sum = 0
    last = len(segments) - 1

    def separator(notation: str, size: int) -> None:
        nonlocal segment_sum, is_broken, total_sum
        if level == 0:
            parts.append(f" ({size}) ")
            return
        if segment_sum:
            if level == 2:
                parts.append(f"{segment_sum}{'*' if is_broken else ''}")
            elif level == 3:
                total_sum += segment_sum
        if level != 3:
            parts.append(notation)
        is_broken = False
        segment_sum = 0

    for i, segment in enumerate(segments):
        size = int((segment.end - segment.start) * multiplier)
        if segment.is_break:
            if i not in (0, last) and size <= 3 and level in (2, 3):
                is_broken = True
                if level == 2:
                    segment_sum += size
            elif i not in (0, last):
                if size <= 4:
                    separator("-", size)
                elif size < 32:
                    separator("/", size)
                else:
                    separator(" | ", size)
        elif level in (2, 3):
            if i > 0 and not segments[i - 1].is_break:
                is_broken = True
                if level == 2:
                    segment_sum += 1
            segment_sum += size
        else:
            if i > 0 and not segments[i - 1].is_break:
                parts.append("-" if level == 0 else "'")
            parts.append(str(size))
    if segment_sum:
        if level == 2:
            parts.append(f"{segment_sum}{'*' if is_broken else ''}")
        elif level == 3:
            total_sum += segment_sum
    suffix = "" if multiplier == 1.0 else f" @ {round(bpm * multiplier)}"
    if level == 3:
        return f"{total_sum} Total{suffix}"
    if not parts:
        return "No Streams!"
    return "".join(parts) + suffix


def total_stream(per_measure: list[int], constant_bpm: bool) -> tuple[float, float]:
    """Port of ``GetTotalStreamAndBreakMeasures``: (stream, break) in measures."""
    thresholds = ((30, 2.0), (22, 1.5), (18, 1.25), (14, 1.0))
    segments, multiplier = _pick_stream_scale(per_measure, constant_bpm, thresholds)
    stream = breaks = edge = 0
    previous_was_stream = False
    for i, segment in enumerate(segments):
        size = segment.end - segment.start
        if segment.is_break and 0 < i < len(segments) - 1:
            breaks += size
            previous_was_stream = False
        elif segment.is_break:
            edge += size
            previous_was_stream = False
        else:
            if previous_was_stream:
                breaks += 1
            stream += size
            previous_was_stream = True
    if stream + breaks < 10 or stream + breaks < edge:
        breaks += edge
    return stream * multiplier, breaks * multiplier


# ---------------------------------------------------------------------------
# Radar values
# ---------------------------------------------------------------------------
RADAR_ORDER = ("stream", "voltage", "air", "freeze", "chaos", "notes", "taps_holds",
               "jumps", "holds", "mines", "hands", "rolls", "lifts", "fakes")


def radar_values(chart: Chart, timing: Timing, song_seconds: float) -> dict[str, float]:
    """Port of ``NoteDataUtil::CalculateRadarValues``."""
    out = dict.fromkeys(RADAR_ORDER, 0.0)
    ordered = chart.sorted_rows()
    hold_tails: dict[tuple[int, int], int] = {}
    open_heads: dict[int, int] = {}
    for row, line in ordered:
        for c, ch in enumerate(line):
            if ch in "24":
                open_heads[c] = row
            elif ch == "3" and c in open_heads:
                hold_tails[(open_heads.pop(c), c)] = row

    window = 8 * ROWS_PER_BEAT
    recent: list[int] = []
    max_recent = 0
    chaos_rows = 0
    total_taps = 0.0
    hold_ends: list[int] = []
    last_note_row = 0

    for row, line in ordered:
        hold_ends = [end for end in hold_ends if end >= row]
        recent = [r for r in recent if r >= row - window]
        if line.strip("03"):  # hold tails aren't notes of their own for the engine
            chaos_rows += _note_type_at_least_12th(row)
        judgable = not timing.is_fake_row(row)
        on_row = holds_on_row = 0
        for c, ch in enumerate(line):
            if ch == "0":
                continue
            last_note_row = max(last_note_row, row)
            if not judgable:
                out["fakes"] += 1
                continue
            if ch in "124L":
                out["notes"] += 1
                on_row += 1
                total_taps += 1
                recent.append(row)
                max_recent = max(max_recent, len(recent))
                if on_row == 1:
                    out["taps_holds"] += 1
                elif on_row == 2:
                    out["jumps"] += 1
                if ch in "24":
                    hold_ends.append(hold_tails.get((row, c), row))
                    holds_on_row += 1
                    out["holds" if ch == "2" else "rolls"] += 1
                elif ch == "L":
                    out["lifts"] += 1
            elif ch == "M":
                out["mines"] += 1
            elif ch == "F":
                out["fakes"] += 1
        if on_row and on_row + (len(hold_ends) - holds_on_row) >= 3:
            out["hands"] += 1

    if song_seconds > 0:
        out["stream"] = (total_taps / song_seconds) / 7.0
        avg_bps = (last_note_row / ROWS_PER_BEAT) / song_seconds
        out["voltage"] = ((max_recent / 8.0) * avg_bps) / 10.0
        out["air"] = out["jumps"] / song_seconds
        out["freeze"] = out["holds"] / song_seconds
        out["chaos"] = chaos_rows / song_seconds * 0.5
    return out


def _note_type_at_least_12th(row: int) -> int:
    # Engine note types: 4th, 8th, 12th, 16th, 24th, 32nd, 48th, 64th, 192nd.
    # A row counts unless it falls on a 4th or an 8th (rows divisible by 24).
    return 0 if row % 24 == 0 else 1


def format_radar(values: dict[str, float]) -> str:
    one_player = ",".join(f"{values[key]:.6f}" for key in RADAR_ORDER)
    return f"{one_player},{one_player}"


# ---------------------------------------------------------------------------
# Theme tech counts: SL-ChartParser.lua GetTechniques
# ---------------------------------------------------------------------------
def theme_techniques(chart: Chart) -> dict[str, int]:
    """Port of Simply Love's ``GetTechniques``: the XO/FS/SS/JA/BR on the wheel.

    A simpler heuristic than the engine's: it assumes alternating feet and
    decides per chunk of stream whether the walk was flipped.
    """
    state = _ThemeTechniques()
    for _, line in chart.sorted_rows():
        state.feed(line)
    state.commit(None)
    return {
        "crossovers": state.crossovers, "footswitches": state.footswitches,
        "sideswitches": state.sideswitches, "jacks": state.jacks, "brackets": state.brackets,
    }


class _ThemeTechniques:
    def __init__(self) -> None:
        self.crossovers = self.footswitches = self.sideswitches = self.jacks = self.brackets = 0
        self.last_foot = False  # False = left, True = right
        self.last_flip = False
        self.last_step: str | None = None
        self.last_repeated: str | None = None
        self.steps_lr: list[bool] = []
        self.any_steps = False
        self.last_arrow_l = "X"
        self.last_arrow_r = "X"
        self.true_arrow_l = "X"
        self.true_arrow_r = "X"
        self.true_foot: str | None = None
        self.just_bracketed = False

    def commit(self, tie_break: str | None) -> None:
        steps = self.steps_lr
        ns = len(steps)
        nx = sum(1 for s in steps if not s)
        need_flip = False
        if nx * 2 > ns:
            need_flip = True
        elif nx * 2 == ns:
            if tie_break:
                if self.just_bracketed:
                    need_flip = False
                elif self.last_foot:
                    need_flip = tie_break == "R"
                else:
                    need_flip = tie_break == "L"
            elif self.footswitches > self.jacks:
                need_flip = self.last_flip
            else:
                need_flip = not self.last_flip

        split_index = None
        first_uncrossed = None
        consecutive = 0
        for i, step in enumerate(steps, start=1):
            crossed = step == need_flip
            if split_index is None:
                consecutive = consecutive + 1 if crossed else 0
                if consecutive == 9:
                    split_index = i - 8
            elif first_uncrossed is None and not crossed:
                first_uncrossed = i

        if split_index is not None:
            if split_index == 1:
                split_index = first_uncrossed
            if split_index is not None:
                self.steps_lr = steps[:split_index - 1]
                self.commit(None)
                self.last_repeated = None
                self.steps_lr = steps[split_index - 1:]
                self.commit(tie_break)
                return

        self.crossovers += ns - nx if need_flip else nx
        if self.last_repeated:
            if need_flip == self.last_flip:
                self.footswitches += 1
                if self.last_repeated in ("L", "R"):
                    self.sideswitches += 1
            else:
                self.jacks += 1
        self.steps_lr = []
        self.last_flip = need_flip
        if self.any_steps:
            if need_flip:
                self.true_foot = "L" if self.last_foot else "R"
                self.true_arrow_l, self.true_arrow_r = self.last_arrow_r, self.last_arrow_l
            else:
                self.true_foot = "R" if self.last_foot else "L"
                self.true_arrow_l, self.true_arrow_r = self.last_arrow_l, self.last_arrow_r
        self.any_steps = False
        self.last_arrow_l = ""
        self.last_arrow_r = ""
        self.just_bracketed = False

    def feed(self, line: str) -> None:
        step = "".join(name for name, ch in zip("LDUR", line) if is_step(ch))
        if not step:
            return
        if len(step) == 1:
            if self.last_step is not None and step == self.last_step:
                self.commit(None)
                self.last_repeated = step
            self.last_step = step
            self.last_foot = not self.last_foot
            if step == "L":
                self.steps_lr.append(not self.last_foot)
            elif step == "R":
                self.steps_lr.append(self.last_foot)
            self.any_steps = True
            if self.last_foot:
                self.last_arrow_r = step
            else:
                self.last_arrow_l = step
            return

        if len(step) == 2:
            bracket_left = step[0] == "L" and step[1] != "R"
            bracket_right = step[0] != "L" and step[1] == "R"
            tie = "L" if bracket_left else "R" if bracket_right else None
            self.commit(tie)
            self.last_step = None
            self.last_repeated = None
            if bracket_left and self.true_foot in (None, "R"):
                if not _lua_match(step, self.true_arrow_r):
                    self.brackets += 1
                    self.true_foot = "L"
                    self.last_foot = False
                    self.true_arrow_l = step[1]
                    self.just_bracketed = True
                else:
                    self.true_foot = None
                    self.true_arrow_l = "L"
                    self.true_arrow_r = step[1]
                    self.last_arrow_r = self.true_arrow_r
                self.last_arrow_l = self.true_arrow_l
            elif bracket_right and self.true_foot in (None, "L"):
                if not _lua_match(step, self.true_arrow_l):
                    self.brackets += 1
                    self.true_foot = "R"
                    self.last_foot = True
                    self.true_arrow_r = step[0]
                    self.just_bracketed = True
                else:
                    self.true_foot = None
                    self.true_arrow_l = step[0]
                    self.true_arrow_r = "R"
                    self.last_arrow_l = self.true_arrow_l
                self.last_arrow_r = self.true_arrow_r
            elif not bracket_left and not bracket_right:
                if step == "DU":
                    left_d = "D" in self.true_arrow_l
                    left_u = "U" in self.true_arrow_l
                    right_d = "D" in self.true_arrow_r
                    right_u = "U" in self.true_arrow_r
                    if (left_d and not right_d) or (right_u and not left_u):
                        self.true_arrow_l, self.true_arrow_r = "D", "U"
                    elif (left_u and not right_u) or (right_d and not left_d):
                        self.true_arrow_l, self.true_arrow_r = "U", "D"
                    else:
                        self.true_arrow_l = self.true_arrow_r = "X"
                else:
                    self.true_arrow_l = self.true_arrow_r = "X"
                self.true_foot = None
            return

        self.commit(None)
        self.last_step = None
        self.last_repeated = None
        self.brackets += 1
        self.true_foot = None


def _lua_match(text: str, pattern: str) -> bool:
    """``string.match`` on a short literal; an empty pattern matches, like Lua."""
    return pattern in text


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
@dataclass
class ChartStats:
    notes: int = 0
    steps: int = 0
    jumps: int = 0
    hands: int = 0
    holds: int = 0
    rolls: int = 0
    mines: int = 0
    seconds: float = 0.0
    first_second: float = 0.0
    last_second: float = 0.0
    avg_nps: float = 0.0
    peak_nps: float = 0.0
    stream_measures: float = 0.0
    break_measures: float = 0.0
    breakdown: str = ""
    per_measure: list[int] = field(default_factory=list)
    nps: list[float] = field(default_factory=list)


def chart_stats(chart: Chart, timing: Timing) -> ChartStats:
    stats = ChartStats()
    ordered = chart.sorted_rows()
    step_rows = []
    for row, line in ordered:
        count = sum(1 for ch in line if is_step(ch))
        stats.notes += count
        if count:
            stats.steps += 1
            step_rows.append(row)
        if count == 2:
            stats.jumps += 1
        elif count >= 3:
            stats.hands += 1
        stats.holds += line.count("2")
        stats.rolls += line.count("4")
        stats.mines += line.count("M")
    stats.per_measure = notes_per_measure(chart)
    stats.nps = nps_per_measure(chart, timing)
    stats.peak_nps = max(stats.nps, default=0.0)
    if step_rows:
        stats.first_second = timing.row_to_sec(step_rows[0])
        stats.last_second = timing.row_to_sec(step_rows[-1])
        stats.seconds = max(stats.last_second - stats.first_second, 1e-3)
        stats.avg_nps = stats.steps / stats.seconds
    constant = timing.is_constant_bpm()
    bpm = timing.display_bpm()[1]
    stats.stream_measures, stats.break_measures = total_stream(stats.per_measure, constant)
    stats.breakdown = breakdown_text(stats.per_measure, constant, bpm)
    return stats
