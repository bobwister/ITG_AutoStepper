"""Drive the real interface in headless Edge, take screenshots and report errors.

Exercises the full path: upload, analysis, generation, editor, edit, export.

    python tools/ui_check.py --song _example/Exquisite/Exquisite.ogg --out <dir>
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import websockets

ROOT = Path(__file__).resolve().parent.parent
EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")

sys.path.insert(0, str(ROOT))

from autostepper import simfile  # noqa: E402


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Page:
    def __init__(self, socket_connection) -> None:
        self.ws = socket_connection
        self.next_id = 0
        self.errors: list[str] = []
        self.pending: dict[int, asyncio.Future] = {}
        self.reader = asyncio.create_task(self._read())

    async def _read(self) -> None:
        async for raw in self.ws:
            message = json.loads(raw)
            if "id" in message:
                future = self.pending.pop(message["id"], None)
                if future and not future.done():
                    future.set_result(message)
            elif message.get("method") == "Runtime.exceptionThrown":
                details = message["params"]["exceptionDetails"]
                description = details.get("exception", {}).get("description", details.get("text"))
                self.errors.append(f"exception: {description}")
            elif message.get("method") == "Log.entryAdded":
                entry = message["params"]["entry"]
                if entry["level"] == "error":
                    self.errors.append(f"log: {entry['text']} {entry.get('url', '')}")
            elif message.get("method") == "Runtime.consoleAPICalled":
                if message["params"]["type"] == "error":
                    self.errors.append("console: " + " ".join(str(a.get("value", a.get("description"))) for a in message["params"]["args"]))

    async def send(self, method: str, **params):
        self.next_id += 1
        future = asyncio.get_running_loop().create_future()
        self.pending[self.next_id] = future
        await self.ws.send(json.dumps({"id": self.next_id, "method": method, "params": params}))
        result = await asyncio.wait_for(future, 60)
        if "error" in result:
            raise RuntimeError(f"{method}: {result['error']}")
        return result.get("result", {})

    async def eval(self, expression: str):
        result = await self.send("Runtime.evaluate", expression=expression, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in result:
            raise RuntimeError(result["exceptionDetails"].get("exception", {}).get("description", "eval failed"))
        return result["result"].get("value")

    async def screenshot(self, path: Path) -> None:
        data = await self.send("Page.captureScreenshot", format="png")
        path.write_bytes(base64.b64decode(data["data"]))
        print(f"  screenshot {path}")

    async def wait(self, expression: str, timeout: float = 240.0, label: str = "") -> None:
        start = time.time()
        while time.time() - start < timeout:
            if await self.eval(expression):
                print(f"  ok after {time.time() - start:.1f}s: {label or expression[:60]}")
                return
            await asyncio.sleep(0.3)
        raise TimeoutError(label or expression)

    async def click(self, selector: str) -> None:
        found = await self.eval(f"(() => {{ const e = document.querySelector({json.dumps(selector)}); if (!e) return false; e.click(); return true; }})()")
        if not found:
            raise RuntimeError(f"nothing matches {selector}")

    async def mouse(self, kind: str, x: float, y: float, button: str = "left", clicks: int = 1, modifiers: int = 0) -> None:
        await self.send("Input.dispatchMouseEvent", type=kind, x=x, y=y, button=button, clickCount=clicks, modifiers=modifiers,
                        buttons=1 if button == "left" else 2 if button == "right" else 0)

    async def key(self, key: str, code: str = "", text: str = "", modifiers: int = 0) -> None:
        await self.send("Input.dispatchKeyEvent", type="rawKeyDown", key=key, code=code or key, modifiers=modifiers,
                        windowsVirtualKeyCode=ord(key.upper()) if len(key) == 1 else 0)
        await self.send("Input.dispatchKeyEvent", type="keyUp", key=key, code=code or key, modifiers=modifiers)


SELECTED = "window.__autostepper.state.songs.find((s) => s.id === window.__autostepper.state.selectedId)"
OPENED_AND_READY = f"""(() => {{
  const song = {SELECTED};
  const detail = window.__autostepper.state.detail;
  return !!song && song.source === 'simfile' && song.status === 'done' && !!detail && detail.id === song.id && !!detail.chart_data;
}})()"""


def expect(condition, label: str) -> None:
    print(f"  {'ok' if condition else 'FAILED'}: {label}")
    if not condition:
        raise AssertionError(label)


async def check_menu(page: Page, title: str, back: bool) -> None:
    """The header names the current menu, and offers the way back only where there is one."""
    expect(await page.eval("document.getElementById('menu-title').textContent") == title, f"menu named {title}")
    expect(await page.eval("document.getElementById('btn-return').hidden") != back, f"back button {'shown' if back else 'hidden'}")


async def send_files(page: Page, *paths: Path) -> None:
    document = await page.send("DOM.getDocument")
    node = await page.send("DOM.querySelector", nodeId=document["root"]["nodeId"], selector="#file-input")
    await page.send("DOM.setFileInputFiles", nodeId=node["nodeId"], files=[str(path) for path in paths])


async def check_timing_matches_python(page: Page) -> None:
    """The preview scrolls with its own Timing: it must agree with the one used for analysis."""
    timing = simfile.Timing(offset=-0.1, bpms=[(0.0, 120.0), (8.0, -60.0), (9.0, 180.0)], stops=[(4.0, 1.0)],
                            delays=[(6.0, 0.5)], warps=[(12.0, 2.0)])
    beats = [i / 4 for i in range(0, 100)]
    seconds = [i / 7 for i in range(-3, 70)]
    config = {"offset": timing.offset, "bpms": timing.bpms, "stops": timing.stops, "delays": timing.delays, "warps": timing.warps}
    result = await page.eval(f"""import('/static/playfield.js').then(({{ Timing }}) => {{
      const timing = new Timing({json.dumps(config)});
      return {{ secs: {json.dumps(beats)}.map((b) => timing.beatToSec(b)), beats: {json.dumps(seconds)}.map((s) => timing.secToBeat(s)) }};
    }})""")
    wrong = [b for b, s in zip(beats, result["secs"]) if abs(timing.beat_to_sec(b) - s) > 1e-6]
    wrong += [s for s, b in zip(seconds, result["beats"]) if abs(timing.sec_to_beat(s) - b) > 1e-6]
    expect(not wrong, f"Timing in the browser matches Python with stops, delays, warps, negative BPM {wrong[:5]}")


async def check_pip(page: Page, out: Path) -> None:
    """The picture in picture shows its images, right of the arrows, and makes way for them."""
    geometry = """(() => {
      const f = window.__autostepper.field;
      const pip = document.getElementById('pip').getBoundingClientRect();
      const close = document.getElementById('pip-close').getBoundingClientRect();
      const canvas = f.canvas.getBoundingClientRect();
      return {
        canvas: canvas.width, lanesEnd: canvas.left + f.fieldLeft + f.fieldWidth, fieldLeft: f.fieldLeft,
        pipLeft: pip.width ? pip.left : null, closeX: close.left + close.width / 2, closeY: close.top + close.height / 2,
      };
    })()"""
    stored = "localStorage.getItem('autostepper.pip.v1')"
    expect(await page.eval("[...document.querySelectorAll('#pip img')].every((i) => i.complete && i.naturalWidth > 0)"), "robot images loaded")
    shown = await page.eval(geometry)
    expect(shown["pipLeft"] is not None and shown["lanesEnd"] + 90 <= shown["pipLeft"], f"robot right of the arrows and their tags {shown}")

    # Real mouse: nothing of the frame must lie over the button.
    await page.mouse("mouseMoved", shown["closeX"], shown["closeY"])
    await page.mouse("mousePressed", shown["closeX"], shown["closeY"])
    await page.mouse("mouseReleased", shown["closeX"], shown["closeY"])
    await asyncio.sleep(0.3)
    hidden = await page.eval(geometry)
    expect(hidden["pipLeft"] is None and hidden["canvas"] > shown["canvas"], "closed robot gives its room to the arrows")
    expect(not await page.eval("document.getElementById('show-pip').checked") and await page.eval(stored) == "hidden", "closed robot remembered, box unticked")

    await page.click("#show-pip")
    await asyncio.sleep(0.3)
    expect(await page.eval(geometry) == shown, "robot back, arrows where they were")
    expect(await page.eval(stored) == "shown", "shown robot remembered")

    # Short of room, the arrows and what surrounds them come first.
    await page.send("Emulation.setDeviceMetricsOverride", width=1100, height=800, deviceScaleFactor=1, mobile=False)
    await asyncio.sleep(0.5)
    narrow = await page.eval(geometry)
    expect(narrow["pipLeft"] is None, f"no robot in a narrow window {narrow}")
    await page.screenshot(out / "04b_editor_narrow.png")
    await page.send("Emulation.clearDeviceMetricsOverride")
    await asyncio.sleep(0.5)


async def check_pad_feet(page: Page) -> None:
    """A foot stays on its key until it leaves for its next arrow, lifts for a mine, or rests in a silence."""
    # One beat is 48 rows and lasts 1 s here, unless the case says otherwise: its last field is (bpm change in beats, bpm)
    # pairs. Expected: for each column, its [start, end] spans. The end of a chart is a silence too: one more beat, and off.
    cases = [
        ("alternating feet", [(0, "1000", "l---"), (48, "0001", "---r"), (96, "0100", "-l--"), (144, "0010", "--r-")], [],
         [[[0, 1.809]], [[2, 4]], [[3, 4]], [[1, 2.809]]]),
        ("jump", [(0, "1001", "l--r"), (48, "0110", "-lr-")], [],
         [[[0, 0.809]], [[1, 2]], [[1, 2]], [[0, 0.809]]]),
        ("bracket", [(0, "1100", "ll--"), (48, "0001", "---r"), (96, "0010", "--l-")], [],
         [[[0, 1.801]], [[0, 1.801]], [[2, 3]], [[1, 3]]]),
        ("back on its key after the other foot: it lifts as for any step", [(0, "1000", "l---"), (24, "0001", "---r"), (48, "1000", "l---")], [],
         [[[0, 0.88], [1, 2]], [], [], [[0.5, 2]]]),
        # The foot giving up its key lifts as the other one sets off for it (SWITCH_LEAD): no double contact.
        ("footswitch: the key changes foot", [(0, "1000", "l---"), (48, "0001", "---r"), (96, "1000", "r---"), (144, "0100", "-l--")], [],
         [[[0, 1.78], [2, 4]], [[3, 4]], [], [[1, 1.78]]]),
        # Kick switch: the foot on a hold stays on it to its end, the other one taking the key after it.
        ("kick switch: off the key at the end of its hold, not before", [(0, "2000", "l---"), (24, "0001", "---r"), (56, "3000", "----"), (60, "1000", "r---")],
         [(0, 0, 56)], [[[0, 1.167], [1.25, 2.25]], [], [], [[0.5, 1.03]]]),
        ("kick switch, the hold over earlier: off as the other foot sets off", [(0, "2000", "l---"), (24, "0001", "---r"), (36, "3000", "----"), (60, "1000", "r---")],
         [(0, 0, 36)], [[[0, 1.03], [1.25, 2.25]], [], [], [[0.5, 1.03]]]),
        # Measure 26 of SPIDER: [DR] then [LD]. The right foot gives Down to the left one, so it lifts off Right too.
        ("bracket and footswitch: the foot giving up its key lifts off its bracket",
         [(0, "0101", "-r-r"), (48, "1100", "ll--"), (96, "0001", "---r")], [],
         [[[1, 3]], [[0, 0.85], [1, 3]], [], [[0, 0.85], [2, 3]]]),
        ("bracket and footswitch, mirrored", [(0, "1100", "ll--"), (48, "0101", "-r-r"), (96, "1000", "l---")], [],
         [[[0, 0.85], [2, 3]], [[0, 0.85], [1, 3]], [], [[1, 3]]]),
        ("footswitch out of a bracket on a hold: the hold stays down to its tail",
         [(0, "0102", "-r-r"), (48, "0100", "-l--"), (96, "0003", "----")], [(3, 0, 96)],
         [[], [[0, 0.85], [1, 3]], [], [[0, 2]]]),
        ("foot still down after its hold", [(0, "2000", "l---"), (48, "0001", "---r"), (96, "3000", "----"), (144, "0100", "-l--")], [(0, 0, 96)],
         [[[0, 2.809]], [[3, 4]], [], [[1, 4]]]),
        # Samba Do Brasil (Wister MEGAPACK 2, Challenge 10), measure 25: Up held, and its foot taps Left.
        ("tap next to its hold: the foot lifts off the hold to land on both", [(0, "2000", "l---"), (48, "0100", "-l--"), (96, "3000", "----")], [(0, 0, 96)],
         [[[0, 0.845], [1, 2]], [[1, 3]], [], []]),
        ("from one side of its hold to the other: the foot lifts off both", [(0, "0020", "--l-"), (48, "1000", "l---"), (96, "0001", "---l"), (144, "0030", "----")], [(2, 0, 144)],
         [[[1, 1.83]], [], [[0, 0.845], [1, 1.83], [2, 3]], [[2, 4]]]),
        # Up Up Up, Challenge, measure 27: the right foot holds Down, and the analysis sends it to Up meanwhile.
        ("hold let go: its foot taps a key out of its reach, the hold stays lit to its end",
         [(0, "1200", "lr--"), (24, "0010", "--r-"), (48, "0301", "---r")], [(1, 0, 48)],
         [[[0, 2]], [[0, 1]], [[0.5, 0.809]], [[1, 2]]]),
        # Levitation Minneapolis, measure 49: the left foot holds Left, its toe on Up, and taps Up again.
        ("tap next to its hold, again: the foot lifts and lands in place",
         [(0, "2010", "l-l-"), (24, "0100", "-r--"), (48, "0010", "--l-"), (96, "3000", "----")], [(0, 0, 96)],
         [[[0, 0.94], [1, 2]], [[0.5, 3]], [[0, 0.94], [1, 3]], []]),
        # APT (Egg Scramble, Challenge 10), measure 34: from [LD] to [LU], Left struck again. The foot lifts off both keys
        # and flies there, rather than turn onto Left alone and lift in place.
        ("bracket to bracket on a shared key: the whole foot lifts", [(0, "1100", "ll--"), (48, "1010", "l-l-")], [],
         [[[0, 0.83], [1, 2]], [[0, 0.83]], [[1, 2]], []]),
        ("mine under the foot", [(0, "1000", "l---"), (36, "M000", "----"), (48, "1000", "l---")], [],
         [[[0, 0.65], [1, 2]], [], [], []]),
        ("mine right after landing: down, and off in time", [(0, "1000", "l---"), (4, "M000", "----")], [],
         [[[0, 0.042]], [], [], []]),
        # Exquisite, Hard, measure 51: off [LD] for Up, a mine on Down. Spiral Tones, Challenge, measure 15: a tap next to
        # its hold, the hold over a little before the next arrow. Not off its keys before it changed footing there.
        ("mine on a bracket key as the foot leaves it: off both at the mine", [(0, "1100", "ll--"), (48, "0M10", "--l-")], [],
         [[[0, 0.9]], [[0, 0.9]], [[1, 2]], []]),
        ("hold over just before the next arrow: the foot leaves from there",
         [(0, "0002", "---r"), (24, "0100", "-r--"), (48, "0003", "----"), (52, "0001", "---r")], [(3, 0, 48)],
         [[], [[0.5, 1]], [], [[0, 0.345], [0.5, 1], [1.083, 2.083]]]),
        ("mine elsewhere: the foot stays", [(0, "1000", "l---"), (24, "0M00", "----"), (48, "0100", "-l--")], [],
         [[[0, 0.809]], [[1, 2]], [], []]),
        ("no analysis: the keys follow the notes", [(0, "1000", None), (48, "0100", None), (96, "1001", None)], [],
         [[[0, 0.809], [2, 3]], [[1, 1.83]], [], [[2, 3]]]),
        ("one arrow per beat is no silence: the feet stay", [(0, "1000", "l---"), (48, "0001", "---r"), (96, "1000", "l---")], [],
         [[[0, 1.88], [2, 3]], [], [], [[1, 3]]]),
        # Temporal Veil, Challenge, measure 11: Right, Left a beat and a half later, then a jump. The right foot stays
        # on Right to jump from both feet: no time to rest at 180 BPM.
        ("a beat and a half is no silence: the foot stays on its key, to jump from there",
         [(0, "0001", "---r"), (72, "1000", "l---"), (120, "1001", "l--r")], [],
         [[[0.5, 0.773], [0.833, 1.167]], [], [], [[0, 0.713], [0.833, 1.167]]], [(0, 180)]),
        ("just past two beats: a silence, feet up as its first beat ends", [(0, "1000", "l---"), (97, "0001", "---r")], [],
         [[[0, 1]], [], [], [[2.021, 3.021]]]),
        ("past two beats, but no time to rest: no silence", [(0, "1000", "l---"), (144, "0001", "---r"), (192, "1000", "l---")], [],
         [[[0, 0.88], [1, 1.25]], [], [], [[0.75, 1.25]]], [(0, 240)]),
        ("silence: both feet lift one beat after the last arrow", [(0, "1000", "l---"), (24, "0001", "---r"), (192, "0100", "-l--")], [],
         [[[0, 1.5]], [[4, 5]], [], [[0.5, 1.5]]]),
        ("silence after a hold: counted from its end", [(0, "2000", "l---"), (96, "3000", "----"), (288, "0100", "-l--")], [(0, 0, 96)],
         [[[0, 3]], [[6, 7]], [], []]),
        ("a hold is no silence: the other foot stays", [(0, "0001", "---r"), (24, "2000", "l---"), (288, "3000", "----"), (312, "0100", "-l--")], [(0, 24, 288)],
         [[[0.5, 6.309]], [[6.5, 7.5]], [], [[0, 7.5]]]),
        ("mine in a silence, foot already up", [(0, "1000", "l---"), (72, "M000", "----"), (192, "1000", "l---")], [],
         [[[0, 1], [4, 5]], [], [], []]),
        ("mine as the feet go to rest: still off in time", [(0, "1000", "l---"), (48, "M000", "----"), (192, "1000", "l---")], [],
         [[[0, 0.9], [4, 5]], [], [], []]),
        ("slow tempo: two seconds per beat are still one beat", [(0, "1000", "l---"), (48, "0001", "---r"), (168, "0100", "-l--")], [],
         [[[0, 4]], [[7, 9]], [], [[2, 4]]], [(0, 30)]),
        ("fast tempo: the same chart, no time to rest", [(0, "1000", "l---"), (48, "0001", "---r"), (168, "0100", "-l--")], [],
         [[[0, 0.684]], [[0.875, 1.125]], [], [[0.25, 1.125]]], [(0, 240)]),
        ("tempo change: the beat is that of the moment", [(0, "1000", "l---"), (120, "0100", "-l--")], [],
         [[[0, 0.5]], [[2, 3]], [], []], [(0, 120), (1, 60)]),
    ]
    # Where each foot stands meanwhile, for the 3D robot: the keys it is on, from its landing to its leaving.
    # Its keys are those lit by it: off a bracket on a hold, it stays on the hold, and off it once the hold is over.
    steps = {
        "bracket": {"l": [("01", 0, 1.801), ("2", 2, 3)], "r": [("3", 1, 3)]},
        "footswitch: the key changes foot": {"l": [("0", 0, 1.78), ("1", 3, 4)], "r": [("3", 1, 1.78), ("0", 2, 4)]},
        "kick switch: off the key at the end of its hold, not before": {"l": [("0", 0, 1.167)], "r": [("3", 0.5, 1.03), ("0", 1.25, 2.25)]},
        "bracket and footswitch: the foot giving up its key lifts off its bracket": {"l": [("01", 1, 3)], "r": [("13", 0, 0.85), ("3", 2, 3)]},
        "footswitch out of a bracket on a hold: the hold stays down to its tail": {"l": [("1", 1, 3)], "r": [("13", 0, 0.85), ("3", 0.85, 2)]},
        "tap next to its hold: the foot lifts off the hold to land on both": {"l": [("0", 0, 0.845), ("01", 1, 2), ("1", 2, 3)], "r": []},
        "from one side of its hold to the other: the foot lifts off both": {"l": [("2", 0, 0.845), ("02", 1, 1.83), ("23", 2, 3), ("3", 3, 4)], "r": []},
        "hold let go: its foot taps a key out of its reach, the hold stays lit to its end": {"l": [("0", 0, 2)], "r": [("1", 0, 0.28), ("2", 0.5, 0.809), ("3", 1, 2)]},
        "tap next to its hold, again: the foot lifts and lands in place": {"l": [("02", 0, 0.94), ("02", 1, 2), ("2", 2, 3)], "r": [("1", 0.5, 3)]},
        "bracket to bracket on a shared key: the whole foot lifts": {"l": [("01", 0, 0.83), ("02", 1, 2)], "r": []},
        "mine under the foot": {"l": [("0", 0, 0.65), ("0", 1, 2)], "r": []},
        "mine on a bracket key as the foot leaves it: off both at the mine": {"l": [("01", 0, 0.9), ("2", 1, 2)], "r": []},
        "hold over just before the next arrow: the foot leaves from there": {"l": [], "r": [("3", 0, 0.345), ("13", 0.5, 1), ("3", 1.083, 2.083)]},
        "silence: both feet lift one beat after the last arrow": {"l": [("0", 0, 1.5), ("1", 4, 5)], "r": [("3", 0.5, 1.5)]},
        "a beat and a half is no silence: the foot stays on its key, to jump from there":
            {"l": [("0", 0.5, 0.773), ("0", 0.833, 1.167)], "r": [("3", 0, 0.713), ("3", 0.833, 1.167)]},
        "no analysis: the keys follow the notes": {"l": [], "r": []},
    }
    async def motion_of(rows, holds, tempo, steps_back=(), holds_let_go=()):
        feet = {row: foot for row, _, foot in rows if foot}
        config = {"offset": 0, "bpms": tempo[0] if tempo else [(0, 60)], "stops": [], "delays": [], "warps": []}
        return await page.eval(f"""Promise.all([import('/static/pad.js'), import('/static/playfield.js')]).then(([{{ padMotion }}, {{ Timing }}]) => {{
          const rows = new Map({json.dumps([[row, line] for row, line, _ in rows])});
          const holds = {json.dumps([{"col": col, "head": head, "tail": tail} for col, head, tail in holds])};
          const timing = new Timing({json.dumps(config)});
          const motion = padMotion([...rows.keys()], rows, holds, {json.dumps(feet or None)}, (row) => timing.beatToSec(row / 48),
            {json.dumps([list(step) for step in steps_back])}, {json.dumps([list(note) for note in holds_let_go])});
          const round = (second) => +second.toFixed(3);
          return {{
            spans: motion.spans.map((spans) => spans.map((span) => span.map(round))),
            steps: Object.fromEntries(Object.entries(motion.steps).map(([foot, list]) => [foot, list.map((s) => [s.cols.join(''), round(s.down), round(s.up)])])),
          }};
        }})""")

    for name, rows, holds, expected, *tempo in cases:
        result = await motion_of(rows, holds, tempo)
        expect(result["spans"] == expected, f"{name} {result['spans']}")
        if name in steps:
            wanted = {foot: [list(step) for step in list_] for foot, list_ in steps[name].items()}
            expect(result["steps"] == wanted, f"  and the feet: {result['steps']}")
    expect(not set(steps) - {case[0] for case in cases}, "every foot case is a case")

    # TECHNOPHOBIA, measure 58: Up held by the right foot, Left, then Down with the right foot, which lets go of Up, and
    # the left foot steps back onto it a 16th later, with no note (a hold switch). The Up key is off in between: the
    # game counts the hold held, but no foot is on it.
    result = await motion_of([(0, "0020", "--r-"), (24, "1000", "l---"), (36, "0100", "-r--"), (72, "0001", "---r"),
                              (96, "0030", "----")], [(2, 0, 96)], (), [(48, 2, "l")], [(36, 2)])
    expect(result["spans"] == [[[0.5, 0.809]], [[0.75, 1.309]], [[0, 0.53], [1, 3]], [[1.5, 3]]],
           f"hold switch: the key is off while no foot is on it {result['spans']}")
    expect(result["steps"] == {"l": [["0", 0.5, 0.809], ["2", 1, 3]], "r": [["2", 0, 0.53], ["1", 0.75, 1.309], ["3", 1.5, 3]]},
           f"  and the free foot steps back onto the hold: {result['steps']}")

    # Paradial Resonator, measure 61, at 156 BPM: Right held by the right foot, Up, then Down with the right foot, which
    # lets go of Right though it could keep it in a bracket, the left foot stepping back onto it (HS and XO); Down, then
    # Up with the left foot, which lets go of Right a 16th before its end; then Right. Each foot plays its note alone,
    # and keeps the hold until the other one has landed on the note before. Right is lit only while a foot is on it.
    result = await motion_of([(0, "0002", "---r"), (24, "0010", "--l-"), (36, "0100", "-r--"), (72, "0100", "-r--"),
                              (84, "0010", "--l-"), (90, "0003", "----"), (96, "0001", "---r")], [(3, 0, 90)],
                             ([(0, 156)],), [(48, 3, "l")], [(36, 3), (84, 3)])
    expect(result["spans"] == [[], [[0.288, 0.517], [0.577, 0.673]], [[0.192, 0.288], [0.673, 1.154]],
                               [[0, 0.192], [0.385, 0.577], [0.769, 1.154]]], f"hold switch on a side arrow: the keys {result['spans']}")
    expect(result["steps"] == {"l": [["2", 0.192, 0.288], ["3", 0.385, 0.577], ["2", 0.673, 1.154]],
                               "r": [["3", 0, 0.192], ["1", 0.288, 0.517], ["1", 0.577, 0.673], ["3", 0.769, 1.154]]},
           f"  and the foot on the hold lets go of it for its note, no bracket: {result['steps']}")


async def check_pad_lights(page: Page, out: Path) -> None:
    """On a real chart, and on screen: each key follows the feet."""
    field = "window.__autostepper.field"
    cursor = await page.eval(f"{field}.cursorBeat")
    found = await page.eval(f"""import('/static/pad.js').then(({{ isDown }}) => {{
      const f = {field}, secondOf = (row) => f.timing.beatToSec(row / 48);
      const down = (col, second) => isDown(f.padSpans[col], second + 0.001);
      const seen = {{ notes: 0, notesOff: 0, mines: 0, minesDown: 0, waits: 0, waitsOff: 0, silences: 0, silencesDown: 0, lifts: 0, liftsDown: 0 }};
      const last = {{}}, mined = [-1, -1, -1, -1], landed = [-1, -1, -1, -1];
      // In a silence, once its first beat is over, no key is down. A silence: more than two beats with no arrow,
      // and three quarters of a second at rest at least, from the end of that first beat.
      const noteRows = f.sortedRows.filter((row) => /[124]/.test(f.rows.get(row)));
      const busyUntil = (row) => Math.max(row, ...f.holds.filter((h) => h.head <= row).map((h) => h.tail));
      const silent = (until, next) => next === undefined || (next - until > 96 && secondOf(next) - secondOf(until + 48) >= 0.75);
      noteRows.forEach((row, index) => {{
        const next = noteRows[index + 1], until = busyUntil(row);
        if (!silent(until, next)) return;
        seen.silences++;
        if ([0, 1, 2, 3].some((c) => down(c, secondOf(until + 48)))) seen.silencesDown++;
      }});
      let lastNote = null, rested = -1;
      for (const row of f.sortedRows) {{
        const line = f.rows.get(row), feet = f.report.feet[row] || '----', second = secondOf(row);
        if (/[124]/.test(line)) {{
          if (lastNote !== null && silent(busyUntil(lastNote), row)) rested = row;
          lastNote = row;
        }}
        for (let c = 0; c < 4; c++) {{
          if (line[c] === 'M' && !f._holdAt(row, c)) {{
            seen.mines++; mined[c] = row;
            if (down(c, second)) seen.minesDown++;
          }}
        }}
        const moved = {{}};
        for (let c = 0; c < 4; c++) {{
          if (!'124'.includes(line[c])) continue;
          seen.notes++;
          if (!down(c, second)) seen.notesOff++;
          (moved[feet[c]] = moved[feet[c]] || []).push(c);
        }}
        // Taking a key of the other foot (a footswitch) lifts that foot: off the rest of its bracket too.
        for (const [foot, cols] of Object.entries(moved)) {{
          const other = foot === 'l' ? 'r' : foot === 'r' ? 'l' : null;
          if (!other || !last[other] || !last[other].cols.some((c) => cols.includes(c))) continue;
          for (const c of last[other].cols) {{
            if (cols.includes(c) || (moved[other] || []).includes(c) || f._holdAt(row, c)) continue;
            seen.lifts++;
            if (down(c, second)) seen.liftsDown++;
          }}
        }}
        // Up to the foot's next arrow, its key stays down: looked at most of the way there.
        // Unless a mine sent it away, the other foot took over one of its keys (a footswitch), or a silence came.
        for (const [foot, cols] of Object.entries(moved)) {{
          if (last[foot]) {{
            const from = secondOf(last[foot].row);
            const displaced = last[foot].cols.some((c) => landed[c] > last[foot].row);
            for (const c of last[foot].cols) {{
              if (mined[c] > last[foot].row || displaced || rested > last[foot].row) continue;
              seen.waits++;
              if (!down(c, from + (second - from) * 0.4)) seen.waitsOff++;
            }}
          }}
          last[foot] = {{ row, cols }};
        }}
        for (const cols of Object.values(moved)) for (const c of cols) landed[c] = row;
      }}
      return seen;
    }})""")
    print("  on this chart:", found)
    expect(found["notes"] > 100 and found["notesOff"] == 0, "every note has its key down")
    expect(found["mines"] > 0 and found["minesDown"] == 0, "no foot on a key when a mine reaches it")
    expect(found["waits"] > 100 and found["waitsOff"] == 0, "a key stays down until its foot moves on")
    # The end of the chart at least: a generated chart may have no break long enough to rest in (check_pad_feet has some).
    expect(found["silences"] >= 1 and found["silencesDown"] == 0, "no key down in a silence")
    expect(found["liftsDown"] == 0, "a foot giving up its key to the other one is off the rest of its bracket")

    # What the page shows follows that, key by key. The image of each column is checked here too.
    lit_keys = """[...document.querySelectorAll('.pip-key')]
      .filter((key) => getComputedStyle(key).filter === 'brightness(1)').map((key) => key.getAttribute('src'))"""
    expected = f"""['left', 'down', 'up', 'right'].filter((name, c) => {field}.padLights[c] === 1).map((name) => `/static/pip/key-${{name}}.png`)"""
    for line, name in (("1000", "left"), ("0100", "down"), ("0010", "up"), ("0001", "right")):
        row = await page.eval(f"""(() => {{
          const f = {field}, row = f.sortedRows.find((r) => f.rows.get(r) === {json.dumps(line)});
          if (row !== undefined) {{ f.cursorBeat = row / 48; f.dirty = true; }}
          return row;
        }})()""")
        expect(row is not None, f"a row with only {line} in this chart")
        await asyncio.sleep(0.3)  # the time for the previous keys to go off
        lit = await page.eval(lit_keys)
        expect(f"/static/pip/key-{name}.png" in lit and lit == await page.eval(expected), f"note {line} on the marker: {name} lit, and what is shown is what is down {lit}")
    await page.screenshot(out / "04c_pad_key_lit.png")

    first = await page.eval(f"{field}.sortedRows[0]")
    expect(first > 0, "the chart doesn't start on its very first row")
    await page.eval(f"(() => {{ {field}.cursorBeat = 0; {field}.dirty = true; }})()")
    await page.wait(f"{field}.padLights.every((level) => level === 0)", 3, "all keys off before the first note")
    expect(await page.eval(lit_keys) == [], "no key shown lit before the first note")
    await page.eval(f"(() => {{ {field}.cursorBeat = {cursor}; {field}.dirty = true; }})()")


async def robot_on_keys(page: Page) -> dict:
    """Whether the 3D robot's feet are where the keys are lit, on the chart in the editor."""
    from cut_assets import KEYS

    field = "window.__autostepper.field"
    robot = "window.__autostepper.robot3d"
    # The robot takes the chart shown on the next frame of the page: until then, it dances the one before.
    await page.wait(f"{robot}.steps === {field}.padSteps", 10, "robot on the chart shown")
    quads = [KEYS[name] for name in ("left", "down", "up", "right")]
    return await page.eval(f"""Promise.all([import('/static/pad.js'), import('/static/dancer.js')]).then(([{{ isDown }}, {{ depthOnKey, poseAt, soleReach }}]) => {{
      const f = {field}, robot = {robot}, quads = {json.dumps(quads)}, sole = robot.body.sole;
      const towards = [[-1, 0], [0, 1], [0, -1], [1, 0]];
      const secondOf = (row) => f.timing.beatToSec(row / 48);
      const side = (p, a, b) => (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]);
      const inside = (p, quad) => [0, 1, 2, 3].every((i) => side(p, quad[i], quad[(i + 1) % 4]) >= 0)
        || [0, 1, 2, 3].every((i) => side(p, quad[i], quad[(i + 1) % 4]) <= 0);
      const toSegment = (p, a, b) => {{
        const [dx, dy] = [b[0] - a[0], b[1] - a[1]];
        const s = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)));
        return Math.hypot(p[0] - a[0] - s * dx, p[1] - a[1] - s * dy);
      }};
      const distance = (p, quad) => inside(p, quad) ? 0 : Math.min(...[0, 1, 2, 3].map((i) => toSegment(p, quad[i], quad[(i + 1) % 4])));
      const standsOn = (foot, col, t) => {{
        const steps = f.padSteps[foot];
        let low = 0, high = steps.length;
        while (low < high) {{ const middle = (low + high) >> 1; if (steps[middle].down <= t) low = middle + 1; else high = middle; }}
        return low > 0 && t < steps[low - 1].up && steps[low - 1].cols.includes(col);
      }};
      // A key is lit when, and only when, a foot stands on it: away from the instants where either changes.
      const changes = [...f.padSpans.flat(2), ...['l', 'r'].flatMap((foot) => f.padSteps[foot].flatMap((s) => [s.down, s.up]))]
        .filter(Number.isFinite).sort((a, b) => a - b);
      let next = 0;
      const seen = {{ samples: 0, mismatches: [], shared: [], holdsLetGo: 0, unplayed: 0, notes: 0, brackets: 0, offKey: [], shallowestMm: Infinity, deepestMm: 0 }};
      const first = secondOf(f.sortedRows[0]) - 1, last = secondOf(f.sortedRows[f.sortedRows.length - 1]) + 2;
      // Unless the analysis sends a foot holding a key to one out of reach: it lets go of the hold, still lit.
      // It has left the hold for keys without it, or is on its way there.
      const letGo = (col, t) => f.holds.some((hold) => {{
        const head = secondOf(hold.head), tail = secondOf(hold.tail);
        if (hold.col !== col || t < head || t > tail) return false;
        const steps = f.padSteps[f.report.feet[hold.head]?.[col]] || [];
        const next = steps.findIndex((s) => t < s.up);
        return steps.some((s, i) => s.down > head && s.down < tail && !s.cols.includes(col) && (s.down <= t || i === next));
      }});
      // Or a note the analysis gives no foot (a fake): its key lights up, and no foot goes there.
      const noteRows = f.sortedRows.filter((row) => /[124]/.test(f.rows.get(row)));
      const unplayed = (col, t) => {{
        const row = noteRows.filter((r) => '124'.includes(f.rows.get(r)[col]) && secondOf(r) <= t).pop();
        return row !== undefined && !'lr'.includes((f.report.feet[row] || '----')[col]);
      }};
      for (let t = first; t < last; t += 0.01) {{
        while (next < changes.length && changes[next] < t - 0.035) next++;
        if (next < changes.length && changes[next] < t + 0.035) continue;
        for (let col = 0; col < 4; col++) {{
          seen.samples++;
          const left = standsOn('l', col, t), right = standsOn('r', col, t);
          // Never both feet on one key: a foot taking a key from the other one (a footswitch, on a roll too) lands
          // there once the other one has lifted.
          if (left && right) seen.shared.push([+t.toFixed(3), col]);
          const lit = isDown(f.padSpans[col], t), stood = left || right;
          if (lit === stood) continue;
          if (lit && letGo(col, t)) seen.holdsLetGo++;
          else if (lit && unplayed(col, t)) seen.unplayed++;
          else seen.mismatches.push([+t.toFixed(3), col]);
        }}
      }}
      // On each note, its foot is on the ground, on its key as painted: on both, for a bracket. On one key, its
      // sole is on it by a centimetre at least (played as far in as can be, the rest of it on the centre panel),
      // and the tip of the sole there is on the painted key, give or take what the camera's fit misses (8 px).
      for (const row of f.sortedRows) {{
        const line = f.rows.get(row), feet = f.report.feet[row] || '----';
        let pose = null;
        for (let col = 0; col < 4; col++) {{
          if (!'124'.includes(line[col]) || !'lr'.includes(feet[col])) continue;
          pose = pose || poseAt(robot.plan, secondOf(row) + 0.001, robot.body);
          const foot = pose.feet[feet[col]];
          const pixel = robot.padPixel(foot.x, 0, foot.z);
          const bracket = foot.keys.length > 1;
          seen.notes++;
          if (bracket) seen.brackets++;
          let onKey = foot.keys.every((key) => distance(pixel, quads[key]) < 15);
          let depth = null;
          if (!bracket) {{
            const [dx, dz] = towards[col];
            const reach = soleReach(foot.yaw, dx, dz, sole) - 0.005;
            depth = depthOnKey(foot, col, sole);
            seen.shallowestMm = Math.min(seen.shallowestMm, +(1000 * depth).toFixed(1));
            seen.deepestMm = Math.max(seen.deepestMm, +(1000 * depth).toFixed(1));
            onKey = depth >= 0.0095 && distance(robot.padPixel(foot.x + dx * reach, 0, foot.z + dz * reach), quads[col]) < 9;
          }}
          if (foot.load !== 1 || foot.y !== 0 || !foot.keys.includes(col) || !onKey) {{
            seen.offKey.push({{ row, col, keys: foot.keys, pixel: pixel.map(Math.round), load: foot.load, y: foot.y, depth }});
          }}
        }}
      }}
      // What one picture costs, the frame of the page apart.
      const start = performance.now();
      for (let i = 0; i < 60; i++) robot.show(first + 1 + i * 0.37, f.padSteps);
      seen.msPerPicture = +((performance.now() - start) / 60).toFixed(2);
      const around = (second) => ({{
        rows: f.sortedRows.filter((row) => Math.abs(secondOf(row) - second) < 0.4).map((row) => `${{row}}:${{f.rows.get(row)}}:${{f.report.feet[row] || ''}}`).join(' '),
        steps: ['l', 'r'].map((foot) => foot + ' ' + f.padSteps[foot].filter((s) => s.up > second - 0.4 && s.down < second + 0.4)
          .map((s) => `[${{s.cols.join('')}}] ${{s.down.toFixed(3)}}-${{s.up.toFixed(3)}}`).join(' ')).join(' | '),
        spans: f.padSpans.map((spans) => spans.filter(([a, b]) => b > second - 0.4 && a < second + 0.4).map(([a, b]) => `${{a.toFixed(3)}}-${{b.toFixed(3)}}`).join(' ')).join(' | '),
      }});
      seen.mismatches = seen.mismatches.slice(0, 4).map(([t, col]) => ({{ t, col, ...around(t) }}));
      seen.shared = seen.shared.slice(0, 4).map(([t, col]) => ({{ t, col, ...around(t) }}));
      seen.offKey = seen.offKey.slice(0, 4).map((miss) => ({{ ...miss, ...around(secondOf(miss.row)) }}));
      return seen;
    }})""")


