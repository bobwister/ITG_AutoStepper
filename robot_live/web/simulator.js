// The simulator: plays a simfile from disk and drives the robot as the game will, through the same door (/ws/game)
// and with the same messages: `chart` when a song starts, `clock` all along, `stop` when it is left.
//
// The game's clock is this page's (performance.now, as the game's time since start), and the music's second is that
// of the sound heard: Web Audio's output timestamp pairs the two, as the game reads its music's position. Without a
// sound heard (no output device, or one the game holds alone, or a headless browser), Web Audio's clock stands still:
// the music's second then runs on this page's clock, as for a song without audio.

const CLOCK_PER_SECOND = 30;
// Web Audio's clock standing still this long (seconds) while playing: no sound comes out.
const AUDIO_STALL = 1;
// Played from the start, the music begins this many seconds before the song's second 0, as the game leaves a lead-in.
const LEAD_IN = 2;
// Latest a message leaves with the simulated jitter, in seconds.
const JITTER = 0.04;
const PATH_KEY = "robot_live.simulator.path";

const $ = (id) => document.getElementById(id);
const controls = ["play", "restart", "back", "forward", "stop", "seek"].map($);

let socket = null;
// The simfile loaded (/api/sim/simfile), null before one is.
let song = null;
// Whether the game is "in the song": a chart was sent and no stop since.
let inSong = false;
let player = $("player").value;
let sent = 0;

// Playback. `from`: the music's second it (re)started from, or stands at when paused; `at`: when, by the clock it runs
// on (the audio context's with audio, this page's without).
let context = null;
let buffer = null;
let source = null;
let duration = 0;
const transport = { playing: false, from: -LEAD_IN, at: 0, rate: 1 };
// The audio context's time last seen to move, and when (this page's clock, seconds).
let audioWatch = { time: 0, at: 0 };

/** The music's second and the game's clock (seconds) at that moment: what a clock message says. */
function now() {
  const engine = performance.now() / 1000;
  if (!transport.playing) return { music: transport.from, engine };
  if (!buffer) return { music: transport.from + (engine - transport.at) * transport.rate, engine };
  const stamp = context.getOutputTimestamp ? context.getOutputTimestamp() : null;
  if (stamp && stamp.contextTime > 0 && stamp.performanceTime > 0) {
    return { music: transport.from + (stamp.contextTime - transport.at) * transport.rate, engine: stamp.performanceTime / 1000 };
  }
  return { music: transport.from + (context.currentTime - transport.at) * transport.rate, engine };
}

async function startPlaying() {
  if (buffer) {
    await context.resume();
    const at = context.currentTime + 0.05;
    source = context.createBufferSource();
    source.buffer = buffer;
    source.playbackRate.value = transport.rate;
    source.connect(context.destination);
    // Before the song's second 0, the sound starts later.
    if (transport.from >= 0) source.start(at, transport.from);
    else source.start(at - transport.from / transport.rate, 0);
    transport.at = at;
    audioWatch = { time: context.currentTime, at: performance.now() / 1000 };
  } else {
    transport.at = performance.now() / 1000;
  }
  transport.playing = true;
  $("play").textContent = "⏸ Pause";
}

function stopPlaying() {
  transport.from = now().music;
  transport.playing = false;
  if (source) {
    source.stop();
    source.disconnect();
    source = null;
  }
  $("play").textContent = "▶ Lecture";
}

/** Web Audio's clock standing still while playing: no sound comes out. The music goes on without it, from where it
 *  stands, on this page's clock. */
function checkAudio() {
  if (!transport.playing || !buffer) return;
  const at = performance.now() / 1000;
  if (context.currentTime !== audioWatch.time) {
    audioWatch = { time: context.currentTime, at };
    return;
  }
  if (at - audioWatch.at < AUDIO_STALL) return;
  stopPlaying();
  buffer = null;
  $("song").textContent += " (pas de son en sortie : la position avance seule)";
  startPlaying();
}

/** Changes the playback while keeping it playing if it was: to another second, or at another rate. */
async function change(update) {
  const playing = transport.playing;
  if (playing) stopPlaying();
  update();
  transport.from = Math.max(-LEAD_IN, Math.min(duration, transport.from));
  if (playing) await startPlaying();
}

// ---------- messages to the server, as the game ----------
function send(message) {
  if (!socket || socket.readyState !== WebSocket.OPEN) return;
  const text = JSON.stringify(message);
  const go = () => { if (socket && socket.readyState === WebSocket.OPEN) socket.send(text); };
  if ($("jitter").checked) setTimeout(go, Math.random() * JITTER * 1000);
  else go();
  sent++;
}

function sendChart() {
  if (!song || !song.charts.length) return;
  const chart = song.charts[Number($("chart").value)];
  send({ type: "chart", player, simfile: song.text, kind: song.kind, steps_type: "dance-single",
    difficulty: chart.difficulty, description: chart.description, meter: chart.meter });
  inSong = true;
  $("stop").disabled = false;
}

function sendStop() {
  send({ type: "stop", player });
  inSong = false;
  $("stop").disabled = true;
}

