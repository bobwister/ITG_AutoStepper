// Interface logic: queue, settings, generation, results and editor panels.
import { autoDanceStyle } from "./dance-style.js";
import { ANTICIPATION } from "./pad.js";
import { Playfield, ROWS_PER_BEAT, Timing, formatTime, snapColor } from "./playfield.js";
import { TECH_COLORS, TECH_LABELS, techTitle } from "./techniques.js";

const SLOTS = [
  { slot: "Beginner", name: "Débutant", color: "var(--d-beginner)", hex: "#a355b8", on: true, level: 2 },
  { slot: "Easy", name: "Facile", color: "var(--d-easy)", hex: "#1ec51d", on: false, level: 4 },
  { slot: "Medium", name: "Medium", color: "var(--d-medium)", hex: "#d6db41", on: true, level: 7 },
  { slot: "Hard", name: "Hard", color: "var(--d-hard)", hex: "#ba3049", on: true, level: 10 },
  { slot: "Challenge", name: "Expert", color: "var(--d-challenge)", hex: "#2691c5", on: true, level: 12 },
  { slot: "Edit", name: "Edit", color: "var(--d-edit)", hex: "#f7f7f7", on: false, level: 14 },
];
const SLOT_BY_ID = Object.fromEntries(SLOTS.map((s) => [s.slot, s]));
// An opened simfile can hold several charts of one difficulty: "Edit-2" is its second Edit.
function slotInfo(key) {
  if (SLOT_BY_ID[key]) return SLOT_BY_ID[key];
  const [base, number] = key.split("-");
  const info = SLOT_BY_ID[base] || SLOT_BY_ID.Edit;
  return { ...info, slot: key, name: `${info.name} ${number}` };
}
const slotRank = (key) => {
  const [base, number = 1] = key.split("-");
  return SLOTS.findIndex((s) => s.slot === base) + Number(number) / 1000;
};
const chartSlots = (charts) => Object.keys(charts).sort((a, b) => slotRank(a) - slotRank(b)).map(slotInfo);
const SECTION_COLORS = { intro: "#3f5f86", calm: "#2d6f8f", verse: "#3a7d6b", build: "#b58a2c", drop: "#ff2fa0", outro: "#3f5f86" };
const SECTION_NAMES = { intro: "Intro", calm: "Calme", verse: "Couplet", build: "Montée", drop: "Drop / refrain", outro: "Fin" };
const SETTINGS_KEY = "autostepper.settings.v1";
const PIP_KEY = "autostepper.pip.v1";
const PIP_3D_KEY = "autostepper.pip3d.v1";
const PROFILE_KEY = "autostepper.profile.v1";
const DANCE_STYLE_KEY = "autostepper.dancestyle.v1";
// The JA BPM Max that the Tech profile uses, fixed (parity.JA_BPM_MAX): also Double step's default.
const TECH_JA_BPM_MAX = 120;
const PROFILE_NAMES = { tech: "Tech", double_step: "Double step", engine: "Engine", physics: "Physics" };

const $ = (id) => document.getElementById(id);
const api = async (path, options = {}) => {
  const response = await fetch(path, options);
  if (!response.ok) {
    let detail = response.statusText;
    try { detail = (await response.json()).detail || detail; } catch { /* keep status text */ }
    throw new Error(detail);
  }
  return response.json();
};
const postJson = (path, body, method = "POST") => api(path, {
  method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});

const state = {
  songs: [],
  selectedId: null,
  detail: null,
  detailKey: "",
  settings: loadSettings(),
  profile: loadProfile(),
  config: {},
  editSlot: null,
  editSongId: null,
  estimates: {},
};

// The picture in picture takes room from the arrows: once hidden, it stays hidden.
function bindPip() {
  const show = (visible) => {
    $("pip").hidden = !visible;
    $("show-pip").checked = visible;
  };
  const choose = (visible) => {
    show(visible);
    try { localStorage.setItem(PIP_KEY, visible ? "shown" : "hidden"); } catch { /* per-viewer convenience only */ }
  };
  try { show(localStorage.getItem(PIP_KEY) !== "hidden"); } catch { /* storage may be unavailable: shown is fine */ }
  $("show-pip").addEventListener("change", (e) => choose(e.target.checked));
  $("pip-close").addEventListener("click", () => choose(false));
}

// The experimental 3D robot, instead of the drawing, in one model or the other (robot3d.js's MODELS). Loaded on
// first use only: three.js and the first model weigh 3.5 MB, the v3 model 3.8 MB. From one model to the other,
// the robot keeps its canvas and its pose: the one shown dances on until the other is ready, kept to come back to.
const ROBOT_STORED = { v1: "3d", v3: "3d-v3" };
const ROBOT_LABELS = { v1: "3D", v3: "3D v3" };
let robot3d = null;
function bindRobot3d() {
  const buttons = { v1: $("pip-3d"), v3: $("pip-3d-v3") };
  // The model asked for, null for the drawing; the robot shown, or loading its first model.
  let wanted = null;
  let robot = null;
  const press = (model) => {
    for (const [name, button] of Object.entries(buttons)) button.setAttribute("aria-pressed", String(name === model));
  };
  const set = async (model, remember) => {
    wanted = model;
    press(model);
    if (remember) {
      try { localStorage.setItem(PIP_3D_KEY, model ? ROBOT_STORED[model] : "2d"); } catch { /* per-viewer convenience only */ }
    }
    if (!model) {
      $("pip").classList.remove("is-3d");
      if (robot) robot.dispose();
      robot = robot3d = null;
      return;
    }
    const button = buttons[model];
    button.classList.add("loading");
    try {
      const { Robot3D } = await import("./robot3d.js");
      if (wanted !== model) return;
      robot = robot || new Robot3D(document.querySelector(".pip-stage"), document.querySelector(".pip-pad"));
      const mine = robot;
      // False when another model, or the drawing, was asked for meanwhile: that choice has its own call.
      if (await mine.use(model) && mine === robot) {
        robot3d = robot;
        $("pip").classList.add("is-3d");
        if (state.profile.name === "physics" && readingPhysicsModel !== model) {
          readingPhysicsModel = model;
          syncProfile();
          showReading();
        }
      }
    } catch (error) {
      if (wanted !== model) return;
      console.error(error);
      toast(`Le robot ${ROBOT_LABELS[model]} n'a pas pu s'afficher : ${error.message}`, "error");
      // Back to what shows: the other model if it dances, the drawing otherwise.
      wanted = robot?.modelName || null;
      press(wanted);
      if (!wanted && robot) {
        robot.dispose();
        robot = robot3d = null;
      }
    } finally {
      button.classList.remove("loading");
    }
  };
  for (const [model, button] of Object.entries(buttons)) {
    button.addEventListener("click", () => set(button.getAttribute("aria-pressed") === "true" ? null : model, true));
  }
  let stored = null;
  try { stored = localStorage.getItem(PIP_3D_KEY); } catch { /* storage may be unavailable: the drawing is fine */ }
  const model = Object.keys(ROBOT_STORED).find((name) => ROBOT_STORED[name] === stored);
  // Physics reads for the robot that will dance, not the one shown while it loads: no second search once it is in.
  if (model) readingPhysicsModel = model;
  if (model) set(model, false);
}

// How the 3D robot plays (dancer.js's style), in percent, the higher the more a seasoned player's way: how low it
// keeps its feet, from knees up to grazing the pad, and how far in it plays the keys, from the middle of the foot on
// the middle of the key to the edge of the foot on it by a centimetre. Each set by hand, or AUTO from the chart in
// the editor (dance-style.js). And its anticipation, in milliseconds: how early a foot sets off from Left for Down
// (pad.js), by hand or the default (null). Kept, per viewer.
const danceStyle = { low: 15, centre: 35, anticipation: null, autoLow: true, autoCentre: true };
const ANTICIPATION_MS = 1000 * ANTICIPATION;

/** The style the robot dances with now: AUTO from the chart in the editor, by hand otherwise. */
function danceStyleNow() {
  const auto = autoDanceStyle(state.detail?.chart_data?.[state.editSlot]);
  return {
    low: danceStyle.autoLow && auto ? auto.low : danceStyle.low,
    centre: danceStyle.autoCentre && auto ? auto.centre : danceStyle.centre,
    anticipation: danceStyle.anticipation ?? ANTICIPATION_MS,
    auto,
  };
}

// Each slider of the style: whether its pill is on (AUTO, or the default), turning it on or off, and how its value
// reads. Out of AUTO or the default, the robot keeps playing as it did: by hand from there.
const autoSlider = (key, flag) => ({
  on: () => danceStyle[flag],
  set: (on) => {
    if (!on && danceStyle[flag]) danceStyle[key] = danceStyleNow()[key];
    danceStyle[flag] = on;
  },
  text: (value, guessed) => `${guessed ? "≈ " : ""}${value} %`,
});
const STYLE_SLIDERS = {
  low: autoSlider("low", "autoLow"),
  centre: autoSlider("centre", "autoCentre"),
  anticipation: {
    on: () => danceStyle.anticipation === null,
    set: (on) => { danceStyle.anticipation = on ? null : Math.round(danceStyleNow().anticipation); },
    text: (value) => `${Math.round(value)} ms`,
  },
};

function renderDanceStyle() {
  const now = danceStyleNow();
  for (const box of document.querySelectorAll(".pip-style .slider")) {
    const key = box.dataset.key;
    const slider = STYLE_SLIDERS[key];
    const on = slider.on();
    const range = box.querySelector("input");
    range.value = now[key];
    const [min, max] = [Number(range.min), Number(range.max)];
    range.style.setProperty("--pct", `${(100 * (Math.min(max, Math.max(min, now[key])) - min)) / (max - min)}%`);
    box.classList.toggle("auto", on);
    box.querySelector(".auto").classList.toggle("on", on);
    box.querySelector(".auto").setAttribute("aria-pressed", String(on));
    box.querySelector(".value").textContent = slider.text(now[key], on && !!now.auto);
  }
  const { auto } = now;
  $("pip-style-source").textContent = !danceStyle.autoLow && !danceStyle.autoCentre ? "Réglé à la main."
    : auto ? `AUTO d'après la chart : niveau ${auto.level.toFixed(1)}, ${auto.techPer100} techniques pour 100 pas (XO, FS, SS, BR, BT).`
    : "AUTO d'après la chart ouverte dans l'éditeur.";
  if (field) field.setAnticipation(now.anticipation / 1000);
}

/** The style read back from the viewer's storage, from before the feet's height was turned around too. */
function storedDanceStyle() {
  let stored = null;
  try { stored = JSON.parse(localStorage.getItem(DANCE_STYLE_KEY)); } catch { /* the defaults are fine */ }
  if (!stored || typeof stored !== "object") return {};
  // `lift` was how high the feet rise: `low` is how low they stay.
  if ("lift" in stored && !("low" in stored)) {
    stored.low = 100 - Number(stored.lift);
    if ("autoLift" in stored) stored.autoLow = stored.autoLift;
  }
  delete stored.lift;
  delete stored.autoLift;
  return stored;
}

function bindDanceStyle() {
  Object.assign(danceStyle, storedDanceStyle());
  document.querySelector('.pip-style .slider[data-key="anticipation"] .auto').title =
    `Par défaut : le pied part ${Math.round(ANTICIPATION_MS)} ms avant la note de Gauche vers Bas, plus tôt pour aller plus loin. Ne dépend pas encore de la chart`;
  const changed = () => {
    try { localStorage.setItem(DANCE_STYLE_KEY, JSON.stringify(danceStyle)); } catch { /* per-viewer convenience only */ }
    renderDanceStyle();
  };
  for (const box of document.querySelectorAll(".pip-style .slider")) {
    const key = box.dataset.key;
    const slider = STYLE_SLIDERS[key];
    box.querySelector("input").addEventListener("input", (e) => {
      slider.set(false);
      danceStyle[key] = Number(e.target.value);
      changed();
    });
    box.querySelector(".auto").addEventListener("click", () => {
      slider.set(!slider.on());
      changed();
    });
  }
  const panel = $("pip-style-panel");
  const open = (shown) => {
    panel.hidden = !shown;
    $("pip-style").setAttribute("aria-expanded", String(shown));
    if (shown) renderDanceStyle();
  };
  $("pip-style").addEventListener("click", () => open(panel.hidden));
  panel.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    open(false);
    $("pip-style").focus();
  });
  renderDanceStyle();
}

