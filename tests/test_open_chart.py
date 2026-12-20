"""Opening an existing simfile: analysis, editing, saving, and the safety of the originals."""
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from autostepper import parity, server, simfile

EXAMPLE = Path(__file__).resolve().parent.parent / "_example" / "Exquisite"
needs_example = pytest.mark.skipif(not (EXAMPLE / "Exquisite.ogg").exists(), reason="example song not available")

STREAM = "\n,\n".join(["1000\n0100\n0010\n0001"] * 4)
SIMFILE = f"""#TITLE:Re\\:Start;
#ARTIST:Someone;
#CREDIT:Pack author;
#BANNER:../banner.png;
#MUSIC:song.ogg;
#OFFSET:-0.100000;
#BPMS:0.000=140.000;
#STOPS:8.000=0.500;
#FAKES:12.000=1.000;
#DISPLAYBPM:140.000;
#SPEEDS:0.000=2.000=0.000=0;
#BGCHANGES:0.000=bg.png=1.000=1=1=1;
#NOTEDATA:;
#STEPSTYPE:dance-single;
#DESCRIPTION:The hard one;
#DIFFICULTY:Hard;
#METER:9;
#CREDIT:Stepper A;
#NOTES:
{STREAM}
;
#NOTEDATA:;
#STEPSTYPE:dance-single;
#DESCRIPTION:First edit;
#DIFFICULTY:Edit;
#METER:10;
#CREDIT:Stepper B;
#NOTES:
{STREAM}
;
#NOTEDATA:;
#STEPSTYPE:dance-single;
#DESCRIPTION:Second edit;
#DIFFICULTY:Edit;
#METER:11;
#CREDIT:Stepper C;
#OFFSET:-0.500000;
#BPMS:0.000=70.000;
#SCROLLS:0.000=2.000;
#NOTES:
{STREAM}
;
#NOTEDATA:;
#STEPSTYPE:dance-double;
#DIFFICULTY:Hard;
#METER:9;
#NOTES:
10000000
00000000
00000001
00000000
;
"""


@pytest.fixture(scope="module")
def client():
    # The app only answers requests addressed to this machine by name.
    return TestClient(server.app, base_url="http://127.0.0.1")


@pytest.fixture(autouse=True)
def empty_queue():
    """The session is global to the app: each test starts with an empty queue."""
    server.session.songs.clear()
    server.session.order.clear()
    # Nor a profile or Physics readings left by another: under Physics, each opening would search the feet.
    server.session.profile = {"profile": "tech", "physics_model": "v2"}
    server._physics_readings.clear()


def post_files(client, *paths, route="/api/charts"):
    return client.post(route, files=[("files", (path.name, path.read_bytes())) for path in paths])


def wait(client, song_id):
    deadline = time.time() + 120
    while time.time() < deadline:
        detail = client.get(f"/api/songs/{song_id}").json()
        if detail["status"] not in ("pending", "analyzing", "generating"):
            return detail
        time.sleep(0.05)
    raise TimeoutError(song_id)


@pytest.fixture
def simfile_path(tmp_path):
    folder = tmp_path / "source"
    folder.mkdir()
    path = folder / "song.ssc"
    path.write_text(SIMFILE, encoding="utf-8")
    return path


@pytest.fixture
def opened(client, simfile_path):
    created = post_files(client, simfile_path).json()["created"]
    return wait(client, created[0])


@needs_example
def test_a_real_song_opens_like_a_generated_one(client):
    result = post_files(client, EXAMPLE / "Exquisite.ssc", EXAMPLE / "Exquisite.ogg").json()
    assert result["without_audio"] == []
    detail = wait(client, result["created"][0])
    assert detail["status"] == "done"
    assert detail["source"] == "simfile" and detail["has_audio"]
    assert detail["title"] == "Exquisite"
    assert set(detail["chart_data"]) == {"Challenge", "Hard", "Medium"}
    assert detail["analysis"]["timing"]["bpms"] == [[0.0, 140.0]]
    assert detail["duration"] == pytest.approx(115.584, abs=0.1)
    assert detail["analysis"]["waveform"]

    original = simfile.load(EXAMPLE / "Exquisite.ssc")
    chart = detail["chart_data"]["Challenge"]
    assert chart["meter"] == 10
    assert chart["credit"] == "Shpadoinkle"
    assert dict(map(tuple, chart["rows"])) == next(c for c in original.charts if c.difficulty == "Challenge").rows
    # What this is all for: feet on the notes, techniques on their rows.
    feet = chart["report"]["feet"]
    assert feet and set("".join(feet.values())) == {"l", "r", "-"}
    assert chart["report"]["tech_rows"]
    assert chart["report"]["stats"]["steps"] > 0
    assert client.get(f"/api/songs/{detail['id']}/audio").status_code == 200