async def robot_ankles(page: Page) -> dict:
    """Whether the legs of the 3D robot, with its model, bring each ankle where dancer.js puts it, on each note."""
    field = "window.__autostepper.field"
    robot = "window.__autostepper.robot3d"
    return await page.eval(f"""import('/static/dancer.js').then(({{ ankleOf }}) => {{
      const f = {field}, robot = {robot};
      const seen = {{ model: robot.modelName, notes: 0, worstMm: 0, off: [] }};
      for (const row of f.sortedRows) {{
        const line = f.rows.get(row), feet = f.report.feet[row] || '----';
        for (let col = 0; col < 4; col++) {{
          if (!'124'.includes(line[col]) || !'lr'.includes(feet[col])) continue;
          robot.show(f.timing.beatToSec(row / 48) + 0.001, f.padSteps);
          const pose = robot.pose.feet[feet[col]];
          const want = ankleOf(robot.body, pose);
          const m = robot.rig.bones.foot[feet[col]].matrixWorld.elements;
          const error = 1000 * Math.hypot(m[12] - want[0], m[13] - want[1], m[14] - want[2]);
          seen.notes++;
          seen.worstMm = Math.max(seen.worstMm, +error.toFixed(2));
          if (error > 2) seen.off.push({{ row, col, mm: +error.toFixed(1) }});
        }}
      }}
      seen.off = seen.off.slice(0, 4);
      return seen;
    }})""")


