// Scrolling chart: live preview with audio, and editor when paused.
//
// Notes scroll upward onto the receptors, as in the game. All arrows are drawn
// from vector shapes here and cached as sprites.

import { ANTICIPATION, isDown, padMotion } from "./pad.js";
import { TECH_COLORS } from "./techniques.js";

export const ROWS_PER_BEAT = 48;
export const ROWS_PER_MEASURE = 192;

/** Beat <-> second conversion, mirrors autostepper/simfile.py. */
export class Timing {
  constructor({ offset = 0, bpms = [[0, 120]], stops = [], delays = [], warps = [], fakes = [] } = {}) {
    this.offset = offset;
    this.bpms = bpms.map((p) => [...p]).sort((a, b) => a[0] - b[0]);
    this.stops = stops.map((p) => [...p]).sort((a, b) => a[0] - b[0]);
    this.warps = warps.map((p) => [...p]);
    this.fakes = fakes.map((p) => [...p]);
    // Beats with a stop or a delay of their own: inside a warp, their notes are judged all the same.
    this.pausedBeats = new Set([...stops, ...delays].filter(([, seconds]) => seconds).map(([beat]) => beat));
    const pauseAt = (pauses) => {
      const at = new Map();
      for (const [beat, seconds] of pauses) at.set(beat, (at.get(beat) || 0) + seconds);
      return at;
    };
    const stopAt = pauseAt(this.stops);
    const delayAt = pauseAt(delays);
    const knots = [...new Set([
      0, ...this.bpms.map((p) => p[0]), ...stopAt.keys(), ...delayAt.keys(),
      ...warps.flatMap(([beat, length]) => [beat, beat + length]),
    ])].sort((a, b) => a - b);
    const first = this.bpms[0][1];
    this.leadSpb = first > 0 ? 60 / first : 0;
    this.beats = [];
    this.noteTime = [];
    this.postTime = [];
    this.spb = [];
    let now = -offset;
    let previous = 0;
    for (const beat of knots) {
      if (beat < 0) continue;
      if (this.spb.length) now += (beat - previous) * this.spb[this.spb.length - 1];
      const noteTime = now + (delayAt.get(beat) || 0);
      now = noteTime + (stopAt.get(beat) || 0);
      let bpm = first;
      for (const [b, value] of this.bpms) { if (b <= beat) bpm = value; else break; }
      const warped = warps.some(([start, length]) => start <= beat && beat < start + length);
      this.beats.push(beat);
      this.noteTime.push(noteTime);
      this.postTime.push(now);
      this.spb.push(bpm > 0 && !warped ? 60 / bpm : 0);
      previous = beat;
    }
  }

  beatToSec(beat) {
    let i = upperBound(this.beats, beat) - 1;
    if (i < 0) return -this.offset + beat * this.leadSpb;
    if (beat === this.beats[i]) return this.noteTime[i];
    return this.postTime[i] + (beat - this.beats[i]) * this.spb[i];
  }

  /** Whether the game leaves the notes of this row unjudged: in a #FAKES segment, or warped over (simfile.py's
   * Timing.is_fake_row). No foot plays them: they are drawn dashed, with no foot or technique, and light no key. */
  isFakeRow(row) {
    const beat = row / ROWS_PER_BEAT;
    const within = ([start, length]) => start <= beat && beat < start + length;
    return this.fakes.some(within) || (this.warps.some(within) && !this.pausedBeats.has(beat));
  }

  secToBeat(seconds) {
    if (seconds < this.noteTime[0]) return this.leadSpb ? (seconds + this.offset) / this.leadSpb : 0;
    let i = upperBound(this.noteTime, seconds) - 1;
    if (seconds <= this.postTime[i]) return this.beats[i];
    const spb = this.spb[i];
    return spb > 0 ? this.beats[i] + (seconds - this.postTime[i]) / spb : this.beats[i];
  }
}

/**
 * The holds and rolls of a chart, in the order they end: `{ col, head, tail, roll, fake }`, rows for head and tail.
 * `rows` maps a row to its line, `sortedRows` lists them in order, and `timing` says which rows are fakes.
 */
export function holdsOf(sortedRows, rows, timing) {
  const holds = [];
  const open = [null, null, null, null];
  for (const row of sortedRows) {
    const line = rows.get(row);
    for (let c = 0; c < 4; c++) {
      const ch = line[c];
      if (ch === "2" || ch === "4") {
        open[c] = { col: c, head: row, tail: null, roll: ch === "4", fake: timing.isFakeRow(row) };
      } else if (ch === "3" && open[c]) {
        open[c].tail = row;
        holds.push(open[c]);
        open[c] = null;
      }
    }
  }
  return holds;
}

function upperBound(list, value) {
  let low = 0;
  let high = list.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (list[middle] <= value) low = middle + 1; else high = middle;
  }
  return low;
}

function lowerBound(list, value) {
  let low = 0;
  let high = list.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (list[middle] < value) low = middle + 1; else high = middle;
  }
  return low;
}

// Note colours by quantization (rows per note value).
const QUANT_COLORS = [
  [48, "#ff2d55"], [24, "#2f8dff"], [16, "#b24dff"], [12, "#ffd60a"],
  [8, "#ff5fd2"], [6, "#ff8c1a"], [4, "#25e0e0"], [3, "#3ddc5a"],
];
function quantColor(row) {
  for (const [rows, color] of QUANT_COLORS) if (row % rows === 0) return color;
  return "#9aa7b8";
}
// Grid values (rows per step) in the order Left/Right cycles through them.
export const SNAPS = [48, 24, 16, 12, 8, 6, 4, 3, 1];
export const SNAP_LABELS = { 48: "4th", 24: "8th", 16: "12th", 12: "16th", 8: "24th", 6: "32nd", 4: "48th", 3: "64th", 1: "192nd" };
export const snapColor = (snap) => quantColor(snap);
const withAlpha = (hex, alpha) => `${hex}${Math.round(alpha * 255).toString(16).padStart(2, "0")}`;
const DIGIT_CODES = ["Digit1", "Digit2", "Digit3", "Digit4"];
const ARROW_ROTATION = [-Math.PI / 2, Math.PI, 0, Math.PI / 2]; // left, down, up, right
const FOOT_COLORS = { l: "#5ec8ff", r: "#ffa35e" };

function arrowPath(ctx, size) {
  // Up-pointing chevron arrow in a box of side `size`, centered on the origin.
  const s = size / 2;
  ctx.beginPath();
  ctx.moveTo(0, -s);
  ctx.lineTo(s, 0);
  ctx.lineTo(s * 0.62, s * 0.34);
  ctx.lineTo(s * 0.26, -0.02 * s);
  ctx.lineTo(s * 0.26, s);
  ctx.lineTo(-s * 0.26, s);
  ctx.lineTo(-s * 0.26, -0.02 * s);
  ctx.lineTo(-s * 0.62, s * 0.34);
  ctx.lineTo(-s, 0);
  ctx.closePath();
}

