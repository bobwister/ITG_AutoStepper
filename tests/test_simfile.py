"""Simfile reading, writing and timing."""
from pathlib import Path

import pytest

from autostepper import metrics, simfile

EXAMPLE = Path(__file__).resolve().parent.parent / "_example" / "Exquisite" / "Exquisite.ssc"
needs_example = pytest.mark.skipif(not EXAMPLE.exists(), reason="example simfile not available")


def test_measure_rows_scale_with_subdivision():
    rows = simfile.parse_note_data("1000\n0000\n0100\n0000\n,\n0010\n0000\n0000\n0001\n0000\n0000\n1000\n0000\n0000\n0100\n0000\n0000\n")
    assert rows[0] == "1000"
    assert rows[96] == "0100"
    assert rows[192] == "0010"
    # Second measure has 12 lines: a line every 16 rows.
    assert rows[192 + 48] == "0001"


def test_format_uses_smallest_subdivision():
    text = simfile.format_note_data({0: "1000", 24: "0100"})
    first_measure = text.split(",")[0].split()
    assert len(first_measure) == 8  # eighth notes need 8 lines


def test_format_keeps_triplets_and_32nds():
    original = {0: "1000", 16: "0100", 32: "0010", 198: "0001"}
    assert simfile.parse_note_data(simfile.format_note_data(original)) == original


def test_constant_timing():
    timing = simfile.Timing(offset=-0.1, bpms=[(0.0, 120.0)])
    assert timing.beat_to_sec(0) == pytest.approx(0.1)
    assert timing.beat_to_sec(4) == pytest.approx(2.1)
    assert timing.sec_to_beat(2.1) == pytest.approx(4)


def test_bpm_change_and_stop():
    timing = simfile.Timing(offset=0.0, bpms=[(0.0, 60.0), (4.0, 120.0)], stops=[(4.0, 1.0)])
    assert timing.beat_to_sec(4) == pytest.approx(4.0)   # a note on the stop is hit before it
    assert timing.beat_to_sec(5) == pytest.approx(5.5)   # 1 s stop + half a second at 120 BPM
    assert timing.sec_to_beat(4.5) == pytest.approx(4.0)  # scrolling is frozen during the stop
    assert timing.sec_to_beat(5.5) == pytest.approx(5.0)



def test_a_warp_makes_its_rows_fake_as_in_the_game():
    # APT. #jesusclub Remix (Egg Scramble): a hold head on beat 15, where a 32-beat warp starts, isn't judged.
    timing = simfile.Timing(offset=0.0, bpms=[(0.0, 149.0)], warps=[(15.0, 32.0)], fakes=[(6.0, 0.083333)])
    assert [timing.is_fake_row(beat * 48) for beat in (14.5, 15, 30, 46.75, 47)] == [False, True, True, True, False]
    assert timing.is_warped_row(15 * 48) and not timing.in_fake_segment(15 * 48)
    assert timing.is_fake_row(6 * 48) and timing.in_fake_segment(6 * 48) and not timing.is_warped_row(6 * 48)
    # A stop of its own inside the warp: that row is judged all the same (TimingData::IsWarpAtRow).
    timing = simfile.Timing(offset=0.0, bpms=[(0.0, 120.0)], warps=[(4.0, 4.0)], stops=[(6.0, 0.5)])
    assert timing.is_fake_row(5 * 48) and not timing.is_fake_row(6 * 48)

def test_unterminated_tag_ends_at_next_tag():
    tags = dict(simfile.iter_tags("#TITLE:Foo\n#ARTIST:Bar;\n"))
    assert tags == {"TITLE": "Foo", "ARTIST": "Bar"}


def test_comments_are_removed():
    assert dict(simfile.iter_tags("#TITLE:Foo; // a comment\n#ARTIST:Bar;"))["ARTIST"] == "Bar"


@needs_example
def test_round_trip_of_a_real_simfile(tmp_path):
    song = simfile.load(EXAMPLE)
    target = tmp_path / "copy.ssc"
    simfile.save(song, target)
    again = simfile.load(target)
    assert again.timing.offset == pytest.approx(song.timing.offset)
    assert again.timing.bpms == song.timing.bpms
    assert again.charts[0].rows == song.charts[0].rows
    assert again.charts[0].meter == song.charts[0].meter
    assert again.charts[0].difficulty == song.charts[0].difficulty


def test_tags_we_do_not_handle_survive_a_round_trip():
    song = simfile._load_ssc(
        "#TITLE:Re\\:Start;#DISPLAYBPM:70.000:140.000;#FGCHANGES:1.000=fg.lua;#SPEEDS:0.000=2.000=0.000=0;\n"
        "#BGCHANGES:0.000=bg.png=1.000=1=1=1;#ATTACKS:TIME=1.000:LEN=2.000:MODS=*1 drunk;\n"
        "#NOTEDATA:;#STEPSTYPE:dance-single;#DIFFICULTY:Edit;#METER:9;#CREDIT:Foo\\;Bar;#SCROLLS:0.000=2.000;\n"
        "#BPMS:0.000=70.000;#NOTES:\n1000\n0000\n0000\n0000\n;",
        None)
    assert song.title == "Re:Start"
    assert song.charts[0].credit == "Foo;Bar"

    again = simfile._load_ssc(simfile.dumps(song), None)
    assert again.title == "Re:Start"
    for tag in ("DISPLAYBPM", "FGCHANGES", "SPEEDS", "BGCHANGES", "ATTACKS"):
        assert again.tags[tag] == song.tags[tag]
    chart = again.charts[0]
    assert chart.credit == "Foo;Bar"
    assert chart.extra_tags["SCROLLS"] == "0.000=2.000"
    assert chart.timing.bpms == [(0.0, 70.0)]