def wait_voices(client, song_id):
    deadline = time.time() + 120
    while time.time() < deadline:
        detail = client.get(f"/api/songs/{song_id}").json()
        if detail["voices"] != "pending":
            return detail
        time.sleep(0.1)
    raise TimeoutError(song_id)


@needs_example
def test_the_voices_of_an_opened_song_come_after_its_charts(client):
    result = post_files(client, EXAMPLE / "Exquisite.ssc", EXAMPLE / "Exquisite.ogg").json()
    song_id = result["created"][0]
    detail = wait(client, song_id)
    # The charts are there first, the voices after: the separation takes seconds.
    assert detail["status"] == "done" and detail["chart_data"]
    assert detail["voices"] in ("pending", "ready")
    detail = wait_voices(client, song_id)
    assert detail["voices"] == "ready"
    voices = detail["analysis"]["voices"]
    assert all(voices["marks"][name] for name in ("kick", "snare", "melody"))
    assert len(voices["calm"]) == len(voices["lanes"]["kick"])

    # On a new timing, the same attacks fall on other rows.
    kicks = voices["marks"]["kick"]
    client.post(f"/api/songs/{song_id}/timing", json={"bpm": 70.0})
    detail = wait(client, song_id)
    assert detail["voices"] == "ready"
    moved = detail["analysis"]["voices"]["marks"]["kick"]
    assert moved and moved != kicks and max(row for row, _ in moved) < max(row for row, _ in kicks)


def test_without_audio_everything_but_the_music_works(client, simfile_path):
    result = post_files(client, simfile_path).json()
    assert result["without_audio"] == ["Re:Start"]
    detail = wait(client, result["created"][0])
    assert detail["status"] == "done"
    assert not detail["has_audio"]
    assert detail["music"] == "song.ogg"
    assert detail["chart_data"]["Hard"]["report"]["feet"]
    assert detail["duration"] > 0
    assert detail["analysis"]["waveform"] == []
    assert detail["voices"] == "" and detail["analysis"]["voices"] is None
    assert client.get(f"/api/songs/{detail['id']}/audio").status_code == 404


def test_an_unreadable_audio_file_only_loses_the_waveform(client, simfile_path):
    audio = simfile_path.with_name("song.ogg")
    audio.write_bytes(b"not audio at all" * 200)
    detail = wait(client, post_files(client, simfile_path, audio).json()["created"][0])
    assert detail["status"] == "done"
    assert detail["analysis"]["waveform"] == []
    assert detail["voices"] == ""
    assert detail["chart_data"]["Hard"]["report"]["feet"]


def test_charts_of_one_difficulty_stay_apart(opened):
    charts = opened["chart_data"]
    assert set(charts) == {"Hard", "Edit", "Edit-2"}
    assert charts["Edit"]["description"] == "First edit"
    assert charts["Edit-2"]["description"] == "Second edit"
    assert charts["Edit-2"]["name"] == "Edit"


def test_a_chart_is_analyzed_on_its_own_timing(opened):
    charts = opened["chart_data"]
    assert charts["Edit"]["timing"] is None
    assert charts["Edit-2"]["timing"]["bpms"] == [[0.0, 70.0]]
    # 16 notes over 15 beats, at each chart's tempo. Only the song's timing has a stop.
    assert charts["Edit"]["report"]["stats"]["avg_nps"] == pytest.approx(16 / (15 * 60 / 140 + 0.5), abs=0.01)
    assert charts["Edit-2"]["report"]["stats"]["avg_nps"] == pytest.approx(16 / (15 * 60 / 70), abs=0.01)


def test_song_timing_reaches_the_interface(opened):
    timing = opened["analysis"]["timing"]
    assert timing["offset"] == pytest.approx(-0.1)
    assert timing["stops"] == [[8.0, 0.5]]
    assert timing["delays"] == [] and timing["warps"] == []


