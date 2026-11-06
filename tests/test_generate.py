"""End to end: audio file to a playable chart."""
from pathlib import Path

import pytest

from autostepper import generate, parity, simfile

AUDIO = Path(__file__).resolve().parent.parent / "_example" / "Exquisite" / "Exquisite.ogg"
pytestmark = pytest.mark.skipif(not AUDIO.exists(), reason="example audio not available")


@pytest.fixture(scope="module")
def analysis():
    return generate.analyze_song(AUDIO)


def assert_valid_rows(rows: dict[int, str]) -> None:
    """Holds must close, and nothing can land on a held column."""
    open_holds = [False] * 4
    for row in sorted(rows):
        line = rows[row]
        assert len(line) == 4 and set(line) <= set("01234M"), f"bad row {row}: {line}"
        for column, ch in enumerate(line):
            if ch == "3":
                assert open_holds[column], f"tail without head at {row}"
                open_holds[column] = False
            elif ch in "124":
                assert not open_holds[column], f"note on a held column at {row}"
                if ch in "24":
                    open_holds[column] = True
    assert not any(open_holds), "a hold never ends"


def test_detected_timing_matches_the_human_chart(analysis):
    assert analysis.bpm == pytest.approx(140.0, abs=0.01)
    human = simfile.load(AUDIO.with_suffix(".ssc"))
    # Beat grid within 20 ms of the human sync, on some beat.
    beat = 60.0 / analysis.bpm
    delta = (analysis.timing.offset - human.timing.offset) % beat
    assert min(delta, beat - delta) < 0.02


@pytest.mark.parametrize("slot,meter", [("Beginner", 2), ("Medium", 7), ("Hard", 10), ("Challenge", 12)])
def test_requested_level_is_reached(analysis, slot, meter):
    chart, report = generate.generate_chart(analysis, generate.ChartRequest(slot=slot, meter=meter, seed=3))
    assert_valid_rows(chart.rows)
    assert chart.difficulty == slot
    assert chart.meter == meter
    assert abs(report.rated - meter) <= 1.0


def test_low_levels_are_simple(analysis):
    chart, report = generate.generate_chart(analysis, generate.ChartRequest(slot="Beginner", meter=2, seed=3))
    assert all(row % 48 == 0 for row, line in chart.rows.items() if any(c in "124" for c in line)), "quarter notes only"
    assert report.tech["crossovers"] == 0
    assert report.tech["doublesteps"] == 0
    assert report.tech["footswitches"] == 0


def test_doublesteps_outside_holds_stay_exceptional(analysis):
    chart, _ = generate.generate_chart(analysis, generate.ChartRequest(slot="Challenge", meter=11, seed=3))
    counts, rows, annotations = parity.analyze(chart, analysis.timing)
    outside = sum(1 for row, notes in zip(rows, annotations) if "DS" in notes and not row.hold_mask)
    assert outside <= max(2, len(rows) // 200)


def test_same_seed_gives_same_chart(analysis):
    request = generate.ChartRequest(slot="Hard", meter=9, seed=42)
    first, _ = generate.generate_chart(analysis, request)
    second, _ = generate.generate_chart(analysis, request)
    assert first.rows == second.rows


def test_other_seed_gives_other_arrows(analysis):
    first, _ = generate.generate_chart(analysis, generate.ChartRequest(slot="Hard", meter=9, seed=1))
    second, _ = generate.generate_chart(analysis, generate.ChartRequest(slot="Hard", meter=9, seed=2))
    assert first.rows != second.rows


def test_tech_slider_controls_technique(analysis):
    def amount(tech):
        _, report = generate.generate_chart(analysis, generate.ChartRequest(slot="Challenge", meter=11, tech=tech, seed=3))
        counts = report.tech
        return (counts["crossovers"] + counts["footswitches"] + counts["sideswitches"] + counts["jacks"] + counts["brackets"]) / report.stats.steps

    none, full = amount(0.0), amount(1.0)
    assert none < 0.02
    assert full > 3 * max(none, 0.01)


def test_stream_slider_controls_stream(analysis):
    def stream(value):
        _, report = generate.generate_chart(analysis, generate.ChartRequest(slot="Challenge", meter=11, stream=value, seed=3))
        return report.stats.stream_measures

    assert stream(0.0) < stream(1.0)
    assert stream(0.0) == 0


def test_speed_slider_shifts_note_values(analysis):
    def sixteenths(value):
        chart, _ = generate.generate_chart(analysis, generate.ChartRequest(slot="Challenge", meter=11, speed=value, seed=3))
        steps = [row for row, line in chart.rows.items() if any(c in "124" for c in line)]
        return sum(1 for row in steps if row % 48 in (12, 36)) / len(steps)

    assert sixteenths(0.0) < sixteenths(1.0)


def test_export_is_readable_by_our_parser(analysis, tmp_path):
    charts = [generate.generate_chart(analysis, generate.ChartRequest(slot=s, meter=m, seed=3))[0]
              for s, m in (("Beginner", 2), ("Challenge", 10))]
    song = generate.build_song(analysis, charts)
    target = tmp_path / "out.ssc"
    simfile.save(song, target)
    again = simfile.load(target)
    assert [c.difficulty for c in again.charts] == ["Beginner", "Challenge"]
    for original, loaded in zip(charts, again.charts):
        assert loaded.rows == original.rows
    assert again.timing.bpms == analysis.timing.bpms
    assert again.music == AUDIO.name


def test_sanitize_repairs_holds():
    fixed = generate.sanitize_rows({0: "2000", 24: "1000", 48: "3000", 96: "0300", 120: "0200"})
    assert_valid_rows(fixed)