function loadSettings() {
  const defaults = {};
  for (const s of SLOTS) {
    defaults[s.slot] = { on: s.on, level: s.level, autoLevel: true, stream: 50, speed: 50, tech: 50, focus: 50, autoStream: true, autoSpeed: true, autoTech: true, autoFocus: true };
  }
  try {
    const stored = JSON.parse(localStorage.getItem(SETTINGS_KEY) || "{}");
    for (const key of Object.keys(defaults)) Object.assign(defaults[key], stored[key] || {});
  } catch { /* storage may be unavailable: defaults are fine */ }
  return defaults;
}

function saveSettings() {
  try { localStorage.setItem(SETTINGS_KEY, JSON.stringify(state.settings)); } catch { /* per-viewer convenience only */ }
}

function loadProfile() {
  const profile = { name: "tech", dsBpmMin: 120, jaBpmMax: TECH_JA_BPM_MAX };
  try {
    const saved = JSON.parse(localStorage.getItem(PROFILE_KEY) || "{}");
    // Saved before the two settings: the old minimum meant what DS BPM Min means, the maximum is gone.
    if (!("dsBpmMin" in saved) && "minBpm" in saved) saved.dsBpmMin = saved.minBpm;
    delete saved.minBpm;
    delete saved.maxBpm;
    Object.assign(profile, saved);
    if (!(profile.name in PROFILE_NAMES)) profile.name = "tech";
  } catch { /* storage may be unavailable: defaults are fine */ }
  return profile;
}

function toast(message, kind = "") {
  const element = document.createElement("div");
  element.className = `toast-item ${kind}`;
  element.textContent = message;
  $("toasts").appendChild(element);
  setTimeout(() => element.remove(), kind === "error" ? 7000 : 4000);
}

// ---------------------------------------------------------------- difficulty rows
function buildDifficultyRows() {
  const container = $("diff-rows");
  container.innerHTML = "";
  for (const info of SLOTS) {
    const row = document.createElement("div");
    row.className = "diff-row";
    row.dataset.slot = info.slot;
    row.style.setProperty("--c", info.color);
    row.innerHTML = `
      <label class="diff-toggle">
        <input type="checkbox" class="toggle" aria-label="Activer ${info.name}">
        <span class="diff-box"></span>
        <span class="diff-name">${info.name}</span>
      </label>
      <div class="diff-settings">
        <div class="level">
          <button class="step minus" aria-label="Baisser le niveau">−</button>
          <div class="value"></div>
          <button class="step plus" aria-label="Monter le niveau">+</button>
          <button class="pill auto-level" title="Le niveau est déduit de la densité de la musique">AUTO</button>
        </div>
        <div class="diff-taken"></div>
        ${["stream", "speed", "tech", "focus"].map((key) => `
          <div class="slider" data-key="${key}">
            <div class="slider-top"><span class="value"></span><button class="pill auto">AUTO</button></div>
            <input type="range" min="0" max="100" step="5" aria-label="${key} ${info.name}">
            <div class="slider-hint"></div>
          </div>`).join("")}
      </div>`;
    container.appendChild(row);

    const settings = state.settings[info.slot];
    row.querySelector(".toggle").addEventListener("change", (e) => { settings.on = e.target.checked; settingsChanged(); });
    row.querySelector(".minus").addEventListener("click", () => { settings.autoLevel = false; settings.level = Math.max(1, levelShown(info.slot) - 1); settingsChanged(); });
    row.querySelector(".plus").addEventListener("click", () => { settings.autoLevel = false; settings.level = Math.min(30, levelShown(info.slot) + 1); settingsChanged(); });
    row.querySelector(".auto-level").addEventListener("click", () => { settings.autoLevel = !settings.autoLevel; settingsChanged(); });
    for (const box of row.querySelectorAll(".slider")) {
      const key = box.dataset.key;
      const flag = `auto${key[0].toUpperCase()}${key.slice(1)}`;
      const range = box.querySelector("input");
      range.addEventListener("input", () => {
        settings[key] = Number(range.value);
        settings[flag] = false;
        settingsChanged();
      });
      box.querySelector(".auto").addEventListener("click", () => { settings[flag] = !settings[flag]; settingsChanged(); });
    }
  }
}

function levelShown(slot) {
  const settings = state.settings[slot];
  if (!settings.autoLevel) return settings.level;
  const estimate = state.estimates[slot];
  return estimate ? estimate.meter : settings.level;
}

function renderDifficultyRows() {
  for (const row of document.querySelectorAll(".diff-row")) {
    const slot = row.dataset.slot;
    const settings = state.settings[slot];
    const estimate = state.estimates[slot];
    // A difficulty the opened file already has is never generated over.
    const taken = takenSlots().has(slot);
    row.classList.toggle("on", settings.on && !taken);
    row.classList.toggle("taken", taken);
    row.querySelector(".toggle").checked = settings.on && !taken;
    row.querySelector(".toggle").disabled = taken;
    if (taken) {
      const chart = selectedSong().charts.find((c) => c.slot === slot);
      row.querySelector(".diff-taken").textContent = `Déjà dans le fichier, niveau ${chart ? chart.meter : "?"} : conservée telle quelle`;
    }
    row.querySelector(".level").classList.toggle("auto", settings.autoLevel);
    row.querySelector(".level .value").textContent = settings.autoLevel ? `≈${levelShown(slot)}` : settings.level;
    row.querySelector(".auto-level").classList.toggle("on", settings.autoLevel);
    for (const box of row.querySelectorAll(".slider")) {
      const key = box.dataset.key;
      const flag = `auto${key[0].toUpperCase()}${key.slice(1)}`;
      const isAuto = settings[flag];
      const range = box.querySelector("input");
      range.value = isAuto ? 50 : settings[key];
      range.style.setProperty("--pct", `${isAuto ? 50 : settings[key]}%`);
      box.classList.toggle("auto", isAuto);
      box.querySelector(".auto").classList.toggle("on", isAuto);
      box.querySelector(".value").textContent = isAuto ? "Auto" : `${settings[key]} %`;
      box.querySelector(".slider-hint").textContent = estimate ? sliderHint(key, estimate) : "";
      box.querySelector(".slider-hint").title = box.querySelector(".slider-hint").textContent;
    }
  }
}

function sliderHint(key, estimate) {
  if (key === "stream") {
    const calm = estimate.calm_percent ? `, ${estimate.calm_percent} % de creux` : "";
    return estimate.stream_percent > 0 ? `≈ ${estimate.stream_percent} % en stream${calm}` : `Rythmique, sans stream${calm}`;
  }
  if (key === "speed") return `≈ ${estimate.target_nps} NPS, pic ${estimate.max_nps}${estimate.bursts ? ", 24èmes si jouées" : ""}`;
  if (key === "focus") {
    if (estimate.focus === null || estimate.focus === undefined) return "Selon le passage";
    if (estimate.focus <= 0.3) return "Suit les percussions";
    if (estimate.focus >= 0.7) return "Suit la mélodie";
    return "Percussions et mélodie";
  }
  return estimate.tech_per_100 > 0 ? `≈ ${estimate.tech_per_100} techniques / 100 pas` : "Aucune technique";
}

function requestPayload() {
  const list = [];
  for (const info of SLOTS) {
    const s = state.settings[info.slot];
    if (!s.on || takenSlots().has(info.slot)) continue;
    list.push(difficultyOf(info.slot));
  }
  return list;
}

function difficultyOf(slot) {
  const s = state.settings[slot];
  return {
    slot,
    meter: s.autoLevel ? null : s.level,
    stream: s.autoStream ? null : s.stream / 100,
    speed: s.autoSpeed ? null : s.speed / 100,
    tech: s.autoTech ? null : s.tech / 100,
    focus: s.autoFocus ? null : s.focus / 100,
  };
}

let estimateTimer = null;
function settingsChanged() {
  saveSettings();
  renderDifficultyRows();
  updateGenerateButton();
  clearTimeout(estimateTimer);
  estimateTimer = setTimeout(refreshEstimates, 120);
}

async function refreshEstimates() {
  try {
    const result = await postJson("/api/estimate", {
      song_id: state.selectedId,
      difficulties: SLOTS.map((s) => difficultyOf(s.slot)),
    });
    state.estimates = result.results;
    renderDifficultyRows();
  } catch (error) { console.warn(error); }
}

// ---------------------------------------------------------------- queue
function renderQueue() {
  const list = $("song-list");
  const existing = new Map([...list.children].map((node) => [node.dataset.id, node]));
  for (const song of state.songs) {
    let item = existing.get(song.id);
    if (!item) {
      item = document.createElement("li");
      item.className = "song-item";
      item.dataset.id = song.id;
      item.innerHTML = `<div class="name"></div><div class="state"><span class="label"></span><span class="right"></span></div><div class="chips"></div><div class="bar"></div><button class="remove" title="Retirer" aria-label="Retirer">×</button>`;
      item.addEventListener("click", () => selectSong(song.id));
      item.querySelector(".remove").addEventListener("click", async (e) => {
        e.stopPropagation();
        await api(`/api/songs/${song.id}`, { method: "DELETE" });
        if (state.selectedId === song.id) { state.selectedId = null; state.detail = null; state.detailKey = ""; }
        if (state.editSongId === song.id) leaveEditor();
        await refreshState(true);
      });
      list.appendChild(item);
    }
    existing.delete(song.id);
    item.classList.toggle("selected", song.id === state.selectedId);
    item.classList.toggle("error", song.status === "error");
    item.classList.toggle("opened", song.source === "simfile");
    item.querySelector(".name").textContent = song.title || song.name;
    item.querySelector(".name").title = song.name;
    const modified = song.source === "simfile" && song.edited ? ", modifiée" : "";
    item.querySelector(".label").textContent = song.status === "error" ? song.error || song.label : song.label + modified;
    item.querySelector(".right").textContent = song.bpm ? `${formatNumber(song.bpm)} BPM` : "";
    const busy = ["analyzing", "generating", "pending"].includes(song.status);
    item.querySelector(".bar").style.width = busy ? `${Math.round(song.progress * 100)}%` : "0";
    const signature = song.charts.map((c) => `${c.slot}${c.meter}`).join();
    const chips = item.querySelector(".chips");
    if (chips.dataset.signature !== signature) {
      chips.dataset.signature = signature;
      chips.innerHTML = sortCharts(song.charts).map((c) => `<span class="chip" style="--c:${slotInfo(c.slot).color}">${c.meter}</span>`).join("");
    }
  }
  for (const node of existing.values()) node.remove();
}

function sortCharts(charts) {
  return [...charts].sort((a, b) => slotRank(a.slot) - slotRank(b.slot));
}

const selectedSong = () => state.songs.find((s) => s.id === state.selectedId);
const isOpened = (song) => Boolean(song) && song.source === "simfile";
/** The difficulties the selected song came with, when it is an opened simfile. */
const takenSlots = () => new Set(isOpened(selectedSong()) ? selectedSong().file_slots : []);

// Songs generation runs on: an opened simfile on its own, when selected, since what it lacks depends on the file.
// Otherwise all the audio files at once.
const generableSongs = () => (isOpened(selectedSong()) ? [selectedSong()].filter((s) => s.generable) : state.songs.filter((s) => !isOpened(s)));
const readySongs = () => generableSongs().filter((s) => s.status === "ready" || s.status === "done" || (isOpened(s) && s.status === "error"));