def test_other_game_modes_are_set_aside(opened):
    assert opened["skipped_charts"] == 1


def test_a_file_with_nothing_to_analyze_says_so(client, tmp_path):
    path = tmp_path / "doubles.ssc"
    path.write_text("#TITLE:D;#BPMS:0=120;#NOTEDATA:;#STEPSTYPE:dance-double;#DIFFICULTY:Hard;#METER:9;#NOTES:\n10000000\n;", encoding="utf-8")
    detail = wait(client, post_files(client, path).json()["created"][0])
    assert detail["status"] == "error"
    assert "dance-single" in detail["error"]
    assert detail["chart_data"] == {}


def test_a_folder_with_both_formats_opens_the_ssc(client, simfile_path):
    twin = simfile_path.with_suffix(".sm")
    twin.write_text("#TITLE:Old;#BPMS:0=120;#NOTES:dance-single:x:Hard:1:0,0,0,0,0:\n1000\n;", encoding="utf-8")
    created = post_files(client, simfile_path, twin).json()["created"]
    assert len(created) == 1
    assert wait(client, created[0])["title"] == "Re:Start"


def test_a_batch_without_simfile_is_refused(client, tmp_path):
    path = tmp_path / "song.ogg"
    path.write_bytes(b"x")
    assert post_files(client, path).status_code == 400


def test_generation_needs_the_audio_of_an_opened_chart(client, opened):
    assert not opened["generable"] and opened["sync"] is None and opened["sync_status"] == ""
    result = client.post("/api/generate", json={"song_ids": [opened["id"]], "difficulties": [{"slot": "Easy"}]}).json()
    assert result["started"] == [] and "audio" in result["refused"][0]
    assert client.get(f"/api/songs/{opened['id']}").json()["chart_data"]["Hard"]["meter"] == 9


def edit(client, song_id, slot, rows, **fields):
    response = client.put(f"/api/songs/{song_id}/charts/{slot}", json={"rows": rows, **fields})
    assert response.status_code == 200
    return response.json()


def test_an_edit_updates_the_analysis(client, opened):
    before = opened["chart_data"]["Hard"]["report"]
    rows = [[row, line] for row, line in opened["chart_data"]["Hard"]["rows"][:8]]
    report = edit(client, opened["id"], "Hard", rows)["report"]
    assert report["stats"]["steps"] == 8 < before["stats"]["steps"]
    assert len(report["feet"]) == 8


def test_an_edit_keeps_keysounds_and_fakes(client, opened):
    edit(client, opened["id"], "Hard", [[0, "1000"], [48, "F00K"]])
    chart = client.get(f"/api/songs/{opened['id']}").json()["chart_data"]["Hard"]
    assert chart["rows"] == [[0, "1000"], [48, "F00K"]]


def test_an_unknown_chart_cannot_appear_in_an_opened_simfile(client, opened):
    assert client.put(f"/api/songs/{opened['id']}/charts/Beginner", json={"rows": []}).status_code == 404


def test_credit_stays_per_chart(client, opened):
    client.post(f"/api/songs/{opened['id']}/metadata", json={"credit": "New", "slot": "Hard"})
    charts = client.get(f"/api/songs/{opened['id']}").json()["chart_data"]
    assert charts["Hard"]["credit"] == "New"
    assert charts["Edit"]["credit"] == "Stepper B"


def test_retiming_keeps_the_notes_and_the_stops(client, opened):
    song_id = opened["id"]
    rows = opened["chart_data"]["Hard"]["rows"]
    result = client.post(f"/api/songs/{song_id}/timing", json={"bpm": 70.0, "offset": -0.2}).json()
    assert result["charts_kept"]
    detail = wait(client, song_id)
    assert detail["status"] == "done" and detail["label"] == "Chart existante, sans audio"
    assert detail["chart_data"]["Hard"]["rows"] == rows
    timing = detail["analysis"]["timing"]
    assert timing["bpms"] == [[0.0, 70.0]] and timing["offset"] == pytest.approx(-0.2)
    assert timing["stops"] == [[8.0, 0.5]]
    assert detail["chart_data"]["Hard"]["report"]["stats"]["avg_nps"] == pytest.approx(
        opened["chart_data"]["Hard"]["report"]["stats"]["avg_nps"] / 2, rel=0.05)
    assert detail["edited"]


