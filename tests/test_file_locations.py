"""Where files are: the location of a loaded song, and showing folders in the file explorer."""
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from autostepper import desktop, server

SIMFILE = "#TITLE:Song;#MUSIC:song.ogg;#BPMS:0=120;#NOTEDATA:;#STEPSTYPE:dance-single;#DIFFICULTY:Hard;#METER:5;#NOTES:\n1000\n0100\n0010\n0001\n;"


@pytest.fixture
def client():
    return TestClient(server.app, base_url="http://127.0.0.1")


@pytest.fixture(autouse=True)
def fresh_session(monkeypatch, tmp_path):
    """An empty queue, and a configuration that isn't the user's: browsing saves it."""
    server.session.songs.clear()
    server.session.order.clear()
    monkeypatch.setattr(server, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(server.session, "config", {"output_dir": str(tmp_path / "out")})


@pytest.fixture
def shown(monkeypatch):
    """What would have opened in the file explorer."""
    paths = []
    monkeypatch.setattr(desktop, "show", paths.append)
    return paths


@pytest.fixture
def song_folder(tmp_path):
    folder = tmp_path / "Pack d'été" / "Song"
    folder.mkdir(parents=True)
    return folder


@pytest.fixture
def simfile_path(song_folder):
    path = song_folder / "song.ssc"
    path.write_text(SIMFILE, encoding="utf-8")
    return path


@pytest.fixture
def audio_path(song_folder):
    path = song_folder / "song.ogg"
    path.write_bytes(b"not audio at all" * 200)
    return path


def pick(monkeypatch, *paths):
    monkeypatch.setattr(server, "_pick_files", lambda *args: list(paths))


def wait(client, song_id):
    deadline = time.time() + 60
    while time.time() < deadline:
        detail = client.get(f"/api/songs/{song_id}").json()
        if detail["status"] not in ("pending", "analyzing", "generating"):
            return detail
        time.sleep(0.05)
    raise TimeoutError(song_id)


@pytest.mark.parametrize("route", ["/api/charts/browse", "/api/songs/browse"])
def test_a_simfile_chosen_on_disk_knows_where_it_came_from(client, monkeypatch, simfile_path, route):
    pick(monkeypatch, simfile_path)
    created = client.post(route).json()["created"]
    assert wait(client, created[0])["source_path"] == str(simfile_path)


def test_a_dropped_file_has_no_known_location(client, simfile_path, shown):
    created = client.post("/api/charts", files=[("files", (simfile_path.name, simfile_path.read_bytes()))]).json()["created"]
    assert wait(client, created[0])["source_path"] == ""
    assert client.post(f"/api/songs/{created[0]}/reveal").status_code == 404
    assert shown == []


def test_an_audio_file_chosen_on_disk_is_copied_and_its_original_left_alone(client, monkeypatch, audio_path):
    original = audio_path.read_bytes()
    pick(monkeypatch, audio_path)
    song_id = client.post("/api/songs/browse").json()["created"][0]
    assert wait(client, song_id)["source_path"] == str(audio_path)
    assert server.session.songs[song_id].path.parent == server.session.upload_dir / song_id

    assert client.delete(f"/api/songs/{song_id}").status_code == 200
    assert audio_path.read_bytes() == original


def test_the_drop_zone_opens_a_simfile_with_its_audio_rather_than_the_audio_alone(client, monkeypatch, simfile_path, audio_path):
    twin = simfile_path.with_suffix(".sm")
    twin.write_text(SIMFILE, encoding="utf-8")
    pick(monkeypatch, audio_path, twin, simfile_path)
    created = client.post("/api/songs/browse").json()["created"]
    assert len(created) == 1
    detail = wait(client, created[0])
    assert detail["source_path"] == str(simfile_path)
    assert detail["has_audio"]


@pytest.mark.parametrize("route", ["/api/charts/browse", "/api/songs/browse"])
def test_a_file_of_another_kind_is_refused(client, monkeypatch, song_folder, route):
    pick(monkeypatch, song_folder / "notes.txt")
    assert client.post(route).status_code == 400
    assert server.session.order == []


@pytest.mark.parametrize("route", ["/api/charts/browse", "/api/songs/browse"])
def test_cancelling_the_dialog_opens_nothing_and_saves_nothing(client, monkeypatch, route):
    pick(monkeypatch)
    assert client.post(route).json()["created"] == []
    assert not server.CONFIG_PATH.exists()


def test_each_dialog_opens_where_the_last_one_of_its_kind_left_off(client, monkeypatch, simfile_path):
    pick(monkeypatch, simfile_path)
    client.post("/api/charts/browse")
    assert server.session.config["chart_dir"] == str(simfile_path.parent.parent)
    client.post("/api/songs/browse")
    assert server.session.config["song_dir"] == str(simfile_path.parent)


@pytest.mark.parametrize("output, expected", [('["C:/Songs/a b/c.ssc", "C:/d.sm"]\n', [Path("C:/Songs/a b/c.ssc"), Path("C:/d.sm")]), ('""\n', []), ("[]\n", [])])
def test_the_dialog_answer_is_read_in_every_form_it_takes(monkeypatch, output, expected):
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(args, 0, stdout=output))
    assert server._pick_files("Title", ("Files", "*.ssc"), "") == expected