async def check_robot3d_v3(page: Page, out: Path) -> None:
    """The v3 model: from v1 to v3 and back without the drawing between, its feet on the keys too."""
    robot = "window.__autostepper.robot3d"
    stored = "localStorage.getItem('autostepper.pip3d.v1')"
    pressed = "['pip-3d', 'pip-3d-v3'].map((id) => document.getElementById(id).getAttribute('aria-pressed'))"
    # Watched on every frame while v3 loads: the drawing must not come back, nor the canvas change.
    await page.eval("""(() => {
      const pip = document.getElementById('pip'), canvas = document.querySelector('.pip-3d-view');
      const seen = window.__switch = { frames: 0, drawing: 0, canvas: 0, longestMs: 0, done: false };
      let last = performance.now();
      const watch = () => {
        const now = performance.now();
        seen.longestMs = Math.max(seen.longestMs, Math.round(now - last));
        last = now;
        seen.frames++;
        if (!pip.classList.contains('is-3d')) seen.drawing++;
        if (document.querySelectorAll('.pip-3d-view').length !== 1 || document.querySelector('.pip-3d-view') !== canvas) seen.canvas++;
        if (!seen.done) requestAnimationFrame(watch);
      };
      requestAnimationFrame(watch);
      return true;
    })()""")
    v1_body = await page.eval(f"JSON.stringify({robot}.body)")
    await page.click("#pip-3d-v3")
    expect(await page.eval(pressed) == ["false", "true"] and await page.eval(stored) == "3d-v3", "v3 pressed alone, choice remembered")
    started = time.monotonic()
    await page.wait(f"{robot}?.modelName === 'v3'", 60, "3D robot v3 loaded")
    print(f"  v3 model in {time.monotonic() - started:.1f} s")
    await asyncio.sleep(0.3)
    seen = await page.eval("(() => { window.__switch.done = true; return window.__switch; })()")
    print("  switch to v3:", seen)
    expect(seen["frames"] > 0 and not seen["drawing"] and not seen["canvas"], f"from v1 to v3 without the drawing between, on the same canvas {seen}")
    expect(await page.eval(f"JSON.stringify({robot}.body)") != v1_body, "the legs of v3 measured on v3")

    found = await robot_on_keys(page)
    print("  robot v3 on this chart:", found)
    expect(found["samples"] > 1000 and not found["mismatches"] and not found["shared"], "v3: a key is lit when, and only when, a foot of the robot stands on it")
    expect(found["notes"] > 100 and not found["offKey"], "v3: on each note, its foot is down on its key as painted")
    ankles = await robot_ankles(page)
    print("  robot v3 ankles:", ankles)
    expect(ankles["notes"] > 100 and not ankles["off"], "v3: on each note, the legs bring the ankle where the foot needs it")
    await shot(page, out / "04e_robot3d_v3.png")

    # Back to v1 at once: it was kept.
    await page.click("#pip-3d")
    await page.wait(f"{robot}?.modelName === 'v1'", 1, "back to v1 at once")
    expect(await page.eval(pressed) == ["true", "false"] and await page.eval(stored) == "3d", "v1 pressed alone, choice remembered")