const formatNumber = (value) => (Number.isInteger(value) ? String(value) : value.toFixed(2).replace(/0+$/, "").replace(/\.$/, ""));

async function selectSong(id) {
  state.selectedId = id;
  state.detailKey = "";
  renderQueue();
  updateGenerateButton();
  await refreshDetail();
  refreshEstimates();
}

function updateGenerateButton() {
  const ready = readySongs();
  const busy = state.songs.some((s) => ["analyzing", "generating", "pending"].includes(s.status));
  const count = requestPayload().length;
  const button = $("btn-generate");
  button.disabled = !ready.length || !count || busy;
  let hint;
  if (!generableSongs().length) hint = isOpened(selectedSong()) ? "Pas d'audio lisible pour cette chart" : "Déposez d'abord une chanson";
  else if (!count) hint = "Activez au moins une difficulté";
  else if (busy) hint = "Traitement en cours…";
  else if (!ready.length) hint = "Aucune chanson prête";
  else if (isOpened(ready[0])) hint = `${count} chart${count > 1 ? "s" : ""} à ajouter à ce fichier`;
  else hint = `${count} chart${count > 1 ? "s" : ""} pour ${ready.length} chanson${ready.length > 1 ? "s" : ""}`;
  $("generate-hint").textContent = hint;
  $("btn-export").disabled = !state.songs.some((s) => s.exportable);
}

// ---------------------------------------------------------------- polling
let pollTimer = null;
async function refreshState(force = false) {
  clearTimeout(pollTimer);
  try {
    const result = await api("/api/state");
    state.songs = result.songs;
    state.config = result.config;
    state.itgSongs = result.itgmania_songs;
    if (document.activeElement !== $("output-dir")) $("output-dir").value = result.config.output_dir || "";
    $("btn-itg").hidden = !result.itgmania_songs;
    $("lib-itg").hidden = !result.itgmania_songs;
    syncLibrary(result.library);
    if (!state.selectedId && state.songs.length) { state.selectedId = state.songs[0].id; refreshEstimates(); }
    renderQueue();
    updateGenerateButton();
    const selected = state.songs.find((s) => s.id === state.selectedId);
    const key = selected ? `${selected.id}|${selected.status}|${selected.voices}|${selected.sync_status}|${selected.charts.map((c) => `${c.slot}${c.meter}`).join()}` : "";
    if (force || key !== state.detailKey) {
      state.detailKey = key;
      await refreshDetail();
      // An opened song's AUTO levels follow the charts it has.
      if (isOpened(selected)) refreshEstimates();
    }
  } catch (error) { console.warn(error); }
  const busy = state.songs.some((s) => ["analyzing", "generating", "pending"].includes(s.status)) || lib.info.status === "scanning";
  pollTimer = setTimeout(refreshState, busy ? 350 : 1800);
}

async function refreshDetail() {
  if (!state.selectedId) {
    state.detail = null;
    renderSongCard();
    renderResults();
    return;
  }
  try {
    state.detail = await api(`/api/songs/${state.selectedId}`);
  } catch { state.detail = null; }
  renderSongCard();
  renderResults();
  if (state.editSongId === state.selectedId) syncEditorWithDetail();
}

// ---------------------------------------------------------------- song card
const signed = (value, digits) => `${value < 0 ? "−" : "+"}${Math.abs(value).toFixed(digits)}`;

/** The timing written in an opened file against the one heard in its audio: what to say, and whether it's a warning. */
function syncVerdict(song) {
  if (song.sync_status === "pending") return { pending: true, warn: false, message: "Analyse du spectrogramme en cours…" };
  if (song.sync_status === "failed") return { warn: false, message: "L'analyse du spectrogramme n'a pas abouti : synchro non comparée." };
  const sync = song.sync;
  if (!sync) return null;
  if (sync.tempo === "other") {
    return { warn: true, message: "BPM différents : les offsets ne se comparent pas. À vérifier à l'oreille, avec les claps de l'éditeur." };
  }
  const notes = [];
  if (sync.tempo === "part") notes.push("Le fichier change de BPM : l'analyse n'a retenu qu'un de ses tempos.");
  else if (sync.tempo !== "same") notes.push(`Même tempo, que l'analyse lit ${sync.tempo === "double" ? "au double" : "à la moitié"}.`);
  if (sync.offset_ok === null) notes.push("Offset non comparé : aucun passage assez long à BPM constant.");
  else if (sync.offset_ok) notes.push(sync.tempo === "same" ? "La synchro du fichier concorde avec l'analyse." : "L'offset concorde.");
  else if (sync.offbeat) notes.push("Offset écarté d'une fraction de temps : l'analyse a pu se caler sur un contretemps. À vérifier à l'oreille.");
  else notes.push("Offset différent : à vérifier à l'oreille, avec les claps de l'éditeur.");
  return { warn: sync.offset_ok === false, message: notes.join(" ") };
}

function renderSync(detail) {
  const box = $("song-sync");
  const verdict = isOpened(detail) ? syncVerdict(detail) : null;
  box.hidden = !verdict;
  if (!verdict) return;
  box.classList.toggle("warn", verdict.warn);
  const sync = detail.sync;
  const row = (label, written, heard, gap, off, title) => `
    <span class="sync-name">${label}</span><span>Fichier <b>${written}</b></span>
    <span title="${title}">Analysé <b>${heard}</b></span><span class="sync-gap${off ? " off" : ""}">${gap}</span>`;
  let table = "";
  if (sync) {
    const bpmGap = sync.bpm - sync.file_bpm;
    const gapText = sync.tempo === "double" ? "× 2" : sync.tempo === "half" ? "÷ 2" : sync.tempo === "part" ? "Dans le fichier" : Math.abs(bpmGap) < 0.001 ? "Aucun écart" : `Écart ${signed(bpmGap, 3)}`;
    const main = (value, variable) => `${formatNumber(value)}${variable ? " (variable)" : ""}`;
    table = `<div class="sync-table">
      ${row("BPM", main(sync.file_bpm, sync.file_variable), main(sync.bpm, sync.variable), gapText, sync.tempo === "other", "BPM détecté dans l'audio, sans tenir compte du fichier. Variable : celui qui dure le plus longtemps")}
      ${row("Offset", `${sync.file_offset.toFixed(3)} s`, sync.offset === null ? "—" : `${sync.offset.toFixed(3)} s`,
    sync.offset === null ? "Non comparé" : `Écart ${signed(sync.offset_gap_ms, 0)} ms`, sync.offset_ok === false,
    "Offset qui pose les temps du fichier sur ceux de la musique, au temps près : l'analyse ne peut pas dire lequel est le premier. Jusqu'à 15 ms, l'écart est dans la marge de la détection")}
    </div>`;
  }
  box.innerHTML = `<span class="sync-title">Synchro : fichier et spectrogramme</span>${table}
    <p>${verdict.message}${sync ? " Le fichier n'est pas modifié." : ""}</p>`;
}

function renderSongCard() {
  const card = $("song-card");
  const detail = state.detail;
  const opened = Boolean(detail) && detail.source === "simfile";
  card.hidden = !detail;
  $("diff-panel").hidden = opened && !detail.generable;
  $("diff-title").textContent = opened ? "Ajouter" : "Difficultés";
  $("diff-title").title = opened ? "Difficultés à générer en plus de celles du fichier, sur son BPM et son offset" : "";
  renderDifficultyRows();
  renderSync(detail);
  if (!detail) return;
  if (document.activeElement !== $("song-title")) $("song-title").value = detail.title || detail.name;
  if (document.activeElement !== $("song-artist")) $("song-artist").value = detail.artist || "";
  const analysis = detail.analysis;
  const facts = [];
  if (analysis) {
    // Gimmick charts use negative BPMs to skip beats: not a tempo to show.
    const bpms = analysis.timing.bpms.map((p) => p[1]).filter((bpm) => bpm > 0);
    const low = Math.min(...bpms);
    const high = Math.max(...bpms);
    facts.push(["BPM", low === high ? formatNumber(low) : `${Math.round(low)}–${Math.round(high)}`]);
    facts.push(["Offset", analysis.timing.offset.toFixed(3)]);
    facts.push(["Durée", formatTime(detail.duration)]);
    if (opened) facts.push(["Charts", Object.keys(detail.chart_data || {}).length]);
    else facts.push(["Niveau naturel", analysis.natural_meter]);
    $("song-facts").innerHTML = facts.map(([label, value]) => `<div class="fact"><b>${value}</b><span>${label}</span></div>`).join("");
    drawSongWave(analysis, detail.duration);
    if (opened) {
      const notes = [];
      if (detail.status === "error") notes.push(detail.error);
      if (!detail.has_audio) notes.push(detail.music ? `Audio introuvable (${detail.music}) : lecture sans musique, pas de génération` : "Pas d'audio : lecture sans musique, pas de génération");
      if (detail.skipped_charts) notes.push(`${detail.skipped_charts} chart(s) d'un autre mode de jeu non analysée(s), conservée(s) à l'enregistrement`);
      $("song-legend").textContent = notes.join(" · ");
      return;
    }
    const kinds = [...new Set(analysis.sections.map((s) => s.kind))];
    $("song-legend").innerHTML = kinds.map((k) => `<span><i style="background:${SECTION_COLORS[k]}"></i>${SECTION_NAMES[k] || k}</span>`).join("")
      + (analysis.silences.length ? `<span><i style="background:#000;outline:1px solid #51667f"></i>Silence</span>` : "")
      + (analysis.voices ? VOICE_LANES.map(([, name, color]) => `<span class="voice"><i style="background:${color}"></i>${name}</span>`).join("") : "");
  } else {
    $("song-facts").innerHTML = "";
    $("song-legend").innerHTML = `<span>${detail.label}…</span>`;
    clearCanvas($("song-wave"));
  }
}

function fitCanvas(canvas, cssHeight) {
  const ratio = window.devicePixelRatio || 1;
  const width = canvas.clientWidth || canvas.parentElement.clientWidth;
  const height = cssHeight || canvas.clientHeight;
  if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, width, height);
  return { ctx, width, height };
}

function clearCanvas(canvas) { fitCanvas(canvas); }

function drawWaveform(ctx, waveform, x0, y0, width, height, color) {
  if (!waveform || !waveform.length) return;
  const peak = Math.max(...waveform, 0.001);
  ctx.fillStyle = color;
  const middle = y0 + height / 2;
  for (let px = 0; px < width; px++) {
    const from = Math.floor((px / width) * waveform.length);
    const to = Math.max(from + 1, Math.floor(((px + 1) / width) * waveform.length));
    let value = 0;
    for (let i = from; i < to; i++) value = Math.max(value, waveform[i]);
    const h = (value / peak) * height * 0.48;
    ctx.fillRect(x0 + px, middle - h, 1, h * 2);
  }
}

const VOICE_LANES = [["melody", "Mélodie", "#62ecff"], ["bass", "Basse", "#58e08f"], ["snare", "Caisse claire", "#ffb65c"], ["kick", "Kick", "#ff6b81"], ["hat", "Charley", "#9d8cff"]];
const LANE_HEIGHT = 11;

const MEASURE_LABELS = 12;
const NICE_STEPS = [1, 2, 4, 5, 8, 10, 16, 20, 25, 32, 40, 50, 64, 80, 100, 128, 160, 200, 250, 256, 320, 400, 500];