def test_a_chart_timing_only_inherits_the_offset_of_the_song():
    header = "#OFFSET:-0.1;#BPMS:0=140;#STOPS:4=1;#FAKES:8=1;\n"
    notes = "#NOTES:\n1000\n;\n"
    song = simfile._load_ssc(
        header
        + f"#NOTEDATA:;#STEPSTYPE:dance-single;#BPMS:0=70;{notes}"
        + f"#NOTEDATA:;#STEPSTYPE:dance-single;#BPMS:0=70;#OFFSET:-0.5;#STOPS:2=1;{notes}"
        + f"#NOTEDATA:;#STEPSTYPE:dance-single;#OFFSET:-0.5;#STOPS:2=1;{notes}"
        + f"#NOTEDATA:;#STEPSTYPE:dance-single;#BPMS:;{notes}",
        None)
    own, complete, no_bpms, empty_bpms = song.charts
    assert own.timing.bpms == [(0.0, 70.0)]
    assert own.timing.offset == pytest.approx(-0.1)
    assert own.timing.stops == [] and own.timing.fakes == []
    assert complete.timing.offset == pytest.approx(-0.5)
    assert complete.timing.stops == [(2.0, 1.0)]
    # Without BPMs of its own, the game plays the chart on the song's timing.
    assert no_bpms.timing is None and song.chart_timing(no_bpms) is song.timing
    assert empty_bpms.timing is None


def test_timing_keeps_its_precision():
    song = simfile.Song(timing=simfile.Timing(bpms=[(0.0, 133.333333)], stops=[(53.333333, 0.123456)]))
    again = simfile._load_ssc(simfile.dumps(song), None)
    assert again.timing.bpms == [(0.0, 133.333333)]
    assert again.timing.stops == [(53.333333, 0.123456)]


def test_notes_of_other_game_modes_are_written_back_as_read():
    # Five columns: our four-panel parser can't read them, but must not lose them.
    notes = "10000\n00000\n00001\n00000"
    song = simfile._load_ssc(f"#NOTEDATA:;#STEPSTYPE:pump-single;#DIFFICULTY:Hard;#METER:9;#NOTES:\n{notes}\n;", None)
    assert notes in simfile.dumps(song)


def test_edited_notes_replace_the_notes_as_read():
    song = simfile._load_ssc("#NOTEDATA:;#STEPSTYPE:dance-single;#DIFFICULTY:Hard;#METER:9;#NOTES:\n1000\n0000\n0000\n0000\n;", None)
    chart = song.charts[0]
    chart.rows = {48: "0100"}
    chart.raw_notes = ""
    assert simfile._load_ssc(simfile.dumps(song), None).charts[0].rows == {48: "0100"}


def test_a_sm_description_is_also_its_credit():
    song = simfile._load_sm("#TITLE:Foo;#NOTES:dance-single:Some\\:one:Hard:9:0,0,0,0,0:\n1000\n0000\n0000\n0000\n;", None)
    assert song.charts[0].credit == "Some:one"
    assert song.charts[0].difficulty == "Hard"


def test_an_escaped_semicolon_does_not_end_a_value():
    tags = dict(simfile.iter_tags("#TITLE:Foo\\;Bar;\n#ARTIST:Baz;"))
    assert tags == {"TITLE": "Foo\\;Bar", "ARTIST": "Baz"}


@pytest.mark.parametrize("music,files,expected", [
    ("song.ogg", ["song.ogg", "other.ogg"], "song.ogg"),
    ("SONG.OGG", ["song.ogg", "other.ogg"], "song.ogg"),         # wrong case
    ("gone.ogg", ["chart.ogg", "other.ogg"], "chart.ogg"),       # wrong tag, named like the simfile
    ("gone.ogg", ["only.mp3"], "only.mp3"),                      # wrong tag, nothing else there
    ("", ["only.mp3", "._only.mp3", "banner.png"], "only.mp3"),  # no tag, macOS metadata ignored
    ("gone.ogg", ["one.ogg", "two.ogg"], None),                  # no way to tell
    ("", [], None),
    ("notes.txt", ["notes.txt"], None),
])
def test_find_music(tmp_path, music, files, expected):
    for name in files:
        (tmp_path / name).write_bytes(b"")
    song = simfile.Song(path=tmp_path / "chart.ssc", tags={"MUSIC": music})
    found = simfile.find_music(song)
    assert (found.name.lower() if found else None) == expected  # Windows keeps the tag's spelling


def test_find_music_follows_a_path_out_of_the_song_folder(tmp_path):
    folder = tmp_path / "song"
    folder.mkdir()
    (tmp_path / "shared.ogg").write_bytes(b"")
    song = simfile.Song(path=folder / "chart.ssc", tags={"MUSIC": "../shared.ogg"})
    assert simfile.find_music(song).resolve() == (tmp_path / "shared.ogg").resolve()


@needs_example
def test_radar_values_match_those_the_game_wrote():
    song = simfile.load(EXAMPLE)
    chart = song.charts[0]
    expected = [float(v) for v in chart.radar.split(",")[:14]]
    values = metrics.radar_values(chart, song.timing, 115.584)
    computed = [values[key] for key in metrics.RADAR_ORDER]
    assert computed == pytest.approx(expected, abs=1e-3)
