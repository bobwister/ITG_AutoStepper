"""The live robot: the chart the game plays, read for the robot, and the messages from the game to the pages."""
import json
import os
from pathlib import Path

import anyio
import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketDenialResponse
from starlette.websockets import WebSocketDisconnect

from autostepper import simfile
from robot_live import charts, server, style

SIMFILE = """#TITLE:Robot Test;
#ARTIST:AutoStepper;
#OFFSET:0;
#BPMS:0=120;
#NOTEDATA:;
#STEPSTYPE:dance-single;
#DIFFICULTY:Challenge;
#METER:9;
#NOTES:
1000
0100
0010
0001
,
2000
0100
3010
0001
;
#NOTEDATA:;
#STEPSTYPE:dance-single;
#DIFFICULTY:Edit;
#DESCRIPTION:First;
#METER:10;
#NOTES:
1000
0000
0000
0000
;
#NOTEDATA:;
#STEPSTYPE:dance-single;
#DIFFICULTY:Edit;
#DESCRIPTION:Second;
#METER:12;
#NOTES:
0001
0000
0000
0000
;
#NOTEDATA:;
#STEPSTYPE:dance-double;
#DIFFICULTY:Hard;
#METER:8;
#NOTES:
10000000
00000000
00000000
00000000
;
"""

# The test client addresses "testserver" by default, which the server refuses: it serves this machine only.
WS = "ws://127.0.0.1"
# This machine as the network knows it, and another machine of the network.
LAN = "192.168.1.11:8766"
ELSEWHERE = ("192.168.1.20", 50000)

CHART = {"type": "chart", "player": "P1", "simfile": SIMFILE, "kind": "ssc",
         "steps_type": "dance-single", "difficulty": "Challenge"}


@pytest.fixture
def song():
    return simfile._load_ssc(SIMFILE, None)


# The model's rating of every chart, in the tests that go through the server: it comes after the chart.
RATED = 9.5
# The robot's style when reglages.py sets none by hand.
SETTINGS = {"type": "settings", "low": None, "centre": None, "anticipation": None, "view": "back", "error": None}


@pytest.fixture
def settings_file(tmp_path):
    return tmp_path / "reglages.py"


