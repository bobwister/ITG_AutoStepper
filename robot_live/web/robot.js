// The live robot: the editor's 3D robot dancing the chart the game plays, at the second the game is at.
//
// The server sends what the game plays (robot_live/server.py): a `chart` message with the notes, the timing and
// the feet of the Tech profile, and `clock` messages all along. The dance is worked out here as in the editor
// (pad.js, dancer.js): the pose depends on the song's second alone, so the robot is drawn at every frame from the
// game's clock, however unevenly its messages come.
//
// In the address: ?player=P2 (by default, the first player whose chart comes), ?model=v1 (v3 by default), ?lead=20
// (milliseconds the robot is shown ahead of the music, negative to show it later: to match the game's capture in
// OBS), ?bg=transparent or ?bg=00ff00 (no room behind the pad: for OBS), ?hud=0 (no caption), ?idle=hide (nothing
// outside a song, on a transparent page: the room, the pad and the robot fade in as the song's chart comes, and out
// when the song is left; for OBS).
//
// The robot's style, the sliders of the editor's "Style du robot 3D" panel, is set in robot_live/reglages.py: the
// server sends it on arrival and again each time that file is saved (`settings` messages). Where the robot is seen
// from too: from behind or the front over the painted pad (from the front, the robot faces the camera: a Right arrow
// on the left of the picture, Up nearest). robot3d.js's view from above isn't offered here.
// The game may choose it instead, with its chart (the theme's Tech-Back, Tech-Face): then it wins.

import { autoDanceStyle } from "/static/dance-style.js";
import { STYLE } from "/static/dancer.js";
import { ANTICIPATION, isDown, padMotion } from "/static/pad.js";
import { PAD_HALF_LIFE_MS, PAD_LEAD, ROWS_PER_BEAT, Timing, holdsOf } from "/static/playfield.js";

const params = new URLSearchParams(location.search);
// The player asked for, else null: the robot then dances the first chart that comes, until it stops.
const WANTED = params.get("player");
const MODEL = params.get("model") === "v1" ? "v1" : "v3";
const LEAD = params.has("lead") && Number.isFinite(Number(params.get("lead"))) ? Number(params.get("lead")) / 1000 : PAD_LEAD;
// The chart's title stays this long once it dances, in milliseconds.
const TITLE_SHOWN = 5000;
// Seconds before trying the server again, once it is gone.
const RETRY = 1;

const hud = document.getElementById("hud");
const keys = [...document.querySelectorAll(".pip-key")];

const page = document.documentElement;
const background = params.get("bg");
if (background === "transparent") page.classList.add("transparent");
else if (background) {
  page.classList.add("plain");
  page.style.background = /^[0-9a-f]{3,8}$/i.test(background) ? `#${background}` : background;
}
if (params.get("hud") === "0") page.classList.add("no-hud");
// Its class is set by robot.html, before the page is first drawn.
const IDLE_HIDE = page.classList.contains("idle-hide");

// The game's clock seen from here. Each message gives the music's second at a moment of the game's own clock (its
// time since start). Between that clock and this page's, the gap is the least one seen lately: that of the message
// that came the fastest, the others being late on the way, by a frame or by the network. The music then runs on from
// the last message at its rate, by this page's clock. A seek, a restart or a new rate show from the next message.
const GAP_WINDOW = 4;
// A gap this much larger, message after message, is a game that started over (its clock back to zero), not lateness.
const GAP_RESTART = 1;
const RESTART_MESSAGES = 5;

class GameClock {
  constructor() {
    this.reset();
  }

  reset() {
    this.last = null;
    this.gaps = [];
    this.larger = 0;
  }

  push(message, now) {
    const gap = now - message.engine;
    const least = this.gap();
    this.larger = least !== null && gap > least + GAP_RESTART ? this.larger + 1 : 0;
    if (this.larger >= RESTART_MESSAGES) this.reset();
    this.gaps.push([now, gap]);
    while (this.gaps.length > 1 && this.gaps[0][0] < now - GAP_WINDOW) this.gaps.shift();
    this.last = message;
  }

  gap() {
    return this.gaps.length ? Math.min(...this.gaps.map(([, gap]) => gap)) : null;
  }

  get running() {
    return Boolean(this.last && !this.last.paused);
  }

  /** The second of the music now (`now` in seconds of this page's clock), null before the game said anything. */
  music(now) {
    const last = this.last;
    if (!last) return null;
    if (last.paused) return last.music;
    return last.music + last.rate * (now - this.gap() - last.engine);
  }

  /** The game gone: the music stays where it is. */
  freeze(now) {
    const music = this.music(now);
    if (music !== null) this.last = { ...this.last, music, paused: true };
  }
}