/** About MEASURE_LABELS measure numbers whatever the length: the step adapts to the song. */
function drawMeasureNumbers(ctx, timing, duration, width, y) {
  const total = Math.ceil(timing.secToBeat(duration) / 4);
  if (!(total > 1)) return;
  const wanted = total / MEASURE_LABELS;
  const step = NICE_STEPS.find((s) => s >= wanted) || Math.ceil(wanted);
  ctx.save();
  ctx.font = "10px system-ui, sans-serif";
  ctx.textBaseline = "top";
  for (let measure = step; measure < total; measure += step) {
    const x = timing.beatToSec(measure * 4) / duration * width;
    if (x < 14 || x > width - 14) continue;
    const label = String(measure + 1);
    ctx.fillStyle = "rgba(255, 255, 255, 0.18)";
    ctx.fillRect(Math.round(x), y, 1, 12);
    ctx.fillStyle = "rgba(220, 232, 245, 0.85)";
    ctx.textAlign = "center";
    ctx.shadowColor = "rgba(3, 7, 16, 0.9)";
    ctx.shadowBlur = 3;
    ctx.fillText(label, x, y + 1);
  }
  ctx.restore();
}

function drawSongWave(analysis, duration) {
  const voices = analysis.voices;
  const laneSpace = voices ? VOICE_LANES.length * LANE_HEIGHT + 2 : 0;
  const canvas = $("song-wave");
  canvas.style.height = `${86 + laneSpace}px`;
  const { ctx, width, height } = fitCanvas(canvas, 86 + laneSpace);
  const waveHeight = height - laneSpace;
  const timing = new Timing(analysis.timing);
  for (const section of analysis.sections) {
    const a = timing.beatToSec(section.start_measure * 4) / duration * width;
    const b = timing.beatToSec(section.end_measure * 4) / duration * width;
    ctx.fillStyle = `${SECTION_COLORS[section.kind] || "#3f5f86"}40`;
    ctx.fillRect(a, 0, b - a, waveHeight);
    ctx.fillStyle = SECTION_COLORS[section.kind] || "#3f5f86";
    ctx.fillRect(a, 0, Math.max(1, b - a - 1), 4);
  }
  drawWaveform(ctx, analysis.waveform, 0, 5, width, waveHeight - 5, "rgba(98, 236, 255, 0.75)");
  if (voices) {
    VOICE_LANES.forEach(([key, , color], lane) => {
      const y = waveHeight + 2 + lane * LANE_HEIGHT;
      ctx.fillStyle = "rgba(255, 255, 255, 0.03)";
      ctx.fillRect(0, y, width, LANE_HEIGHT - 2);
      ctx.fillStyle = color;
      voices.lanes[key].forEach((power, measure) => {
        if (power < 0.05) return;
        const a = timing.beatToSec(measure * 4) / duration * width;
        const b = timing.beatToSec((measure + 1) * 4) / duration * width;
        ctx.globalAlpha = 0.15 + 0.85 * power;
        ctx.fillRect(a, y, Math.max(1, b - a - 0.5), LANE_HEIGHT - 2);
      });
      ctx.globalAlpha = 1;
    });
    // The calm measures, across all voices.
    ctx.fillStyle = "rgba(4, 8, 18, 0.5)";
    voices.calm.forEach((calm, measure) => {
      if (!calm) return;
      const a = timing.beatToSec(measure * 4) / duration * width;
      const b = timing.beatToSec((measure + 1) * 4) / duration * width;
      ctx.fillRect(a, waveHeight + 2, b - a, laneSpace - 2);
    });
  }
  ctx.fillStyle = "rgba(0, 0, 0, 0.7)";
  for (const [start, end] of analysis.silences) ctx.fillRect(start / duration * width, 0, (end - start) / duration * width, height);
  drawMeasureNumbers(ctx, timing, duration, width, 6);
}

/** Note density as a line over the waveform, which stays readable under it. */
function drawDensityCurve(ctx, nps, timing, duration, width, height, color) {
  const peak = Math.max(...nps, 0.1);
  const points = nps.map((value, measure) => [
    timing.beatToSec((measure + 0.5) * 4) / duration * width,
    height - 2 - (value / peak) * (height - 10),
  ]);
  ctx.beginPath();
  ctx.moveTo(...points[0]);
  // Curving towards each point and on to the next midpoint can't overshoot the real values.
  for (let i = 1; i < points.length - 1; i++) {
    const [x, y] = points[i];
    const [nextX, nextY] = points[i + 1];
    ctx.quadraticCurveTo(x, y, (x + nextX) / 2, (y + nextY) / 2);
  }
  ctx.lineTo(...points[points.length - 1]);
  ctx.lineJoin = "round";
  ctx.strokeStyle = "rgba(3, 7, 16, 0.85)";
  ctx.lineWidth = 4;
  ctx.stroke();
  ctx.strokeStyle = color;
  ctx.lineWidth = 2;
  ctx.stroke();
}

function drawDensity(canvas, nps, color, cssHeight, labelPeak = false) {
  const { ctx, width, height } = fitCanvas(canvas, cssHeight);
  if (!nps || !nps.length) return;
  const peak = Math.max(...nps, 0.1);
  const bar = width / nps.length;
  const gradient = ctx.createLinearGradient(0, 0, 0, height);
  gradient.addColorStop(0, `${color}d0`);
  gradient.addColorStop(1, `${color}1c`);
  ctx.fillStyle = gradient;
  ctx.beginPath();
  ctx.moveTo(0, height);
  nps.forEach((value, i) => {
    const y = height - (value / peak) * (height - 3);
    ctx.lineTo(i * bar, y);
    ctx.lineTo((i + 1) * bar, y);
  });
  ctx.lineTo(width, height);
  ctx.closePath();
  ctx.fill();
  ctx.strokeStyle = color;
  ctx.lineWidth = 1.2;
  ctx.beginPath();
  nps.forEach((value, i) => {
    const y = height - (value / peak) * (height - 3);
    if (i === 0) ctx.moveTo(0, y); else ctx.lineTo(i * bar, y);
    ctx.lineTo((i + 1) * bar, y);
  });
  ctx.stroke();
  // Top of the Y axis: the song's peak NPS, i.e. the curve's maximum amplitude.
  if (labelPeak) {
    ctx.save();
    ctx.font = "10px system-ui, sans-serif";
    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    ctx.shadowColor = "rgba(3, 7, 16, 0.95)";
    ctx.shadowBlur = 3;
    ctx.fillStyle = "rgba(220, 232, 245, 0.9)";
    ctx.fillText(`${Number(peak.toFixed(1))} NPS`, 4, 2);
    ctx.restore();
  }
}

// ---------------------------------------------------------------- results
/** A technique's definition, ready for a title attribute. */
const techAttribute = (label) => techTitle(label).replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;");

function renderResults() {
  const panel = $("results");
  const grid = $("result-grid");
  const detail = state.detail;
  const data = detail && detail.chart_data ? detail.chart_data : {};
  const slots = chartSlots(data);
  const opened = Boolean(detail) && detail.source === "simfile";
  $("results-title").textContent = opened ? "Charts du fichier" : "Résultats";
  panel.hidden = !slots.length;
  grid.innerHTML = "";
  const finished = detail && detail.status === "done";
  for (const info of slots) {
    const chart = data[info.slot];
    const report = chart.report;
    const stats = report.stats;
    const gap = Math.abs(report.rated - chart.meter) > 1;
    let ratedTitle = "Niveau estimé par le modèle entraîné sur les charts de référence";
    if (gap) ratedTitle = opened && !chart.generated ? "Écart notable entre le niveau annoncé par le fichier et l'estimation du modèle" : "Écart notable : la musique de ce passage ne porte pas ce niveau. Monter Stream au-dessus de 50 % le force, au prix du relief.";
    const card = document.createElement("div");
    card.className = "result-card";
    card.style.setProperty("--c", info.color);
    card.innerHTML = `
      <div class="result-head">
        <span class="slot">${info.name}</span>${opened && chart.generated ? `<span class="added" title="Générée par AutoStepper, absente du fichier d'origine">ajoutée</span>` : ""}
        <span class="rated${gap ? " off" : ""}" title="${ratedTitle}">noté ${report.rated.toFixed(1)} par le modèle</span>
        <span class="meter">${chart.meter}</span>
      </div>
      <div class="result-description" hidden></div>
      <canvas height="44"></canvas>
      <div class="result-stats">
        <div><b>${stats.steps}</b>pas</div>
        <div><b>${stats.avg_nps}</b>NPS moy.</div>
        <div><b>${stats.peak_nps}</b>NPS pic</div>
        <div><b>${Math.round(stats.stream_measures)}</b>mes. stream</div>
        <div><b>${stats.jumps + stats.hands}</b>sauts</div>
        <div><b>${stats.holds}</b>holds</div>
        <div><b>${stats.rolls}</b>rolls</div>
        <div><b>${stats.mines}</b>mines</div>
      </div>
      <div class="result-tech">${TECH_LABELS.map(([key, label]) => `<div title="${techAttribute(label)}"><b>${report.tech[key] ?? 0}</b>${label}</div>`).join("")}</div>
      <div class="result-breakdown" title="${stats.breakdown}">${stats.breakdown}</div>
      ${report.voice_share ? `<div class="result-voices" title="Part des pas qui tombent sur une attaque de chaque voix. Un pas peut en suivre plusieurs.">
        <span style="--v:#ffb65c"><b>${report.voice_share.drums} %</b>percussions</span>
        <span style="--v:#62ecff"><b>${report.voice_share.melody} %</b>mélodie</span>
        <span style="--v:#58e08f"><b>${report.voice_share.bass} %</b>basse</span>
      </div>` : ""}
      <div class="result-actions">
        <button class="btn accent small wide open">Prévisualiser / éditer</button>
        ${opened && !chart.generated ? "" : `<button class="btn ghost small again" title="Nouvelle version de cette difficulté, avec une autre graine">Autre version</button>`}
      </div>`;
    grid.appendChild(card);
    if (opened && chart.description) {
      // Comes from the file, and tells several Edits apart.
      const description = card.querySelector(".result-description");
      description.textContent = chart.description;
      description.title = chart.description;
      description.hidden = false;
    }
    drawDensity(card.querySelector("canvas"), report.nps, info.hex === "#f7f7f7" ? "#c7d4e4" : info.hex, 44);
    card.querySelector(".open").addEventListener("click", () => openEditor(detail.id, info.slot));
    if (!opened || chart.generated) card.querySelector(".again").addEventListener("click", () => regenerateOne(detail.id, info.slot));
  }
  if (finished && state.scrollToResults && slots.length) {
    state.scrollToResults = false;
    panel.scrollIntoView({ behavior: "smooth", block: "end" });
  }
}

async function regenerateOne(songId, slot) {
  const seed = Math.floor(Math.random() * 100000) + 1;
  try {
    await postJson("/api/generate", { song_ids: [songId], difficulties: [{ ...difficultyOf(slot), seed }], seed });
    await refreshState(true);
  } catch (error) { toast(error.message, "error"); }
}

// ---------------------------------------------------------------- files
const AUDIO_FILE = /\.(ogg|oga|mp3|wav|flac)$/i;
const SIMFILE = /\.(ssc|sm)$/i;
// Names starting with "._" are macOS metadata files, common in downloaded packs.
const usableFile = (file) => (AUDIO_FILE.test(file.name) || SIMFILE.test(file.name)) && !file.name.startsWith("._");

function showOpened(result) {
  for (const name of result.without_audio || []) {
    toast(`${name} : audio introuvable. Les pieds et les techniques restent disponibles. Pour entendre la musique, déposez le dossier de la chanson.`);
  }
  if (!result.created.length) return;
  state.selectedId = result.created[0];
  state.detailKey = "";
  if (field.active) { flushSave(); setView("generate"); }
}

/** Each group goes on its own: a simfile looks for its audio among the files sent with it. */
async function uploadGroups(groups) {
  try {
    let shown = false;
    for (const files of groups) {
      const form = new FormData();
      for (const file of files) form.append("files", file);
      const route = files.some((file) => SIMFILE.test(file.name)) ? "/api/charts" : "/api/songs";
      const result = await api(route, { method: "POST", body: form });
      showOpened(shown ? { ...result, created: [] } : result); // only the first song gets selected
      shown = shown || result.created.length > 0;
      await refreshState(true);
    }
  } catch (error) { toast(`Envoi impossible : ${error.message}`, "error"); }
}