@pytest.fixture
def client(monkeypatch, settings_file):
    # A fresh hub for each test: the server keeps what the game plays between connections. No chart read before,
    # and a reglages.py of its own (none yet), not the one the robot is set with.
    server.hub = server.Hub(settings_file)
    monkeypatch.setattr(charts, "_known", type(charts._known)())
    monkeypatch.setattr(charts, "_rated", lambda chart, timing: RATED)
    with TestClient(server.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as test_client:
        yield test_client


@pytest.fixture
def network(monkeypatch, client):
    """Another machine of the network, robot_live started with --reseau."""
    monkeypatch.setattr(server, "NETWORK", True)
    with TestClient(server.app, base_url=f"http://{LAN}", client=ELSEWHERE) as other:
        yield other


def test_the_chart_played_is_found_by_its_difficulty_as_lua_names_it(song):
    chart = charts.find_chart(song, "StepsType_Dance_Single", "Difficulty_Challenge")
    assert (chart.difficulty, chart.meter) == ("Challenge", 9)


def test_an_edit_is_found_by_its_description_then_by_its_meter(song):
    assert charts.find_chart(song, "dance-single", "Edit", "second").meter == 12
    assert charts.find_chart(song, "dance-single", "Edit", "", meter=12).description == "Second"
    assert charts.find_chart(song, "dance-single", "Edit", "unknown").description == "First"


def test_a_chart_the_robot_cannot_dance_is_refused(song):
    with pytest.raises(charts.ChartError, match="dance-double"):
        charts.find_chart(song, "StepsType_Dance_Double", "Hard")
    with pytest.raises(charts.ChartError, match="Beginner"):
        charts.find_chart(song, "dance-single", "Beginner")


def test_a_chart_comes_with_its_timing_and_a_foot_on_each_note():
    prepared = charts.prepare(CHART)
    assert (prepared["title"], prepared["difficulty"], prepared["meter"]) == ("Robot Test", "Challenge", 9)
    assert prepared["timing"]["bpms"] == [(0.0, 120.0)]
    rows = dict(prepared["rows"])
    feet = prepared["reading"]["feet"]
    assert set(feet) == set(rows)
    for row, line in rows.items():
        for col, note in enumerate(line):
            assert (feet[row][col] in "lr") == (note in "124")
    assert prepared["steps"] == 8
    # Read once: a restart, or the same chart again, gets the same reading at once.
    assert charts.prepare(dict(CHART)) is prepared


def test_an_empty_message_is_refused():
    with pytest.raises(charts.ChartError):
        charts.prepare({"type": "chart", "difficulty": "Challenge"})


def receive_within(socket, seconds):
    """The next message of a test client's WebSocket, failing after so long instead of waiting for ever."""
    async def receive():
        with anyio.fail_after(seconds):
            return await socket._send_rx.receive()

    return json.loads(socket.portal.call(receive)["text"])


def test_the_pages_get_the_chart_and_the_clock_of_the_game(client):
    with client.websocket_connect(f"{WS}/ws/view") as view:
        assert view.receive_json() == {"type": "game", "connected": False}
        assert view.receive_json() == SETTINGS
        with client.websocket_connect(f"{WS}/ws/game") as game:
            assert view.receive_json() == {"type": "game", "connected": True}
            game.send_json(CHART)
            assert view.receive_json() == {"type": "loading", "player": "P1"}
            chart = view.receive_json()
            assert chart["type"] == "chart" and chart["player"] == "P1" and chart["title"] == "Robot Test"
            assert chart["reading"]["feet"]["0"] in ("l---", "r---")
            # At once, without the model's rating; then again with it.
            assert chart["rated"] is None
            rated = view.receive_json()
            assert rated == {**chart, "rated": RATED}
            game.send_json({"type": "clock", "music": 1.5, "engine": 100.25, "rate": 1.5, "paused": False})
            assert view.receive_json() == {"type": "clock", "music": 1.5, "engine": 100.25, "rate": 1.5, "paused": False}
            # A page that comes later gets at once what the game plays, and where it is.
            with client.websocket_connect(f"{WS}/ws/view") as late:
                welcome = [late.receive_json() for _ in range(4)]
                assert [message["type"] for message in welcome] == ["game", "settings", "chart", "clock"]
                assert welcome[2] == rated
            # The same chart again (a restart): known, rating and all, it comes once.
            game.send_json(CHART)
            assert view.receive_json() == {"type": "loading", "player": "P1"}
            assert view.receive_json() == rated
            game.send_json({"type": "clock", "music": 0, "engine": 101, "rate": 1})
            assert view.receive_json()["type"] == "clock"
            game.send_json({"type": "stop", "player": "P1"})
            assert view.receive_json() == {"type": "stop", "player": "P1"}
        assert view.receive_json() == {"type": "game", "connected": False}


def test_a_game_gone_in_the_middle_of_a_song_plays_nothing_any_more(client):
    with client.websocket_connect(f"{WS}/ws/view") as view:
        view.receive_json()
        view.receive_json()
        with client.websocket_connect(f"{WS}/ws/game") as game:
            view.receive_json()
            game.send_json(CHART)
            assert view.receive_json()["type"] == "loading"
            assert view.receive_json()["type"] == "chart"
            assert view.receive_json()["rated"] == RATED
            game.send_json({"type": "clock", "music": 1.5, "engine": 2})
            view.receive_json()
        # Closed without a stop (the game quit, or crashed): the pages are told the song is over, then the game gone.
        assert view.receive_json() == {"type": "stop", "player": "P1"}
        assert view.receive_json() == {"type": "game", "connected": False}
        # Back on another screen: no robot from the song before, for a page that comes then.
        with client.websocket_connect(f"{WS}/ws/game"):
            assert view.receive_json() == {"type": "game", "connected": True}
            with client.websocket_connect(f"{WS}/ws/view") as late:
                welcome = [late.receive_json() for _ in range(3)]
                assert [message["type"] for message in welcome] == ["game", "settings", "clock"]
                assert welcome[2]["paused"] is True
    assert client.get("/api/state").json()["players"] == {}


def test_what_the_game_sends_wrong_is_said_or_ignored(client):
    with client.websocket_connect(f"{WS}/ws/view") as view:
        view.receive_json()
        view.receive_json()
        with client.websocket_connect(f"{WS}/ws/game") as game:
            view.receive_json()
            game.send_text("not json")
            game.send_json({"type": "clock", "music": "soon", "engine": 1})
            game.send_json({**CHART, "difficulty": "Beginner"})
            assert view.receive_json() == {"type": "loading", "player": "P1"}
            error = view.receive_json()
            assert error["type"] == "error" and "Beginner" in error["message"]
            game.send_json({"type": "clock", "music": 2, "engine": 3, "rate": 0})
            assert view.receive_json() == {"type": "clock", "music": 2.0, "engine": 3.0, "rate": 1.0, "paused": False}


def test_the_theme_sends_the_simfile_as_it_is_on_disk(client):
    # As Scripts/SL-DancingRobot.lua sends a chart: a line of JSON, then the simfile's bytes, here Windows-1252.
    header = b'{"type":"chart","player":"P2","kind":"ssc","steps_type":"StepsType_Dance_Single",' \
             b'"difficulty":"Difficulty_Edit","description":"Second","meter":12,"view":"front"}'
    body = SIMFILE.replace("Robot Test", "Robot Été").encode("cp1252")
    with client.websocket_connect(f"{WS}/ws/view") as view:
        view.receive_json()
        view.receive_json()
        with client.websocket_connect(f"{WS}/ws/game") as game:
            view.receive_json()
            game.send_bytes(header + b"\n" + body)
            assert view.receive_json() == {"type": "loading", "player": "P2"}
            chart = view.receive_json()
            assert chart["type"] == "chart" and chart["player"] == "P2"
            assert chart["title"] == "Robot Été" and chart["description"] == "Second" and chart["meter"] == 12
            assert chart["view"] == "front"
            assert view.receive_json()["rated"] == RATED
            game.send_bytes(b'{"type":"chart","player":"P2","kind":"dwi"}\n#TITLE:Old;')
            view.receive_json()
            error = view.receive_json()
            assert error["type"] == "error" and ".dwi" in error["message"]
            game.send_bytes(b"\xff not json\n")
            game.send_json({"type": "clock", "music": 1, "engine": 2})
            assert view.receive_json()["type"] == "clock"


def test_the_view_chosen_in_the_game_goes_with_its_chart(client):
    # The theme's Tech-Back, Tech-Face: the pages show the robot from there, ahead of VUE in reglages.py.
    with client.websocket_connect(f"{WS}/ws/view") as view:
        view.receive_json()
        view.receive_json()
        with client.websocket_connect(f"{WS}/ws/game") as game:
            view.receive_json()
            game.send_json({**CHART, "view": "front"})
            assert view.receive_json() == {"type": "loading", "player": "P1"}
            assert view.receive_json()["view"] == "front"
            rated = view.receive_json()
            assert (rated["rated"], rated["view"]) == (RATED, "front")
            assert client.get("/api/state").json()["players"]["P1"]["view"] == "front"
            # The same chart again, seen from elsewhere: its reading kept, with the view now asked.
            game.send_json({**CHART, "view": " Back "})
            assert view.receive_json() == {"type": "loading", "player": "P1"}
            assert view.receive_json() == {**rated, "view": "back"}
            with client.websocket_connect(f"{WS}/ws/view") as late:
                assert [late.receive_json() for _ in range(3)][2]["view"] == "back"
            # No view, or one the robot hasn't (Tech-Top's, no longer offered): none, the pages follow reglages.py.
            for wrong in ({}, {"view": None}, {"view": "side"}, {"view": 3}, {"view": "top"}):
                game.send_json({**CHART, **wrong})
                assert view.receive_json() == {"type": "loading", "player": "P1"}
                assert view.receive_json() == {**rated, "view": None}, wrong


def test_the_robot_is_set_as_in_the_editor_by_reglages_py(tmp_path):
    # The robot's own reads, whatever it is set to.
    assert set(style.read(Path(server.__file__).parent / "reglages.py")) == set(style.DEFAULTS)
    path = tmp_path / "reglages.py"
    assert style.read(path) == style.DEFAULTS  # no file
    path.write_text("# hand set\nOPTIMISATION_HAUTEUR_PIEDS = 40\nJEU_AU_CENTRE = AUTO\nANTICIPATION = 'défaut'\n",
                    encoding="utf-8")
    assert style.read(path) == {"low": 40, "centre": None, "anticipation": None, "view": "back"}
    # Notepad's Windows-1252 will do too.
    path.write_bytes("JEU_AU_CENTRE = 72.5  # é\nANTICIPATION = 250\n".encode("cp1252"))
    assert style.read(path) == {"low": None, "centre": 72.5, "anticipation": 250, "view": "back"}
    assert style.describe(style.read(path)) == ("hauteur des pieds AUTO, jeu au centre 72.5 %, anticipation 250 ms, "
                                                "vue de dos")
    # Where the robot is seen from: a word, in the case one likes.
    for word, view in [('"FRONT"', "front"), ("back", "back"), ("' Back '", "back"), ('"Front"', "front")]:
        path.write_text(f"VUE = {word}\n", encoding="utf-8")
        assert style.read(path)["view"] == view
    assert style.describe(style.read(path)).endswith(", vue de face")
    for text, said in [("ANTICIPATION = 20", "de 50 à 400 ms"), ("JEU_AU_CENTRE = 'beaucoup'", "de 0 à 100 %"),
                       ("HAUTEUR = 3", "HAUTEUR inconnu"), ("JEU_AU_CENTRE = (", "ligne 1"),
                       ("import os", "NOM = valeur"), ("JEU_AU_CENTRE = True", "de 0 à 100 %"),
                       ("VUE = 'côté'", 'VUE vaut "BACK" ou "FRONT"'), ("VUE = 'DOS'", "VUE vaut"),
                       ("VUE = 'TOP'", 'VUE vaut "BACK" ou "FRONT"'), ("VUE = 2", "VUE vaut")]:
        path.write_text(text, encoding="utf-8")
        with pytest.raises(style.SettingsError, match=said):
            style.read(path)


def test_a_change_of_reglages_py_reaches_the_robot_at_once(client, settings_file, monkeypatch):
    monkeypatch.setattr(server, "SETTINGS_POLL", 0.05)
    with client.websocket_connect(f"{WS}/ws/view") as view:
        view.receive_json()
        assert view.receive_json() == SETTINGS
        settings_file.write_text("JEU_AU_CENTRE = 60\nANTICIPATION = 120\nVUE = 'FRONT'\n", encoding="utf-8")
        assert receive_within(view, 3) == {**SETTINGS, "centre": 60, "anticipation": 120, "view": "front"}
        # A file that's wrong is said; the robot keeps its style from before.
        settings_file.write_text("JEU_AU_CENTRE = 160\n", encoding="utf-8")
        wrong = receive_within(view, 3)
        assert (wrong["centre"], wrong["anticipation"], wrong["view"]) == (60, 120, "front")
        assert "JEU_AU_CENTRE" in wrong["error"]
        assert client.get("/api/state").json()["settings"] == {"low": None, "centre": 60, "anticipation": 120,
                                                               "view": "front"}
        # Back to AUTO, once the file is gone.
        os.remove(settings_file)
        assert receive_within(view, 3) == SETTINGS


def test_a_page_from_elsewhere_cannot_drive_the_robot(client):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"{WS}/ws/game", headers={"origin": "http://example.com"}) as game:
            game.receive_text()
    with client.websocket_connect(f"{WS}/ws/game", headers={"origin": "http://127.0.0.1:8766"}):
        pass


