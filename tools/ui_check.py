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
    expect(await page.eval("document.getElementById('diff-panel').hidden"), "no generation settings for an opened chart")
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

    # Without audio: analysis all the same, and playback over silence.
    await send_files(page, source)
    await page.wait(f"{OPENED_AND_READY} && !{SELECTED}.has_audio", 60, "chart opened without audio")
    await asyncio.sleep(0.5)
    await page.screenshot(out / "09_opened_without_audio.png")
    print("  toast:", await page.eval("[...document.querySelectorAll('.toast-item')].map((e) => e.textContent).join(' | ')"))
    print("  legend:", await page.eval("document.getElementById('song-legend').textContent"))
    await page.click(".result-card .open")
    await page.wait(f"{field}.active && !!{field}.buffer", 10, "silence ready")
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
      Object.defineProperty(event, 'dataTransfer', { value: { items: [{ webkitGetAsEntry: () => root }], files: [] } });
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
            # A browser doesn't give the path of what it uploads: the editor says so.
            expect(await page.eval("!document.getElementById('source-note').hidden && document.getElementById('btn-reveal').hidden"), "uploaded file: location unknown, and said so")
            expect(await page.eval("document.getElementById('source-file').textContent") == song.name, "uploaded file named all the same")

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
            print("  click changed the chart:", before != after)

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
            await asyncio.sleep(2.5)
            playing = await page.eval("({ playing: window.__autostepper.field.playing, second: window.__autostepper.field.currentSecond() })")
            print("  playing:", playing)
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