function uploadFiles(files) {
  const accepted = [...files].filter(usableFile);
  if (accepted.length < files.length) toast(`${files.length - accepted.length} fichier(s) ignoré(s) : ni audio, ni .ssc, ni .sm`, "error");
  if (accepted.length) uploadGroups([accepted]);
}

/** The usable files under dropped folders, grouped by folder. */
async function filesByFolder(entries) {
  const groups = new Map();
  const visit = async (entry) => {
    if (entry.isFile) {
      const file = await new Promise((resolve, reject) => entry.file(resolve, reject));
      if (!usableFile(file)) return;
      const folder = entry.fullPath.slice(0, entry.fullPath.lastIndexOf("/"));
      groups.set(folder, [...(groups.get(folder) || []), file]);
    } else if (entry.isDirectory) {
      const reader = entry.createReader();
      // A folder comes in batches, until an empty one.
      for (;;) {
        const batch = await new Promise((resolve, reject) => reader.readEntries(resolve, reject));
        if (!batch.length) break;
        for (const child of batch) await visit(child);
      }
    }
  };
  for (const entry of entries) await visit(entry);
  return [...groups.values()];
}

const LIB_DRAG_TYPE = "application/x-autostepper-song";
const isLibraryDrag = (e) => Boolean(e.dataTransfer) && [...e.dataTransfer.types].includes(LIB_DRAG_TYPE);

/** A song dragged from the library, dropped on the work area: same as the Open button. */
function bindLibraryDrop() {
  const target = document.querySelector(".queue");
  for (const name of ["dragenter", "dragover"]) {
    target.addEventListener(name, (e) => {
      if (!isLibraryDrag(e)) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "copy";
      target.classList.add("drop-target");
    });
  }
  target.addEventListener("dragleave", (e) => {
    if (!target.contains(e.relatedTarget)) target.classList.remove("drop-target");
  });
  target.addEventListener("drop", (e) => {
    if (!isLibraryDrag(e)) return;
    e.preventDefault();
    target.classList.remove("drop-target");
    const id = e.dataTransfer.getData(LIB_DRAG_TYPE);
    const song = lib.songs.find((s) => s.id === id);
    if (song) openFromLibrary(song);
  });
  document.addEventListener("dragend", () => target.classList.remove("drop-target"));
}

function bindDropzone() {
  const zone = $("dropzone");
  for (const name of ["dragenter", "dragover"]) {
    document.addEventListener(name, (e) => {
      if (isLibraryDrag(e)) return;
      e.preventDefault();
      zone.classList.add("over");
    });
  }
  for (const name of ["dragleave", "drop"]) {
    document.addEventListener(name, (e) => {
      if (isLibraryDrag(e)) return;
      e.preventDefault();
      if (name === "drop" || e.relatedTarget === null) zone.classList.remove("over");
    });
  }
  document.addEventListener("drop", async (e) => {
    if (!e.dataTransfer || isLibraryDrag(e)) return;
    // The entries of a drop can only be read during the event itself.
    const entries = [...e.dataTransfer.items].map((item) => item.webkitGetAsEntry()).filter(Boolean);
    if (entries.some((entry) => entry.isDirectory)) {
      const groups = await filesByFolder(entries);
      if (groups.length) uploadGroups(groups);
      else toast("Aucun fichier audio, .ssc ou .sm dans ce dossier", "error");
    } else if (e.dataTransfer.files.length) {
      uploadFiles(e.dataTransfer.files);
    }
  });
  $("file-input").addEventListener("change", (e) => { uploadFiles(e.target.files); e.target.value = ""; });
}

// ---------------------------------------------------------------- editor
let field;
let saveTimer = null;

function setView(name) {
  $("view-generate").classList.toggle("hidden", name !== "generate");
  $("view-edit").classList.toggle("hidden", name !== "edit");
  $("menu-title").textContent = name === "edit" ? "Prévisualisation & édition" : "Sélection des chansons";
  $("btn-return").hidden = name !== "edit";
  $("btn-library").hidden = name === "edit";
  field.active = name === "edit";
  if (name !== "edit" && field.playing) field.pause();
  if (name === "edit") { field._resize(); drawTimeline(); }
  if (name === "generate") setTimeout(() => { renderSongCard(); renderResults(); }, 0);
}

function leaveEditor() {
  state.editSongId = null;
  state.editSlot = null;
  setView("generate");
}

async function openEditor(songId, slot) {
  if (state.editSongId !== songId) {
    flushSave();
    state.selectedId = songId;
    state.detail = await api(`/api/songs/${songId}`);
    state.editSongId = songId;
    if (state.detail.has_audio) field.setAudio(`/api/songs/${songId}/audio`).catch((error) => toast(`Audio illisible : ${error.message}`, "error"));
    else field.setSilence(state.detail.duration);
    field.cursorBeat = 0;
  }
  setView("edit");
  loadChartIntoEditor(slot);
  renderSourceBar();
}

function renderSourceBar() {
  const path = state.detail.source_path;
  const cut = path.lastIndexOf("\\") + 1;
  $("source-folder").textContent = path.slice(0, cut);
  $("source-file").textContent = path ? path.slice(cut) : state.detail.name;
  $("source-path").title = path;
  $("source-note").hidden = Boolean(path);
  $("btn-reveal").hidden = !path;
  $("btn-copy-path").hidden = !path;
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    // Without the clipboard API (or its permission), the old way still works on a click.
    const area = document.createElement("textarea");
    area.value = text;
    area.style.cssText = "position: fixed; opacity: 0;";
    document.body.appendChild(area);
    area.select();
    const copied = document.execCommand("copy");
    area.remove();
    if (!copied) throw new Error("le presse-papier a refusé");
  }
}

// A chart of an opened simfile can have a timing of its own.
const chartTiming = (data) => new Timing(data.timing || state.detail.analysis.timing);

/** The voices under a chart. They follow the song's timing: on a chart with its own, they go where its beats fall. */
function voicesFor(data) {
  const voices = state.detail.analysis?.voices || null;
  if (!voices || !data.timing) return voices;
  const song = new Timing(state.detail.analysis.timing);
  const chart = chartTiming(data);
  const rowOf = (row) => Math.round(chart.secToBeat(song.beatToSec(row / ROWS_PER_BEAT)) * ROWS_PER_BEAT);
  const byRow = (a, b) => a[0] - b[0];
  return {
    ...voices,
    marks: Object.fromEntries(Object.entries(voices.marks).map(([name, marks]) => [name, marks.map(([row, strength]) => [rowOf(row), strength]).sort(byRow)])),
    notes: voices.notes.map(([row, beats, pitch]) => {
      const start = rowOf(row);
      return [start, (rowOf(row + beats * ROWS_PER_BEAT) - start) / ROWS_PER_BEAT, pitch];
    }).sort(byRow),
  };
}

/** The voices box says why it does nothing: still being separated, or nothing to separate. */
function renderVoicesOption() {
  const status = state.songs.find((song) => song.id === state.editSongId)?.voices ?? "";
  $("show-voices").disabled = status !== "ready";
  $("voices-state").textContent = status === "pending" ? "(séparation…)" : status ? "" : "(indisponible)";
  $("show-voices-label").title = status === "ready" ? "Attaques détectées à gauche des flèches : mélodie, basse, caisse claire, kick, charley"
    : status === "pending" ? "Séparation des voix de la musique en cours : elles apparaîtront d'elles-mêmes"
      : "Pas de voix pour cette chanson : pas d'audio lisible, ou une synchro que la grille ne peut pas suivre";
}

function syncEditorWithDetail() {
  const detail = state.detail;
  if (!detail || !detail.chart_data) return;
  renderChartTabs();
  const data = detail.chart_data[state.editSlot];
  if (!data) {
    const first = chartSlots(detail.chart_data)[0];
    if (first) loadChartIntoEditor(first.slot);
    return;
  }
  // A regenerated chart replaces what's on screen, but not while edits are saving.
  const signature = JSON.stringify(data.rows.slice(0, 40)) + data.rows.length;
  if (signature !== state.loadedSignature && !saveTimer) loadChartIntoEditor(state.editSlot);
  else {
    field.setTiming(chartTiming(data));
    // The voices of an opened simfile come after its charts.
    field.setVoices(voicesFor(data));
    renderVoicesOption();
    if (state.profile.name === "tech") renderEditorStats(data.report, data);
    else showReading(data);
  }
  fillTiming();
}

function loadChartIntoEditor(slot) {
  const detail = state.detail;
  if (!detail || !detail.chart_data || !detail.chart_data[slot]) return;
  flushSave();
  state.editSlot = slot;
  const data = detail.chart_data[slot];
  const info = slotInfo(slot);
  state.loadedSignature = JSON.stringify(data.rows.slice(0, 40)) + data.rows.length;
  // Under another profile, no marks at all until they come, rather than those of another player.
  const report = state.profile.name === "tech" ? data.report : { ...data.report, feet: {}, tech_rows: {} };
  field.load({
    rows: data.rows, timing: chartTiming(data), report,
    color: info.hex, duration: detail.duration, voices: detail.analysis ? voicesFor(data) : null,
  });
  renderVoicesOption();
  $("edit-meter").value = data.meter;
  $("edit-title").value = detail.title || "";
  $("edit-subtitle").value = detail.subtitle || "";
  $("edit-artist").value = detail.artist || "";
  $("edit-description").value = data.description || "";
  $("edit-credit").value = data.credit || detail.credit || "";
  fillTiming();
  renderChartTabs();
  renderEditorStats(report, data);
  drawTimeline();
  if (state.profile.name !== "tech") showReading(data);
}

// ---------------------------------------------------------------- player profile
// A chart's report is always the reference reading (TECH): another profile only replaces what depends on the feet.
let readingRequest = 0;
let readingPhysicsModel = "v2";
let physicsStatusTimer = null;
let fieldBusyTimer = null;

/** Over the chart while its feet are computed (null: done). Physics takes up to minutes, its feet cleared meanwhile. */
function setFieldBusy(message) {
  clearTimeout(fieldBusyTimer);
  const busy = $("field-busy");
  if (message === null) { busy.hidden = true; return; }
  $("field-busy-text").textContent = message;
  busy.hidden = false;
}

function setPhysicsStatus(message, state) {
  const status = $("physics-status");
  status.textContent = status.title = message;
  status.dataset.state = state;
  status.setAttribute("role", state === "error" ? "alert" : "status");
  status.setAttribute("aria-live", state === "pending" ? "off" : state === "error" ? "assertive" : "polite");
}

// The reading on screen, and the one asked for, by what they depend on (readingKey). The song's details come again
// with each change of its state (its voices separated, a poll): the same chart, read the same way, isn't asked
// again, nor its feet cleared. Physics takes minutes: starting over at each of these, its feet never came.
let shownReading = null;
let askedReading = null;

const physicsModel = () => robot3d?.modelName || readingPhysicsModel;

function readingKey(data) {
  const { name, dsBpmMin, jaBpmMax } = state.profile;
  return JSON.stringify([state.editSongId, state.editSlot, name, name === "double_step" ? [dsBpmMin, jaBpmMax] : null,
    name === "physics" ? physicsModel() : null, data.rows, data.timing || state.detail?.analysis?.timing]);
}

/** Tells the server the viewer's profile: under Physics, the charts opened next come with their feet. */
function syncProfile() {
  postJson("/api/profile", { profile: state.profile.name, physics_model: physicsModel() })
    .catch((error) => console.warn(error));
}

