// Interface logic: queue, settings, generation, results and editor panels.
import { Playfield, Timing, formatTime, snapColor } from "./playfield.js";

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
  config: {},
  editSlot: null,
  editSongId: null,
  estimates: {},
};

function loadSettings() {
  const defaults = {};
  for (const s of SLOTS) {
    defaults[s.slot] = { on: s.on, level: s.level, autoLevel: true, stream: 50, speed: 50, tech: 50, autoStream: true, autoSpeed: true, autoTech: true };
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
        ${["stream", "speed", "tech"].map((key) => `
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
    row.classList.toggle("on", settings.on);
    row.querySelector(".toggle").checked = settings.on;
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
    return estimate.stream_percent > 0 ? `≈ ${estimate.stream_percent} % en stream de ${estimate.stream_note}` : "Rythmique, sans stream";
  }
  if (key === "speed") return `≈ ${estimate.target_nps} NPS, pic ${estimate.max_nps}${estimate.bursts ? " + bursts" : ""}`;
  return estimate.tech_per_100 > 0 ? `≈ ${estimate.tech_per_100} techniques / 100 pas` : "Aucune technique";
}

function requestPayload() {
  const list = [];
  for (const info of SLOTS) {
    const s = state.settings[info.slot];
    if (!s.on) continue;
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

// Songs generation can run on: an opened simfile is there to be inspected.
const generableSongs = () => state.songs.filter((s) => s.source !== "simfile");
const readySongs = () => generableSongs().filter((s) => s.status === "ready" || s.status === "done");

const formatNumber = (value) => (Number.isInteger(value) ? String(value) : value.toFixed(2).replace(/0+$/, "").replace(/\.$/, ""));

async function selectSong(id) {
  state.selectedId = id;
  state.detailKey = "";
  renderQueue();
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
  if (!generableSongs().length) hint = "Déposez d'abord une chanson";
  else if (!count) hint = "Activez au moins une difficulté";
  else if (busy) hint = "Traitement en cours…";
  else if (!ready.length) hint = "Aucune chanson prête";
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
    if (!state.selectedId && state.songs.length) { state.selectedId = state.songs[0].id; refreshEstimates(); }
    renderQueue();
    updateGenerateButton();
    const selected = state.songs.find((s) => s.id === state.selectedId);
    const key = selected ? `${selected.id}|${selected.status}|${selected.charts.map((c) => `${c.slot}${c.meter}`).join()}` : "";
    if (force || key !== state.detailKey) {
      state.detailKey = key;
      await refreshDetail();
    }
  } catch (error) { console.warn(error); }
  const busy = state.songs.some((s) => ["analyzing", "generating", "pending"].includes(s.status));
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
  updateEditorAvailability();
  if (state.editSongId === state.selectedId) syncEditorWithDetail();
}

// ---------------------------------------------------------------- song card
function renderSongCard() {
  const card = $("song-card");
  const detail = state.detail;
  const opened = Boolean(detail) && detail.source === "simfile";
  card.hidden = !detail;
  $("diff-panel").hidden = opened;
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
      if (!detail.has_audio) notes.push(detail.music ? `Audio introuvable (${detail.music}) : lecture sans musique` : "Pas d'audio : lecture sans musique");
      if (detail.skipped_charts) notes.push(`${detail.skipped_charts} chart(s) d'un autre mode de jeu non analysée(s), conservée(s) à l'enregistrement`);
      $("song-legend").textContent = notes.join(" · ");
      return;
    }
    const kinds = [...new Set(analysis.sections.map((s) => s.kind))];
    $("song-legend").innerHTML = kinds.map((k) => `<span><i style="background:${SECTION_COLORS[k]}"></i>${SECTION_NAMES[k] || k}</span>`).join("")
      + (analysis.silences.length ? `<span><i style="background:#000;outline:1px solid #51667f"></i>Silence</span>` : "");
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

function drawSongWave(analysis, duration) {
  const { ctx, width, height } = fitCanvas($("song-wave"), 86);
  const timing = new Timing(analysis.timing);
  for (const section of analysis.sections) {
    const a = timing.beatToSec(section.start_measure * 4) / duration * width;
    const b = timing.beatToSec(section.end_measure * 4) / duration * width;
    ctx.fillStyle = `${SECTION_COLORS[section.kind] || "#3f5f86"}40`;
    ctx.fillRect(a, 0, b - a, height);
    ctx.fillStyle = SECTION_COLORS[section.kind] || "#3f5f86";
    ctx.fillRect(a, 0, Math.max(1, b - a - 1), 4);
  }
  drawWaveform(ctx, analysis.waveform, 0, 5, width, height - 5, "rgba(98, 236, 255, 0.75)");
  ctx.fillStyle = "rgba(0, 0, 0, 0.7)";
  for (const [start, end] of analysis.silences) ctx.fillRect(start / duration * width, 0, (end - start) / duration * width, height);
}

function drawDensity(canvas, nps, color, cssHeight) {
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
}

// ---------------------------------------------------------------- results
const TECH_LABELS = [["crossovers", "XO"], ["footswitches", "FS"], ["sideswitches", "SS"], ["jacks", "JK"], ["brackets", "BR"], ["doublesteps", "DS"]];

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
    if (gap) ratedTitle = opened ? "Écart notable entre le niveau annoncé par le fichier et l'estimation du modèle" : "Écart notable : cette chanson ne permet sans doute pas ce niveau à ce BPM";
    const card = document.createElement("div");
    card.className = "result-card";
    card.style.setProperty("--c", info.color);
    card.innerHTML = `
      <div class="result-head">
        <span class="slot">${info.name}</span>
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
      <div class="result-tech">${TECH_LABELS.map(([key, label]) => `<div title="${key}"><b>${report.tech[key]}</b>${label}</div>`).join("")}</div>
      <div class="result-breakdown" title="${stats.breakdown}">${stats.breakdown}</div>
      <div class="result-actions">
        <button class="btn accent small wide open">Prévisualiser / éditer</button>
        ${opened ? "" : `<button class="btn ghost small again" title="Nouvelle version de cette difficulté, avec une autre graine">Autre version</button>`}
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
    if (!opened) card.querySelector(".again").addEventListener("click", () => regenerateOne(detail.id, info.slot));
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

function bindDropzone() {
  const zone = $("dropzone");
  for (const name of ["dragenter", "dragover"]) {
    document.addEventListener(name, (e) => { e.preventDefault(); zone.classList.add("over"); });
  }
  for (const name of ["dragleave", "drop"]) {
    document.addEventListener(name, (e) => {
      e.preventDefault();
      if (name === "drop" || e.relatedTarget === null) zone.classList.remove("over");
    });
  }
  document.addEventListener("drop", async (e) => {
    if (!e.dataTransfer) return;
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
  for (const tab of document.querySelectorAll(".tab")) tab.classList.toggle("active", tab.dataset.view === name);
  field.active = name === "edit";
  if (name !== "edit" && field.playing) field.pause();
  if (name === "edit") { field._resize(); drawTimeline(); }
  if (name === "generate") setTimeout(() => { renderSongCard(); renderResults(); }, 0);
}

function updateEditorAvailability() {
  const song = state.songs.find((s) => s.id === state.selectedId);
  $("tab-edit").disabled = !(song && song.charts.length) && !state.editSongId;
}

function leaveEditor() {
  state.editSongId = null;
  state.editSlot = null;
  setView("generate");
  updateEditorAvailability();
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
}

// A chart of an opened simfile can have a timing of its own.
const chartTiming = (data) => new Timing(data.timing || state.detail.analysis.timing);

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
  else { field.setTiming(chartTiming(data)); renderEditorStats(data.report, data); }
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
  field.load({
    rows: data.rows, timing: chartTiming(data), report: data.report,
    color: info.hex, duration: detail.duration,
  });
  $("edit-meter").value = data.meter;
  $("edit-description").value = data.description || "";
  $("edit-credit").value = data.credit || detail.credit || "";
  fillTiming();
  renderChartTabs();
  renderEditorStats(data.report, data);
  drawTimeline();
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
  const colors = { XO: "#ff5fd2", FS: "#ffd60a", SS: "#ff8c1a", JK: "#ff5a6e", BR: "#3ddc84", DS: "#7fb3ff" };
  const theme = report.theme_tech || {};
  $("tech-grid").innerHTML = TECH_LABELS.map(([key, label]) => {
    const themed = key in theme ? `<small>(${theme[key]})</small>` : "";
    return `<div style="--tc:${colors[label]}"><b>${report.tech[key]}${themed}</b>${label}</div>`;
  }).join("");
  $("breakdown").textContent = stats.breakdown;
  const hex = slotInfo(state.editSlot).hex;
  drawDensity($("density"), report.nps, hex === "#f7f7f7" ? "#c7d4e4" : hex, 88);
  state.editNps = report.nps;
  drawTimeline();
}

function scheduleSave() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(saveEditedChart, 350);
}

function flushSave() {
  if (saveTimer) { clearTimeout(saveTimer); saveEditedChart(); }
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
      field.setReport(result.report);
      renderEditorStats(result.report, data);
      renderChartTabs();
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

function drawTimeline(second) {
  const canvas = $("timeline");
  const detail = state.detail;
  if (!detail || !detail.analysis || !field.active) return;
  const { ctx, width, height } = fitCanvas(canvas, 72);
  const duration = detail.duration;
  const analysis = detail.analysis;
  const timing = field.timing;
  for (const section of analysis.sections) {
    const a = timing.beatToSec(section.start_measure * 4) / duration * width;
    const b = timing.beatToSec(section.end_measure * 4) / duration * width;
    ctx.fillStyle = SECTION_COLORS[section.kind] || "#3f5f86";
    ctx.fillRect(a, 0, Math.max(1, b - a - 1), 4);
  }
  drawWaveform(ctx, analysis.waveform, 0, 6, width, height - 6, "rgba(98, 236, 255, 0.28)");
  const nps = state.editNps;
  if (nps && nps.length) {
    const peak = Math.max(...nps, 0.1);
    const hex = state.editSlot ? slotInfo(state.editSlot).hex : "#00c8de";
    ctx.fillStyle = `${hex === "#f7f7f7" ? "#c7d4e4" : hex}aa`;
    nps.forEach((value, i) => {
      const a = timing.beatToSec(i * 4) / duration * width;
      const b = timing.beatToSec((i + 1) * 4) / duration * width;
      const h = (value / peak) * (height - 8);
      ctx.fillRect(a, height - h, Math.max(1, b - a - 0.5), h);
    });
  }
  const now = second === undefined ? field.currentSecond() : second;
  const x = (now / duration) * width;
  ctx.fillStyle = "#ffffff";
  ctx.shadowColor = "#62ecff";
  ctx.shadowBlur = 8;
  ctx.fillRect(x - 1, 0, 2, height);
  ctx.shadowBlur = 0;
}

function bindEditor() {
  field = new Playfield($("playfield"), {
    onEdit: scheduleSave,
    onWarn: (message) => {
      const box = $("field-toast");
      box.textContent = message;
      box.hidden = false;
      clearTimeout(box.timer);
      box.timer = setTimeout(() => { box.hidden = true; }, 1800);
    },
    onPlayState: (playing) => { $("btn-play").textContent = playing ? "❚❚ Pause" : "▶ Lecture"; },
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
      };
    })(),
  });

  $("btn-play").addEventListener("click", () => field.toggle());
  $("btn-start").addEventListener("click", () => field.seekSecond(0));
  $("btn-back").addEventListener("click", () => field.moveBeats(-4));
  $("btn-forward").addEventListener("click", () => field.moveBeats(4));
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
  $("edit-meter").addEventListener("change", scheduleSave);
  $("edit-description").addEventListener("change", scheduleSave);
  $("edit-credit").addEventListener("change", async () => {
    const credit = $("edit-credit").value;
    // Generated charts share one credit; in an opened simfile, each has its own.
    if (state.detail.source === "simfile") {
      await postJson(`/api/songs/${state.editSongId}/metadata`, { credit, slot: state.editSlot });
      state.detail.chart_data[state.editSlot].credit = credit;
    } else {
      await postJson(`/api/songs/${state.editSongId}/metadata`, { credit });
    }
  });
  $("timeline").addEventListener("pointerdown", (e) => {
    const seek = (event) => {
      const rect = $("timeline").getBoundingClientRect();
      field.seekSecond(((event.clientX - rect.left) / rect.width) * state.detail.duration);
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

// ---------------------------------------------------------------- top-level actions
function bindActions() {
  for (const tab of document.querySelectorAll(".tab")) {
    tab.addEventListener("click", async () => {
      if (tab.disabled) return;
      if (tab.dataset.view === "edit" && !state.editSongId) {
        const song = state.songs.find((s) => s.id === state.selectedId);
        if (song && song.charts.length) {
          await openEditor(song.id, sortCharts(song.charts)[sortCharts(song.charts).length - 1].slot);
          return;
        }
      }
      setView(tab.dataset.view);
    });
  }
  $("btn-open-chart").addEventListener("click", async () => {
    const button = $("btn-open-chart");
    button.disabled = true;
    try {
      showOpened(await api("/api/charts/browse", { method: "POST" }));
      await refreshState(true);
    } catch (error) { toast(error.message, "error"); }
    button.disabled = false;
  });
  $("btn-generate").addEventListener("click", async () => {
    const ready = readySongs().map((s) => s.id);
    try {
      await postJson("/api/generate", { song_ids: ready, difficulties: requestPayload(), seed: Number($("seed").value) || 1 });
      state.scrollToResults = true;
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
    try { await postJson("/api/open_folder", { output_dir: $("output-dir").value.trim() }); }
    catch (error) { toast(`${error.message} (rien n'a encore été enregistré ici)`, "error"); }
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
bindEditor();
bindActions();
refreshEstimates();
refreshState(true);
window.__autostepper = { state, get field() { return field; }, openEditor, setView };