const VOICE_ORDER = [["melody", "#62ecff"], ["bass", "#58e08f"], ["snare", "#ffb65c"], ["kick", "#ff6b81"], ["hat", "#9d8cff"]];
// Left of the lanes, from the inside out: measure numbers, voices, grid badge.
const NUMBERS_WIDTH = 34;
const VOICE_BAR = 7;
const VOICE_STEP = VOICE_BAR + 2;
const VOICES_WIDTH = VOICE_ORDER.length * VOICE_STEP;
// What must fit beside the lanes: the position readout and the measure numbers on the left,
// the technique tags on the right. Short of room, the lanes keep the tags and come closer to the left edge:
// down to 168 px, for the grid badge, the voices and the measure numbers, the readout on two lines. The robot
// beside them leaves that much (the last term of .pip's width in style.css).
const READOUT_WIDTH = 228;
const TAGS_WIDTH = 90;
// How fast a key of the pad goes off when the foot leaves it: gone by the time a mine arrives.
export const PAD_HALF_LIFE_MS = 40;
// In play, the pad and its robot are shown this many seconds ahead of the music: a foot is seen pressing
// its key on the note, not just after it. Stopped, they show the marker's moment exactly.
export const PAD_LEAD = 0.02;
// Step by step, the marker is this close to a step's moment to be on it: the next step is the one after.
const ON_STEP = 1e-4;

// The clap on the notes: noise around 2.2 kHz, in three quick bursts and a tail, like hands. The former
// 10 ms beep lay 6 dB under a mastered song in its own band (SPIDER, ITL Online 2026 Unlocks); this one
// comes out about 8 dB above it, over its first 40 ms.
const CLAP_SECONDS = 0.12;
const CLAP_BURSTS = [0, 0.006, 0.012];  // seconds
const CLAP_BURST_DECAY = 0.0025;        // seconds for a burst to fall by e
const CLAP_TAIL_DECAY = 0.035;
const CLAP_CENTER = 2200;               // Hz
const CLAP_Q = 1;
const CLAP_LEVEL = 1;                   // its peak, before the volume

function clapBuffer(context) {
  const rate = context.sampleRate;
  const buffer = context.createBuffer(1, Math.round(rate * CLAP_SECONDS), rate);
  const data = buffer.getChannelData(0);
  // Band-pass biquad, constant peak gain (RBJ cookbook).
  const w0 = (2 * Math.PI * CLAP_CENTER) / rate;
  const alpha = Math.sin(w0) / (2 * CLAP_Q);
  const [b0, b2, a0, a1, a2] = [alpha, -alpha, 1 + alpha, -2 * Math.cos(w0), 1 - alpha];
  let x1 = 0, x2 = 0, y1 = 0, y2 = 0, peak = 0;
  const last = CLAP_BURSTS[CLAP_BURSTS.length - 1];
  const fadeOut = Math.round(rate * 0.01);
  for (let i = 0; i < data.length; i++) {
    const t = i / rate;
    const x = Math.random() * 2 - 1;
    const y = (b0 * x + b2 * x2 - a1 * y1 - a2 * y2) / a0;
    [x2, x1, y2, y1] = [x1, x, y1, y];
    let envelope = t >= last ? 0.8 * Math.exp(-(t - last) / CLAP_TAIL_DECAY) : 0;
    for (const start of CLAP_BURSTS) if (t >= start) envelope = Math.max(envelope, Math.exp(-(t - start) / CLAP_BURST_DECAY));
    data[i] = y * envelope * Math.min(1, (data.length - i) / fadeOut);
    peak = Math.max(peak, Math.abs(data[i]));
  }
  for (let i = 0; i < data.length; i++) data[i] /= peak;
  return buffer;
}