def test_a_browser_asks_for_the_pages_files_again_at_each_load(client):
    # OBS kept robot.js from before an update for hours: now it asks each time, and gets a 304 if unchanged.
    for path in ("/live/robot.js", "/live/robot.css", "/static/dancer.js"):
        first = client.get(path)
        assert first.headers["cache-control"] == "no-cache", path
        again = client.get(path, headers={"if-none-match": first.headers["etag"]})
        assert again.status_code == 304 and again.headers["cache-control"] == "no-cache", path
    assert client.get("/robot").headers["cache-control"] == "no-store"


def test_this_machine_must_address_the_server_by_its_own_name(client):
    assert client.get("/robot").status_code == 200
    # A web page whose domain is pointed at 127.0.0.1 gets nothing.
    with TestClient(server.app, base_url="http://robot.example.com", client=("127.0.0.1", 50000)) as page:
        assert page.get("/api/state").status_code == 403
        with pytest.raises(WebSocketDenialResponse):
            with page.websocket_connect("ws://robot.example.com/ws/game"):
                pass


def test_without_reseau_another_machine_gets_nothing(client):
    with TestClient(server.app, base_url=f"http://{LAN}", client=ELSEWHERE) as other:
        assert other.get("/robot").status_code == 403
        with pytest.raises(WebSocketDenialResponse):
            with other.websocket_connect(f"ws://{LAN}/ws/view"):
                pass