const clock = new GameClock();
// The chart danced, with what the pad and the robot make of it; null when none.
let dance = null;
// With ?idle=hide, the last one danced: once the song is left, the robot holds its pose while the stage fades out.
let held = null;
let robot = null;
let gameHere = false;
let titleTimer = null;
// The player whose chart is danced, or awaited.
let player = WANTED;
// The style set in reglages.py, as the editor keeps it (app.js, danceStyle): the feet's height (`low`) and the
// play on the centre in percent, the anticipation in milliseconds; each null for AUTO (from the chart) or the
// default. And where the robot is seen from (`view`): back or front. `seen`: the settings came once already,
// a change is then said.
let settings = { low: null, centre: null, anticipation: null, view: "back" };
const VIEWS = { back: "de dos", front: "de face" };
let settingsSeen = false;
// Where the game chose the robot to be seen from, with the last chart of the player danced: back or front, ahead
// of reglages.py; null when it chose none (the simulator). Kept once the song is left, until the next chart: the robot
// doesn't turn round between two songs.
let gameView = null;

function mine(message) {
  return message.player === player || (!WANTED && player === null);
}

function say(text, { error = false, fades = false } = {}) {
  clearTimeout(titleTimer);
  hud.textContent = text;
  hud.classList.toggle("error", error);
  hud.classList.remove("gone");
  // Gone after a while, or back to what the robot waits for.
  if (fades) titleTimer = setTimeout(() => (dance ? hud.classList.add("gone") : waiting()), TITLE_SHOWN);
}

function waiting() {
  if (gameHere && dance) return;
  // With ?idle=hide, nothing is said outside a song: the stage fades out.
  if (IDLE_HIDE) say("");
  else say(gameHere ? "En attente d'une chanson…" : "En attente du jeu (ITGmania ou le simulateur)…");
}

/** Where the robot is seen from, as the game chose it, else as set in reglages.py: from behind or from the front,
 *  over the painted pad and its room. Should robot3d.js draw a pad in 3D, the painted one is hidden, and the room
 *  with it (robot.css, html.pad-3d). Before the robot is there, the painted one. */
function showView() {
  if (!robot) return;
  robot.setViewpoint(gameView ?? settings.view);
  page.classList.toggle("pad-3d", !robot.painted);
}

/** The stage shows while a chart is danced, the game there: with ?idle=hide only (robot.css, html.dancing). */
function showStage() {
  page.classList.toggle("dancing", Boolean(dance) && gameHere);
}

/** What the pad and the robot make of a chart message: the keys lit (spans), where each foot stands, the style. */
function danceOf(chart) {
  const timing = new Timing(chart.timing);
  const rows = new Map(chart.rows);
  const sortedRows = chart.rows.map(([row]) => row);
  const holds = holdsOf(sortedRows, rows, timing);
  // No foot goes onto a fake or warped note, nor lifts for a fake mine, as in the editor (playfield.js).
  const realRows = sortedRows.filter((row) => !timing.isFakeRow(row));
  const secondOf = (row) => timing.beatToSec(row / ROWS_PER_BEAT);
  const { reading } = chart;
  const motion = padMotion(realRows, rows, holds.filter((hold) => !hold.fake), reading.feet, secondOf,
    reading.hold_switches, reading.holds_let_go, anticipation());
  return { chart, spans: motion.spans, steps: motion.steps, style: styleOf(chart) };
}

/** How early a foot sets off from Left for Down, in seconds: as set in reglages.py, else by default. */
function anticipation() {
  return settings.anticipation === null ? ANTICIPATION : settings.anticipation / 1000;
}

/** The robot's style, as in the editor: each as set in reglages.py, else AUTO, by the model's rating of the
 *  chart or by its own level, else the robot's own. */
function styleOf(chart) {
  const auto = autoDanceStyle({
    meter: chart.meter, report: { rated: chart.rated, stats: { steps: chart.steps }, tech: chart.reading.tech },
  });
  const low = settings.low ?? auto?.low ?? 100 * (1 - STYLE.lift);
  const centre = settings.centre ?? auto?.centre ?? 100 * STYLE.centre;
  return { lift: 1 - low / 100, centre: centre / 100 };
}

/** "Hauteur des pieds AUTO · Jeu au centre 40 % · Anticipation 191 ms (défaut) · Vue de dos", the view followed by
 *  "(choisie dans le jeu)" when the game chose it: VUE in reglages.py then changes nothing. */
function describeSettings() {
  const { low, centre, anticipation: early, view } = settings;
  return [
    `Hauteur des pieds ${low === null ? "AUTO" : `${low} %`}`,
    `Jeu au centre ${centre === null ? "AUTO" : `${centre} %`}`,
    `Anticipation ${early === null ? `${Math.round(1000 * ANTICIPATION)} ms (défaut)` : `${early} ms`}`,
    gameView ? `Vue ${VIEWS[gameView]} (choisie dans le jeu)` : `Vue ${VIEWS[view]}`,
  ].join(" · ");
}