def test_reapplying_the_same_timing_is_not_an_edit(client, opened):
    client.post(f"/api/songs/{opened['id']}/timing", json={"offset": -0.1})
    detail = wait(client, opened["id"])
    assert not detail["edited"] and not detail["exportable"]


def test_an_untouched_chart_is_not_saved(client, opened, tmp_path):
    assert not opened["exportable"]
    client.post("/api/export", json={"output_dir": str(tmp_path / "out")})
    assert not (tmp_path / "out" / "ReStart").exists()


def test_saving_only_changes_what_was_edited(client, opened, tmp_path):
    song_id = opened["id"]
    edit(client, song_id, "Hard", [[0, "0001"], [48, "0010"]], meter=8)
    assert client.get(f"/api/songs/{song_id}").json()["exportable"]

    result = client.post("/api/export", json={"song_ids": [song_id], "output_dir": str(tmp_path / "out")}).json()
    assert len(result["written"]) == 1
    assert "sans audio" in result["errors"][0]
    saved = simfile.load(result["written"][0])

    assert saved.title == "Re:Start"
    assert saved.artist == "Someone"
    assert saved.tags["CREDIT"] == "Pack author"
    assert saved.tags["BANNER"] == "../banner.png"
    assert saved.music == "song.ogg"
    assert saved.tags["DISPLAYBPM"] == "140.000"
    assert saved.tags["SPEEDS"] == "0.000=2.000=0.000=0"
    assert saved.tags["BGCHANGES"] == "0.000=bg.png=1.000=1=1=1"
    assert saved.timing.offset == pytest.approx(-0.1)
    assert saved.timing.stops == [(8.0, 0.5)]
    assert saved.timing.fakes == [(12.0, 1.0)]

    original = simfile._load_ssc(SIMFILE, None)
    assert [(c.steps_type, c.difficulty) for c in saved.charts] == [(c.steps_type, c.difficulty) for c in original.charts]
    hard, first_edit, second_edit, doubles = saved.charts
    assert hard.rows == {0: "0001", 48: "0010"}
    assert hard.meter == 8
    assert hard.credit == "Stepper A"
    assert first_edit.rows == original.charts[1].rows
    assert second_edit.rows == original.charts[2].rows
    assert second_edit.timing.bpms == [(0.0, 70.0)]
    assert second_edit.timing.offset == pytest.approx(-0.5)
    assert second_edit.extra_tags["SCROLLS"] == "0.000=2.000"
    assert doubles.rows == original.charts[3].rows


def test_saving_over_a_simfile_keeps_its_first_version(client, opened, tmp_path):
    folder = tmp_path / "out" / "ReStart"
    folder.mkdir(parents=True)
    target = folder / "ReStart.ssc"
    target.write_text("someone's work", encoding="utf-8")
    edit(client, opened["id"], "Hard", [[0, "0001"]])
    for _ in range(2):
        written = client.post("/api/export", json={"song_ids": [opened["id"]], "output_dir": str(tmp_path / "out")}).json()["written"]
        assert written == [str(target)]
    assert (folder / "ReStart.ssc.old").read_text(encoding="utf-8") == "someone's work"
    assert simfile.load(target).charts[0].rows == {0: "0001"}


def test_songs_of_the_same_title_do_not_overwrite_each_other(client, simfile_path, tmp_path):
    first, second = [wait(client, post_files(client, simfile_path).json()["created"][0]) for _ in range(2)]
    edit(client, first["id"], "Hard", [[0, "1000"]])
    edit(client, second["id"], "Hard", [[0, "0001"]])
    result = client.post("/api/export", json={"output_dir": str(tmp_path / "out")}).json()
    assert len(result["written"]) == 1
    assert any("même titre" in line for line in result["errors"])
    assert simfile.load(result["written"][0]).charts[0].rows == {0: "1000"}
    assert not (tmp_path / "out" / "ReStart" / "ReStart.ssc.old").exists()