def test_with_reseau_another_machine_watches_the_robot_and_nothing_more(client, network):
    for path in ("/robot", "/static/dancer.js", "/static/vendor/three/build/three.module.min.js", "/live/robot.js"):
        assert network.get(path).status_code == 200, path
    assert network.get("/").url.path == "/robot"
    assert network.get("/api/state").json()["games"] == 0
    for path in ("/simulator", "/api/sim/examples", "/api/sim/simfile?path=C:/song.ssc", "/api/sim/audio?path=a.sm"):
        assert network.get(path).status_code == 403, path
    # The robot's page there, as a browser or OBS opens it: it gets what the game, on this machine, plays.
    with network.websocket_connect(f"ws://{LAN}/ws/view", headers={"origin": f"http://{LAN}"}) as view:
        assert view.receive_json() == {"type": "game", "connected": False}
        assert view.receive_json() == SETTINGS
        with client.websocket_connect(f"{WS}/ws/game") as game:
            assert view.receive_json() == {"type": "game", "connected": True}
            game.send_json({"type": "clock", "music": 1.5, "engine": 2})
            assert view.receive_json()["music"] == 1.5
    # It can't drive the robot; a page from elsewhere can't even watch it.
    with pytest.raises(WebSocketDenialResponse):
        with network.websocket_connect(f"ws://{LAN}/ws/game"):
            pass
    with pytest.raises(WebSocketDisconnect):
        with network.websocket_connect(f"ws://{LAN}/ws/view", headers={"origin": "http://example.com"}) as view:
            view.receive_json()


def test_the_simulator_reads_a_simfile_from_disk(client, tmp_path):
    path = tmp_path / "song.ssc"
    path.write_bytes(SIMFILE.encode("utf-8"))
    data = client.get("/api/sim/simfile", params={"path": str(path)}).json()
    assert data["text"] == SIMFILE and data["kind"] == "ssc" and data["has_audio"] is False
    assert [(c["difficulty"], c["meter"]) for c in data["charts"]] == [("Challenge", 9), ("Edit", 10), ("Edit", 12)]
    assert data["charts"][0]["end"] == pytest.approx(3.5)
    assert client.get("/api/sim/simfile", params={"path": str(tmp_path / "notes.txt")}).status_code == 404
    assert client.get("/api/sim/audio", params={"path": str(path)}).status_code == 404