function receive(message, now) {
  switch (message.type) {
    case "clock":
      clock.push(message, now);
      break;
    case "game":
      gameHere = message.connected;
      if (gameHere) clock.reset();  // its clock may have started over
      else clock.freeze(now);
      waiting();
      break;
    case "settings": {
      const before = settings;
      settings = {
        low: message.low ?? null, centre: message.centre ?? null, anticipation: message.anticipation ?? null,
        view: message.view in VIEWS ? message.view : "back",
      };
      showView();
      // A new anticipation moves the feet's flights: the dance is worked out again. The rest is the style.
      if (dance) {
        dance = settings.anticipation !== before.anticipation ? danceOf(dance.chart)
          : { ...dance, style: styleOf(dance.chart) };
      }
      // An error stays said until the file is right again.
      if (message.error) say(`reglages.py : ${message.error}`, { error: true });
      else if (settingsSeen) say(describeSettings(), { fades: true });
      settingsSeen = true;
      break;
    }
    case "loading":
      if (mine(message)) say("Lecture de la chart…");
      break;
    case "chart":
      if (!mine(message)) break;
      player = message.player;
      gameView = message.view in VIEWS ? message.view : null;
      showView();
      // The same chart again, with the model's rating: only the style changes.
      if (dance && dance.chart.id === message.id) {
        dance = { ...dance, chart: message, style: styleOf(message) };
        break;
      }
      dance = danceOf(message);
      say([message.title, `${message.difficulty} ${message.meter}`].filter(Boolean).join(" · "), { fades: true });
      break;
    case "error":
      if (!mine(message)) break;
      dance = null;
      say(message.message, { error: true });
      break;
    case "stop":
      if (message.player !== player) break;
      dance = null;
      // The song is left: no clock comes for it any more.
      clock.freeze(now);
      if (!WANTED) player = null;
      waiting();
      break;
    default:
      break;
  }
}

function connect() {
  const socket = new WebSocket(`ws://${location.host}/ws/view`);
  socket.addEventListener("message", (event) => {
    const now = performance.now() / 1000;
    let message;
    try { message = JSON.parse(event.data); } catch { return; }
    receive(message, now);
    showStage();
  });
  socket.addEventListener("close", () => {
    gameHere = false;
    showStage();
    clock.freeze(performance.now() / 1000);
    say("Serveur du robot injoignable : nouvel essai…", { error: true });
    setTimeout(connect, RETRY * 1000);
  });
}

// The keys of the chart (left, down, up, right): lit where a foot is down, fading out as in the editor. Each shows on
// the painted key where the robot steps for it: from the front, the other way round (robot3d.js, paintedCols).
const lights = [0, 0, 0, 0];
// How lit each painted key is shown (left, nearest, furthest, right of the picture).
const painted = [0, 0, 0, 0];
const SAME_COLS = [0, 1, 2, 3];
let lightsAt = performance.now();
function light(second, shown) {
  const now = performance.now();
  const fade = 0.5 ** ((now - lightsAt) / PAD_HALF_LIFE_MS);
  lightsAt = now;
  for (let col = 0; col < 4; col++) {
    const faded = lights[col] * fade;
    lights[col] = shown && isDown(shown.spans[col], second + 0.001) ? 1 : faded < 0.01 ? 0 : faded;
  }
  const cols = robot?.paintedCols ?? SAME_COLS;
  for (let key = 0; key < 4; key++) {
    const level = lights[cols[key]];
    if (level !== painted[key]) keys[key].style.setProperty("--lit", level.toFixed(2));
    painted[key] = level;
  }
}

function frame() {
  requestAnimationFrame(frame);
  const music = clock.music(performance.now() / 1000);
  const second = (music ?? 0) + (clock.running ? LEAD : 0);
  if (dance) held = dance;
  // Without a chart, the robot rests; with ?idle=hide, it isn't seen then, and holds its pose as the stage fades out.
  const shown = IDLE_HIDE ? held : dance;
  light(second, shown);
  if (robot) {
    robot.light(lights);
    robot.show(second, shown ? shown.steps : null, shown?.style);
  }
}

// For tools/live_check.py, as window.__autostepper in the editor.
window.__robotLive = {
  clock,
  get dance() { return dance; },
  get robot() { return robot; },
  get settings() { return settings; },
  get gameView() { return gameView; },
  lights,
};

async function start() {
  waiting();
  connect();
  requestAnimationFrame(frame);
  try {
    // three.js and the model weigh 3.5 to 3.8 MB: the page listens to the game meanwhile.
    const { Robot3D } = await import("/static/robot3d.js");
    const loading = new Robot3D(document.querySelector(".pip-stage"), document.querySelector(".pip-pad"));
    if (await loading.use(MODEL)) {
      robot = loading;
      showView();
    }
  } catch (error) {
    console.error(error);
    say(`Le robot 3D n'a pas pu s'afficher : ${error.message}`, { error: true });
  }
}

start();