setInterval(() => {
  checkAudio();
  if (!inSong) return;
  const { music, engine } = now();
  send({ type: "clock", music, engine, rate: transport.rate, paused: !transport.playing });
}, 1000 / CLOCK_PER_SECOND);

function connect() {
  socket = new WebSocket(`ws://${location.host}/ws/game`);
  socket.addEventListener("open", () => {
    status("Connecté au serveur du robot.");
    if (inSong) sendChart();
  });
  socket.addEventListener("close", () => {
    status("Serveur du robot injoignable : nouvel essai…", true);
    setTimeout(connect, 1000);
  });
}

function status(text, error = false) {
  $("status").textContent = text;
  $("status").classList.toggle("error", error);
}

setInterval(() => {
  if (socket && socket.readyState === WebSocket.OPEN) {
    status(`Connecté au serveur du robot · ${sent} messages/s${inSong ? ` · ${player} dans la chanson` : ""}`);
  }
  sent = 0;
}, 1000);

// ---------- loading a song ----------
async function load(path) {
  if (transport.playing) stopPlaying();
  if (inSong) sendStop();
  status("Chargement…");
  const response = await fetch(`/api/sim/simfile?path=${encodeURIComponent(path)}`);
  if (!response.ok) {
    status((await response.json().catch(() => ({}))).detail || "Simfile introuvable", true);
    return;
  }
  song = await response.json();
  try { localStorage.setItem(PATH_KEY, song.path); } catch { /* remembered for convenience only */ }
  $("path").value = song.path;
  $("song").textContent = song.charts.length
    ? `${song.title}${song.artist ? ` — ${song.artist}` : ""}${song.has_audio ? "" : " (sans audio : la position avance seule)"}`
    : `${song.title} : aucune chart dance-single.`;
  const select = $("chart");
  select.replaceChildren(...song.charts.map((chart, index) => new Option(
    `${chart.difficulty} ${chart.meter}${chart.description ? ` — ${chart.description}` : ""}`, String(index))));
  select.value = String(Math.max(0, song.charts.length - 1));
  select.disabled = !song.charts.length;
  buffer = null;
  if (song.has_audio) {
    status("Décodage de la musique…");
    context = context || new AudioContext({ latencyHint: "interactive" });
    try {
      const audio = await fetch(`/api/sim/audio?path=${encodeURIComponent(song.path)}`);
      buffer = await context.decodeAudioData(await audio.arrayBuffer());
    } catch (error) {
      console.error(error);
      status("Musique illisible : la position avance sans elle.", true);
    }
  }
  setDuration();
  transport.from = -LEAD_IN;
  for (const control of controls) control.disabled = !song.charts.length;
  if (song.charts.length) sendChart();
}

function setDuration() {
  const chart = song?.charts[Number($("chart").value)];
  duration = buffer ? buffer.duration : (chart ? chart.end + 2 : 0);
  $("seek").max = String(duration);
}

// ---------- controls ----------
fetch("/api/sim/examples").then((response) => response.json()).then((examples) => {
  $("examples").append(...examples.map((example) => new Option(example.name, example.path)));
});
$("examples").addEventListener("change", (event) => { if (event.target.value) load(event.target.value); });
$("path-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if ($("path").value.trim()) load($("path").value.trim());
});
$("chart").addEventListener("change", () => {
  setDuration();
  sendChart();
});
$("player").addEventListener("change", (event) => {
  if (inSong) sendStop();
  player = event.target.value;
  if (song) sendChart();
});
$("play").addEventListener("click", async () => {
  if (!inSong) sendChart();
  if (transport.playing) stopPlaying();
  else await startPlaying();
});
$("restart").addEventListener("click", () => change(() => { transport.from = -LEAD_IN; }));
$("back").addEventListener("click", () => change(() => { transport.from -= 5; }));
$("forward").addEventListener("click", () => change(() => { transport.from += 5; }));
$("rate").addEventListener("change", (event) => change(() => { transport.rate = Number(event.target.value); }));
$("stop").addEventListener("click", () => {
  if (transport.playing) stopPlaying();
  sendStop();
});
let seeking = false;
$("seek").addEventListener("input", () => { seeking = true; });
$("seek").addEventListener("change", (event) => {
  seeking = false;
  change(() => { transport.from = Number(event.target.value); });
});
addEventListener("pagehide", () => { if (inSong) sendStop(); });

function clockText(seconds) {
  const sign = seconds < 0 ? "−" : "";
  const whole = Math.floor(Math.abs(seconds));
  return `${sign}${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

function frame() {
  requestAnimationFrame(frame);
  if (!song) return;
  const { music } = now();
  if (transport.playing && music > duration + 0.5) {
    stopPlaying();
    transport.from = duration;
  }
  if (!seeking) $("seek").value = String(music);
  $("time").textContent = `${clockText(music)} / ${clockText(duration)}`;
}

let stored = null;
try { stored = localStorage.getItem(PATH_KEY); } catch { /* nothing remembered */ }
if (stored) $("path").value = stored;
connect();
requestAnimationFrame(frame);
