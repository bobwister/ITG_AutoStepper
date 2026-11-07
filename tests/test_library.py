"""The song library: a reference Songs folder, scanned and opened into the work zone."""
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from autostepper import library as songs_library, server

NOTES = "1000\n0100\n0010\n0001\n"


def ssc(title="Song", artist="Someone", charts=(("dance-single", "Hard", 9),), extra=""):
    blocks = "".join(
        f"#NOTEDATA:;\n#STEPSTYPE:{kind};\n#DIFFICULTY:{difficulty};\n#METER:{meter};\n#NOTES:\n{NOTES};\n"
        for kind, difficulty, meter in charts)
    return f"#TITLE:{title};\n#ARTIST:{artist};\n#MUSIC:song.ogg;\n#BPMS:0=120;\n{extra}{blocks}"


@pytest.fixture
def client():
    return TestClient(server.app, base_url="http://127.0.0.1")


@pytest.fixture(autouse=True)
def fresh_session(monkeypatch, tmp_path):
    server.session.songs.clear()
    server.session.order.clear()
    monkeypatch.setattr(server, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(server.session, "config", {"output_dir": str(tmp_path / "out")})
    monkeypatch.setattr(server, "library", songs_library.Library())


@pytest.fixture
def songs_dir(tmp_path):
    root = tmp_path / "Songs"
    for pack, folder, text in [
        ("Pack A", "Alpha", ssc("Alpha", "Zed", (("dance-single", "Beginner", 2), ("dance-single", "Challenge", 12)))),
        ("Pack A", "Beta", ssc("Béta", "Ann", (("dance-single", "Hard", 9), ("dance-double", "Hard", 10)))),
        ("Pack B", "Gamma", ssc("Gamma", "Bob", (("dance-double", "Hard", 10),))),
    ]:
        (root / pack / folder).mkdir(parents=True)
        (root / pack / folder / "song.ssc").write_text(text, encoding="utf-8")
    return root


def scanned(client, root):
    assert client.post("/api/library/root", json={"path": str(root)}).status_code == 200
    deadline = time.time() + 20
    while time.time() < deadline:
        info = client.get("/api/state").json()["library"]
        if info["status"] != "scanning":
            return info
        time.sleep(0.02)
    raise TimeoutError


def wait(client, song_id):
    deadline = time.time() + 60
    while time.time() < deadline:
        detail = client.get(f"/api/songs/{song_id}").json()
        if detail["status"] not in ("pending", "analyzing", "generating"):
            return detail
        time.sleep(0.05)
    raise TimeoutError(song_id)


def test_the_scan_lists_packs_songs_and_their_single_charts(client, songs_dir):
    info = scanned(client, songs_dir)
    assert (info["status"], info["count"]) == ("ready", 3)
    songs = {song["title"]: song for song in client.get("/api/library").json()["songs"]}
    assert songs["Alpha"]["pack"] == "Pack A" and songs["Gamma"]["pack"] == "Pack B"
    assert songs["Alpha"]["artist"] == "Zed"
    assert songs["Alpha"]["charts"] == [{"difficulty": "Beginner", "meter": 2}, {"difficulty": "Challenge", "meter": 12}]
    assert songs["Béta"]["charts"] == [{"difficulty": "Hard", "meter": 9}]  # the double chart is not listed
    assert songs["Gamma"]["charts"] == []


def test_the_folder_is_remembered_and_read_again_at_startup(client, songs_dir):
    scanned(client, songs_dir)
    assert server.session.config["songs_dir"] == str(songs_dir)
    assert server.CONFIG_PATH.exists()
    server.library = songs_library.Library()
    with TestClient(server.app, base_url="http://127.0.0.1"):  # entering the client runs the startup
        deadline = time.time() + 20
        while server.library.summary()["status"] == "scanning" and time.time() < deadline:
            time.sleep(0.02)
    assert server.library.summary()["count"] == 3


def test_a_missing_folder_is_refused_and_not_remembered(client, tmp_path):
    response = client.post("/api/library/root", json={"path": str(tmp_path / "nowhere")})
    assert response.status_code == 400
    assert "songs_dir" not in server.session.config


def test_an_empty_path_forgets_the_folder(client, songs_dir):
    scanned(client, songs_dir)
    assert client.post("/api/library/root", json={"path": ""}).json()["status"] == "idle"
    assert client.get("/api/library").json()["songs"] == []
    assert "songs_dir" not in server.session.config


def test_a_sm_is_listed_and_the_ssc_beats_it(tmp_path):
    folder = tmp_path / "Songs" / "Pack" / "Both"
    folder.mkdir(parents=True)
    (folder / "a.sm").write_text("#TITLE:From sm;#NOTES:\n     dance-single:\n     :\n     Hard:\n     7:\n     0,0,0,0,0:\n1000\n;", encoding="utf-8")
    only_sm = tmp_path / "Songs" / "Pack" / "Old"
    only_sm.mkdir()
    (only_sm / "b.sm").write_text("#TITLE:Old song;#NOTES:\n     dance-single:\n     :\n     Challenge:\n     11:\n     0,0,0,0,0:\n1000\n;", encoding="utf-8")
    (folder / "a.ssc").write_text(ssc("From ssc"), encoding="utf-8")
    library = songs_library.Library()
    library.scan_now(tmp_path / "Songs")
    songs = {song["title"]: song for song in library.songs}
    assert set(songs) == {"From ssc", "Old song"}
    assert songs["Old song"]["charts"] == [{"difficulty": "Challenge", "meter": 11}]


def test_a_song_without_a_title_takes_its_folder_name_and_a_loose_song_has_no_pack(tmp_path):
    root = tmp_path / "Songs"
    (root / "Loose").mkdir(parents=True)
    (root / "Loose" / "x.ssc").write_text("#ARTIST:No title;", encoding="utf-8")
    library = songs_library.Library()
    library.scan_now(root)
    [song] = library.songs
    assert (song["title"], song["pack"], song["charts"]) == ("Loose", songs_library.ROOT_PACK, [])


def test_hidden_folders_and_macos_metadata_are_ignored(tmp_path):
    root = tmp_path / "Songs"
    for folder, name in [(".git/Pack/Song", "x.ssc"), ("$RECYCLE.BIN/Song", "x.ssc"), ("Pack/Real", "._x.ssc")]:
        (root / folder).mkdir(parents=True)
        (root / folder / name).write_text(ssc(), encoding="utf-8")
    library = songs_library.Library()
    library.scan_now(root)
    assert library.songs == []


def test_a_header_with_escapes_and_comments_is_read_without_the_notes(tmp_path):
    path = tmp_path / "x.ssc"
    path.write_text(ssc("Re\\:Start", extra="// a comment\n#SUBTITLE:(feat. X);\n"), encoding="utf-8")
    header = songs_library.read_header(path)
    assert (header["title"], header["subtitle"]) == ("Re:Start", "(feat. X)")


def test_ids_survive_a_new_scan(client, songs_dir):
    scanned(client, songs_dir)
    first = {song["title"]: song["id"] for song in client.get("/api/library").json()["songs"]}
    scanned(client, songs_dir)
    assert {song["title"]: song["id"] for song in client.get("/api/library").json()["songs"]} == first


def test_opening_a_song_brings_it_into_the_work_zone_once(client, songs_dir):
    scanned(client, songs_dir)
    alpha = next(s for s in client.get("/api/library").json()["songs"] if s["title"] == "Alpha")
    result = client.post("/api/library/open", json={"id": alpha["id"]}).json()
    assert result["existing"] is False and len(result["created"]) == 1
    detail = wait(client, result["created"][0])
    assert detail["source_path"] == alpha["simfile"]
    assert [c["slot"] for c in detail["charts"]] == ["Beginner", "Challenge"]

    again = client.post("/api/library/open", json={"id": alpha["id"]}).json()
    assert again["existing"] is True and again["created"] == result["created"]
    assert len(server.session.order) == 1


def test_a_song_without_single_charts_cannot_be_opened(client, songs_dir):
    scanned(client, songs_dir)
    gamma = next(s for s in client.get("/api/library").json()["songs"] if s["title"] == "Gamma")
    assert client.post("/api/library/open", json={"id": gamma["id"]}).status_code == 400
    assert server.session.order == []


def test_a_song_that_moved_or_an_unknown_id_say_to_scan_again(client, songs_dir):
    scanned(client, songs_dir)
    alpha = next(s for s in client.get("/api/library").json()["songs"] if s["title"] == "Alpha")
    Path(alpha["simfile"]).unlink()
    assert client.post("/api/library/open", json={"id": alpha["id"]}).status_code == 404
    assert client.post("/api/library/open", json={"id": "nope"}).status_code == 404


def test_opening_never_touches_the_library(client, songs_dir):
    scanned(client, songs_dir)
    before = {path: path.read_bytes() for path in songs_dir.rglob("*") if path.is_file()}
    alpha = next(s for s in client.get("/api/library").json()["songs"] if s["title"] == "Alpha")
    song_id = client.post("/api/library/open", json={"id": alpha["id"]}).json()["created"][0]
    wait(client, song_id)
    client.delete(f"/api/songs/{song_id}")
    assert {path: path.read_bytes() for path in songs_dir.rglob("*") if path.is_file()} == before


def test_rescan_needs_a_folder_and_finds_new_songs(client, songs_dir):
    assert client.post("/api/library/rescan").status_code == 400
    scanned(client, songs_dir)
    new = songs_dir / "Pack B" / "Delta"
    new.mkdir()
    (new / "d.ssc").write_text(ssc("Delta"), encoding="utf-8")
    client.post("/api/library/rescan")
    deadline = time.time() + 20
    while server.library.summary()["status"] == "scanning" and time.time() < deadline:
        time.sleep(0.02)
    assert server.library.summary()["count"] == 4


def test_the_folder_dialog_answer_is_used_and_cancelling_changes_nothing(client, monkeypatch, songs_dir):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout='""\n'))
    assert client.post("/api/library/browse").json()["status"] == "idle"
    assert "songs_dir" not in server.session.config

    answer = str(songs_dir).replace("\\", "/")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=f'"{answer}"\n'))
    assert client.post("/api/library/browse").status_code == 200
    assert Path(server.session.config["songs_dir"]) == Path(answer)


def test_a_dialog_that_cannot_open_says_what_to_do_instead(client, monkeypatch):
    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "python")

    monkeypatch.setattr(subprocess, "run", fail)
    response = client.post("/api/library/browse")
    assert response.status_code == 501 and "chemin" in response.json()["detail"]