async def check_robot_style(page: Page, out: Path) -> None:
    """How the 3D robot plays: AUTO from the chart, or by hand, from knees up to grazing the pad, from the middle of the keys
    to their edge; and how early a foot sets off for its next keys."""
    robot = "window.__autostepper.robot3d"
    panel = "document.getElementById('pip-style-panel')"
    sliders = "[...document.querySelectorAll('.pip-style .slider')].map((b) => [b.dataset.key, b.classList.contains('auto'), b.querySelector('.value').textContent])"
    # Its flights, but those freeing a key for the other foot (FS, SS, KS: dancer.js's SWITCH_CLEARANCE), which have a peak.
    highest = f"Math.max(...['l', 'r'].flatMap((foot) => {robot}.plan[foot].filter((s) => s.b && !s.pivot && s.peak === undefined).map((s) => s.lift)))"
    switches = f"['l', 'r'].flatMap((foot) => {robot}.plan[foot].filter((s) => s.b && !s.pivot && s.peak !== undefined).map((s) => s.lift))"
    expect(await page.eval(f"{panel}.hidden"), "style closed at first")
    await page.click("#pip-style")
    expect(not await page.eval(f"{panel}.hidden") and await page.eval("document.getElementById('pip-style').getAttribute('aria-expanded')") == "true", "style opened")
    shown = await page.eval(sliders)
    expect(all(auto and value.startswith("≈") for key, auto, value in shown if key != "anticipation"), f"AUTO by default, from the chart {shown}")
    expect("niveau" in await page.eval("document.getElementById('pip-style-source').textContent"), "AUTO says what it reads")
    # In a window 1280 px wide, the robot shows, and none of its texts loses its end: they wrap instead.
    cut = """(() => {
      const bpm = document.getElementById('profile-bpm'), hidden = bpm.hidden;
      bpm.hidden = false;
      const pip = document.getElementById('pip');
      const texts = '.pip-title, .pip-3d, .profile-option, .step-button, .profile-bpm span, .pip-style .slider-top > *, .pip-style .slider-hint span';
      const cut = pip.getBoundingClientRect().width ? [...pip.querySelectorAll(texts)].filter((e) => e.offsetParent && e.scrollWidth > e.clientWidth + 0.5).map((e) => e.textContent.trim()) : null;
      bpm.hidden = hidden;
      return cut;
    })()"""
    for height in (720, 800):
        await page.send("Emulation.setDeviceMetricsOverride", width=1280, height=height, deviceScaleFactor=1, mobile=False)
        await asyncio.sleep(0.5)
        found = await page.eval(cut)
        expect(found == [], f"1280 x {height}: the robot whole, its texts too {found}")
    await page.send("Emulation.clearDeviceMetricsOverride")
    await asyncio.sleep(0.5)
    auto = await page.eval(f"({{ ...{robot}.style }})")
    # The feet's height reads the other way round from the robot's lift: the higher, the lower the feet.
    low = next(value for key, _, value in shown if key == "low")
    expect(abs(auto["lift"] - (1 - int(low.strip("≈ %")) / 100)) < 1e-9, f"the feet as low as the slider says ({low}, lift {auto['lift']})")

    async def by_hand(low: int, centre: int) -> None:
        await page.eval(f"""(() => {{
          for (const [key, value] of [['low', {low}], ['centre', {centre}]]) {{
            const input = document.querySelector(`.pip-style .slider[data-key="${{key}}"] input`);
            input.value = value;
            input.dispatchEvent(new Event('input'));
          }}
        }})()""")
        await page.wait(f"{robot}.style.lift === {1 - low / 100} && {robot}.style.centre === {centre / 100}", 3, f"robot playing at {low} / {centre}")

    # As far in as can be, grazing the pad: the sole on its key by a centimetre, and its feet hardly up.
    await by_hand(100, 100)
    expect(not any(auto for key, auto, _ in await page.eval(sliders) if key != "anticipation"), "a slider moved is set by hand")
    found = await robot_on_keys(page)
    print("  robot in, low:", {key: found[key] for key in ("notes", "shallowestMm", "deepestMm")}, "highest flight", round(await page.eval(highest), 4))
    expect(not found["mismatches"] and not found["offKey"], "in, low: still on the lit keys, and only there")
    expect(9.5 <= found["shallowestMm"] <= 10.5, f"in: the sole on its key by a centimetre ({found['shallowestMm']} mm)")
    expect(await page.eval(highest) <= 0.0121, "low: the feet graze the pad")
    freeing = await page.eval(switches)
    expect(freeing and all(0.0599 <= lift < 0.1 for lift in freeing), f"low: 6 cm up all the same to free a key for the other foot ({len(freeing)} flights, {max(freeing or [0]):.3f} m at most)")
    await shot(page, out / "04f_robot_style_in_low.png")
    # In the middle of the keys, knees up: 20 cm at most.
    await by_hand(0, 0)
    found = await robot_on_keys(page)
    top = await page.eval(highest)
    print("  robot out, high:", {key: found[key] for key in ("notes", "shallowestMm", "deepestMm")}, "highest flight", round(top, 4))
    expect(not found["mismatches"] and not found["offKey"], "out, high: still on the lit keys, and only there")
    expect(found["shallowestMm"] > 200, "out: the foot on the middle of its key")
    expect(0.15 < top <= 0.2, f"high: knees up, 20 cm at most ({top:.3f} m)")
    await shot(page, out / "04g_robot_style_out_high.png")
    stored = await page.eval("JSON.parse(localStorage.getItem('autostepper.dancestyle.v1'))")
    expect(stored == {"low": 0, "centre": 0, "anticipation": None, "autoLow": False, "autoCentre": False}, f"style remembered {stored}")
    # Back to AUTO: as before.
    for key in ("low", "centre"):
        await page.click(f'.pip-style .slider[data-key="{key}"] .auto')
    await page.wait(f"{robot}.style.lift === {auto['lift']} && {robot}.style.centre === {auto['centre']}", 3, "back to AUTO")

    # Anticipation: the default, then a foot setting off earlier by hand, still on the lit keys only.
    field = "window.__autostepper.field"
    anticipation = '.pip-style .slider[data-key="anticipation"]'
    default = await page.eval("import('/static/pad.js').then((pad) => pad.ANTICIPATION)")
    shown = await page.eval(f"[document.querySelector('{anticipation} .value').textContent, document.querySelector('{anticipation} .auto').classList.contains('on')]")
    expect(await page.eval(f"{field}.anticipation") == default and shown == [f"{round(default * 1000)} ms", True], f"anticipation by default {shown}")
    # Time in the air between two keys, summed over the chart.
    flights = f"['l', 'r'].reduce((sum, foot) => sum + {field}.padSteps[foot].slice(1).reduce((s, step, i) => s + step.down - {field}.padSteps[foot][i].up, 0), 0)"
    before = await page.eval(flights)
    await page.eval(f"(() => {{ const input = document.querySelector('{anticipation} input'); input.value = 300; input.dispatchEvent(new Event('input')); }})()")
    await page.wait(f"{field}.anticipation === 0.3 && {robot}.steps === {field}.padSteps", 3, "anticipation by hand: 300 ms")
    after = await page.eval(flights)
    expect(after > before, f"the feet set off earlier: {before:.1f} s in the air, {after:.1f} s at 300 ms")
    found = await robot_on_keys(page)
    expect(not found["mismatches"] and not found["offKey"], "early: still on the lit keys, and only there")
    expect(await page.eval("JSON.parse(localStorage.getItem('autostepper.dancestyle.v1')).anticipation") == 300, "anticipation remembered")
    await page.click(f"{anticipation} .auto")
    await page.wait(f"{field}.anticipation === {default}", 3, "back to the default anticipation")
    expect(await page.eval(flights) == before, "the feet as before")
    await page.eval(f"{panel}.dispatchEvent(new KeyboardEvent('keydown', {{ key: 'Escape', bubbles: true }}))")
    expect(await page.eval(f"{panel}.hidden"), "Escape closes the style")