/** Puts the chart being edited on screen as the chosen profile reads it. */
async function showReading(data = state.detail?.chart_data?.[state.editSlot]) {
  if (!data) return;
  const key = readingKey(data);
  if (state.profile.name !== "tech") {
    // Under way: it shows when it comes, with the chart's report as it is then.
    if (askedReading === key) return;
    if (shownReading?.key === key) {
      const report = { ...data.report, ...shownReading.reading };
      field.setReport(report);
      renderEditorStats(report, data);
      return;
    }
  }
  clearInterval(physicsStatusTimer);
  setFieldBusy(null);
  shownReading = askedReading = null;
  const request = ++readingRequest;
  const reference = data.report;
  let report = reference;
  // Clear the preceding player's feet while the new reading is pending, including on failure.
  const pending = { ...reference, feet: {}, tech_rows: {}, hold_switches: [], holds_let_go: [], physics: null,
    reading_pending: true, tech: Object.fromEntries(Object.keys(reference.tech || {}).map(key => [key, 0])) };
  field.setReport(pending);
  renderEditorStats(pending, data);
  if (state.profile.name !== "tech") {
    const { name, dsBpmMin, jaBpmMax } = state.profile;
    const button = document.querySelector(`.profile-option[data-profile="${name}"]`);
    for (const option of document.querySelectorAll(".profile-option")) option.removeAttribute("aria-busy");
    button?.setAttribute("aria-busy", "true");
    if (name === "physics") $("tech-source").textContent = "Physics : recherche des trajectoires en cours…";
    if (name === "physics") {
      const started = performance.now();
      const tick = () => {
        const elapsed = formatTime((performance.now() - started) / 1000);
        setPhysicsStatus(`Calcul des pieds… ${elapsed}`, "pending");
        $("field-busy-text").textContent = `Calcul des pieds Physics… ${elapsed}`;
      };
      setFieldBusy("");
      tick();
      physicsStatusTimer = setInterval(tick, 1000);
    } else {
      // The other profiles answer at once: only a slow answer is announced, the chart doesn't blink.
      fieldBusyTimer = setTimeout(() => setFieldBusy("Calcul des pieds…"), 400);
    }
    const model = physicsModel();
    if (name === "physics") readingPhysicsModel = model;
    askedReading = key;
    let reading;
    try {
      reading = await postJson(`/api/songs/${state.editSongId}/charts/${state.editSlot}/reading`, { profile: name, ds_bpm_min: dsBpmMin, ja_bpm_max: jaBpmMax, physics_model: model });
    } catch (error) {
      if (request === readingRequest) {
        askedReading = null; // asking again tries again
        toast(`Lecture du profil impossible : ${error.message}`, "error");
        if (name === "physics") $("tech-source").textContent = error.message;
        if (name === "physics") setPhysicsStatus(error.message, "error");
      }
      return;
    } finally {
      if (request === readingRequest) {
        button?.removeAttribute("aria-busy");
        clearInterval(physicsStatusTimer);
        setFieldBusy(null);
      }
    }
    // Another chart or setting since this was asked, or other notes. The same chart come again in the song's
    // details is still this one: the reading goes with its report as it is now.
    if (request !== readingRequest) return;
    askedReading = null;
    data = state.detail?.chart_data?.[state.editSlot];
    if (!data || readingKey(data) !== key) return;
    shownReading = { key, reading };
    report = { ...data.report, ...reading };
  }
  field.setReport(report);
  if (state.profile.name === "physics") setPhysicsStatus("Analyse des pieds terminée", "ready");
  renderProfile();
  renderEditorStats(report, data);
}

function renderProfile() {
  const { name, dsBpmMin, jaBpmMax } = state.profile;
  for (const option of document.querySelectorAll(".profile-option")) {
    const chosen = option.dataset.profile === name;
    option.classList.toggle("active", chosen);
    option.setAttribute("aria-checked", String(chosen));
  }
  $("profile-bpm").hidden = name !== "double_step";
  $("physics-status").hidden = name !== "physics";
  // While typing, what is in the field may not be a value yet.
  if (document.activeElement !== $("profile-ds-min")) $("profile-ds-min").value = dsBpmMin ?? "";
  if (document.activeElement !== $("profile-ja-max")) $("profile-ja-max").value = jaBpmMax ?? "";
  // The choice is made in the robot's panel, which can be hidden: the techniques say whose they are.
  $("tech-profile").textContent = PROFILE_NAMES[name];
  $("tech-source").textContent = name === "physics"
    ? "Modèle physique réduit, expérimental : mouvements, posture et pression, sans intention de style."
    : name === "engine"
    ? "Analyse des pieds du moteur d'ITGmania, telle quelle. Entre parenthèses, l'affichage du thème Simply Love."
    : "Analyse des pieds du moteur, corrigée sur les brackets et les footswitches. Entre parenthèses, l'affichage du thème Simply Love.";
}

function chooseProfile(changes) {
  if (Object.entries(changes).every(([key, value]) => state.profile[key] === value)
      && !(state.profile.name === "physics" && $("physics-status").dataset.state === "error")) return;
  for (const option of document.querySelectorAll(".profile-option")) option.removeAttribute("aria-busy");
  Object.assign(state.profile, changes);
  try { localStorage.setItem(PROFILE_KEY, JSON.stringify(state.profile)); } catch { /* per-viewer convenience only */ }
  if ("name" in changes) syncProfile();
  renderProfile();
  showReading();
}

function bindProfile() {
  for (const option of document.querySelectorAll(".profile-option")) {
    option.addEventListener("click", () => chooseProfile({ name: option.dataset.profile }));
  }
  const bindLimit = (id, key) => {
    let typing = null;
    $(id).addEventListener("input", (e) => {
      clearTimeout(typing);
      const value = e.target.value === "" ? null : Math.max(0, Number(e.target.value));
      typing = setTimeout(() => chooseProfile({ [key]: value }), 250);
    });
    $(id).addEventListener("blur", renderProfile);
  };
  bindLimit("profile-ds-min", "dsBpmMin");
  bindLimit("profile-ja-max", "jaBpmMax");
  renderProfile();
  syncProfile();
}

function fillTiming() {
  const detail = state.detail;
  const own = detail.chart_data[state.editSlot] && detail.chart_data[state.editSlot].timing;
  const timing = own || detail.analysis.timing;
  if (document.activeElement !== $("timing-bpm")) $("timing-bpm").value = timing.bpms[0][1];
  if (document.activeElement !== $("timing-offset")) $("timing-offset").value = timing.offset.toFixed(3);
  for (const control of document.querySelectorAll(".timing-box input, .timing-box button")) control.disabled = Boolean(own);
  $("timing-bpm").disabled = Boolean(own) || timing.bpms.length > 1;
  let note = "Changer l'offset garde les notes. Changer le BPM demande de régénérer.";
  if (own) note = "Cette chart a sa propre synchro dans le fichier : elle ne se règle pas ici.";
  else if (detail.source === "simfile") note = "Changer l'offset ou le BPM garde les notes sur leurs lignes.";
  $("timing-note").textContent = note;
  // What the audio says of the file's timing, where it can be corrected.
  const verdict = isOpened(detail) && !own ? syncVerdict(detail) : null;
  const heard = detail.sync;
  $("timing-sync").hidden = !verdict;
  $("timing-sync").classList.toggle("warn", Boolean(verdict?.warn));
  $("timing-sync").textContent = !verdict ? "" : heard
    ? `Analysé : ${formatNumber(heard.bpm)} BPM${heard.offset === null ? "" : `, offset ${heard.offset.toFixed(3)} (${signed(heard.offset_gap_ms, 0)} ms)`}. ${verdict.message}` : verdict.message;
}

function renderChartTabs() {
  const detail = state.detail;
  const tabs = $("chart-tabs");
  tabs.innerHTML = "";
  for (const info of chartSlots(detail.chart_data || {})) {
    const data = detail.chart_data[info.slot];
    const tab = document.createElement("button");
    tab.className = `chart-tab${info.slot === state.editSlot ? " active" : ""}`;
    tab.dataset.slot = info.slot;
    tab.title = data.description || "";
    tab.style.setProperty("--c", info.color);
    tab.innerHTML = `${info.name} <b>${data.meter}</b>`;
    tab.addEventListener("click", () => loadChartIntoEditor(info.slot));
    tabs.appendChild(tab);
  }
}

function renderEditorStats(report, data) {
  if (!report || !report.stats) return;
  const stats = report.stats;
  $("stat-rated").textContent = `noté ${report.rated.toFixed(1)}`;
  $("stat-grid").innerHTML = [
    ["pas", stats.steps], ["NPS moy.", stats.avg_nps], ["NPS pic", stats.peak_nps],
    ["sauts", stats.jumps], ["mains", stats.hands], ["holds", stats.holds],
    ["rolls", stats.rolls], ["mines", stats.mines], ["stream", Math.round(stats.stream_measures)],
  ].map(([label, value]) => `<div><b>${value}</b>${label}</div>`).join("");
  const theme = report.theme_tech || {};
  $("tech-grid").innerHTML = TECH_LABELS.map(([key, label]) => {
    const themed = key in theme ? `<small>(${theme[key]})</small>` : "";
    return `<div style="--tc:${TECH_COLORS[label]}" title="${techAttribute(label)}"><b>${report.tech[key] ?? 0}${themed}</b>${label}</div>`;
  }).join("");
  // A lone "1" says nothing: only show the breakdown when there is more to it.
  $("breakdown").textContent = stats.breakdown.trim() === "1" ? "" : stats.breakdown;
  const hex = slotInfo(state.editSlot).hex;
  drawDensity($("density"), report.nps, hex === "#f7f7f7" ? "#c7d4e4" : hex, 88, true);
  state.editNps = report.nps;
  drawTimeline();
  // AUTO follows the chart: another one, or the same edited.
  renderDanceStyle();
}

function scheduleSave() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(saveEditedChart, 350);
}

/** Saves pending edits now. The promise says when they are saved, if there were any. */
function flushSave() {
  if (!saveTimer) return null;
  clearTimeout(saveTimer);
  return saveEditedChart();
}

async function saveEditedChart() {
  saveTimer = null;
  const slot = state.editSlot;
  const songId = state.editSongId;
  const detail = state.detail; // the editor may move on to another song while this saves
  if (!slot || !songId) return;
  const rows = field.exportRows();
  const description = $("edit-description").value;
  try {
    const result = await postJson(`/api/songs/${songId}/charts/${slot}`, {
      rows, meter: Number($("edit-meter").value) || undefined, description,
    }, "PUT");
    const data = detail.chart_data[slot];
    data.rows = rows;
    data.meter = result.meter;
    data.description = description;
    data.report = result.report;
    if (state.editSongId !== songId) return;
    state.loadedSignature = JSON.stringify(rows.slice(0, 40)) + rows.length;
    if (state.editSlot === slot) {
      renderChartTabs();
      await showReading(data);
    }
  } catch (error) { toast(`Enregistrement impossible : ${error.message}`, "error"); }
}

async function applyTiming(body) {
  try {
    const result = await postJson(`/api/songs/${state.editSongId}/timing`, body);
    if (!result.charts_kept) {
      toast("BPM modifié : les charts ont été retirées. Relancez la génération.", "error");
      leaveEditor();
    } else {
      toast("Synchro appliquée, les notes restent à leur place sur la grille.", "good");
    }
    await refreshState(true);
  } catch (error) { toast(error.message, "error"); }
}

/** Seconds the timeline spans: the audio, or the chart if it runs past the end of the audio. */
function timelineSpan() {
  const duration = state.detail.duration;
  const nps = state.editNps;
  if (!nps || !nps.length || !field.timing) return duration;
  return Math.max(duration, field.timing.beatToSec(nps.length * 4));
}