def test_originals_survive_removing_the_song_from_the_queue(client, simfile_path):
    """Opening by path reads the user's real song folder: removal must not reach it."""
    audio = simfile_path.with_name("song.ogg")
    audio.write_bytes(b"not audio at all" * 200)
    entry = server._open_simfile(simfile_path)
    assert entry.has_audio
    assert entry.path.parent == server.session.upload_dir / entry.id
    assert wait(client, entry.id)["status"] == "done"

    assert client.delete(f"/api/songs/{entry.id}").status_code == 200
    assert simfile_path.read_text(encoding="utf-8") == SIMFILE
    assert audio.exists()
    assert not (server.session.upload_dir / entry.id).exists()


def test_opening_from_a_path_finds_the_audio_next_to_the_simfile(client, simfile_path):
    audio = simfile_path.with_name("song.ogg")
    audio.write_bytes(b"not audio at all" * 200)
    entry = server._open_simfile(simfile_path)
    assert client.get(f"/api/songs/{entry.id}/audio").content == audio.read_bytes()


def test_a_broken_file_lands_in_the_queue_as_an_error(client, tmp_path):
    entry = server._open_simfile(tmp_path / "gone.ssc")
    detail = wait(client, entry.id)
    assert detail["status"] == "error" and detail["label"] == "Chart illisible"
    assert client.delete(f"/api/songs/{entry.id}").status_code == 200


CROSSING = [[192, "1000"], [204, "0010"], [216, "0100"], [228, "1000"]]


def test_a_profile_reads_a_chart_without_touching_its_report(client, opened):
    song = opened["id"]
    assert client.put(f"/api/songs/{song}/charts/Hard", json={"rows": CROSSING}).status_code == 200
    reference = client.get(f"/api/songs/{song}").json()["chart_data"]["Hard"]["report"]
    assert reference["tech"]["crossovers"] == 1

    route = f"/api/songs/{song}/charts/Hard/reading"
    tech = client.post(route, json={"profile": "tech", "ds_bpm_min": 140, "ja_bpm_max": 120}).json()
    assert tech == {key: reference[key] for key in ("tech", "feet", "tech_rows", "hold_switches", "holds_let_go")}

    # 16ths at 140 BPM: above this limit, the player plays the crossover.
    above = client.post(route, json={"profile": "double_step", "ds_bpm_min": 120, "ja_bpm_max": 120}).json()
    assert above == tech

    double_step = client.post(route, json={"profile": "double_step", "ds_bpm_min": 140, "ja_bpm_max": 120}).json()
    assert double_step["tech"]["crossovers"] == 0 and double_step["tech"]["doublesteps"] == 1
    assert double_step["feet"]["228"] == "l---" and tech["feet"]["228"] == "r---"
    assert double_step["tech_rows"]["228"] == ["DS"] and tech["tech_rows"]["228"] == ["XO"]

    # An empty field is no limit on that side.
    assert client.post(route, json={"profile": "double_step"}).json() == tech
    assert client.get(f"/api/songs/{song}").json()["chart_data"]["Hard"]["report"] == reference


def test_the_engine_profile_reads_a_chart_as_the_game_does(client, opened):
    song = opened["id"]
    route = f"/api/songs/{song}/charts/Hard/reading"
    reference = client.get(f"/api/songs/{song}").json()["chart_data"]["Hard"]["report"]
    engine = client.post(route, json={"profile": "engine", "ds_bpm_min": 140}).json()
    assert set(engine) == {"tech", "feet", "tech_rows", "hold_switches", "holds_let_go"}
    assert engine["tech"]["kickswitches"] == 0
    assert engine["tech"]["holdswitches"] == 0 and engine["hold_switches"] == []
    assert not any("KS" in tags for tags in engine["tech_rows"].values())
    assert engine["feet"].keys() == reference["feet"].keys()
    assert client.get(f"/api/songs/{song}").json()["chart_data"]["Hard"]["report"] == reference


# Measure 61 of Paradial Resonator (ITL Online 2026, Challenge 13, BXF+ HS, 156 BPM), from measure 2: Right held by the
# right foot, Up, Down, Down, Up, then Right as the hold ends, and a run.
PARADIAL_61 = {192: "0002", 216: "0010", 228: "0100", 264: "0100", 276: "0010", 282: "0003", 288: "0001", 300: "1000",
               312: "0100", 324: "0010", 336: "0001"}
TIMING_156 = simfile.Timing(offset=0.0, bpms=[(0.0, 156.0)])


