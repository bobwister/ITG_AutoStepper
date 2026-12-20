"""Generating more difficulties for an existing simfile, and its timing against the one heard in its audio."""
import pytest

from autostepper import generate, simfile, sync
from autostepper.simfile import Timing
from test_open_chart import EXAMPLE, client, empty_queue, needs_example, post_files, wait, wait_voices  # noqa: F401


@pytest.fixture(scope="module")
def heard():
    return generate.listen(EXAMPLE / "Exquisite.ogg")


def open_example(client, tmp_path, change=lambda text: text):
    path = tmp_path / "Exquisite.ssc"
    path.write_text(change((EXAMPLE / "Exquisite.ssc").read_text(encoding="utf-8-sig")), encoding="utf-8")
    result = post_files(client, path, EXAMPLE / "Exquisite.ogg").json()
    return wait(client, result["created"][0]), simfile.load(path)


@needs_example
def test_difficulties_are_added_next_to_those_of_the_file(client, tmp_path):
    detail, original = open_example(client, tmp_path)
    song_id = detail["id"]
    assert detail["generable"] and detail["file_slots"] == ["Challenge", "Hard", "Medium"]

    wanted = [{"slot": "Hard"}, {"slot": "Easy"}]
    result = client.post("/api/generate", json={"song_ids": [song_id], "difficulties": wanted}).json()
    assert result == {"started": [song_id], "refused": []}
    after = wait(client, song_id)
    assert after["status"] == "done", after["error"]
    charts = after["chart_data"]
    assert charts["Hard"]["rows"] == detail["chart_data"]["Hard"]["rows"] and not charts["Hard"]["generated"]
    added = charts["Easy"]
    assert added["generated"] and len(added["rows"]) > 50 and added["credit"] == "AutoStepper"
    assert added["meter"] < charts["Medium"]["meter"]
    assert after["file_slots"] == ["Challenge", "Hard", "Medium"]
    assert after["exportable"]
    # The file's timing stands, whatever was heard.
    assert after["analysis"]["timing"] == detail["analysis"]["timing"]

    # Another version takes the place of the added chart, and of that one only.
    client.post("/api/generate", json={"song_ids": [song_id], "difficulties": [{"slot": "Easy", "seed": 77}], "seed": 77})
    again = wait(client, song_id)["chart_data"]
    assert again["Easy"]["rows"] != added["rows"]

    client.post("/api/export", json={"output_dir": str(tmp_path / "out")})
    saved = simfile.load(tmp_path / "out" / "Exquisite" / "Exquisite.ssc")
    assert saved.timing.offset == original.timing.offset and saved.timing.bpms == original.timing.bpms
    assert len(saved.charts) == len(original.charts) + 1
    assert [c.rows for c in saved.charts[:-1]] == [c.rows for c in original.charts]
    assert saved.charts[-1].difficulty == "Easy"
    assert saved.charts[-1].rows == dict(map(tuple, again["Easy"]["rows"]))
    assert saved.tags.get("CREDIT") == original.tags.get("CREDIT")


@needs_example
def test_the_charts_of_the_file_are_never_generated_over(client, tmp_path):
    detail, _ = open_example(client, tmp_path)
    result = client.post("/api/generate", json={"song_ids": [detail["id"]], "difficulties": [{"slot": "Hard"}]}).json()
    assert result["started"] == [] and "déjà" in result["refused"][0]


@needs_example
def test_the_interface_gets_both_timings_and_the_file_keeps_its_own(client, tmp_path):
    detail, _ = open_example(client, tmp_path, lambda text: text.replace("#OFFSET:-0.085000", "#OFFSET:-0.145000"))
    assert detail["analysis"]["timing"]["offset"] == pytest.approx(-0.145)
    detail = wait_voices(client, detail["id"])
    assert detail["sync_status"] == "ready"
    result = detail["sync"]
    assert result["tempo"] == "same" and result["file_offset"] == -0.145
    assert result["offset_ok"] is False and result["offset_gap_ms"] == pytest.approx(48, abs=5)
    assert detail["analysis"]["timing"]["offset"] == pytest.approx(-0.145) and not detail["edited"]

    # Once corrected by hand, the comparison follows.
    client.post(f"/api/songs/{detail['id']}/timing", json={"offset": result["offset"]})
    assert wait(client, detail["id"])["sync"]["offset_gap_ms"] == pytest.approx(0, abs=1)