def test_a_dialog_that_cannot_open_says_what_to_do_instead(client, monkeypatch):
    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "python")

    monkeypatch.setattr(subprocess, "run", fail)
    response = client.post("/api/songs/browse")
    assert response.status_code == 501
    assert "déposez" in response.json()["detail"]


def open_from_disk(client, path):
    entry = server._open_simfile(path, source=path)
    wait(client, entry.id)
    return entry.id


def test_reveal_shows_the_source_file(client, simfile_path, shown):
    result = client.post(f"/api/songs/{open_from_disk(client, simfile_path)}/reveal").json()
    assert shown == [simfile_path]
    assert result == {"opened": str(simfile_path), "exists": True}


def test_reveal_falls_back_on_the_folder_of_a_file_that_moved(client, simfile_path, shown):
    song_id = open_from_disk(client, simfile_path)
    simfile_path.unlink()
    result = client.post(f"/api/songs/{song_id}/reveal").json()
    assert shown == [simfile_path.parent]
    assert result == {"opened": str(simfile_path.parent), "exists": False}


def test_reveal_falls_back_on_what_is_left_of_a_folder_that_moved(client, simfile_path, shown):
    song_id = open_from_disk(client, simfile_path)
    simfile_path.unlink()
    simfile_path.parent.rmdir()
    assert client.post(f"/api/songs/{song_id}/reveal").json()["exists"] is False
    assert shown == [simfile_path.parent.parent]


def test_reveal_of_an_unknown_song_is_refused(client, shown):
    assert client.post("/api/songs/nothing/reveal").status_code == 404
    assert shown == []


def test_open_folder_shows_an_existing_folder(client, tmp_path, shown):
    result = client.post("/api/open_folder", json={"output_dir": str(tmp_path)}).json()
    assert shown == [tmp_path]
    assert result == {"opened": str(tmp_path), "exists": True}


def test_open_folder_of_a_folder_not_created_yet_shows_its_closest_parent(client, tmp_path, shown):
    result = client.post("/api/open_folder", json={"output_dir": str(tmp_path / "Pack" / "Song" / "Deep")}).json()
    assert shown == [tmp_path]
    assert result == {"opened": str(tmp_path), "exists": False}


def test_open_folder_without_a_path_uses_the_configured_one(client, tmp_path, shown):
    assert client.post("/api/open_folder", json={"output_dir": ""}).json()["exists"] is False
    assert shown == [tmp_path]


def test_a_folder_that_cannot_be_reached_says_so(client, monkeypatch, shown):
    monkeypatch.setattr(Path, "is_dir", lambda self: False)
    response = client.post("/api/open_folder", json={"output_dir": r"Z:\Songs"})
    assert response.status_code == 404
    assert shown == []


def test_a_failure_to_open_the_explorer_is_reported(client, monkeypatch, tmp_path):
    def fail(path):
        raise OSError("no explorer")

    monkeypatch.setattr(desktop, "show", fail)
    response = client.post("/api/open_folder", json={"output_dir": str(tmp_path)})
    assert response.status_code == 500
    assert "no explorer" in response.json()["detail"]


@pytest.fixture
def explorer_windows(monkeypatch):
    """The Explorer windows on screen, as the test sets them."""
    windows = {}
    monkeypatch.setattr(desktop, "_explorer_windows", lambda: windows)
    monkeypatch.setattr(desktop, "NEW_WINDOW_GRACE", 0.0)
    monkeypatch.setattr(desktop, "TIMEOUT", 0.2)
    return windows


def test_a_new_explorer_window_is_the_one_to_show(explorer_windows):
    explorer_windows.update({1: "Songs : Explorateur de fichiers", 2: "Other : Explorateur de fichiers"})
    assert desktop._wait_for_window({1}, "Songs") == 2


def test_without_a_new_window_the_one_on_that_folder_is_shown(explorer_windows):
    explorer_windows.update({1: "Other - File Explorer", 2: "songs et 2 autres onglets : Explorateur de fichiers"})
    assert desktop._wait_for_window({1, 2}, "Songs") == 2


def test_a_window_on_a_folder_of_a_similar_name_is_left_alone(explorer_windows):
    explorer_windows.update({1: "Songs 2 : Explorateur de fichiers", 2: "Songs2 : Explorateur de fichiers"})
    assert desktop._wait_for_window({1, 2}, "Songs 2") == 1
    assert desktop._wait_for_window({2}, "Song") == 1
    explorer_windows.pop(1)
    assert desktop._wait_for_window({2}, "Songs") is None


def test_a_drive_root_is_not_found_by_its_empty_name(explorer_windows):
    explorer_windows.update({1: "Disque local (C:) : Explorateur de fichiers"})
    assert desktop._wait_for_window({1}, "") is None