async def check_step_mode(page: Page, out: Path) -> None:
    """Step by step: the robot's way to the next step, or back to the previous one, as fast as it is played, the arrows along."""
    field = "window.__autostepper.field"
    robot = "window.__autostepper.robot3d"
    steps = await page.eval(f"{field}.stepSeconds()")
    expect(len(steps) > 100 and steps == sorted(steps), f"the chart's steps, in order ({len(steps)})")
    found_at = await page.eval(f"{field}.cursorBeat")
    # Steps far enough apart to watch the way between them: a quarter of a second at least.
    first = next(i for i in range(20, len(steps) - 4) if min(b - a for a, b in zip(steps[i:i + 4], steps[i + 1:i + 4])) >= 0.25)
    a, b, c, d = steps[first:first + 4]

    async def ride(*buttons: str) -> list:
        """Clicks these buttons a few frames apart, then each frame until the marker stops: [ms, second, beat]."""
        return await page.eval(f"""new Promise((done) => {{
          const f = {field}, seen = [], begin = performance.now(), buttons = {json.dumps(list(buttons))};
          const look = () => {{
            if (buttons.length) document.getElementById(buttons.shift()).click();
            seen.push([performance.now() - begin, f.currentSecond(), f.cursorBeat]);
            if (f.stepping || buttons.length) requestAnimationFrame(look); else done(seen);
          }};
          look();
        }})""")

    await page.eval(f"{field}.seekSecond({(a + b) / 2}); true")
    await asyncio.sleep(0.2)
    start = await page.eval(f"{field}.currentSecond()")
    seen = await ride("step-next")
    (t1, s1, b1), (t2, s2, b2) = seen[1], seen[-2]
    speed = (s2 - s1) / ((t2 - t1) / 1000)
    expect(len(seen) > 5 and 0.9 < speed < 1.1 and b2 > b1, f"as fast as the song plays ({speed:.3f} s of song per second over {len(seen)} frames), the arrows along")
    expect(all(start - 1e-9 <= second <= b + 1e-9 for _, second, _ in seen), "from the marker to the next step, not beyond")
    await asyncio.sleep(0.1)
    end = await page.eval(f"[{field}.currentSecond(), {robot}?.second ?? null]")
    expect(abs(end[0] - b) < 1e-6, f"stopped on the next step {end[0]:.4f} / {b:.4f}")
    expect(end[1] is None or abs(end[1] - b) < 1e-6, "the robot shows that very moment")
    await shot(page, out / "04h_robot_step.png")

    # Asked again on its way: on to the step after.
    seen = await ride("step-next", "step-next")
    expect(abs(seen[-1][1] - d) < 1e-6 and all(b - 1e-9 <= second <= d + 1e-9 for _, second, _ in seen), "two clicks, two steps")
    seen = await ride("step-prev")
    seconds = [second for _, second, _ in seen]
    expect(abs(seconds[-1] - c) < 1e-6 and seconds == sorted(seconds, reverse=True) and len(set(seconds)) > 3, "back to the previous step, the way back")
    # Moved meanwhile: the marker stays where it was put.
    await page.click("#step-next")
    await page.eval(f"{field}.moveBeats(4); true")
    beat = await page.eval(f"{field}.cursorBeat")
    await asyncio.sleep(0.4)
    expect(await page.eval(f"{field}.cursorBeat") == beat and not await page.eval(f"{field}.stepping"), "moved on its way: it stops there")
    # Past the last step: nothing to go to, and said so.
    await page.eval(f"{field}.seekSecond({steps[-1] + 1}); true")
    await page.click("#step-next")
    expect(not await page.eval(f"{field}.stepping") and await page.eval("document.getElementById('field-toast').textContent") == "Plus de pas après le repère",
           "no step after the last one, said so")
    # Back where it was, for what comes next.
    await page.eval(f"(() => {{ const f = {field}; f.cursorBeat = {found_at}; f.dirty = true; return true; }})()")


async def check_robot3d(page: Page, out: Path) -> None:
    """The 3D robot: shown on request, its feet on the lit keys, and only there, dancing in play."""
    field = "window.__autostepper.field"
    robot = "window.__autostepper.robot3d"
    stored = "localStorage.getItem('autostepper.pip3d.v1')"
    drawing_shown = "getComputedStyle(document.querySelector('.pip-robot')).display !== 'none'"
    expect(await page.eval(drawing_shown) and not await page.eval(robot), "the drawing by default")
    await page.click("#pip-3d")
    await page.wait(f"!!{robot} && document.getElementById('pip').classList.contains('is-3d')", 30, "3D robot loaded")
    view = await page.eval("(() => { const c = document.querySelector('.pip-3d-view'); return c ? [c.clientWidth, c.clientHeight] : null; })()")
    expect(view and view[0] > 100 and view[1] > 100, f"3D view over the stage {view}")
    expect(not await page.eval(drawing_shown), "drawing hidden in 3D")
    expect(await page.eval("document.getElementById('pip-3d').getAttribute('aria-pressed')") == "true" and await page.eval(stored) == "3d",
           "button pressed, choice remembered")

    found = await robot_on_keys(page)
    print("  robot on this chart:", found)
    expect(found["samples"] > 1000 and not found["mismatches"] and not found["shared"], "a key is lit when, and only when, a foot of the robot stands on it")
    expect(found["notes"] > 100 and not found["offKey"], "on each note, its foot is down on its key as painted")
    expect(found["brackets"] > 0 or "BR" not in json.dumps(await page.eval(f"{field}.report.tech_rows")), "brackets checked on both keys")
    ankles = await robot_ankles(page)
    print("  robot ankles:", ankles)
    expect(ankles["model"] == "v1" and ankles["notes"] > 100 and not ankles["off"], "on each note, the legs bring the ankle where the foot needs it")
    await check_robot_style(page, out)
    await check_step_mode(page, out)

    # In play, it dances.
    await page.click("#btn-play")
    await asyncio.sleep(1.5)
    before = await page.eval(f"({{ second: {robot}.second, feet: JSON.stringify({robot}.pose.feet) }})")
    await asyncio.sleep(1)
    after = await page.eval(f"({{ second: {robot}.second, feet: JSON.stringify({robot}.pose.feet) }})")
    await shot(page, out / "04d_robot3d_playing.png")
    await page.click("#btn-play")
    expect(after["second"] > before["second"] + 0.5 and after["feet"] != before["feet"], "the robot moves in play")
    await check_robot3d_v3(page, out)

    await page.click("#pip-3d")
    await asyncio.sleep(0.3)
    expect(await page.eval(drawing_shown) and not await page.eval("document.querySelector('.pip-3d-view')") and await page.eval(stored) == "2d",
           "back to the drawing, remembered")
    await page.click("#pip-3d")
    await page.wait(f"!!{robot} && document.getElementById('pip').classList.contains('is-3d')", 30, "3D robot again")