@needs_example
@pytest.mark.parametrize("bpm, expected", [(140.0, "same"), (70.0, "double"), (280.0, "half"), (140.2, "other"), (128.0, "other")])
def test_bpm_gaps(heard, bpm, expected):
    result = sync.compare(Timing(offset=-0.0967, bpms=[(0.0, bpm)]), *heard)
    assert result["tempo"] == expected and result["bpm"] == 140.0 and result["file_bpm"] == bpm
    assert (result["offset"] is None) == (expected == "other")


@needs_example
def test_a_whole_beat_apart_is_the_same_sync_and_half_a_beat_is_not(heard):
    beat = 60.0 / 140.0
    for beats in (-8, 1, 3):
        assert sync.compare(Timing(offset=-0.0967 + beats * beat, bpms=[(0.0, 140.0)]), *heard)["offset_ok"]
    off = sync.compare(Timing(offset=-0.0967 + beat / 2, bpms=[(0.0, 140.0)]), *heard)
    assert not off["offset_ok"] and off["offbeat"]


@needs_example
def test_one_tempo_of_a_file_that_changes_bpm_is_no_disagreement(heard):
    result = sync.compare(Timing(offset=-0.0967, bpms=[(0.0, 140.0), (100.0, 93.0)]), *heard)
    assert result["tempo"] == "part" and result["offset"] is not None


def test_the_main_bpm_ignores_the_spikes_of_a_gimmick():
    timing = Timing(bpms=[(0.0, 150.0), (100.0, 100000.0), (101.0, 150.0)], stops=[(50.0, 0.5)], warps=[(120.0, 4.0)])
    assert timing.display_bpm()[1] == 100000.0
    assert sync.main_bpm(timing, 90.0) == 150.0


def test_auto_levels_follow_the_charts_of_the_file():
    assert generate.auto_meter_beside("Hard", {"Challenge": 13}, 9.0) == 11
    assert generate.auto_meter_beside("Challenge", {"Hard": 9}, 14.0) == 11
    # Between its neighbours, whatever the usual ladder says.
    assert generate.auto_meter_beside("Hard", {"Challenge": 11, "Medium": 10}, 9.0) == 10
    assert generate.auto_meter_beside("Medium", {"Hard": 3}, 12.0) == 3
    assert generate.auto_meter_beside("Hard", {}, 12.0) == generate.auto_meter_for_slot("Hard", 12.0)


@needs_example
def test_generated_notes_stay_out_of_warps_fakes_and_stops(heard):
    spectral, _ = heard
    timing = Timing(offset=-0.085, bpms=[(0.0, 140.0), (64.0, 70.0), (96.0, 140.0)], stops=[(32.0, 0.5)],
                    warps=[(100.0, 8.0)], fakes=[(120.0, 8.0)])
    song = simfile.Song(path=EXAMPLE / "Exquisite.ssc", timing=timing, charts=[simfile.Chart(rows={0: "1000"})])
    grid = generate.simfile_grid(generate.simfile_analysis(song, EXAMPLE / "Exquisite.ogg"), spectral)
    chart, _ = generate.generate_chart(grid, generate.ChartRequest(slot="Hard", meter=9))
    steps = [row for row, line in chart.rows.items() if set(line) & set("124")]
    assert len(steps) > 200 and not any(timing.is_fake_row(row) for row in steps)


@needs_example
def test_a_timing_no_grid_can_follow_is_refused(heard):
    song = simfile.Song(path=EXAMPLE / "Exquisite.ssc", timing=Timing(bpms=[(0.0, 100000.0)]),
                        charts=[simfile.Chart(rows={0: "1000"})])
    with pytest.raises(ValueError, match="synchro"):
        generate.simfile_grid(generate.simfile_analysis(song, EXAMPLE / "Exquisite.ogg"), heard[0])