function drawTimeline(second) {
  const canvas = $("timeline");
  const detail = state.detail;
  if (!detail || !detail.analysis || !field.active) return;
  const { ctx, width, height } = fitCanvas(canvas, 72);
  const duration = timelineSpan();
  const analysis = detail.analysis;
  const timing = field.timing;
  for (const section of analysis.sections) {
    const a = timing.beatToSec(section.start_measure * 4) / duration * width;
    const b = timing.beatToSec(section.end_measure * 4) / duration * width;
    ctx.fillStyle = SECTION_COLORS[section.kind] || "#3f5f86";
    ctx.fillRect(a, 0, Math.max(1, b - a - 1), 4);
  }
  // Neutral, for the density line to stand out in the colour of any difficulty.
  drawWaveform(ctx, analysis.waveform, 0, 6, width * detail.duration / duration, height - 6, "rgba(150, 170, 195, 0.4)");
  const nps = state.editNps;
  if (nps && nps.length) {
    const hex = state.editSlot ? slotInfo(state.editSlot).hex : "#00c8de";
    drawDensityCurve(ctx, nps, timing, duration, width, height, hex === "#f7f7f7" ? "#c7d4e4" : hex);
  }
  drawMeasureNumbers(ctx, timing, duration, width, 6);
  const now = second === undefined ? field.currentSecond() : second;
  const x = (now / duration) * width;
  ctx.fillStyle = "#ffffff";
  ctx.shadowColor = "#62ecff";
  ctx.shadowBlur = 8;
  ctx.fillRect(x - 1, 0, 2, height);
  ctx.shadowBlur = 0;
}

function bindEditor() {
  const padKeys = document.querySelectorAll(".pip-key");
  field = new Playfield($("playfield"), {
    onEdit: scheduleSave,
    onPadLights: (levels) => { for (const key of padKeys) key.style.setProperty("--lit", levels[key.dataset.col].toFixed(2)); },
    onWarn: (message) => {
      const box = $("field-toast");
      box.textContent = message;
      box.hidden = false;
      clearTimeout(box.timer);
      box.timer = setTimeout(() => { box.hidden = true; }, 1800);
    },
    onPlayState: (playing) => { $("btn-play").textContent = playing ? "❚❚ Pause" : "▶ Lecture"; },
    onTechHover: (tag, box) => {
      // The definition of the technique label under the pointer, beside it, kept inside the field.
      const tip = $("tech-tip");
      if (!tag) { tip.hidden = true; return; }
      const [name, ...definition] = techTitle(tag).split("\n");
      tip.innerHTML = "";
      const title = document.createElement("b");
      title.textContent = name;
      title.style.color = TECH_COLORS[tag] || "";
      tip.append(title, document.createTextNode(definition.join(" ")));
      tip.hidden = false;
      // Beside the label, on its right, or on its left when the field has no room there: never over the label.
      const zone = tip.parentElement.getBoundingClientRect();
      const right = box.x + box.width + 8;
      const left = right + tip.offsetWidth + 8 <= zone.width ? right : box.x - tip.offsetWidth - 8;
      tip.style.left = `${Math.max(8, left)}px`;
      tip.style.top = `${Math.max(8, Math.min(box.y - 4, zone.height - tip.offsetHeight - 8))}px`;
    },
    onSnap: (value) => {
      const select = $("snap");
      select.value = String(value);
      const label = select.selectedOptions[0];
      $("snap-value").textContent = label.textContent.split(" ")[0];
      $("snap-value").style.color = snapColor(value);
    },
    onXmod: (value) => { $("xmod").value = value; updateRangeLabel("xmod", `×${value}`); },
    onTick: (() => {
      let last = -1;
      return (second) => {
        const rounded = Math.round(second * 12);
        if (rounded !== last) { last = rounded; drawTimeline(second); }
        if (robot3d) {
          const style = danceStyleNow();
          robot3d.show(field.padSecond, field.padSteps, { lift: 1 - style.low / 100, centre: style.centre / 100 });
        }
      };
    })(),
  });

  $("btn-play").addEventListener("click", () => field.toggle());
  $("step-prev").addEventListener("click", () => field.playStep(-1));
  $("step-next").addEventListener("click", () => field.playStep(1));
  $("btn-start").addEventListener("click", () => field.seekSecond(0));
  $("btn-back").addEventListener("click", () => field.moveBeats(-4));
  $("btn-forward").addEventListener("click", () => field.moveBeats(4));
  $("goto-measure").addEventListener("submit", (e) => {
    e.preventDefault();
    const input = $("measure-input");
    const value = parseInt(input.value, 10);
    if (!Number.isFinite(value)) return;
    input.value = field.seekMeasure(value);
    document.getElementById("playfield").focus();
  });
  const bindRange = (id, apply, label) => {
    const input = $(id);
    const update = () => {
      const value = Number(input.value);
      apply(value);
      updateRangeLabel(id, label(value));
    };
    input.addEventListener("input", update);
    update();
  };
  bindRange("rate", (v) => field.setRate(v / 100), (v) => `${v} %`);
  bindRange("xmod", (v) => { field.xmod = v; field.dirty = true; }, (v) => `×${v}`);
  bindRange("volume", (v) => field.setVolume(v / 100), (v) => `${v} %`);
  $("clap").addEventListener("change", (e) => { field.claps = e.target.checked; });
  $("show-feet").addEventListener("change", (e) => { field.showFeet = e.target.checked; field.dirty = true; });
  $("show-tech").addEventListener("change", (e) => { field.showTech = e.target.checked; field.dirty = true; });
  $("show-voices").addEventListener("change", (e) => { field.showVoices = e.target.checked; field.dirty = true; });
  bindPip();
  bindRobot3d();
  bindDanceStyle();
  bindProfile();
  $("snap").addEventListener("change", (e) => {
    field.setSnap(Number(e.target.value));
    e.target.blur(); // keep Left/Right free for cycling the grid
  });
  field.setSnap(field.snap);
  for (const tool of document.querySelectorAll(".tool")) {
    tool.addEventListener("click", () => {
      for (const other of document.querySelectorAll(".tool")) other.classList.toggle("active", other === tool);
      field.tool = tool.dataset.tool;
    });
  }
  $("btn-undo").addEventListener("click", () => field.undo());
  $("btn-redo").addEventListener("click", () => field.redo());
  for (const button of document.querySelectorAll("[data-action]")) {
    button.addEventListener("click", () => field.applyAction(button.dataset.action));
  }
  $("timeline").addEventListener("pointerdown", (e) => {
    const seek = (event) => {
      const rect = $("timeline").getBoundingClientRect();
      field.seekSecond(((event.clientX - rect.left) / rect.width) * timelineSpan());
    };
    seek(e);
    $("timeline").setPointerCapture(e.pointerId);
    $("timeline").onpointermove = seek;
    $("timeline").onpointerup = () => { $("timeline").onpointermove = null; };
  });
  $("bpm-half").addEventListener("click", () => { $("timing-bpm").value = Number($("timing-bpm").value) / 2; });
  $("bpm-double").addEventListener("click", () => { $("timing-bpm").value = Number($("timing-bpm").value) * 2; });
  $("offset-minus").addEventListener("click", () => { $("timing-offset").value = (Number($("timing-offset").value) - 0.005).toFixed(3); });
  $("offset-plus").addEventListener("click", () => { $("timing-offset").value = (Number($("timing-offset").value) + 0.005).toFixed(3); });
  $("timing-apply").addEventListener("click", () => {
    const timing = state.detail.analysis.timing;
    const body = { offset: Number($("timing-offset").value) };
    if (timing.bpms.length === 1 && Number($("timing-bpm").value) !== timing.bpms[0][1]) body.bpm = Number($("timing-bpm").value);
    applyTiming(body);
  });
  window.addEventListener("resize", () => { if (field.active) drawTimeline(); else { renderSongCard(); renderResults(); } });
}

function updateRangeLabel(id, text) {
  const input = $(id);
  const min = Number(input.min);
  const max = Number(input.max);
  input.style.setProperty("--pct", `${((Number(input.value) - min) / (max - min)) * 100}%`);
  $(`${id}-value`).textContent = text;
}

// ---------------------------------------------------------------- library
// The reference Songs folder, listed in a sidebar. Filtering and sorting happen here:
// the whole list is a few hundred kilobytes, and typing in the search box stays instant.
const LIB_KEY = "autostepper.library.v1";
const LIB_ROW = 46; // packs and songs share one height, which keeps the scrolling window simple
const collator = new Intl.Collator("fr", { numeric: true, sensitivity: "base" });
const fold = (text) => text.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
const samePath = (a, b) => a.toLowerCase() === b.toLowerCase();

const lib = {
  songs: [], version: -1, info: { status: "idle", root: "", count: 0, scanned: 0, error: "", version: 0 },
  query: "", sort: "pack", pack: "", expanded: new Set(), rows: [], shown: 0,
  visible: true, workKey: "", fetching: false,
};

(function loadLibraryPrefs() {
  try {
    const stored = JSON.parse(localStorage.getItem(LIB_KEY) || "{}");
    if (typeof stored.visible === "boolean") lib.visible = stored.visible;
    if (["pack", "title", "artist", "high", "low", "recent"].includes(stored.sort)) lib.sort = stored.sort;
  } catch { /* storage may be unavailable: defaults are fine */ }
})();

function saveLibraryPrefs() {
  try { localStorage.setItem(LIB_KEY, JSON.stringify({ visible: lib.visible, sort: lib.sort })); } catch { /* per-viewer convenience only */ }
}

const workPaths = () => state.songs.filter((s) => s.source_path).map((s) => s.source_path);
const openEntryOf = (song) => state.songs.find((s) => s.source_path && samePath(s.source_path, song.simfile));

async function fetchLibrary() {
  if (lib.fetching) return;
  lib.fetching = true;
  try {
    const result = await api("/api/library");
    lib.songs = result.songs.map((song) => {
      const meters = song.charts.map((c) => c.meter);
      return {
        ...song,
        key: fold(`${song.title} ${song.subtitle} ${song.artist} ${song.alt} ${song.pack} ${song.folder}`),
        high: meters.length ? Math.max(...meters) : -1,
        low: meters.length ? Math.min(...meters) : 999,
      };
    });
    lib.version = result.version;
    const packs = new Set(lib.songs.map((song) => song.pack));
    if (packs.size === 1) lib.expanded = new Set(packs); // nothing to browse among: show the songs
    if (lib.pack && !packs.has(lib.pack)) lib.pack = "";
    fillPackFilter(packs);
    buildLibraryRows();
  } catch (error) { console.warn(error); }
  lib.fetching = false;
}

function fillPackFilter(packs) {
  const select = $("lib-pack");
  const counts = new Map();
  for (const song of lib.songs) counts.set(song.pack, (counts.get(song.pack) || 0) + 1);
  select.innerHTML = "";
  select.append(new Option(`Tous les packs (${packs.size})`, ""));
  for (const pack of [...packs].sort(collator.compare)) select.append(new Option(`${pack} (${counts.get(pack)})`, pack));
  select.value = lib.pack;
}

const bySort = {
  title: (a, b) => collator.compare(a.title, b.title),
  artist: (a, b) => collator.compare(a.artist || "￿", b.artist || "￿") || collator.compare(a.title, b.title),
  high: (a, b) => b.high - a.high || collator.compare(a.title, b.title),
  low: (a, b) => a.low - b.low || collator.compare(a.title, b.title),
  recent: (a, b) => b.modified - a.modified,
  pack: (a, b) => collator.compare(a.pack, b.pack) || collator.compare(a.title, b.title),
};

function buildLibraryRows() {
  const tokens = fold(lib.query).split(/\s+/).filter(Boolean);
  const found = lib.songs
    .filter((song) => (!lib.pack || song.pack === lib.pack) && tokens.every((token) => song.key.includes(token)))
    .sort(bySort[lib.sort] || bySort.pack);
  lib.shown = found.length;
  lib.rows = [];
  if (lib.sort === "pack") {
    // Packs fold away to give an overview, except while looking for something.
    const open = tokens.length > 0 || Boolean(lib.pack);
    const groups = new Map();
    for (const song of found) groups.set(song.pack, [...(groups.get(song.pack) || []), song]);
    for (const [pack, songs] of groups) {
      const expanded = open || lib.expanded.has(pack);
      lib.rows.push({ kind: "pack", pack, count: songs.length, expanded, locked: open });
      if (expanded) for (const song of songs) lib.rows.push({ kind: "song", song, showPack: false });
    }
  } else {
    for (const song of found) lib.rows.push({ kind: "song", song, showPack: true });
  }
  const scroll = $("lib-scroll");
  $("lib-spacer").style.height = `${lib.rows.length * LIB_ROW}px`;
  scroll.scrollTop = Math.min(scroll.scrollTop, Math.max(0, lib.rows.length * LIB_ROW - scroll.clientHeight));
  renderLibraryWindow();
  renderLibraryStatus();
}