async def shot(page: Page, path: Path) -> None:
    """The picture in picture alone, at twice its size."""
    rect = await page.eval("(() => { const r = document.getElementById('pip').getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })()")
    data = await page.send("Page.captureScreenshot", format="png", clip={"x": rect[0], "y": rect[1], "width": rect[2], "height": rect[3], "scale": 2})
    path.write_bytes(base64.b64decode(data["data"]))
    print(f"  screenshot {path}")


async def check_claps(page: Page) -> None:
    """While playing, the box sends claps on the notes, or none. Measured where they join the music, before the volume."""
    field = "window.__autostepper.field"
    loudest = f"""new Promise((done) => {{
      const f = {field}, probe = f.audioCtx.createAnalyser(), samples = new Float32Array(2048), start = performance.now();
      let peak = 0;
      probe.fftSize = samples.length;
      f.clapGain.connect(probe);
      const look = () => {{
        probe.getFloatTimeDomainData(samples);
        for (const value of samples) peak = Math.max(peak, Math.abs(value));
        if (performance.now() - start < 1500) requestAnimationFrame(look); else {{ f.clapGain.disconnect(probe); done(peak); }}
      }};
      look();
    }})"""
    expect(await page.eval(f"{field}.playing && document.getElementById('clap').checked"), "playing, claps on")
    on = await page.eval(loudest)
    expect(on > 0.5, f"claps heard at full level ({on:.2f})")
    await page.click("#clap")
    await asyncio.sleep(0.3)  # the claps already scheduled
    off = await page.eval(loudest)
    expect(off == 0, f"no clap once the box is unticked ({off:.2f})")
    await page.click("#clap")
    expect(await page.eval(f"{field}.claps"), "claps back")


async def check_rate(page: Page) -> None:
    """The playback speed goes from half to twice the music."""
    expect(await page.eval("[document.getElementById('rate').min, document.getElementById('rate').max]") == ["50", "200"], "speed from 50 to 200 %")
    result = await page.eval("""(() => {
      const input = document.getElementById('rate'), f = window.__autostepper.field;
      input.value = 200; input.dispatchEvent(new Event('input'));
      const fast = [f.rate, document.getElementById('rate-value').textContent];
      input.value = 100; input.dispatchEvent(new Event('input'));
      return [...fast, f.rate];
    })()""")
    expect(result == [2, "200 %", 1], f"200 % plays twice as fast, and back to 100 % {result}")


async def check_copy_path(page: Page) -> None:
    """The icon next to the file's location copies its path, with a real click."""
    path = r"C:\Jeux\ITGmania\Songs\Pack\Song\song.ssc"
    # A browser gives no path for an upload: pretend this one has one, as a file opened from disk does.
    await page.eval(f"(() => {{ window.__autostepper.state.detail.source_path = {json.dumps(path)}; document.getElementById('btn-copy-path').hidden = false; return true; }})()")
    await page.send("Browser.grantPermissions", permissions=["clipboardReadWrite", "clipboardSanitizedWrite"])
    box = await page.eval("(() => { const r = document.getElementById('btn-copy-path').getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width }; })()")
    expect(box["w"] > 0, "copy icon next to the path")
    await page.mouse("mouseMoved", box["x"], box["y"])
    await page.mouse("mousePressed", box["x"], box["y"])
    await page.mouse("mouseReleased", box["x"], box["y"])
    await page.wait("[...document.querySelectorAll('.toast-item.good')].some((e) => e.textContent.includes('Chemin copié'))", 5, "copy confirmed")
    expect(await page.eval("navigator.clipboard.readText()") == path, "the path is in the clipboard")


async def check_player_profile(page: Page, out: Path) -> None:
    """A profile changes the feet and techniques on screen and holds through an edit. Tech gives the reference back."""
    field = "window.__autostepper.field"
    feet = f"JSON.stringify({field}.report.feet)"
    tags = f"Object.values({field}.report.tech_rows).flat()"
    spans = f"JSON.stringify({field}.padSpans)"
    limit = "(id) => document.getElementById(id).value"

    async def type_limit(element: str, value: str) -> None:
        await page.eval(f"""(() => {{
          const e = document.getElementById('{element}');
          e.focus();
          e.value = '{value}';
          e.dispatchEvent(new Event('input', {{ bubbles: true }}));
          e.blur();
        }})()""")

    expect(await page.eval("window.__autostepper.state.profile.name") == "tech", "Tech by default")
    expect(await page.eval("document.querySelector('.profile-option.active').dataset.profile") == "tech", "Tech shown as chosen")
    expect(await page.eval("document.getElementById('profile-bpm').hidden"), "no BPM limits for Tech")
    expect(await page.eval("document.querySelectorAll('#pip .profile-option').length") == 3, "the three profiles, in the robot's panel")
    expect(await page.eval("document.querySelector('.edit-left .profile-option') === null"), "and no more in the balance")
    reference, reference_tags, reference_spans = await page.eval(f"[{feet}, {tags}, {spans}]")
    expect("XO" in reference_tags, "this chart has crossovers to replace")

    await page.click('.profile-option[data-profile="double_step"]')
    await page.wait(f"{feet} !== {json.dumps(reference)}", 15, "the feet follow the profile")
    expect(not await page.eval("document.getElementById('profile-bpm').hidden"), "BPM limits for Double Step")
    expect(await page.eval(f"[({limit})('profile-ds-min'), ({limit})('profile-ja-max')]") == ["120", "120"], "limits by default")
    expect("deviennent des double steps" in await page.eval("document.querySelector('#profile-bpm label').title"), "the limits say what they do")

    await type_limit("profile-ds-min", "10000")
    await page.wait(f"{field}.report.tech.crossovers === 0", 15, "no speed left to play crossovers at")
    await asyncio.sleep(0.4)
    await page.screenshot(out / "08_profile_double_step.png")
    shown = await page.eval(tags)
    expect("XO" not in shown and "SS" not in shown and "DS" in shown, "double steps in place of the technique")
    expect(await page.eval("document.querySelector('#tech-grid b').firstChild.textContent") == "0", "the balance counts them")
    expect(await page.eval(spans) != reference_spans, "the pad follows the feet")

    # An edit is analysed under the same profile, with no moment under another one.
    steps = await page.eval(f"{field}.report.stats.steps")
    await page.eval(f"""(() => {{
      const f = {field};
      for (let row = f._cursorRow() + 480; ; row += 12) {{
        if (!f.rows.has(row) && !f.holds.some((h) => row >= h.head && row <= h.tail)) {{ f.toggleNote(row, 0); return true; }}
      }}
    }})()""")
    await page.wait(f"{field}.report.stats.steps === {steps} + 1", 15, "an edit is read under the profile")
    expect(await page.eval(f"{field}.report.tech.crossovers") == 0, "still no crossover after an edit")
    await page.eval(f"{field}.undo(); true")
    await page.wait(f"{field}.report.stats.steps === {steps}", 15, "and so is its undo")

    # Another chart, then this one again.
    await page.click('.chart-tab[data-slot="Hard"]')
    await page.wait(f"Object.keys({field}.report.feet).length > 0 && {field}.report.tech.crossovers === 0", 15, "another chart under the profile")
    await page.click('.chart-tab[data-slot="Challenge"]')
    await page.wait(f"Object.keys({field}.report.feet).length > 0 && {field}.report.tech.crossovers === 0", 15, "back on this chart under the profile")

    await type_limit("profile-ds-min", "")
    await page.wait(f"{feet} === {json.dumps(reference)}", 15, "no DS BPM Min and the JA BPM Max of Tech: the reference reading")
    expect(await page.eval("window.__autostepper.state.profile.dsBpmMin") is None, "an empty limit is no limit")

    await type_limit("profile-ds-min", "120")
    await type_limit("profile-ja-max", "120")
    await page.wait("window.__autostepper.state.profile.dsBpmMin === 120 && window.__autostepper.state.profile.jaBpmMax === 120", 5, "limits set again")
    expect(await page.eval("JSON.parse(localStorage.getItem('autostepper.profile.v1')).name") == "double_step", "the profile is kept for next time")
    await page.click('.profile-option[data-profile="tech"]')
    await page.wait(f"{feet} === {json.dumps(reference)}", 15, "Tech gives the reference back")
    expect(await page.eval(tags) == reference_tags, "with its techniques")
    expect(await page.eval(spans) == reference_spans, "and the pad")
    expect(await page.eval("document.getElementById('profile-bpm').hidden"), "no more BPM limits")

    # Engine: the game's own reading, as the server gives it for that profile.
    engine = await page.eval("""(async () => {
      const { state } = window.__autostepper;
      const response = await fetch(`/api/songs/${state.editSongId}/charts/${state.editSlot}/reading`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ profile: "engine" }) });
      return JSON.stringify((await response.json()).feet);
    })()""")
    await page.click('.profile-option[data-profile="engine"]')
    await page.wait(f"{feet} === {json.dumps(engine)}", 15, "Engine shows the game's feet")
    expect("KS" not in await page.eval(tags), "no kick switch: the game doesn't count them")
    expect(await page.eval("document.getElementById('profile-bpm').hidden"), "no BPM limits for Engine")
    expect("ITGmania" in await page.eval("document.getElementById('tech-source').textContent"), "the techniques say whose reading it is")
    expect(await page.eval("document.getElementById('tech-profile').textContent") == "Engine", "the techniques say whose they are")
    await asyncio.sleep(0.4)
    await page.screenshot(out / "08b_profile_engine.png")
    await page.click('.profile-option[data-profile="tech"]')
    await page.wait(f"{feet} === {json.dumps(reference)}", 15, "Tech again after Engine")