def test_the_robot_is_told_which_notes_the_foot_on_a_hold_plays_alone():
    # Down with the right foot, which lets go of Right for the left foot to step back onto it (HS and XO), then Up with
    # the left foot, which lets go of Right a 16th before its end: neither foot keeps the hold in a bracket.
    chart = simfile.Chart()
    chart.rows.update(PARADIAL_61)
    tech = server._reading_dict(chart, TIMING_156)
    assert tech["feet"][228] == "-r--" and tech["feet"][276] == "--l-"
    assert tech["hold_switches"] == [[240, 3, "l", ["HS", "XO"]]]
    assert tech["holds_let_go"] == [[228, 3], [276, 3]]
    # A player who avoids crossovers taps Down twice beside Right, keeping it (BT): no foot lets go of it.
    double_step = server._reading_dict(chart, TIMING_156, profile=parity.DoubleStepProfile())
    assert double_step["tech_rows"] == {228: ["BT"], 264: ["BT"]} and double_step["holds_let_go"] == []


def test_a_hold_the_other_foot_takes_with_its_note_is_not_let_go():
    # MIND (Maxx Simz #3, Challenge 12, 125 BPM), measure 34: Down rolled, [LU] by the left foot, then [UR] by the
    # right foot, and back (BR). As a player reads it, the roll changes feet before each bracket: the foot on it
    # taps it a 16th after the bracket before, then the other one takes it a 16th before the next, a tap with no note
    # (FS), sent with the steps back of the hold switches. Not a hold the robot lets go of, whose key would go off.
    chart = simfile.Chart()
    chart.rows.update({192: "1000", 204: "0011", 216: "0400", 240: "1010", 276: "0011", 312: "1010", 348: "0302"})
    reading = server._reading_dict(chart, simfile.Timing(offset=0.0, bpms=[(0.0, 125.0)]))
    assert reading["feet"][276] == "--rr" and reading["tech_rows"][276] == ["BR"]
    assert [step for step in reading["hold_switches"] if step[0] < 300] == [
        [228, 1, "r", ["FS"]], [252, 1, "r", []], [264, 1, "l", ["FS"]]]
    assert reading["holds_let_go"] == []


def test_a_reading_refuses_what_is_not_a_chart_or_a_profile(client, opened):
    song = opened["id"]
    assert client.post(f"/api/songs/{song}/charts/Beginner/reading", json={}).status_code == 404
    assert client.post(f"/api/songs/{song}/charts/Hard/reading", json={"profile": "jacks"}).status_code == 422
    assert client.post(f"/api/songs/{song}/charts/Hard/reading", json={"profile": "double_step", "ja_bpm_max": -1}).status_code == 422


def test_physics_profile_exports_its_own_trajectory_and_preserves_the_report(client, opened):
    song = opened["id"]
    route = f"/api/songs/{song}/charts/Hard/reading"
    before = client.get(f"/api/songs/{song}").json()["chart_data"]["Hard"]["report"]
    response = client.post(route, json={"profile": "physics", "physics_model": "v2"})
    assert response.status_code == 200, response.text
    reading = response.json()
    assert reading["physics"]["model"] == "reduced-v1"
    assert reading["physics"]["l"] and reading["physics"]["r"]
    assert reading["feet"]
    assert client.get(f"/api/songs/{song}").json()["chart_data"]["Hard"]["report"] == before
    # The Double step parameters have no role in a physical reading.
    assert client.post(route, json={"profile": "physics", "ds_bpm_min": 999, "ja_bpm_max": 0}).json() == reading
    assert client.post(route, json={"profile": "physics", "physics_model": "unknown"}).status_code == 422


def test_physics_profile_reads_with_the_v3_robot(client, opened):
    # The 3D v3 robot asks for its own legs and soles (robot3d.js's MODELS.v3).
    from autostepper import physics
    route = f"/api/songs/{opened['id']}/charts/Hard/reading"
    response = client.post(route, json={"profile": "physics", "physics_model": "v3"})
    assert response.status_code == 200, response.text
    trajectory = response.json()["physics"]
    assert trajectory["rig"] == "v3" and trajectory["body"] == list(physics.BODY["v3"])
    assert trajectory["l"] and trajectory["r"]