function libraryRow(row) {
  const item = document.createElement("li");
  if (row.kind === "pack") {
    item.className = "lib-pack";
    item.innerHTML = `<span class="caret"></span><span class="name"></span><span class="n"></span>`;
    item.querySelector(".caret").textContent = row.locked ? "" : row.expanded ? "▾" : "▸";
    item.querySelector(".name").textContent = row.pack;
    item.querySelector(".name").title = row.pack;
    item.querySelector(".n").textContent = row.count;
    if (!row.locked) {
      item.addEventListener("click", () => {
        if (lib.expanded.has(row.pack)) lib.expanded.delete(row.pack); else lib.expanded.add(row.pack);
        buildLibraryRows();
      });
    }
    return item;
  }
  const song = row.song;
  const entry = openEntryOf(song);
  const playable = song.charts.length > 0;
  item.className = `lib-row${entry ? " open" : ""}${playable ? "" : " unplayable"}`;
  item.innerHTML = `<div class="t"><span class="title"></span><small></small></div><div class="s"><span class="artist"></span><span class="pack"></span><span class="chips"></span></div><button class="go"></button>`;
  item.querySelector(".title").textContent = song.title;
  item.querySelector("small").textContent = song.subtitle;
  item.querySelector(".artist").textContent = song.artist;
  item.querySelector(".pack").textContent = row.showPack ? song.pack : "";
  item.querySelector(".chips").innerHTML = song.charts
    .map((c) => `<span class="chip" style="--c:${slotInfo(c.difficulty).color}">${c.meter}</span>`).join("");
  item.title = `${song.simfile}${playable ? "" : "\nAucune chart dance-single"}`;
  const go = item.querySelector(".go");
  go.textContent = entry ? "Ouverte" : "Ouvrir";
  go.title = entry ? "Déjà dans la zone de travail : la sélectionner" : "Ouvrir dans la zone de travail";
  go.addEventListener("click", (e) => { e.stopPropagation(); openFromLibrary(song); });
  item.addEventListener("dblclick", () => openFromLibrary(song));
  if (playable) {
    item.draggable = true;
    item.addEventListener("dragstart", (e) => {
      e.dataTransfer.setData(LIB_DRAG_TYPE, song.id);
      e.dataTransfer.effectAllowed = "copy";
    });
  }
  return item;
}

function renderLibraryWindow() {
  const scroll = $("lib-scroll");
  const first = Math.max(0, Math.floor(scroll.scrollTop / LIB_ROW) - 4);
  const last = Math.min(lib.rows.length, Math.ceil((scroll.scrollTop + scroll.clientHeight) / LIB_ROW) + 4);
  const list = $("lib-window");
  list.style.top = `${first * LIB_ROW}px`;
  list.replaceChildren(...lib.rows.slice(first, last).map(libraryRow));
  lib.workKey = workPaths().join("|");
}

function renderLibraryStatus() {
  const { status, error, scanned, count, root } = lib.info;
  $("lib-empty").hidden = Boolean(root);
  $("lib-body").hidden = !root;
  for (const id of ["lib-rescan", "lib-change"]) $(id).hidden = !root;
  $("lib-root").textContent = root;
  $("lib-root").title = root;
  const note = $("lib-status");
  note.classList.toggle("bad", status === "error");
  $("lib-count").textContent = status === "ready" ? `${count} chanson${count > 1 ? "s" : ""}` : "";
  const message = $("lib-none");
  message.hidden = true;
  if (status === "scanning") note.textContent = `Lecture du dossier… ${scanned} chanson${scanned > 1 ? "s" : ""}`;
  else if (status === "error") note.textContent = error;
  else if (status === "ready") {
    const packs = new Set(lib.songs.map((song) => song.pack)).size;
    note.textContent = lib.shown === count ? `${count} chansons dans ${packs} pack${packs > 1 ? "s" : ""}` : `${lib.shown} sur ${count} chansons`;
    message.hidden = lib.rows.length > 0;
    message.textContent = count
      ? "Aucune chanson ne correspond à cette recherche."
      : "Aucune chanson trouvée. Le dossier doit contenir des packs, qui contiennent des dossiers de chanson avec un .ssc ou un .sm.";
  } else note.textContent = "";
}

/** Called after each state refresh: follows the scan, and what the work zone holds. */
function syncLibrary(info) {
  const before = lib.info;
  lib.info = info;
  if (info.status === "ready" && info.version !== lib.version) fetchLibrary();
  else if (info.status === "idle" && lib.songs.length) {
    lib.songs = [];
    lib.version = -1;
    fillPackFilter(new Set());
    buildLibraryRows();
  } else if (workPaths().join("|") !== lib.workKey) renderLibraryWindow();
  if (info.status !== before.status || info.root !== before.root || info.scanned !== before.scanned) renderLibraryStatus();
}

async function openFromLibrary(song) {
  try {
    const result = await postJson("/api/library/open", { id: song.id });
    if (result.existing) toast(`${song.title} est déjà dans la zone de travail`);
    showOpened(result);
    await refreshState(true);
  } catch (error) { toast(error.message, "error"); }
}

async function chooseLibraryRoot(route, body) {
  try {
    await (body ? postJson(route, body) : api(route, { method: "POST" }));
    await refreshState(true);
  } catch (error) { toast(error.message, "error"); }
}

function setLibraryVisible(visible) {
  lib.visible = visible;
  $("view-generate").classList.toggle("lib-collapsed", !visible);
  $("btn-library").setAttribute("aria-pressed", String(visible));
  saveLibraryPrefs();
  if (visible) renderLibraryWindow();
}

function bindLibrary() {
  $("btn-library").addEventListener("click", () => setLibraryVisible(!lib.visible));
  setLibraryVisible(lib.visible);
  $("lib-sort").value = lib.sort;
  let browsing = false;
  const browse = async () => {
    if (browsing) return; // one dialog at a time
    browsing = true;
    await chooseLibraryRoot("/api/library/browse");
    browsing = false;
  };
  $("lib-choose").addEventListener("click", browse);
  $("lib-change").addEventListener("click", browse);
  $("lib-rescan").addEventListener("click", () => chooseLibraryRoot("/api/library/rescan"));
  $("lib-itg").addEventListener("click", () => chooseLibraryRoot("/api/library/root", { path: state.itgSongs }));
  $("lib-path").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.value.trim()) chooseLibraryRoot("/api/library/root", { path: e.target.value.trim() });
  });
  let typing = null;
  $("lib-search").addEventListener("input", (e) => {
    clearTimeout(typing);
    typing = setTimeout(() => { lib.query = e.target.value; $("lib-scroll").scrollTop = 0; buildLibraryRows(); }, 90);
  });
  $("lib-sort").addEventListener("change", (e) => { lib.sort = e.target.value; saveLibraryPrefs(); $("lib-scroll").scrollTop = 0; buildLibraryRows(); });
  $("lib-pack").addEventListener("change", (e) => { lib.pack = e.target.value; $("lib-scroll").scrollTop = 0; buildLibraryRows(); });
  let frame = 0;
  $("lib-scroll").addEventListener("scroll", () => {
    if (!frame) frame = requestAnimationFrame(() => { frame = 0; renderLibraryWindow(); });
  });
  new ResizeObserver(() => { if (lib.visible) renderLibraryWindow(); }).observe($("lib-scroll"));
}

// ---------------------------------------------------------------- top-level actions
function bindActions() {
  $("btn-return").addEventListener("click", () => {
    const saving = flushSave();
    setView("generate");
    // The song's cards show what the last edit changed.
    if (saving) saving.then(renderResults);
  });
  $("btn-copy-path").addEventListener("click", async () => {
    const path = state.detail?.source_path;
    if (!path) return;
    try {
      await copyText(path);
      toast("Chemin copié dans le presse-papier", "good");
    } catch (error) { toast(`Copie impossible : ${error.message}`, "error"); }
  });
  $("btn-reveal").addEventListener("click", async () => {
    try {
      const result = await api(`/api/songs/${state.editSongId}/reveal`, { method: "POST" });
      if (!result.exists) toast(`Ce fichier n'est plus à cet endroit. Ouverture de ${result.opened}`, "error");
    } catch (error) { toast(error.message, "error"); }
  });
  let browsing = false;
  const browse = async (route) => {
    if (browsing) return; // one file dialog at a time
    browsing = true;
    $("btn-open-chart").disabled = true;
    try {
      showOpened(await api(route, { method: "POST" }));
      await refreshState(true);
    } catch (error) { toast(error.message, "error"); }
    $("btn-open-chart").disabled = false;
    browsing = false;
  };
  $("btn-open-chart").addEventListener("click", () => browse("/api/charts/browse"));
  // This dialog gives the files' real location, which the browser's own won't.
  $("dropzone").addEventListener("click", (e) => { e.preventDefault(); browse("/api/songs/browse"); });
  $("btn-generate").addEventListener("click", async () => {
    const ready = readySongs().map((s) => s.id);
    try {
      const result = await postJson("/api/generate", { song_ids: ready, difficulties: requestPayload(), seed: Number($("seed").value) || 1 });
      for (const line of result.refused) toast(line, "error");
      state.scrollToResults = result.started.length > 0;
      await refreshState(true);
    } catch (error) { toast(error.message, "error"); }
  });
  $("btn-seed").addEventListener("click", () => { $("seed").value = Math.floor(Math.random() * 100000) + 1; });
  $("btn-export").addEventListener("click", async () => {
    flushSave();
    try {
      const output = $("output-dir").value.trim();
      await postJson("/api/config", { output_dir: output });
      const result = await postJson("/api/export", { output_dir: output });
      for (const line of result.errors) toast(line, "error");
      if (result.written.length) toast(`${result.written.length} chanson(s) enregistrée(s) dans ${output}`, "good");
      await refreshState(true);
    } catch (error) { toast(`Enregistrement impossible : ${error.message}`, "error"); }
  });
  $("btn-itg").addEventListener("click", async () => {
    const target = `${state.itgSongs}\\AutoStepper`;
    $("output-dir").value = target;
    await postJson("/api/config", { output_dir: target });
    toast(`Les chansons iront dans le pack « AutoStepper » d'ITGMania`);
  });
  $("btn-open-folder").addEventListener("click", async () => {
    try {
      const result = await postJson("/api/open_folder", { output_dir: $("output-dir").value.trim() });
      if (!result.exists) toast(`Ce dossier n'existe pas encore : il sera créé au premier enregistrement. Ouverture de ${result.opened}`);
    } catch (error) { toast(error.message, "error"); }
  });
  $("output-dir").addEventListener("change", (e) => postJson("/api/config", { output_dir: e.target.value.trim() }));
  const metadata = async () => {
    if (!state.selectedId) return;
    await postJson(`/api/songs/${state.selectedId}/metadata`, { title: $("song-title").value, artist: $("song-artist").value });
    refreshState();
  };
  $("song-title").addEventListener("change", metadata);
  $("song-artist").addEventListener("change", metadata);
}

buildDifficultyRows();
renderDifficultyRows();
bindDropzone();
bindLibraryDrop();
bindEditor();
bindActions();
bindLibrary();
refreshEstimates();
refreshState(true);
window.__autostepper = { state, lib, get field() { return field; }, get robot3d() { return robot3d; }, openEditor, setView };