async def check_opened_chart(page: Page, song: Path, out: Path) -> None:
    """Open an existing simfile: results, editor with feet and techniques, editing, saving."""
    source = song.with_suffix(".ssc")
    if not source.exists():
        print("  no simfile next to the song: skipping")
        return
    await check_timing_matches_python(page)

    # With its audio. The upload starts from the editor, which must make way.
    await send_files(page, source, song)
    await page.wait(OPENED_AND_READY, 60, "chart opened with its audio")
    await asyncio.sleep(0.6)
    await page.screenshot(out / "07_opened_chart.png")
    expect(await page.eval("!document.getElementById('view-generate').classList.contains('hidden')"), "back on the song list")
    expect(await page.eval("!document.getElementById('diff-panel').hidden"), "generation settings for an opened chart with its audio")
    taken = await page.eval("[...document.querySelectorAll('.diff-row.taken')].map((r) => r.dataset.slot).sort().join()")
    expect(taken == await page.eval(f"[...{SELECTED}.file_slots].sort().join()") != "", f"the file's difficulties can't be generated over ({taken})")
    expect(await page.eval("document.getElementById('results-title').textContent") == "Charts du fichier", "results titled for a file")
    cards = await page.eval("document.querySelectorAll('.result-card').length")
    expect(cards == len([c for c in simfile.load(source).charts if c.steps_type == "dance-single"]), f"one card per chart ({cards})")
    expect(await page.eval("!document.querySelector('.result-card .again')"), "no regeneration on an opened chart")
    expect(await page.eval(f"!{SELECTED}.exportable"), "nothing to save yet")
    expect(await page.eval("document.getElementById('btn-export').disabled === window.__autostepper.state.songs.every((s) => !s.exportable)"), "save button follows the songs to save")

    await page.click(".result-card:last-child .open")
    await page.wait("window.__autostepper.field.active && !!window.__autostepper.field.buffer", 60, "editor ready, audio decoded")
    await page.eval("window.__autostepper.field.moveBeats(96); true")
    await asyncio.sleep(0.5)
    await page.screenshot(out / "08_opened_chart_editor.png")
    field = "window.__autostepper.field"
    expect(await page.eval(f"Object.keys({field}.report.feet).length > 0"), "feet on the notes")
    expect(await page.eval(f"Object.keys({field}.report.tech_rows).length > 0"), "techniques on the rows")
    # Hovering a technique's label shows what it means, beside it; leaving the field hides it. Each counter of the
    # panel tells it too.
    await page.eval(f"(() => {{ const f = {field}; f.cursorBeat = Math.min(...Object.keys(f.report.tech_rows).map(Number)) / 48; f.dirty = true; return true; }})()")
    await asyncio.sleep(0.3)
    box = await page.eval(f"""(() => {{
      const f = {field}, b = (f.tagBoxes || [])[0];
      if (!b) return null;
      const r = f.canvas.getBoundingClientRect();
      return {{ tag: b.tag, x: r.left + b.x + b.width / 2, y: r.top + b.y + b.height / 2 }};
    }})()""")
    expect(box is not None, "technique labels on screen")
    if box:
        await page.mouse("mouseMoved", box["x"], box["y"], button="none")
        await page.wait("!document.getElementById('tech-tip').hidden", 5, "a definition when hovering a technique's label")
        expect((await page.eval("document.getElementById('tech-tip').textContent")).startswith(box["tag"]), "the definition of that label")
        await page.screenshot(out / "08b_technique_definition.png")
        await page.mouse("mouseMoved", 5, 5, button="none")
        await page.wait("document.getElementById('tech-tip').hidden", 5, "hidden once the pointer leaves the field")
    expect(await page.eval("[...document.querySelectorAll('#tech-grid div')].every((d) => d.title.includes('\\n'))")
           and await page.eval("document.querySelectorAll('#tech-grid div').length") == 9, "each counter, HS included, tells what it counts")
    # The voices come after the charts, and show up by themselves.
    print("  voices when the editor opens:", await page.eval(f"{SELECTED}.voices"), await page.eval("document.getElementById('voices-state').textContent"))
    await page.wait(f"{SELECTED}.voices === 'ready' && !!{field}.voices && !document.getElementById('show-voices').disabled", 60,
                    "voices of the opened chart reach the editor")
    expect(await page.eval(f"{field}._voicesShown()") and await page.eval("document.getElementById('voices-state').textContent") == "", "and are drawn")
    await page.click("#show-voices")
    expect(not await page.eval(f"{field}._voicesShown()"), "the box hides them")
    await page.click("#show-voices")
    expect(await page.eval("document.querySelectorAll('.chart-tab').length") == cards, "a tab per chart")
    expect("sur leurs lignes" in await page.eval("document.getElementById('timing-note').textContent"), "synchro note for a file")

    # An edit updates the analysis and makes the song worth saving.
    before = await page.eval(f"{field}.report.stats.steps")
    await page.eval(f"""(() => {{
      const f = {field};
      for (let row = f._cursorRow() + 480; ; row += 12) {{
        if (!f.rows.has(row) && !f.holds.some((h) => row >= h.head && row <= h.tail)) {{ f.toggleNote(row, 0); return true; }}
      }}
    }})()""")
    await page.wait(f"{field}.report.stats.steps === {before} + 1", 15, "analysis updated after an edit")
    await page.wait(f"{SELECTED}.exportable && !document.getElementById('btn-export').disabled", 15, "song to save once edited")
    await check_player_profile(page, out)

    export_dir = out / "export_opened"
    await page.eval(f"""(() => {{ const e = document.getElementById('output-dir'); e.value = {json.dumps(str(export_dir))}; e.dispatchEvent(new Event('change')); return true; }})()""")
    await asyncio.sleep(0.3)
    # The song generated earlier has the same title: it keeps its place, and this says so.
    await page.click("#btn-export")
    await asyncio.sleep(1.5)
    expect(await page.eval("[...document.querySelectorAll('.toast-item.error')].some((e) => e.textContent.includes('même titre'))"), "same title refused, with a message")
    expect(len(simfile.load(export_dir / song.stem / f"{song.stem}.ssc").charts) == 4, "generated song not overwritten")

    title = f"{song.stem} (ouverte)"
    await page.eval(f"""(() => {{ const e = document.getElementById('song-title'); e.value = {json.dumps(title)}; e.dispatchEvent(new Event('change')); return true; }})()""")
    await asyncio.sleep(0.5)
    await page.click("#btn-export")
    await asyncio.sleep(1.5)
    saved = export_dir / title / f"{title}.ssc"
    expect(saved.exists(), f"saved {saved}")
    expect(len(simfile.load(saved).charts) == len(simfile.load(source).charts), "all charts of the file kept")
    expect(simfile.load(saved).tags.get("BANNER") == simfile.load(source).tags.get("BANNER"), "file tags kept")

    # The file's timing against the one heard in the audio, and one more difficulty generated on the file's.
    timing = await page.eval("JSON.stringify(window.__autostepper.state.detail.analysis.timing)")
    await page.eval("window.__autostepper.setView('generate'); document.querySelector('.stage').scrollTop = 0; true")
    await page.wait(f"{SELECTED}.sync_status === 'ready' && document.querySelectorAll('#song-sync .sync-gap').length === 2", 60, "timing compared with the audio")
    print("  sync:", await page.eval("document.getElementById('song-sync').innerText.replace(/\\s+/g, ' ')"))
    await page.eval("""(() => {
      for (const row of document.querySelectorAll('.diff-row:not(.taken)')) {
        const box = row.querySelector('.toggle');
        if (box.checked !== (row.dataset.slot === 'Easy')) box.click();
      }
      return true;
    })()""")
    await asyncio.sleep(0.5)
    await page.screenshot(out / "08c_opened_sync_and_difficulties.png")
    print("  hint:", await page.eval("document.getElementById('generate-hint').textContent"))
    await page.click("#btn-generate")
    await page.wait(f"{SELECTED}.status === 'done' && !!window.__autostepper.state.detail.chart_data.Easy", 90, "difficulty added to the opened file")
    await asyncio.sleep(0.8)
    await page.screenshot(out / "08d_opened_difficulty_added.png")
    expect(await page.eval("document.querySelectorAll('.result-card').length") == cards + 1, "its card next to the file's")
    expect(await page.eval("document.querySelectorAll('.result-card .again').length") == 1
           and await page.eval("document.querySelectorAll('.result-card .added').length") == 1, "only the added chart can be generated again")
    expect(await page.eval("JSON.stringify(window.__autostepper.state.detail.analysis.timing)") == timing, "the file's timing untouched")

    # Without audio: analysis all the same, and playback over silence.
    await send_files(page, source)
    await page.wait(f"{OPENED_AND_READY} && !{SELECTED}.has_audio", 60, "chart opened without audio")
    await asyncio.sleep(0.5)
    await page.screenshot(out / "09_opened_without_audio.png")
    expect(await page.eval("document.getElementById('diff-panel').hidden && document.getElementById('song-sync').hidden"), "no audio, no generation nor timing to compare")
    print("  toast:", await page.eval("[...document.querySelectorAll('.toast-item')].map((e) => e.textContent).join(' | ')"))
    print("  legend:", await page.eval("document.getElementById('song-legend').textContent"))
    await page.click(".result-card .open")
    await page.wait(f"{field}.active && !!{field}.buffer", 10, "silence ready")
    expect(await page.eval("document.getElementById('show-voices').disabled && document.getElementById('voices-state').textContent === '(indisponible)'"),
           "no audio, no voices: the box says so")
    await page.click("#btn-play")
    await asyncio.sleep(1.2)
    expect(await page.eval(f"{field}.playing && {field}.currentSecond() > 0.5"), "plays without audio")
    await page.click("#btn-play")
    await page.eval("window.__autostepper.setView('generate'); true")

    # A dropped folder: its files are found, whatever else lies around them.
    await page.eval("""(() => {
      const text = '#TITLE:Dropped;#MUSIC:absent.ogg;#BPMS:0=120;#NOTEDATA:;#STEPSTYPE:dance-single;#DIFFICULTY:Hard;#METER:5;#NOTES:\\n1000\\n0100\\n0010\\n0001\\n;';
      const file = (name, body) => ({ isFile: true, isDirectory: false, fullPath: `/Pack/Dropped/${name}`, file: (ok) => ok(new File([body], name)) });
      const folder = (fullPath, children) => ({
        isFile: false, isDirectory: true, fullPath,
        createReader() { let sent = false; return { readEntries(ok) { ok(sent ? [] : children); sent = true; } }; },
      });
      const root = folder('/Pack', [folder('/Pack/Dropped', [file('dropped.ssc', text), file('banner.png', 'x'), file('._dropped.ssc', 'x')])]);
      const event = new Event('drop', { bubbles: true, cancelable: true });
      Object.defineProperty(event, 'dataTransfer', { value: { types: ['Files'], items: [{ webkitGetAsEntry: () => root }], files: [] } });
      document.dispatchEvent(event);
      return true;
    })()""")
    await page.wait(f"{OPENED_AND_READY} && {SELECTED}.title === 'Dropped'", 20, "dropped folder opened")
    expect(await page.eval("document.querySelectorAll('.result-card').length") == 1, "one chart from the dropped folder")


async def close_browser(debug_port: int) -> None:
    """Edge's launcher exits at once, so ending that process would leave the browser running."""
    try:
        version = json.load(urllib.request.urlopen(f"http://127.0.0.1:{debug_port}/json/version", timeout=2))
        async with websockets.connect(version["webSocketDebuggerUrl"]) as connection:
            await connection.send(json.dumps({"id": 1, "method": "Browser.close"}))
            await asyncio.wait_for(connection.recv(), 5)
    except (OSError, ValueError, KeyError, TimeoutError, websockets.WebSocketException) as error:
        print(f"  could not close the browser: {error}")