export class Playfield {
  constructor(canvas, callbacks = {}) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.callbacks = callbacks;
    this.rows = new Map();
    this.sortedRows = [];
    this.realRows = []; // read by _placeFeet, which a saved dance style calls before any chart is loaded
    this.clapRows = [];
    this.holds = [];
    this.timing = new Timing();
    this.report = null;
    this.color = "#00c8de";
    this.duration = 0;
    this.xmod = 3;
    this.snap = 12;
    this.held = new Map();
    this.shiftDown = false;
    this.tool = "tap";
    this.showFeet = true;
    this.showTech = true;
    this.showVoices = true;
    this.voices = null;
    this.claps = true;
    this.volume = 0.8;
    this.rate = 1;
    this.cursorBeat = 0;
    this.hover = null;
    this.selection = null;
    this.clipboard = null;
    this.undoStack = [];
    this.redoStack = [];
    this.playing = false;
    this.sprites = new Map();
    this.flashes = [0, 0, 0, 0];
    this.padSpans = [[], [], [], []];
    // Where each foot stands, for the 3D robot: see padMotion. How early a foot sets off for its next keys, in seconds.
    this.padSteps = { l: [], r: [] };
    this.anticipation = ANTICIPATION;
    // Step by step (playStep): the way from one step to another the marker is on, null otherwise.
    this.stepping = null;
    this.padLights = [0, 0, 0, 0];
    this.padSecond = 0;
    this.padTime = performance.now();
    this.pressed = [0, 0, 0, 0];
    this.audioCtx = null;
    this.buffer = null;
    this.source = null;
    this.gain = null;
    this.drag = null;
    this.dirty = true;
    this.clapIndex = 0;
    this._bindEvents();
    this._resize();
    new ResizeObserver(() => this._resize()).observe(canvas);
    requestAnimationFrame((t) => this._frame(t));
  }

  // ---------- data ----------
  load({ rows, timing, report, color, duration, voices }) {
    // Playing: the audio source is left alone, so changing chart doesn't cut the music.
    // The playback clock is audio-driven, so only the notes and timing are swapped under it.
    const second = this.playing ? this.currentSecond() : null;
    this.stepping = null;
    this.rows = new Map(rows.map(([row, line]) => [row, line]));
    this.voices = voices || null;
    this.timing = timing;
    this.report = report || null;
    this.color = color || this.color;
    this.duration = duration || 0;
    this.undoStack = [];
    this.redoStack = [];
    this.selection = null;
    this._reindex();
    if (second !== null) this._resyncPlayback(second);
    this.dirty = true;
  }

  /** After the notes changed under a running playback: reschedule claps and flashes from `second`. */
  _resyncPlayback(second) {
    this.clapIndex = lowerBound(this.clapSeconds, second);
    this._flashIndex = this.clapIndex;
    this._lastFlashSecond = second;
  }

  setReport(report) {
    this.report = report;
    this._placeFeet();
    this.dirty = true;
  }

  setVoices(voices) {
    this.voices = voices || null;
    this.dirty = true;
  }

  /** Tell which technique label is under the pointer, if any, at rest: its definition is shown beside it. */
  _hoverTag() {
    const at = this.pointer;
    const box = at && !this.playing && (this.tagBoxes || []).find((b) => at.x >= b.x && at.x <= b.x + b.width
      && at.y >= b.y && at.y <= b.y + b.height);
    const key = box ? `${box.tag}:${box.x}:${box.y}` : null;
    if (key === this.hoveredTag) return;
    this.hoveredTag = key;
    if (this.callbacks.onTechHover) this.callbacks.onTechHover(box ? box.tag : null, box);
  }

  _placeFeet() {
    if (this.report?.reading_pending) {
      this.padSpans = [[], [], [], []];
      this.padSteps = { l: [], r: [] };
      return;
    }
    const secondOf = (row) => this.timing.beatToSec(row / ROWS_PER_BEAT);
    // No foot goes onto a fake or warped note, nor lifts for a fake mine: the pad leaves those rows out.
    // Whatever the profile that chose the feet, the pad and the robot play them the same way.
    const motion = padMotion(this.realRows, this.rows,
      this.holds.filter((hold) => !hold.fake), this.report && this.report.feet, secondOf,
      this.report && this.report.hold_switches, this.report && this.report.holds_let_go, this.anticipation);
    this.padSpans = motion.spans;
    this.padSteps = motion.steps;
  }

  /** How early a foot sets off from Left for Down, in seconds (pad.js's padMotion): the pad and the robot follow. */
  setAnticipation(seconds) {
    if (seconds === this.anticipation) return;
    this.anticipation = seconds;
    this._placeFeet();
    this.dirty = true;
  }

  setTiming(timing) {
    const second = this.playing ? this.currentSecond() : null;
    this.timing = timing;
    this._reindex();
    if (second !== null) this._resyncPlayback(second);
    this.dirty = true;
  }

  exportRows() { return [...this.rows.entries()].sort((a, b) => a[0] - b[0]); }

  _reindex() {
    this.sortedRows = [...this.rows.keys()].sort((a, b) => a - b);
    this.holds = holdsOf(this.sortedRows, this.rows, this.timing);
    // Rows the game judges: fakes and warped notes get no clap, no flash and no foot (see Timing.isFakeRow).
    this.realRows = this.sortedRows.filter((row) => !this.timing.isFakeRow(row));
    this.clapRows = this.realRows.filter((row) => /[124]/.test(this.rows.get(row)));
    this.clapSeconds = this.clapRows.map((row) => this.timing.beatToSec(row / ROWS_PER_BEAT));
    this._placeFeet();
  }

  // ---------- editing ----------
  _snapshot() {
    this.undoStack.push(new Map(this.rows));
    if (this.undoStack.length > 300) this.undoStack.shift();
    this.redoStack = [];
  }

  _changed() {
    this._reindex();
    this.dirty = true;
    if (this.callbacks.onEdit) this.callbacks.onEdit();
  }

  undo() {
    if (!this.undoStack.length) return;
    this.redoStack.push(new Map(this.rows));
    this.rows = this.undoStack.pop();
    this._changed();
  }

  redo() {
    if (!this.redoStack.length) return;
    this.undoStack.push(new Map(this.rows));
    this.rows = this.redoStack.pop();
    this._changed();
  }

  _setCell(row, col, ch) {
    const line = (this.rows.get(row) || "0000").split("");
    line[col] = ch;
    const text = line.join("");
    if (text === "0000") this.rows.delete(row); else this.rows.set(row, text);
  }

  _holdAt(row, col) {
    return this.holds.find((h) => h.col === col && row >= h.head && row <= h.tail) || null;
  }

  toggleNote(row, col, kind = "1") {
    const hold = this._holdAt(row, col);
    this._snapshot();
    if (hold) {
      if (row === hold.head || row === hold.tail) {
        this._setCell(hold.head, col, "0");
        this._setCell(hold.tail, col, "0");
      } else {
        this.undoStack.pop();
        this._warn("Une note ne peut pas tomber sur un hold de la même colonne");
        return;
      }
      this._changed();
      return;
    }
    const current = (this.rows.get(row) || "0000")[col];
    this._setCell(row, col, current === kind || (current !== "0" && kind === "1") ? "0" : kind);
    this._changed();
  }

  eraseAt(row, col) {
    const hold = this._holdAt(row, col);
    if (hold) {
      this._snapshot();
      this._setCell(hold.head, col, "0");
      this._setCell(hold.tail, col, "0");
      this._changed();
      return;
    }
    if ((this.rows.get(row) || "0000")[col] === "0") return;
    this._snapshot();
    this._setCell(row, col, "0");
    this._changed();
  }

  addHold(startRow, endRow, col, roll) {
    const head = Math.min(startRow, endRow);
    const tail = Math.max(startRow, endRow);
    if (tail - head < 3) return;
    for (const row of this.sortedRows) {
      if (row < head || row > tail) continue;
      if (this.rows.get(row)[col] !== "0") {
        this._warn("Ce hold chevauche une note existante");
        return;
      }
    }
    if (this._holdAt(head, col) || this._holdAt(tail, col)) {
      this._warn("Ce hold chevauche un autre hold");
      return;
    }
    this._snapshot();
    this._setCell(head, col, roll ? "4" : "2");
    this._setCell(tail, col, "3");
    this._changed();
  }

  _selectedRows() {
    if (!this.selection) return [];
    const low = Math.min(this.selection.start, this.selection.end);
    const high = Math.max(this.selection.start, this.selection.end);
    return this.sortedRows.filter((row) => row >= low && row <= high);
  }

  applyAction(action) {
    if (action === "paste") return this.paste();
    if (!this.selection) { this._warn("Sélectionnez d'abord une zone avec Maj + glisser"); return; }
    if (action === "copy") {
      const low = Math.min(this.selection.start, this.selection.end);
      this.clipboard = this._selectedRows().map((row) => [row - low, this.rows.get(row)]);
      this._warn(`${this.clipboard.length} ligne(s) copiée(s)`);
      return;
    }
    const rows = this._selectedRows();
    if (!rows.length) return;
    this._snapshot();
    const swaps = { mirror: [3, 1, 2, 0], flip: [0, 2, 1, 3] };
    for (const row of rows) {
      const line = this.rows.get(row);
      if (action === "delete") {
        this.rows.delete(row);
      } else {
        const map = swaps[action];
        this.rows.set(row, map.map((source) => line[source]).join(""));
      }
    }
    if (action === "delete") this._sanitizeHolds();
    this._changed();
  }

  paste() {
    if (!this.clipboard || !this.clipboard.length) { this._warn("Rien à coller"); return; }
    this._snapshot();
    const base = this._cursorRow();
    for (const [delta, line] of this.clipboard) this.rows.set(base + delta, line);
    this._sanitizeHolds();
    this._changed();
  }

  /** Removes orphan hold heads and tails left by partial deletions. */
  _sanitizeHolds() {
    const rows = [...this.rows.keys()].sort((a, b) => a - b);
    const open = [null, null, null, null];
    for (const row of rows) {
      const line = this.rows.get(row);
      for (let c = 0; c < 4; c++) {
        const ch = line[c];
        if (ch === "2" || ch === "4") {
          if (open[c] !== null) this._setCell(open[c], c, "1");
          open[c] = row;
        } else if (ch === "3") {
          if (open[c] === null) this._setCell(row, c, "0");
          open[c] = null;
        }
      }
    }
    for (let c = 0; c < 4; c++) if (open[c] !== null) this._setCell(open[c], c, "1");
  }

  _warn(message) { if (this.callbacks.onWarn) this.callbacks.onWarn(message); }

  _cursorRow() {
    return Math.max(0, Math.round((this.cursorBeat * ROWS_PER_BEAT) / this.snap) * this.snap);
  }

  // ---------- geometry ----------
  _resize() {
    const ratio = window.devicePixelRatio || 1;
    const rect = this.canvas.getBoundingClientRect();
    this.width = Math.max(rect.width, 100);
    this.height = Math.max(rect.height, 100);
    this.canvas.width = Math.round(this.width * ratio);
    this.canvas.height = Math.round(this.height * ratio);
    this.ratio = ratio;
    this.lane = Math.min(84, Math.max(46, this.height / 8.5));
    this.fieldWidth = this.lane * 4;
    // Centered, unless that leaves too little for the readout and there is room to shift.
    const free = this.width - this.fieldWidth;
    this.fieldLeft = Math.round(Math.max(free / 2, Math.min(READOUT_WIDTH, free - TAGS_WIDTH)));
    this.receptorY = Math.round(Math.max(this.lane * 1.0, this.height * 0.15));
    this.sprites.clear();
    this.dirty = true;
  }

  _pxPerBeat() { return 48 * this.xmod; }
  _yOfBeat(beat, nowBeat) { return this.receptorY + (beat - nowBeat) * this._pxPerBeat(); }
  _beatOfY(y, nowBeat) { return nowBeat + (y - this.receptorY) / this._pxPerBeat(); }
  _colOfX(x) {
    const col = Math.floor((x - this.fieldLeft) / this.lane);
    return col >= 0 && col < 4 ? col : -1;
  }
  _rowOfY(y) {
    const row = Math.round((this._beatOfY(y, this.cursorBeat) * ROWS_PER_BEAT) / this.snap) * this.snap;
    return Math.max(0, row);
  }

  // ---------- audio ----------
  _ensureAudioContext() {
    if (this.audioCtx) return;
    this.audioCtx = new AudioContext();
    this.gain = this.audioCtx.createGain();
    this.gain.gain.value = this.volume;
    this.gain.connect(this.audioCtx.destination);
    this.clapSound = clapBuffer(this.audioCtx);
    this.clapGain = this.audioCtx.createGain();
    this.clapGain.gain.value = CLAP_LEVEL;
    this.clapGain.connect(this.gain);
  }

  /** No audio file: playback still scrolls and claps, over silence. */
  setSilence(duration) {
    this.audioUrl = null;
    this._ensureAudioContext();
    this.buffer = this.audioCtx.createBuffer(1, Math.max(1, Math.ceil(duration * 8000)), 8000);
  }

  async setAudio(url) {
    this.buffer = null;
    this.audioUrl = url;
    this._ensureAudioContext();
    const response = await fetch(url);
    const data = await response.arrayBuffer();
    if (this.audioUrl !== url) return;
    const buffer = await this.audioCtx.decodeAudioData(data);
    if (this.audioUrl !== url) return; // another song was opened during the decoding
    this.buffer = buffer;
    if (this.callbacks.onAudioReady) this.callbacks.onAudioReady();
  }

  setVolume(value) { this.volume = value; if (this.gain) this.gain.gain.value = value; }

  setRate(value) {
    const wasPlaying = this.playing;
    if (wasPlaying) this.pause();
    this.rate = value;
    if (wasPlaying) this.play();
  }

  currentSecond() {
    if (this.playing && this.audioCtx) {
      return this.startSecond + (this.audioCtx.currentTime - this.startContextTime) * this.rate;
    }
    // Step by step, the second itself: it goes on through a stop, where the beat waits. Unless the marker was moved since.
    if (this.stepping && this.stepping.beat === this.cursorBeat) return this.stepping.second;
    return this.timing.beatToSec(this.cursorBeat);
  }

  /** The seconds of the chart's steps, in order: its rows with arrows the game judges (no fakes), and the steps back
   * of hold switches, which have no note. */
  stepSeconds() {
    const rows = new Set(this.clapRows);
    for (const [row] of this.report?.hold_switches || []) rows.add(row);
    return [...rows].sort((a, b) => a - b).map((row) => this.timing.beatToSec(row / ROWS_PER_BEAT));
  }

  /**
   * Step by step: the dance from the marker to the next step of the chart (`direction` 1), or back to the previous
   * one (-1), as fast as it is played at this rate, the arrows scrolling along, without the music. Asked again on
   * its way, it goes on to the step after the one it was heading for. False if there is no step that way.
   */
  playStep(direction) {
    if (this.playing) this.pause();
    const now = this.currentSecond();
    // Still on its way there, unless the marker was moved since.
    const going = this.stepping?.beat === this.cursorBeat && this.stepping.direction === direction;
    const from = going ? this.stepping.to : now;
    const steps = this.stepSeconds();
    const to = direction > 0 ? steps.find((second) => second > from + ON_STEP) : steps.findLast((second) => second < from - ON_STEP);
    if (to === undefined) {
      this._warn(direction > 0 ? "Plus de pas après le repère" : "Aucun pas avant le repère");
      return false;
    }
    this.stepping = { direction, to, second: now, time: performance.now(), beat: this.cursorBeat };
    this.dirty = true;
    return true;
  }

  // The marker on its way, step by step, at this time of the page: on the step at the end.
  _step(time) {
    const step = this.stepping;
    // Played, scrolled or sought meanwhile: the marker is where that put it.
    if (this.playing || this.cursorBeat !== step.beat) {
      this.stepping = null;
      return;
    }
    // From the last frame on, at the rate of now: a new rate takes over from there.
    const second = step.second + step.direction * ((time - step.time) / 1000) * this.rate;
    step.time = time;
    const done = step.direction > 0 ? second >= step.to : second <= step.to;
    step.second = done ? step.to : second;
    this.cursorBeat = Math.max(0, this.timing.secToBeat(step.second));
    step.beat = this.cursorBeat;
    if (done) this.stepping = null;
    this.dirty = true;
  }

  async play() {
    if (this.playing) return;
    if (!this.buffer) { this._warn("Audio en cours de chargement…"); return; }
    await this.audioCtx.resume();
    // From the marker, or where step by step has got to: it is over.
    const start = this.currentSecond();
    this.stepping = null;
    const leadIn = Math.max(0, -start);
    this.source = this.audioCtx.createBufferSource();
    this.source.buffer = this.buffer;
    this.source.playbackRate.value = this.rate;
    this.source.connect(this.gain);
    const startAt = this.audioCtx.currentTime + 0.06;
    this.source.start(startAt + leadIn / this.rate, Math.max(0, start));
    this.startContextTime = startAt;
    this.startSecond = start;
    this.clapIndex = lowerBound(this.clapSeconds, start);
    this.playing = true;
    this.source.onended = () => {
      if (this.playing && this.currentSecond() >= this.buffer.duration - 0.2) this.pause();
    };
    if (this.callbacks.onPlayState) this.callbacks.onPlayState(true);
  }

  pause() {
    if (!this.playing) return;
    const second = this.currentSecond();
    this.playing = false;
    try { this.source.stop(); } catch { /* already stopped */ }
    this.source = null;
    this.cursorBeat = Math.max(0, this.timing.secToBeat(second));
    this.dirty = true;
    if (this.callbacks.onPlayState) this.callbacks.onPlayState(false);
  }

  toggle() { if (this.playing) this.pause(); else this.play(); }

  seekSecond(second) {
    const wasPlaying = this.playing;
    if (wasPlaying) this.pause();
    this.cursorBeat = Math.max(0, this.timing.secToBeat(second));
    this.dirty = true;
    if (wasPlaying) this.play();
  }

  moveBeats(delta) {
    const wasPlaying = this.playing;
    if (wasPlaying) this.pause();
    this.cursorBeat = Math.max(0, this.cursorBeat + delta);
    this.dirty = true;
    if (wasPlaying) this.play();
  }

  /** Jump to the start of a measure (1-based, as displayed). Returns the measure actually reached. */
  seekMeasure(measure) {
    const lastBeat = Math.max(0, this.timing.secToBeat(this.buffer ? this.buffer.duration : 0));
    const lastMeasure = Math.max(1, Math.floor(lastBeat / 4) + 1);
    const target = Math.min(lastMeasure, Math.max(1, Math.floor(measure)));
    const wasPlaying = this.playing;
    if (wasPlaying) this.pause();
    this.cursorBeat = (target - 1) * 4;
    this._noteCursorMoved();
    this.dirty = true;
    if (wasPlaying) this.play();
    return target;
  }

  moveSnap(direction) {
    const row = this._cursorRow() + direction * this.snap;
    this.cursorBeat = Math.max(0, row) / ROWS_PER_BEAT;
    this._noteCursorMoved();
    this.dirty = true;
  }

  _scheduleClaps(now) {
    if (!this.claps || !this.gain) return;
    const lookahead = now + 0.12 * this.rate;
    while (this.clapIndex < this.clapSeconds.length && this.clapSeconds[this.clapIndex] < lookahead) {
      const when = this.startContextTime + (this.clapSeconds[this.clapIndex] - this.startSecond) / this.rate;
      this.clapIndex++;
      if (when < this.audioCtx.currentTime) continue;
      const clap = this.audioCtx.createBufferSource();
      clap.buffer = this.clapSound;
      clap.connect(this.clapGain);
      clap.start(when);
    }
  }

  // ---------- input ----------
  _bindEvents() {
    const canvas = this.canvas;
    canvas.addEventListener("contextmenu", (e) => e.preventDefault());
    canvas.addEventListener("wheel", (e) => {
      e.preventDefault();
      if (e.ctrlKey) {
        this.xmod = Math.min(8, Math.max(1, this.xmod + (e.deltaY < 0 ? 0.25 : -0.25)));
        if (this.callbacks.onXmod) this.callbacks.onXmod(this.xmod);
        this.dirty = true;
        return;
      }
      if (this.playing) this.pause();
      this.moveSnap(e.deltaY > 0 ? 1 : -1);
    }, { passive: false });

    const position = (e) => {
      const rect = canvas.getBoundingClientRect();
      return { x: e.clientX - rect.left, y: e.clientY - rect.top };
    };

    canvas.addEventListener("pointermove", (e) => {
      this.pointer = position(e);
      if (this.playing) return;
      const { y } = this.pointer;
      if (this.drag && this.drag.kind === "selection") this.selection.end = this._rowOfY(y);
      this.dirty = true;
    });
    canvas.addEventListener("pointerleave", () => {
      this.pointer = null;
      this._hoverTag();
    });

    canvas.addEventListener("pointerdown", (e) => {
      canvas.focus();
      if (this.playing) return;
      const row = this._rowOfY(position(e).y);
      canvas.setPointerCapture(e.pointerId);
      if (e.shiftKey) {
        this.selection = { start: row, end: row };
        this.drag = { kind: "selection" };
      } else {
        // The mouse never edits arrows: notes go in with the number keys.
        this.selection = null;
      }
      this.dirty = true;
    });

    canvas.addEventListener("pointerup", (e) => {
      if (!this.drag) return;
      this.drag = null;
      this.dirty = true;
    });

    window.addEventListener("keydown", (e) => {
      if (e.key === "Shift") { this.shiftDown = true; this._noteCursorMoved(); }
      this._onKey(e);
    });
    window.addEventListener("keyup", (e) => {
      if (e.key === "Shift") this.shiftDown = false;
      this._onKeyUp(e);
    });
    window.addEventListener("blur", () => { this.held.clear(); this.shiftDown = false; this.dirty = true; });
  }

  _onKey(e) {
    if (!this.active) return;
    const target = e.target;
    if (target && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName) && target.type !== "range") return;
    const ctrl = e.ctrlKey || e.metaKey;
    const key = e.key.toLowerCase();
    // Top-row digits only (physical key, so AZERTY works); the numpad is ignored.
    const digitColumn = DIGIT_CODES.indexOf(e.code);
    if (digitColumn >= 0) {
      e.preventDefault();
      if (ctrl || e.repeat || this.playing || this.held.has(digitColumn)) return;
      this.held.set(digitColumn, { col: digitColumn, startRow: this._cursorRow(), moved: false, roll: false, mineKey: e.shiftKey });
      this.dirty = true;
      return;
    }
    if (e.code === "Space") { e.preventDefault(); this.toggle(); }
    else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      this.cycleSnap(e.key === "ArrowRight" ? 1 : -1);
    }
    else if (ctrl && key === "z") { e.preventDefault(); this.undo(); }
    else if (ctrl && key === "y") { e.preventDefault(); this.redo(); }
    else if (ctrl && key === "c") { e.preventDefault(); this.applyAction("copy"); }
    else if (ctrl && key === "v") { e.preventDefault(); this.applyAction("paste"); }
    else if (e.key === "ArrowDown") { e.preventDefault(); if (this.playing) this.pause(); this.moveSnap(1); }
    else if (e.key === "ArrowUp") { e.preventDefault(); if (this.playing) this.pause(); this.moveSnap(-1); }
    else if (e.key === "PageDown") { e.preventDefault(); this.moveBeats(4); }
    else if (e.key === "PageUp") { e.preventDefault(); this.moveBeats(-4); }
    else if (e.key === "Home") { e.preventDefault(); this.seekSecond(0); }
    else if (e.key === "Delete") { e.preventDefault(); this.applyAction("delete"); }
  }

  _onKeyUp(e) {
    const column = DIGIT_CODES.indexOf(e.code);
    if (column < 0) return;
    const held = this.held.get(column);
    if (!held) return;
    this.held.delete(column);
    if (!this.active || this.playing) return;
    const mine = held.mineKey || this.tool === "mine";
    if (held.moved) {
      this.addHold(held.startRow, this._cursorRow(), column, held.roll || e.shiftKey || this.tool === "roll");
    } else {
      this.toggleNote(held.startRow, column, mine ? "M" : "1");
    }
    this.dirty = true;
  }

  /** Called whenever the cursor moves: a held digit key turns into a hold or roll. */
  _noteCursorMoved() {
    for (const held of this.held.values()) {
      if (this._cursorRow() !== held.startRow) held.moved = true;
      if (this.shiftDown) held.roll = true;
    }
  }

  setSnap(value) {
    this.snap = value;
    this.dirty = true;
    if (this.callbacks.onSnap) this.callbacks.onSnap(value);
  }

  cycleSnap(direction) {
    const index = SNAPS.indexOf(this.snap);
    const next = SNAPS[(Math.max(0, index) + direction + SNAPS.length) % SNAPS.length];
    this.setSnap(next);
  }

  // ---------- drawing ----------
  _sprite(col, color, fake = false) {
    const key = `${col}|${color}|${this.lane}|${fake}`;
    let sprite = this.sprites.get(key);
    if (sprite) return sprite;
    const padding = 12;
    const size = Math.ceil(this.lane * 0.82);
    const canvas = document.createElement("canvas");
    const dimension = size + padding * 2;
    canvas.width = dimension * this.ratio;
    canvas.height = dimension * this.ratio;
    const ctx = canvas.getContext("2d");
    ctx.scale(this.ratio, this.ratio);
    ctx.translate(dimension / 2, dimension / 2);
    ctx.rotate(ARROW_ROTATION[col]);
    arrowPath(ctx, size);
    if (fake) {
      // A note the game doesn't judge (a fake, or warped over): only its outline, dashed, over a faint fill.
      ctx.fillStyle = withAlpha(color, 0.14);
      ctx.fill();
      ctx.lineWidth = 2;
      ctx.lineJoin = "round";
      ctx.setLineDash([4, 3]);
      ctx.strokeStyle = color;
      ctx.stroke();
      sprite = { canvas, dimension };
      this.sprites.set(key, sprite);
      return sprite;
    }
    ctx.shadowColor = color;
    ctx.shadowBlur = 9;
    const gradient = ctx.createLinearGradient(0, -size / 2, 0, size / 2);
    gradient.addColorStop(0, "#ffffff");
    gradient.addColorStop(0.2, color);
    gradient.addColorStop(1, color);
    ctx.fillStyle = gradient;
    ctx.fill();
    ctx.shadowBlur = 0;
    ctx.lineWidth = 2;
    ctx.lineJoin = "round";
    ctx.strokeStyle = "rgba(0,0,0,0.75)";
    ctx.stroke();
    sprite = { canvas, dimension };
    this.sprites.set(key, sprite);
    return sprite;
  }

  _drawArrow(col, y, color, fake = false) {
    const sprite = this._sprite(col, color, fake);
    const x = this.fieldLeft + this.lane * (col + 0.5);
    this.ctx.drawImage(sprite.canvas, x - sprite.dimension / 2, y - sprite.dimension / 2, sprite.dimension, sprite.dimension);
  }

  _drawMine(col, y, fake = false) {
    const ctx = this.ctx;
    const x = this.fieldLeft + this.lane * (col + 0.5);
    const radius = this.lane * 0.27;
    ctx.save();
    ctx.translate(x, y);
    // A fake mine (or one warped over) explodes on no one: dashed and faded.
    if (fake) {
      ctx.globalAlpha = 0.55;
      ctx.setLineDash([3, 3]);
    }
    ctx.strokeStyle = "#ff5a6e";
    ctx.lineWidth = 2;
    for (let i = 0; i < 8; i++) {
      const angle = (Math.PI / 4) * i;
      ctx.beginPath();
      ctx.moveTo(Math.cos(angle) * radius, Math.sin(angle) * radius);
      ctx.lineTo(Math.cos(angle) * radius * 1.45, Math.sin(angle) * radius * 1.45);
      ctx.stroke();
    }
    ctx.beginPath();
    ctx.arc(0, 0, radius, 0, Math.PI * 2);
    ctx.fillStyle = "#31121c";
    ctx.fill();
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(0, 0, radius * 0.42, 0, Math.PI * 2);
    ctx.fillStyle = "#ff5a6e";
    ctx.fill();
    ctx.restore();
  }

  _drawHold(hold, nowBeat, active) {
    const ctx = this.ctx;
    const yHead = this._yOfBeat(hold.head / ROWS_PER_BEAT, nowBeat);
    const yTail = this._yOfBeat(hold.tail / ROWS_PER_BEAT, nowBeat);
    const x = this.fieldLeft + this.lane * hold.col + this.lane * 0.2;
    const width = this.lane * 0.6;
    const top = active ? Math.max(yHead, this.receptorY) : yHead;
    if (yTail < top) return;
    // The whole hold takes the colour of its head, which is the colour of its rhythm.
    const color = quantColor(hold.head);
    if (hold.fake) {
      // A hold the game doesn't judge (fake or warped head): its outline only, dashed, like its head.
      ctx.save();
      ctx.fillStyle = withAlpha(color, 0.1);
      ctx.fillRect(x, top, width, yTail - top);
      ctx.strokeStyle = withAlpha(color, 0.8);
      ctx.lineWidth = 1.5;
      ctx.setLineDash([4, 3]);
      ctx.strokeRect(x + 0.75, top, width - 1.5, yTail - top);
      ctx.restore();
      return;
    }
    const alpha = active ? 0.95 : 0.62;
    const gradient = ctx.createLinearGradient(x, 0, x + width, 0);
    gradient.addColorStop(0, withAlpha(color, alpha * 0.55));
    gradient.addColorStop(0.5, withAlpha(color, alpha));
    gradient.addColorStop(1, withAlpha(color, alpha * 0.55));
    ctx.fillStyle = gradient;
    ctx.fillRect(x, top, width, yTail - top);
    if (hold.roll) {
      // Same colours as a hold: its stripes are what tell a roll apart.
      ctx.fillStyle = "rgba(0, 0, 0, 0.35)";
      const step = 14;
      for (let y = top; y < yTail; y += step) ctx.fillRect(x, y, width, Math.min(5, yTail - y));
    }
    ctx.fillStyle = color;
    ctx.fillRect(x, yTail - 3, width, 5);
  }

  // A horizontal line across the lanes, on whole device pixels: a blurred line can't look thin.
  _gridLine(y, thickness) {
    const top = Math.round((y - thickness / 2) * this.ratio) / this.ratio;
    this.ctx.fillRect(this.fieldLeft, top, this.fieldWidth, thickness);
  }

  _frame() {
    requestAnimationFrame(() => this._frame());
    if (!this.active) {
      this.stepping = null;
      return;
    }
    if (this.stepping) this._step(performance.now());
    let nowBeat = this.cursorBeat;
    if (this.playing) {
      const second = this.currentSecond();
      nowBeat = this.timing.secToBeat(second);
      this._scheduleClaps(second);
      this._triggerFlashes(second);
      this.cursorBeat = Math.max(0, nowBeat);
      if (this.buffer && second > this.buffer.duration + 0.3) this.pause();
      this.dirty = true;
    } else if (this.flashes.some((v) => v > 0.01)) {
      this.dirty = true;
    }
    const shownSecond = this.currentSecond();
    this.padSecond = shownSecond + (this.playing ? PAD_LEAD : 0);
    this._updatePad(this.padSecond);
    if (this.callbacks.onTick) this.callbacks.onTick(shownSecond);
    if (!this.dirty) return;
    this.dirty = false;
    this._draw(nowBeat);
  }

  _triggerFlashes(second) {
    while (this._flashIndex < this.clapSeconds.length && this.clapSeconds[this._flashIndex] <= second) {
      const line = this.rows.get(this.clapRows[this._flashIndex]) || "0000";
      for (let c = 0; c < 4; c++) if ("124".includes(line[c])) this.flashes[c] = 1;
      this._flashIndex++;
    }
    if (this._lastFlashSecond === undefined || second < this._lastFlashSecond - 0.2) {
      this._flashIndex = lowerBound(this.clapSeconds, second);
    }
    this._lastFlashSecond = second;
  }

  // The keys of the pad: lit where a foot is down at this moment, in play or stopped alike.
  _updatePad(second) {
    const now = performance.now();
    const fade = 0.5 ** ((now - this.padTime) / PAD_HALF_LIFE_MS);
    this.padTime = now;
    let changed = false;
    for (let c = 0; c < 4; c++) {
      const before = this.padLights[c];
      const faded = before * fade;
      // The small margin: stopped on a row, the marker's second is that of its notes, rounding aside.
      this.padLights[c] = isDown(this.padSpans[c], second + 0.001) ? 1 : faded < 0.01 ? 0 : faded;
      changed = changed || this.padLights[c] !== before;
    }
    if (changed && this.callbacks.onPadLights) this.callbacks.onPadLights(this.padLights);
  }

  _voicesShown() {
    return Boolean(this.showVoices && this.voices) && this.fieldLeft - NUMBERS_WIDTH >= VOICES_WIDTH;
  }

  // What the music plays, voice by voice, beside the arrows.
  _drawVoices(firstBeat, lastBeat, nowBeat) {
    if (!this._voicesShown()) return;
    const ctx = this.ctx;
    const width = VOICE_BAR;
    const right = this.fieldLeft - NUMBERS_WIDTH;
    const firstRow = firstBeat * ROWS_PER_BEAT;
    const lastRow = lastBeat * ROWS_PER_BEAT;
    VOICE_ORDER.forEach(([key, color], lane) => {
      const x = right - (VOICE_ORDER.length - lane) * VOICE_STEP;
      ctx.fillStyle = "rgba(255, 255, 255, 0.025)";
      ctx.fillRect(x, 0, width, this.height);
      const marks = this.voices.marks[key] || [];
      ctx.fillStyle = color;
      let low = 0, high = marks.length;
      while (low < high) {
        const middle = (low + high) >> 1;
        if (marks[middle][0] < firstRow) low = middle + 1; else high = middle;
      }
      for (let i = low; i < marks.length && marks[i][0] <= lastRow; i++) {
        ctx.globalAlpha = 0.25 + 0.75 * marks[i][1];
        ctx.fillRect(x, this._yOfBeat(marks[i][0] / ROWS_PER_BEAT, nowBeat) - 1.5, width, 3);
      }
      ctx.globalAlpha = 1;
    });
    // Melody notes keep their length, next to the attacks.
    const notes = this.voices.notes || [];
    const x = right - VOICES_WIDTH;
    ctx.fillStyle = VOICE_ORDER[0][1];
    ctx.globalAlpha = 0.35;
    for (const [row, beats] of notes) {
      if (row > lastRow || row + beats * ROWS_PER_BEAT < firstRow) continue;
      const y0 = this._yOfBeat(row / ROWS_PER_BEAT, nowBeat);
      const y1 = this._yOfBeat(row / ROWS_PER_BEAT + beats, nowBeat);
      ctx.fillRect(x + 2, Math.min(y0, y1), width - 4, Math.abs(y1 - y0));
    }
    ctx.globalAlpha = 1;
  }

  _draw(nowBeat) {
    const ctx = this.ctx;
    ctx.setTransform(this.ratio, 0, 0, this.ratio, 0, 0);
    ctx.clearRect(0, 0, this.width, this.height);
    const left = this.fieldLeft;
    const lane = this.lane;
    const fieldWidth = this.fieldWidth;
    const pixels = this._pxPerBeat();
    const firstBeat = this._beatOfY(-lane, nowBeat);
    const lastBeat = this._beatOfY(this.height + lane, nowBeat);

    // Lanes: dark enough underneath for the arrows to read over the background image.
    ctx.fillStyle = "rgba(3, 6, 13, 0.85)";
    ctx.fillRect(left, 0, fieldWidth, this.height);
    const laneGradient = ctx.createLinearGradient(left, 0, left + fieldWidth, 0);
    laneGradient.addColorStop(0, "rgba(14, 26, 48, 0.75)");
    laneGradient.addColorStop(0.5, "rgba(18, 32, 58, 0.45)");
    laneGradient.addColorStop(1, "rgba(14, 26, 48, 0.75)");
    ctx.fillStyle = laneGradient;
    ctx.fillRect(left, 0, fieldWidth, this.height);
    ctx.strokeStyle = "rgba(47, 88, 136, 0.5)";
    ctx.lineWidth = 1;
    for (let c = 0; c <= 4; c++) {
      ctx.beginPath();
      ctx.moveTo(left + c * lane + 0.5, 0);
      ctx.lineTo(left + c * lane + 0.5, this.height);
      ctx.stroke();
    }

    // Selection
    if (this.selection) {
      const low = Math.min(this.selection.start, this.selection.end) / ROWS_PER_BEAT;
      const high = Math.max(this.selection.start, this.selection.end) / ROWS_PER_BEAT;
      ctx.fillStyle = "rgba(0, 200, 222, 0.18)";
      ctx.fillRect(left, this._yOfBeat(low, nowBeat), fieldWidth, (high - low) * pixels);
      ctx.strokeStyle = "rgba(0, 200, 222, 0.9)";
      ctx.strokeRect(left + 0.5, this._yOfBeat(low, nowBeat) + 0.5, fieldWidth - 1, (high - low) * pixels);
    }

    // Subdivisions while editing: one device pixel, and discreet. Beats keep their own lines.
    if (!this.playing) {
      const snapBeats = this.snap / ROWS_PER_BEAT;
      if (snapBeats * pixels >= 8 && this.snap < ROWS_PER_BEAT) {
        const first = Math.max(0, Math.floor(firstBeat / snapBeats));
        const last = Math.ceil(lastBeat / snapBeats);
        ctx.fillStyle = withAlpha(snapColor(this.snap), 0.2);
        for (let k = first; k <= last; k++) {
          if ((k * this.snap) % ROWS_PER_BEAT !== 0) this._gridLine(this._yOfBeat(k * snapBeats, nowBeat), 1 / this.ratio);
        }
      }
    }

    // Beat lines and measure numbers
    ctx.font = "12px Bahnschrift, Segoe UI, sans-serif";
    ctx.textBaseline = "middle";
    ctx.textAlign = "right";
    const startBeat = Math.max(0, Math.floor(firstBeat));
    for (let beat = startBeat; beat <= lastBeat; beat++) {
      const y = this._yOfBeat(beat, nowBeat);
      const isMeasure = beat % 4 === 0;
      ctx.fillStyle = isMeasure ? "rgba(98, 236, 255, 0.6)" : "rgba(98, 236, 255, 0.3)";
      this._gridLine(y, isMeasure ? 4 : 2);
      if (isMeasure) {
        ctx.fillStyle = "#8399b4";
        ctx.fillText(String(beat / 4 + 1), left - 10, y);
      }
    }

    this._drawVoices(firstBeat, lastBeat, nowBeat);

    // Holds
    const nowRow = nowBeat * ROWS_PER_BEAT;
    for (const hold of this.holds) {
      if (hold.tail / ROWS_PER_BEAT < firstBeat || hold.head / ROWS_PER_BEAT > lastBeat) continue;
      // Like the arrows, a hold that the playhead has passed stays hidden while playing.
      if (this.playing && nowRow > hold.tail) continue;
      this._drawHold(hold, nowBeat, this.playing && nowRow >= hold.head && nowRow <= hold.tail);
    }

    // Receptors
    const pulse = 1 - ((nowBeat % 1) + 1) % 1;
    for (let c = 0; c < 4; c++) {
      const x = left + lane * (c + 0.5);
      ctx.save();
      ctx.translate(x, this.receptorY);
      ctx.rotate(ARROW_ROTATION[c]);
      arrowPath(ctx, lane * 0.82);
      ctx.strokeStyle = `rgba(190, 225, 255, ${0.45 + 0.4 * pulse * pulse})`;
      ctx.lineWidth = 2.5;
      ctx.lineJoin = "round";
      ctx.stroke();
      const flash = this.flashes[c];
      if (flash > 0.01) {
        ctx.shadowColor = this.color;
        ctx.shadowBlur = 24 * flash;
        ctx.fillStyle = `rgba(255, 255, 255, ${0.8 * flash})`;
        ctx.fill();
        this.flashes[c] = flash * 0.86;
      } else {
        this.flashes[c] = 0;
      }
      ctx.restore();
    }

    // Notes
    const rows = this.sortedRows;
    const firstIndex = lowerBound(rows, firstBeat * ROWS_PER_BEAT);
    const feet = this.report && this.report.feet;
    const techRows = this.report && this.report.tech_rows;
    // Where each technique label is drawn, for the definition shown when hovering it.
    this.tagBoxes = [];
    const drawTags = (tags, y) => {
      ctx.font = "bold 12px Bahnschrift, Segoe UI, sans-serif";
      ctx.textAlign = "left";
      let tagX = left + fieldWidth + 8;
      for (const tag of new Set(tags)) {
        const width = ctx.measureText(tag).width + 8;
        ctx.fillStyle = TECH_COLORS[tag] || "#ffffff";
        ctx.fillRect(tagX, y - 8, width, 16);
        ctx.fillStyle = "#06101c";
        ctx.fillText(tag, tagX + 4, y + 0.5);
        this.tagBoxes.push({ tag, x: tagX, y: y - 8, width, height: 16 });
        tagX += width + 3;
      }
    };
    // A hold switch: the foot that steps back onto the hold, with no note, drawn hollow on the hold, then its labels.
    for (const [row, col, foot, tags] of (this.report && this.report.hold_switches) || []) {
      const beat = row / ROWS_PER_BEAT;
      if (beat < firstBeat || beat > lastBeat || (this.playing && row < nowRow - 2)) continue;
      const y = this._yOfBeat(beat, nowBeat);
      if (this.showFeet) {
        const x = left + lane * (col + 0.5);
        const badge = Math.max(6, lane * 0.13);
        ctx.fillStyle = "rgba(4, 8, 18, 0.85)";
        ctx.beginPath();
        ctx.arc(x, y, badge, 0, Math.PI * 2);
        ctx.fill();
        ctx.strokeStyle = FOOT_COLORS[foot];
        ctx.lineWidth = 1.5;
        ctx.setLineDash([2, 2]);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = FOOT_COLORS[foot];
        ctx.font = `bold ${Math.round(badge * 1.3)}px Bahnschrift, Segoe UI, sans-serif`;
        ctx.textAlign = "center";
        ctx.fillText(foot === "l" ? "G" : "D", x, y + 0.5);
      }
      if (this.showTech) drawTags(tags, y);
    }
    for (let i = firstIndex; i < rows.length; i++) {
      const row = rows[i];
      const beat = row / ROWS_PER_BEAT;
      if (beat > lastBeat) break;
      if (this.playing && row < nowRow - 2) continue;
      const y = this._yOfBeat(beat, nowBeat);
      const line = this.rows.get(row);
      const color = quantColor(row);
      // A row the game doesn't judge (#FAKES, or warped over): its notes are dashed, with no foot and no technique.
      const fakeRow = this.timing.isFakeRow(row);
      const rowFeet = feet && !fakeRow ? feet[row] : null;
      let any = false;
      for (let c = 0; c < 4; c++) {
        const ch = line[c];
        if (ch === "M") { this._drawMine(c, y, fakeRow); continue; }
        if (ch === "F" || (fakeRow && "124L".includes(ch))) { this._drawArrow(c, y, color, true); continue; }
        if (ch === "1" || ch === "2" || ch === "4" || ch === "L") {
          any = true;
          this._drawArrow(c, y, color);
          if (this.showFeet && rowFeet && rowFeet[c] !== "-") {
            const x = left + lane * (c + 0.5);
            const badge = Math.max(6, lane * 0.13);
            ctx.fillStyle = "rgba(4, 8, 18, 0.85)";
            ctx.beginPath();
            ctx.arc(x, y, badge, 0, Math.PI * 2);
            ctx.fill();
            ctx.fillStyle = FOOT_COLORS[rowFeet[c]];
            ctx.font = `bold ${Math.round(badge * 1.3)}px Bahnschrift, Segoe UI, sans-serif`;
            ctx.textAlign = "center";
            ctx.fillText(rowFeet[c] === "l" ? "G" : "D", x, y + 0.5);
          }
        }
      }
      if (any && this.showTech && techRows && techRows[row]) drawTags(techRows[row], y);
    }
    this._hoverTag();

    // Hover ghost and hold being drawn
    if (!this.playing) {
      // Keys currently held: tap/mine preview, or hold/roll being stretched
      const cursorRow = this._cursorRow();
      for (const held of this.held.values()) {
        if (held.moved) {
          const roll = held.roll || this.shiftDown || this.tool === "roll";
          this._drawHold({ col: held.col, head: Math.min(held.startRow, cursorRow), tail: Math.max(held.startRow, cursorRow), roll }, nowBeat, false);
        } else {
          const y = this._yOfBeat(held.startRow / ROWS_PER_BEAT, nowBeat);
          ctx.globalAlpha = 0.6;
          if (held.mineKey || this.tool === "mine") this._drawMine(held.col, y);
          else this._drawArrow(held.col, y, quantColor(held.startRow));
          ctx.globalAlpha = 1;
        }
      }
      // Current position marker
      const snapTint = snapColor(this.snap);
      ctx.fillStyle = snapTint;
      ctx.fillRect(left - 6, this.receptorY - 1, fieldWidth + 12, 2);
      // Grid badge: current rhythm in its note colour, with the Left/Right hint
      const label = `◀ ${SNAP_LABELS[this.snap] || this.snap + "/192"} ▶`;
      ctx.font = "bold 13px Bahnschrift, Segoe UI, sans-serif";
      const badgeWidth = ctx.measureText(label).width + 16;
      const gutter = NUMBERS_WIDTH + (this._voicesShown() ? VOICES_WIDTH : 0);
      const badgeX = Math.max(4, left - gutter - 8 - badgeWidth);
      ctx.fillStyle = "rgba(4, 8, 18, 0.9)";
      ctx.fillRect(badgeX, this.receptorY - 11, badgeWidth, 22);
      ctx.strokeStyle = snapTint;
      ctx.lineWidth = 1.5;
      ctx.strokeRect(badgeX, this.receptorY - 11, badgeWidth, 22);
      ctx.fillStyle = snapTint;
      ctx.textAlign = "center";
      ctx.fillText(label, badgeX + badgeWidth / 2, this.receptorY + 0.5);
    }

    // Position readout
    const second = this.timing.beatToSec(nowBeat);
    ctx.font = "13px Bahnschrift, Segoe UI, sans-serif";
    ctx.textAlign = "left";
    const measure = Math.floor(nowBeat / 4) + 1;
    const where = `Mesure ${measure}  ·  temps ${(nowBeat % 4 + 1).toFixed(2)}`;
    let lines = [`${where}  ·  ${formatTime(second)}`];
    // Too long for the room left of the lanes: the time under the rest.
    if (16 + ctx.measureText(lines[0]).width > this.fieldLeft) lines = [where, formatTime(second)];
    // On its own backing: the voice columns can pass behind it.
    ctx.fillStyle = "rgba(3, 6, 13, 0.85)";
    ctx.fillRect(8, this.height - 10 - 16 * lines.length, Math.max(...lines.map((line) => ctx.measureText(line).width)) + 8, 4 + 16 * lines.length);
    ctx.fillStyle = "#8399b4";
    lines.forEach((line, i) => ctx.fillText(line, 12, this.height - 16 * (lines.length - i)));
    // The hint only appears where it can't overlap the lanes.
    if (!this.playing && this.width - this.fieldLeft - this.fieldWidth > 340) {
      ctx.textAlign = "right";
      ctx.fillStyle = "#51667f";
      ctx.fillText("1-4 : note  ·  maintenir + ↑↓ : hold  ·  Maj : roll / mine  ·  ←→ : rythme", this.width - 12, this.height - 16);
    }
  }
}

export function formatTime(seconds) {
  const sign = seconds < 0 ? "-" : "";
  const value = Math.abs(seconds);
  const minutes = Math.floor(value / 60);
  return `${sign}${minutes}:${String(Math.floor(value % 60)).padStart(2, "0")}`;
}