def test_physics_failure_is_explicit_and_does_not_fall_back_to_tech(client, opened, monkeypatch):
    from autostepper import physics
    def impossible(*args, **kwargs):
        raise physics.NoTrajectory("Aucune trajectoire dans ce modèle")
    monkeypatch.setattr(physics, "analyze", impossible)
    result = client.post(f"/api/songs/{opened['id']}/charts/Hard/reading", json={"profile": "physics"})
    assert result.status_code == 422
    assert result.json() == {"detail": "Aucune trajectoire dans ce modèle"}


def test_under_physics_a_song_opens_at_once_and_its_feet_are_searched_behind_it(client, simfile_path, monkeypatch):
    import threading
    from autostepper import physics
    real, calls, release = physics.analyze, [], threading.Event()
    def slow(*args, **kwargs):
        calls.append(args)
        release.wait(10)
        return real(*args, **kwargs)
    monkeypatch.setattr(physics, "analyze", slow)
    # The viewer's profile, said by its interface.
    assert client.post("/api/profile", json={"profile": "physics", "physics_model": "v2"}).status_code == 200
    opened = wait(client, post_files(client, simfile_path).json()["created"][0])
    assert opened["status"] == "done" and not release.is_set()  # open while its search is still waiting
    release.set()
    response = client.post(f"/api/songs/{opened['id']}/charts/Hard/reading", json={"profile": "physics", "physics_model": "v2"})
    assert response.status_code == 200, response.text
    assert response.json()["physics"]["l"] and response.json()["feet"]
    # Hard and the first Edit share their notes and timing, the second Edit has its own: two searches in all,
    # whether the background or the editor did each of them.
    deadline = time.time() + 60
    while len(server._physics_readings) < 2 and time.time() < deadline:
        time.sleep(0.05)
    assert len(server._physics_readings) == 2 and len(calls) == 2


def test_the_search_in_the_background_gives_way_to_the_editor(opened, monkeypatch):
    from autostepper import physics
    calls = []
    def search(*args, **kwargs):
        calls.append(args)
        return dict.fromkeys(parity.COUNT_KEYS, 0), [], [], None
    monkeypatch.setattr(physics, "analyze", search)
    server.session.profile = {"profile": "physics", "physics_model": "v2"}
    entry = server.session.get(opened["id"])
    with server._asked_by_the_editor():
        server._search_physics_later(entry, {"Hard": entry.charts["Hard"]})
        time.sleep(0.5)
        assert not calls
    deadline = time.time() + 10
    while not calls and time.time() < deadline:
        time.sleep(0.05)
    assert len(calls) == 1


def test_other_profiles_open_without_a_physics_search(client, simfile_path, monkeypatch):
    from autostepper import physics
    def searched(*args, **kwargs):
        raise AssertionError("Physics searched under Tech")
    monkeypatch.setattr(physics, "analyze", searched)
    assert wait(client, post_files(client, simfile_path).json()["created"][0])["status"] == "done"


def test_a_physics_reading_asked_twice_meanwhile_is_searched_once(opened, monkeypatch):
    import threading
    from autostepper import physics
    entry = server.session.get(opened["id"])
    chart = entry.charts["Hard"]
    real, calls, started, release = physics.analyze, [], threading.Event(), threading.Event()
    def slow(*args, **kwargs):
        calls.append(args)
        started.set()
        release.wait(10)
        return real(*args, **kwargs)
    monkeypatch.setattr(physics, "analyze", slow)
    results = []
    def read():
        results.append(server._physics_reading(chart, server._timing_of(entry, chart), "v2"))
    first = threading.Thread(target=read)
    first.start()
    assert started.wait(10)
    second = threading.Thread(target=read)
    second.start()
    release.set()
    first.join(30)
    second.join(30)
    assert len(calls) == 1 and len(results) == 2 and results[0] is results[1]


def test_a_physics_failure_is_kept_with_the_chart(opened, monkeypatch):
    from autostepper import physics
    calls = []
    def impossible(*args, **kwargs):
        calls.append(args)
        raise physics.NoTrajectory("Aucune trajectoire dans ce modèle")
    monkeypatch.setattr(physics, "analyze", impossible)
    route = f"/api/songs/{opened['id']}/charts/Hard/reading"
    client = TestClient(server.app, base_url="http://127.0.0.1")
    for _ in range(2):
        result = client.post(route, json={"profile": "physics"})
        assert result.status_code == 422 and result.json() == {"detail": "Aucune trajectoire dans ce modèle"}
    assert len(calls) == 1