async def run(args: argparse.Namespace) -> int:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    port = free_port()
    debug_port = free_port()
    profile = tempfile.mkdtemp(prefix="ui_check_")
    # Settings changed by the test must not reach the user's own configuration.
    environment = {**os.environ, "AUTOSTEPPER_CONFIG": str(Path(profile) / "config.json")}
    server = subprocess.Popen([sys.executable, "-m", "autostepper", "--no-window", "--port", str(port)], cwd=ROOT, env=environment)
    browser = None
    exit_code = 1
    try:
        url = f"http://127.0.0.1:{port}"
        for _ in range(100):
            try:
                urllib.request.urlopen(url + "/api/state", timeout=1)
                break
            except OSError:
                time.sleep(0.2)
        browser = subprocess.Popen([
            str(EDGE), "--headless=new", f"--remote-debugging-port={debug_port}", f"--user-data-dir={profile}",
            f"--window-size={args.width},{args.height}", "--no-first-run", "--mute-audio",
            "--autoplay-policy=no-user-gesture-required", url,
        ])
        target = None
        for _ in range(100):
            try:
                pages = json.load(urllib.request.urlopen(f"http://127.0.0.1:{debug_port}/json", timeout=1))
                target = next((p for p in pages if p.get("type") == "page" and "127.0.0.1" in p.get("url", "")), None)
                if target:
                    break
            except OSError:
                pass
            time.sleep(0.2)
        if not target:
            raise RuntimeError("no browser page")

        async with websockets.connect(target["webSocketDebuggerUrl"], max_size=None) as connection:
            page = Page(connection)
            for domain in ("Page", "Runtime", "Log", "DOM"):
                await page.send(f"{domain}.enable")
            await page.wait("document.readyState === 'complete' && !!window.__autostepper", 20, "app loaded")
            await asyncio.sleep(0.5)
            await page.screenshot(out / "01_empty.png")
            await check_menu(page, "Sélection des chansons", back=False)

            # Upload through the same code path as a drop.
            song = (ROOT / args.song).resolve()
            document = await page.send("DOM.getDocument")
            node = await page.send("DOM.querySelector", nodeId=document["root"]["nodeId"], selector="#file-input")
            # Batch of two: a real song and a file that only pretends to be audio.
            bogus = out / "fichier_corrompu.ogg"
            bogus.write_bytes(b"not audio at all" * 200)
            await page.send("DOM.setFileInputFiles", nodeId=node["nodeId"], files=[str(song), str(bogus)])
            await page.wait("window.__autostepper.state.songs.length === 2 && window.__autostepper.state.songs[0].status === 'ready' && window.__autostepper.state.songs[1].status === 'error'",
                            label="real song analyzed, corrupted file reported")
            print("  corrupted file shows:", await page.eval("window.__autostepper.state.songs[1].label"))
            await asyncio.sleep(0.8)
            await page.screenshot(out / "02_analyzed.png")
            print("  hint:", await page.eval("document.getElementById('generate-hint').textContent"))

            # Use the sliders on the Expert row: fixed level, boosted tech.
            await page.eval("""
              (() => {
                const row = document.querySelector('.diff-row[data-slot="Challenge"]');
                row.querySelector('.plus').click();
                const tech = row.querySelector('.slider[data-key="tech"] input');
                tech.value = 80; tech.dispatchEvent(new Event('input'));
                return true;
              })()""")
            await asyncio.sleep(0.5)
            print("  expert level shown:", await page.eval("document.querySelector('.diff-row[data-slot=\"Challenge\"] .level .value').textContent"))
            print("  expert tech hint:", await page.eval("document.querySelector('.diff-row[data-slot=\"Challenge\"] .slider[data-key=\"tech\"] .slider-hint').textContent"))

            await page.click("#btn-generate")
            await page.wait("window.__autostepper.state.songs[0].status === 'done' && !!window.__autostepper.state.detail && !!window.__autostepper.state.detail.chart_data && Object.keys(window.__autostepper.state.detail.chart_data).length >= 4",
                            label="generation finished")
            await asyncio.sleep(0.8)
            await page.screenshot(out / "03_results.png")
            summary = await page.eval("""
              Object.entries(window.__autostepper.state.detail.chart_data).map(([slot, c]) =>
                `${slot} ${c.meter} rated ${c.report.rated} steps ${c.report.stats.steps} nps ${c.report.stats.avg_nps} XO ${c.report.tech.crossovers} FS ${c.report.tech.footswitches} BR ${c.report.tech.brackets} DS ${c.report.tech.doublesteps}`).join('\\n')""")
            print(summary)

            # Editor
            await page.click(".result-card:last-child .open")
            await page.wait("window.__autostepper.field.active && !!window.__autostepper.field.buffer", 60, "editor ready, audio decoded")
            await asyncio.sleep(0.5)
            await page.eval("window.__autostepper.field.moveBeats(96); true")
            await asyncio.sleep(0.5)
            await page.screenshot(out / "04_editor.png")
            await check_menu(page, "Prévisualisation & édition", back=True)
            await check_pip(page, out)
            await check_pad_feet(page)
            await check_pad_lights(page, out)
            await check_robot3d(page, out)
            # A browser doesn't give the path of what it uploads: the editor says so.
            expect(await page.eval("!document.getElementById('source-note').hidden && document.getElementById('btn-reveal').hidden"), "uploaded file: location unknown, and said so")
            expect(await page.eval("document.getElementById('source-file').textContent") == song.name, "uploaded file named all the same")
            expect(await page.eval("document.getElementById('btn-copy-path').hidden"), "no path to copy for an upload")
            await check_copy_path(page)
            await check_rate(page)
            expect(await page.eval("!document.getElementById('show-voices').disabled && !!window.__autostepper.field.voices"), "voices of an analysed song shown")

            # Back to the songs, and into the same chart where it was left.
            cursor = await page.eval("window.__autostepper.field.cursorBeat")
            await page.click("#btn-return")
            await asyncio.sleep(0.3)
            await check_menu(page, "Sélection des chansons", back=False)
            expect(await page.eval("!document.getElementById('view-generate').classList.contains('hidden') && !window.__autostepper.field.active"), "back on the song list")
            await page.click(".result-card:last-child .open")
            await page.wait("window.__autostepper.field.active", 10, "editor reopened")
            expect(await page.eval("window.__autostepper.field.cursorBeat") == cursor, "editor reopened where it was left")

            # Real mouse: click on an empty cell to add a note.
            geometry = await page.eval("""
              (() => {
                const f = window.__autostepper.field;
                const r = f.canvas.getBoundingClientRect();
                return { left: r.left, top: r.top, fieldLeft: f.fieldLeft, lane: f.lane, receptor: f.receptorY, pxPerBeat: f._pxPerBeat(), count: f.rows.size };
              })()""")
            x = geometry["left"] + geometry["fieldLeft"] + geometry["lane"] * 1.5
            y = geometry["top"] + geometry["receptor"] + geometry["pxPerBeat"] * 2.0
            before = await page.eval("JSON.stringify([...window.__autostepper.field.rows.entries()])")
            await page.mouse("mouseMoved", x, y)
            await page.mouse("mousePressed", x, y)
            await page.mouse("mouseReleased", x, y)
            await asyncio.sleep(0.3)
            after = await page.eval("JSON.stringify([...window.__autostepper.field.rows.entries()])")
            print("  click leaves the chart untouched:", before == after)

            # The number key places the note instead (cursor moved onto the same beat).
            await page.eval("(() => { const f = window.__autostepper.field; f.cursorBeat += 2.0; f.dirty = true; })()")
            await page.key("2", "Digit2")
            await asyncio.sleep(0.3)
            after = await page.eval("JSON.stringify([...window.__autostepper.field.rows.entries()])")
            print("  number key changed the chart:", before != after)

            # Undo and redo
            await page.key("z", "KeyZ", modifiers=2)
            await asyncio.sleep(0.2)
            undone = await page.eval("JSON.stringify([...window.__autostepper.field.rows.entries()])")
            print("  undo restored the chart:", undone == before)
            await page.key("y", "KeyY", modifiers=2)
            await asyncio.sleep(0.2)
            redone = await page.eval("JSON.stringify([...window.__autostepper.field.rows.entries()])")
            print("  redo reapplied the edit:", redone == after)

            # Hold by dragging, on a column free over the whole length.
            spot = await page.eval("""
              (() => {
                const f = window.__autostepper.field;
                const base = f._cursorRow();
                for (let start = base + 48; start < base + 48 * 5; start += 12) {
                  for (let col = 0; col < 4; col++) {
                    const end = start + 36;
                    const free = f.sortedRows.every((row) => row < start || row > end || f.rows.get(row)[col] === '0')
                      && !f._holdAt(start, col) && !f._holdAt(end, col);
                    if (free) return { col, beats: (start - base) / 48, length: 36 / 48 };
                  }
                }
                return null;
              })()""")
            if spot:
                x2 = geometry["left"] + geometry["fieldLeft"] + geometry["lane"] * (spot["col"] + 0.5)
                y2 = geometry["top"] + geometry["receptor"] + geometry["pxPerBeat"] * spot["beats"]
                y3 = y2 + geometry["pxPerBeat"] * spot["length"]
                holds_before = await page.eval("window.__autostepper.field.holds.length")
                await page.mouse("mouseMoved", x2, y2)
                await page.mouse("mousePressed", x2, y2)
                await page.mouse("mouseMoved", x2, y3)
                await page.mouse("mouseReleased", x2, y3)
                await asyncio.sleep(0.8)
                print("  drag made a hold:", await page.eval("window.__autostepper.field.holds.length"), "from", holds_before)
            print("  stats refreshed after edit:", await page.eval("document.getElementById('stat-rated').textContent"))

            # Playback
            await page.click("#btn-play")
            await page.wait("window.__autostepper.field.padLights.some((level) => level > 0.5)", 5, "a key lights up in play")
            await asyncio.sleep(2.5)
            playing = await page.eval("({ playing: window.__autostepper.field.playing, second: window.__autostepper.field.currentSecond() })")
            print("  playing:", playing)
            # Sampled in the page, at every frame: this is about the keys changing with the notes.
            seen = await page.eval("""new Promise((done) => {
              const f = window.__autostepper.field, seen = [0, 0, 0, 0], start = performance.now();
              const look = () => {
                f.padLights.forEach((level, c) => { if (level > 0.5) seen[c] = 1; });
                if (performance.now() - start < 3000) requestAnimationFrame(look); else done(seen.reduce((a, b) => a + b));
              };
              look();
            })""")
            expect(seen >= 3, f"at least 3 keys of the pad lit up in 3 s of play ({seen})")
            await check_claps(page)
            await page.screenshot(out / "05_playing.png")
            await page.click("#btn-play")
            await asyncio.sleep(0.3)

            # Export to a scratch folder, not the game's folder.
            export_dir = out / "export"
            await page.eval(f"""(() => {{ const e = document.getElementById('output-dir'); e.value = {json.dumps(str(export_dir))}; e.dispatchEvent(new Event('change')); return true; }})()""")
            await asyncio.sleep(0.5)
            await page.click("#btn-export")
            await page.wait("document.querySelector('.toast-item.good') !== null || document.querySelector('.toast-item.error') !== null", 30, "export done")
            print("  toast:", await page.eval("[...document.querySelectorAll('.toast-item')].map(e => e.textContent).join(' | ')"))
            await asyncio.sleep(0.4)
            await page.screenshot(out / "06_after_export.png")

            await check_opened_chart(page, song, out)

            print("page errors:", page.errors or "none")
            exit_code = 1 if page.errors else 0
            page.reader.cancel()
    finally:
        if browser:
            await close_browser(debug_port)
            browser.terminate()
        server.terminate()
        time.sleep(0.5)
        shutil.rmtree(profile, ignore_errors=True)
    return exit_code


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--song", default="_example/Exquisite/Exquisite.ogg")
    parser.add_argument("--out", required=True)
    parser.add_argument("--width", type=int, default=1600)
    parser.add_argument("--height", type=int, default=950)
    args = parser.parse_args()
    sys.exit(asyncio.run(run(args)))


if __name__ == "__main__":
    main()
