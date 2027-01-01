"use strict";
const { language, messages, version, stage } = window.fxKitLocale;
const versionLabel = document.getElementById("app-version");
if (version) {
  setText(versionLabel, version);
  versionLabel.hidden = false;
}
const t = (text) => messages[text] ?? text;
const deviceOrder = new Intl.Collator(language, { sensitivity: "base" });
const deviceOptions = (devices) => [...devices]
  .sort((a, b) => Number(!!b.bypass) - Number(!!a.bypass) || deviceOrder.compare(t(a.label), t(b.label)))
  .map(({ id, label }) => [id, t(label)]);
const translateStatus = (text) => {
  if (!text) return "";
  if (Object.hasOwn(messages, text)) return t(text);
  if (text.endsWith(" · attesa Sync")) return text.slice(0, -"attesa Sync".length) + t("attesa Sync");
  const prefix = ["Ingresso audio: ", "Audio della scena mancante: "].find((item) => text.startsWith(item));
  return prefix ? t(prefix) + t(text.slice(prefix.length)) : text.split(" · ").map(t).join(" · ");
};
const languagePicker = document.getElementById("language");
languagePicker.value = language;
function openLanguage(code) {
  const url = new URL(location.href);
  url.searchParams.set("lang", code);
  location.replace(url);
}
languagePicker.addEventListener("change", () => {
  localStorage.setItem("fx-kit-language", languagePicker.value);
  openLanguage(languagePicker.value);
});
const preferredLanguage = localStorage.getItem("fx-kit-language");
if (!new URLSearchParams(location.search).has("lang") &&
    ["it", "en"].includes(preferredLanguage) && preferredLanguage !== language) {
  openLanguage(preferredLanguage);
}
const labels = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
while (labels.nextNode()) {
  const node = labels.currentNode;
  const label = node.data.trim();
  if (label && Object.hasOwn(messages, label)) node.data = node.data.replace(label, t(label));
}
for (const node of document.querySelectorAll("[aria-label], [title], [placeholder]")) {
  for (const attr of ["aria-label", "title", "placeholder"]) {
    const label = node.getAttribute(attr);
    if (label && Object.hasOwn(messages, label)) node.setAttribute(attr, t(label));
  }
}
let activeDialog = document.getElementById("modal");
const dialogTemplate = activeDialog.cloneNode(true);
const dialogStack = [];
let dialogSequence = 0;
const $ = (id) => id === "modal" ? activeDialog :
  id.startsWith("modal-") ? activeDialog.querySelector(`[data-dialog-part="${id}"]`) : document.getElementById(id);
const panelOptions = new URLSearchParams(location.search);
const panelKind = ["routing", "tuner", "parameters", "help"].includes(panelOptions.get("panel"))
  ? panelOptions.get("panel") : null;
document.body.classList.toggle("tool-window", !!panelKind);
// Routings needs no status strip: the engine's messages reach the main
// window's status bar.
document.body.classList.toggle("without-status", panelKind === "routing");
if (panelKind) document.querySelector(".status-bar").append($("status"));
// Stage view for a phone or tablet: the same panels as large tiles above the
// pedal, without settings. The engine imposes it on the phone's address.
const stageView = !panelKind && (!!stage || panelOptions.get("view") === "stage");
document.body.classList.toggle("stage-view", stageView);
if (stageView) setText(document.querySelector('.context-title[data-context="0"]'), "Master");
let panelInitialized = false;
const panelWindows = new Map();
const popupSizes = new Map([["routing", [1040, 760]], ["tuner", [480, 340]]]);
function openPanel(kind, values = {}) {
  const size = popupSizes.get(kind);
  if (panelKind || !size) return false;
  const url = new URL(location.href);
  url.searchParams.set("panel", kind);
  for (const [key, value] of Object.entries(values)) url.searchParams.set(key, value);
  url.hash = token;
  const name = "fx-kit-" + kind + "-" + Object.values(values).join("-");
  let child = panelWindows.get(name);
  if (!child || child.closed) {
    const [width, height] = size;
    child = window.open(url, name, `popup,width=${width},height=${height},resizable=yes,scrollbars=yes`);
    if (child) panelWindows.set(name, child);
    else notice(t("Consenti l’apertura delle finestre di FX-Kit nel browser."));
  }
  child?.focus();
  return true;
}
const make = (tag, text, cls) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
};
const button = (text, fn, cls, icon) => {
  const node = make("button", text, cls);
  node.type = "button";
  if (icon) node.dataset.icon = icon;
  node.addEventListener("click", fn);
  return node;
};
// Every line icon: stroked outline, optional solid shapes and a short text.
function lineIcon(cls, { line = "", solid = "", text = "" }, size = 24) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.classList.add("line-icon", cls);
  svg.setAttribute("viewBox", `0 0 ${size} ${size}`);
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  for (const [d, kind] of [[line, "line"], [solid, "solid"]]) {
    if (!d) continue;
    const path = document.createElementNS(svg.namespaceURI, "path");
    path.setAttribute("d", d);
    path.setAttribute("class", kind);
    svg.append(path);
  }
  if (text) {
    const label = document.createElementNS(svg.namespaceURI, "text");
    label.setAttribute("x", size / 2);
    label.setAttribute("y", size / 2);
    label.textContent = text;
    svg.append(label);
  }
  return svg;
}
const functionIcons = {
  play: { solid: "M7 4v16l13-8z" },
  pause: { solid: "M6 4h4v16H6zM14 4h4v16h-4z" },
  "play-pause": { solid: "M3 5v14l10-7zM15 5h2.5v14H15zM19.5 5H22v14h-2.5z" },
  stop: { solid: "M6 6h12v12H6z" },
  // Falling levels that end on the stop square.
  "stop-fade": { line: "M3 4v16M7.5 8v12M12 12v8", solid: "M15.5 14H22v6h-6.5z" },
  record: { line: "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18", solid: "M12 7.5a4.5 4.5 0 1 0 0 9a4.5 4.5 0 1 0 0-9" },
  "record-play": { solid: "M6 7.5a4.5 4.5 0 1 0 0 9a4.5 4.5 0 1 0 0-9M13 5v14l9-7z" },
  // A second layer recorded over the first one.
  overdub: { line: "M3 9.5L12 5l9 4.5l-9 4.5zM3 14.5l9 4.5l3.5-1.75M20 14.5v6M17 17.5h6" },
  undo: { line: "M8 4L3.5 8.5L8 13M4 8.5h10a5.5 5.5 0 0 1 0 11H9" },
  clear: { line: "M4 6.5h16M9 6.5V3.5h6v3M6 6.5l1 14h10l1-14M10 10.5v6M14 10.5v6" },
  save: { line: "M4 4h12l4 4v12H4zM8 4v5h7V4M8 20v-6h8v6" },
  // Metronome.
  sync: { line: "M9 3h6l4 18H5zM6.2 16h11.6M12 16l7.5-10" },
  restart: { line: "M5 12a7.5 7.5 0 1 0 2.5-5.6M4 3.5v5h5" },
  // Crossed sticks and the hit.
  fill: { line: "M4 21L16 9M20 21L8 9M12 2v3M5.5 4l1.8 2.2M18.5 4l-1.8 2.2" },
  drums: { line: "M3 10a9 3.5 0 1 0 18 0a9 3.5 0 1 0-18 0M3 10v7c0 2 4 3.5 9 3.5s9-1.5 9-3.5v-7M7.5 13v6.8M16.5 13v6.8M13 9.5L21 2.5" },
  // Jack plug.
  input: { line: "M2 12h4M6 8h7v8H6zM13 10h5v4h-5M18 10.7l4 1.3l-4 1.3" },
  // Faders.
  master: { line: "M5 3v7M5 15v6M12 3v2M12 10v11M19 3v10M19 18v3M2.5 12.5h5M9.5 7.5h5M16.5 15.5h5" },
  loop: { line: "M17 2l3.5 3.5L17 9M3.5 11V9A3.5 3.5 0 0 1 7 5.5h13M7 22l-3.5-3.5L7 15M20.5 13v2a3.5 3.5 0 0 1-3.5 3.5H4" },
  routing: { line: "M7 6h3c4 0 3 12 7 12M7 6h10M4.5 3.5a2.5 2.5 0 1 0 0 5a2.5 2.5 0 1 0 0-5M19.5 3.5a2.5 2.5 0 1 0 0 5a2.5 2.5 0 1 0 0-5M19.5 15.5a2.5 2.5 0 1 0 0 5a2.5 2.5 0 1 0 0-5" },
  effects: { line: "M10 3l2 6l6 2l-6 2l-2 6l-2-6l-6-2l6-2zM19 15v6M16 18h6" },
  power: { line: "M12 3v9M7 6.5a8 8 0 1 0 10 0" },
  // The sound jumps over the effect.
  bypass: { line: "M3 14a9 9 0 0 1 17.5-2.5M21 5.5v6h-6", solid: "M12 14.5a3 3 0 1 0 0 6a3 3 0 1 0 0-6" },
  next: { line: "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18M10 8l4 4l-4 4" },
  previous: { line: "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18M14 8l-4 4l4 4" },
  other: { line: "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18", solid: "M12 10a2 2 0 1 0 0 4a2 2 0 1 0 0-4" },
  // A file going into the tray, or out of it.
  import: { line: "M12 3v11M7.5 9.5L12 14l4.5-4.5M4 14.5V20h16v-5.5" },
  export: { line: "M12 14V3M7.5 7.5L12 3l4.5 4.5M4 14.5V20h16v-5.5" },
  none: { line: "M7 12h10" },
  // Tuning fork.
  tuner: { line: "M7.5 3v6.5a4.5 4.5 0 0 0 9 0V3M12 14v7" },
  card: { line: "M4 9.5h3.5L13 5v14l-5.5-4.5H4zM16.5 9a4.5 4.5 0 0 1 0 6M19 6.5a8 8 0 0 1 0 11" },
  phone: { line: "M7 2.5h10v19H7zM10.5 18.5h3" },
  info: { line: "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18M12 11v5.5", solid: "M12 6.8a.9.9 0 1 0 0 1.8a.9.9 0 1 0 0-1.8" },
  new: { line: "M6 3h8l5 5v13H6zM14 3v5h5M12.5 11.5v6M9.5 14.5h6" },
  open: { line: "M3 19V5h6l2 2.5h8V10M3 19l3-9h16l-3 9z" },
  window: { line: "M3 4.5h18v15H3zM3 9h18" },
  add: { line: "M12 4v16M4 12h16" },
  close: { line: "M5.5 5.5l13 13M18.5 5.5l-13 13" },
  confirm: { line: "M4 12.5l5.5 5.5L20 6.5" },
  link: { line: "M10 14a4 4 0 0 0 5.7 0l3.6-3.6a4 4 0 0 0-5.7-5.7L12 6.3M14 10a4 4 0 0 0-5.7 0l-3.6 3.6a4 4 0 0 0 5.7 5.7l1.6-1.6" },
  // Settings written to the pedalboard.
  program: { line: "M12 3v9M8 8.5l4 4l4-4M4 15.5h16v5H4z" },
  learn: { line: "M12 5a7 7 0 1 0 0 14a7 7 0 1 0 0-14M12 2v5M12 17v5M2 12h5M17 12h5" },
  matrix: { line: "M4 4h16v16H4zM4 9.3h16M4 14.7h16M9.3 4v16M14.7 4v16" },
};
// Buttons name their icon in data-icon and the style sheet draws it before the
// text, in its colour: texts and translations change without touching it.
function addIconRules(sheet) {
  for (const [name, { line = "", solid = "" }] of Object.entries(functionIcons)) {
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" stroke="#000" stroke-linecap="round" stroke-linejoin="round">` +
      `<path d="${line}" fill="none" stroke-width="2"/><path d="${solid}" stroke-width="1"/></svg>`;
    sheet.insertRule(`[data-icon="${name}"] { --icon: url("data:image/svg+xml,${encodeURIComponent(svg)}"); }`);
  }
}
// This script can run before the style sheet is ready, for instance when the
// page reloads in another language: the icons wait for it, the page does not.
const styleLink = document.querySelector('link[rel="stylesheet"]');
if (styleLink.sheet) addIconRules(styleLink.sheet);
else styleLink.addEventListener("load", () => addIconRules(styleLink.sheet), { once: true });
// Icon of each pedal command, by the engine's action names.
const actionIcons = {
  record: "record", record_in_place: "record", record_play: "record-play", restart: "restart",
  overdub: "overdub", undo: "undo", clear: "clear", save: "save",
  pause: "play-pause", pause_toggle: "pause", stop: "stop", stop_fade: "stop-fade",
  "master:start": "play", "master:pause": "pause", "master:stop": "stop-fade",
  "master:stop-now": "stop", "master:sync-toggle": "sync", "master:toggle": "play-pause",
  "drums:start": "play", "drums:pause": "pause", "drums:stop": "stop-fade",
  "drums:fill": "fill", "drums:sync-toggle": "sync", "drums:toggle": "play-pause",
  "routing:input-next": "next", "routing:input-previous": "previous", "routing:input-toggle": "play-pause",
  "editor:patch-next": "next", "editor:patch-previous": "previous",
  "editor:effect-next": "next", "editor:effect-previous": "previous",
  "editor:channel-next": "next", "editor:toggle": "power",
  "editor:active": "power", "editor:bypass": "bypass",
};
const contextIcons = { 0: "master", drums: "drums", editor: "input", routing: "routing" };
function gestureIcon(binding) {
  let name = "none", text = "";
  if (binding.available && ["next", "previous"].includes(binding.action)) {
    // D shows the section it opens; a loop carries its number.
    const target = catalog.contexts.find(item => item.label === binding.label)?.id;
    const loop = typeof target === "number" && target > 0;
    name = loop ? "loop" : contextIcons[target] || "other";
    if (loop) text = String(target);
  } else if (binding.available) name = actionIcons[binding.commands[0]?.action] || "other";
  const icon = lineIcon("gesture-icon", { ...functionIcons[name], text });
  icon.dataset.icon = name;
  return icon;
}
function selectedEffect() {
  const { effects, effect_slot } = state.effects.state;
  return effects?.find(effect => effect.slot === effect_slot);
}
function contextLabel(context) {
  return t(catalog.contexts.find(item => item.id === context)?.label || "Loop");
}
function patchSelectionAvailable(deviceProfile, effects) {
  return deviceProfile?.patch_selector !== false &&
    (effects.patch_count ?? effects.patches?.length ?? 0) > 1;
}
// C on the input's effects: bypass and, held, On/Off with Carla; the other
// processors have On/Off alone.
function effectGesture(binding) {
  const action = binding.commands[0]?.action, both = !!state.effects.state.editable;
  if (action?.startsWith("editor:parameter:")) {
    const effect = selectedEffect();
    const name = action.slice("editor:parameter:".length);
    const available = !!effect?.enabled && effect.switches?.filter(key => key === name).length === 1;
    return { ...binding, available, label: name };
  }
  if (action === "editor:toggle" && both)
    return { ...binding, label: "Bypass", commands: [{ ...binding.commands[0], action: "editor:bypass" }] };
  return action === "editor:active" && !both ? { ...binding, available: false } : binding;
}
const gestureKinds = ["Breve", "Lungo", "Doppio"];
const gestureRow = binding => binding.double ? 2 : binding.held ? 1 : 0;
function renderChocolate(context) {
  const legend = $("chocolate-legend");
  const gestures = (catalog?.chocolate?.find(item => item.context === context)?.gestures || []).map(effectGesture);
  setText($("chocolate-context"), contextLabel(context));
  const key = JSON.stringify([context, gestures]);
  if (legend.dataset.bindings !== key) {
    legend.setAttribute("aria-label", "Chocolate · " + contextLabel(context));
    legend.dataset.bindings = key;
    // Groups and buttons are kept and updated in place: rebuilding the whole
    // legend on every D made WebKitGTK repaint the bar for a frame.
    if (!legend.children.length) {
      const headings = make("div", undefined, "chocolate-rows");
      headings.setAttribute("aria-hidden", "true"); // Each button includes its row in the accessible name.
      headings.append(...gestureKinds.map(kind => make("strong", t(kind))));
      legend.replaceChildren(headings, ...[..."ABCD"].map(letter => {
        const group = make("div", undefined, "chocolate-pedal");
        group.dataset.letter = letter;
        group.setAttribute("role", "group");
        group.setAttribute("aria-label", "Chocolate " + letter);
        group.append(make("strong", letter, "chocolate-letter"));
        return group;
      }));
    }
    for (const group of legend.querySelectorAll(".chocolate-pedal")) {
      const bindings = gestures.filter(binding => binding.letter === group.dataset.letter)
        .sort((a, b) => gestureRow(a) - gestureRow(b));
      const controls = [...group.querySelectorAll("button")];
      while (controls.length > bindings.length) controls.pop().remove();
      bindings.forEach((binding, index) => {
        let control = controls[index];
        if (!control) {
          control = button(undefined, () => {
            const current = control.binding;
            const execute = async () => {
              if (await command({ kind: "chocolate", context: control.context, letter: current.letter, held: current.held, double: !!current.double })) closeDialog();
            };
            if (current.commands.some(item => item.action === "clear"))
              confirmDialog(t("Cancellare il loop ") + control.context + "?", t("La registrazione corrente verrà cancellata."), execute);
            else execute();
          });
          control.append(gestureIcon(binding), make("span"));
          group.append(control);
        }
        control.binding = binding;
        control.context = context;
        control.dataset.pedal = binding.letter.toLowerCase() + (binding.double ? "-double" : binding.held ? "-long" : "-short");
        control.dataset.available = String(binding.available);
        const kind = t(gestureKinds[gestureRow(binding)]);
        const gesture = `${binding.letter} · ${kind}`;
        const label = t(binding.available ? binding.label : "Non assegnato");
        const [icon, span] = control.children;
        const drawn = gestureIcon(binding);
        if (!icon.isEqualNode(drawn)) icon.replaceWith(drawn);
        setText(span, label);
        control.title = `${gesture} · ${label}`;
        control.setAttribute("aria-label", control.title);
      });
    }
  }
  const lit = state.connections.pedal_pressed || [];
  for (const control of legend.querySelectorAll("button")) {
    const commands = control.binding.commands;
    control.classList.toggle("pedal-pressed", lit.some(item =>
      item.letter === control.binding.letter && item.held === control.binding.held && !!item.double === !!control.binding.double));
    control.disabled = enginePhase !== "running" || !control.binding.available || commands.some(item => {
      if (typeof item.target === "number" && item.target > 0) {
        const loop = state.loops[item.target - 1];
        return !loop?.ready || (item.action === "undo" && !loop.can_undo_dub);
      }
      if (item.action.startsWith("editor:")) {
        const fx = state.effects;
        const profile = catalog.devices.find(device => device.id === fx.device);
        return !fx.state.connected || !!fx.pending ||
          (["editor:toggle", "editor:bypass"].includes(item.action) && selectedEffect()?.toggle_available === false) ||
          (item.action === "editor:active" && !selectedEffect()) ||
          (item.action.startsWith("editor:patch-") && !patchSelectionAvailable(profile, fx.state)) ||
          (item.action.startsWith("editor:effect-") && !(fx.state.effect_count > 1));
      }
      return false;
    });
    const lamp = { "editor:toggle": "enabled", "editor:active": "active", "editor:bypass": "bypassed" }[commands[0]?.action];
    if (lamp && control.binding.available) pressed(control, !!selectedEffect()?.[lamp]);
    else control.removeAttribute("aria-pressed");
  }
}

const fixed = (value) => Number(value || 0).toFixed(2);
const maxGainDb = 6;
const periodFormat = new Intl.NumberFormat(language, { maximumFractionDigits: 2 });
function renderJackTiming(timing) {
  const output = $("jack-timing");
  const frames = timing?.buffer_size ?? timing?.buffer_frames;
  const rate = timing?.sample_rate;
  const known = frames > 0 && rate > 0;
  const period = known ? periodFormat.format(1000 * frames / rate) : "";
  const kilohertz = known ? periodFormat.format(rate / 1000) : "";
  setText(output, known ? `JACK ${frames} · ${period} ms · ${kilohertz} kHz` : "");
  output.title = (known ? `${frames} frame · ${period} ${t("ms/periodo")} · ${kilohertz} kHz. ` : "") +
    t("Durata di un periodo JACK. La latenza audio totale richiede una misura separata.");
}
let token =
  location.hash.slice(1) || localStorage.getItem("fx-kit-token") ||
  sessionStorage.getItem("fx-kit-token") || "";
if (token) {
  sessionStorage.setItem("fx-kit-token", token);
  localStorage.setItem("fx-kit-token", token);
}
history.replaceState(null, "", location.pathname + location.search);
let catalog,
  state,
  connected = false,
  modalKind = null,
  effectKey = "",
  sceneKey = "",
  localNoticeUntil = 0,
  enginePhase = null;
// getRandomValues also works when the kit is opened over HTTP on the LAN.
const tunerClient = Array.from(crypto.getRandomValues(new Uint8Array(16)),
  byte => byte.toString(16).padStart(2, "0")).join("");
const loopViews = [],
  cycles = [];
// Name, authors and licence of everything FX-Kit is built on, by group.
const credits = [
  ["Audio e MIDI", [
    ["JACK2", "Stéphane Letz, Paul Davis, Grame", "GPL-2.0+ / LGPL-2.1+"],
    ["SooperLooper", "Jesse Chappell; sooperlooper-mods: abarker", "GPL-2.0+"],
    ["Carla", "Filipe Coelho (falkTX)", "GPL-2.0+"],
    ["Guitarix", "Hermann Meyer, Andreas Degert", "GPL-2.0+"],
    ["zita-ajbridge", "Fons Adriaensen", "GPL-3.0+"],
    ["a2jmidid", "Nedko Arnaudov, Dmitry Baikov", "GPL-2.0"],
    ["ALSA", "ALSA Project", "LGPL-2.1+ / GPL-2.0+"],
    ["GStreamer, FFmpeg", "GStreamer, FFmpeg", "LGPL-2.1+"],
    ["liblo", "Steve Harris, Stephen Sinclair", "LGPL-2.1+"],
    ["libsndfile", "Erik de Castro Lopo", "LGPL-2.1+"],
    ["libsamplerate", "Erik de Castro Lopo", "BSD-2-Clause"],
    ["Rubber Band", "Chris Cannam, Particular Programs", "GPL-2.0+"],
    ["FFTW", "Matteo Frigo, Steven G. Johnson", "GPL-2.0+"],
  ]],
  ["Interfaccia e sistema", [
    ["Rust", "The Rust Project", "MIT / Apache-2.0"],
    ["GTK", "GNOME", "LGPL-2.1+"],
    ["WebKitGTK", "WebKit, Igalia, Apple", "LGPL-2.1+ / BSD"],
    ["wmctrl", "Tomas Styblo", "GPL-2.0+"],
    ["libxml2", "Daniel Veillard", "MIT"],
    ["libsigc++", "libsigc++", "LGPL-2.1+"],
    ["Cygwin, bash (Windows)", "Red Hat, Cygwin, GNU", "LGPL-3.0+ / GPL-3.0+"],
    ["QjackCtl (Windows)", "Rui Nuno Capela", "GPL-2.0+"],
    ["Qt, PyQt5, Python (Windows)", "The Qt Company, Riverbank, PSF", "LGPL-3.0 / GPL-3.0 / PSF"],
  ]],
  ["Librerie Rust", [
    ["anyhow, serde, serde_json, clap, reqwest, rustls, regex, uuid, tempfile, flate2, crc32fast, libc, getrandom, crossbeam", "", "MIT / Apache-2.0"],
    ["rustfft, rtrb, tiny_http, alsa, signal-hook, ctrlc, oxttl, oxrdf, windows-sys", "", "MIT / Apache-2.0"],
    ["jack, gtk4-rs, quick-xml, zip, midir, objc2, qrcodegen, uds_windows", "", "MIT"],
    ["symphonia", "", "MPL-2.0"],
    ["libloading", "", "ISC"],
  ]],
  ["Suoni e ritmi della batteria", [
    ["IntervalsMaster", "", "GPL-3.0"],
    ["AVL Drumkits", "Glen MacArthur", "CC BY-SA 3.0"],
    ["Salamander Drumkit", "Alexander Holm; kinwie, Jesse Chappell", "CC BY-SA 3.0"],
    ["FluidR3", "Frank Wen", "MIT"],
  ]],
  ["Protocolli delle pedaliere", [
    ["SonicMaster (Pocket Master)", "Andrii Klaptsov", "MIT"],
    ["pocket-master-mcp", "", "MIT"],
    ["Zoom G Series", "cwoodard1121", "MIT"],
    ["mvave-chocolate-sysex", "cbix", ""],
  ]],
];
function creditsContent() {
  const list = make("div", undefined, "credits");
  for (const [title, items] of credits) {
    const rows = make("ul");
    for (const [name, authors, licence] of items) {
      const row = make("li");
      row.append(make("strong", name), make("span", authors), make("small", licence));
      rows.append(row);
    }
    list.append(make("h3", t(title)), rows);
  }
  const logo = make("img", undefined, "brand-logo");
  Object.assign(logo, { src: "/studiorizzi-logo.png", width: 420, height: 104, alt: "Studio Rizzi" });
  return [
    logo,
    make("p", `FX-Kit${version ? " " + version : ""} · ${t("Sviluppatore")}: Guido Rizzi, studiorizzi.net`),
    make("p", t("FX-Kit è software open source, con licenza GNU GPL versione 3 o successiva. Codice sorgente:") + " github.com/somotechsrl/FX-Kit"),
    make("p", t("Usa questi programmi, librerie e suoni, ciascuno con la propria licenza. Grazie ai loro autori.") + " " +
      t("I testi delle licenze sono nella cartella «licenses» installata con FX-Kit.")),
    list,
  ];
}
const helpers = {
  credits: [t("Crediti"), creditsContent],
  drums: [
    t("Batteria"),
    t("Il suono è generato dal motore locale. Sync, nel Master Loop Control, usa il clock audio per allineare batteria e loop. Kit, genere e groove cambiano la selezione; il nuovo groove si avvia con Start. Chocolate: A Start, B Sync On/Off, B lungo Fill alla battuta successiva, C Pause On/Off, C lungo Stop con fade. Il volume agisce anche durante la riproduzione."),
  ],
  master: [
    "Master Loop Control",
    t("Play avvia la performance e, anche in pausa, riparte dalla battuta. B commuta Sync On/Off. C breve mette in pausa e riprende dallo stesso punto, all’istante; C lungo ferma con la sfumatura Fade. I salvataggi conservano tracce WAV, batteria e impostazioni degli effetti supportati. Ferma il Master prima di caricare. Nuovo azzera tutti i loop correnti dopo la conferma. I routings correnti restano invariati durante salvataggio e caricamento. I pulsanti B (batteria) e L1…L6 scelgono le parti che Play avvia; mentre il Master suona, accendere un pulsante avvia la parte alla battuta successiva e spegnerlo la ferma subito. Lo stato dei loop non cambia i pulsanti, che sono salvati con il loop."),
  ],
  effects: [
    t("Elaborazione ingresso"),
    t("Ogni ingresso acceso nei Routings ha la sua scheda con i propri effetti PRE; suonano tutti insieme e M ne silenzia uno. La scheda selezionata riceve i comandi del pannello e del Chocolate: A passa all’ingresso successivo, A lungo Mute. On/Off spegne gli effetti di Guitarix e Carla: l’ingresso passa diretto senza usare CPU. Zoom G Series e Pocket Master servono un solo ingresso alla volta. Gli ingressi spenti conservano le impostazioni e non consumano CPU né memoria.") + " " + t("Con Carla la catena si compone qui: Aggiungi effetto inserisce un plug-in installato sul PC che esegue FX-Kit, il cestino lo rimuove e Annulla rimozione lo riporta con le sue regolazioni. Trascina una scheda per spostarla (con il dito tienila premuta un istante) oppure usa Alt e le frecce. Il primo pulsante accende o spegne il plug-in: spento, la catena resta muta. Il secondo è il bypass: il suono passa senza quell’effetto. La catena si salva da sola.") + " " + t("Seleziona un dispositivo e una patch. Premi il nome di un effetto per i parametri. La barra Chocolate seleziona gli effetti e ne cambia lo stato On/Off; con Carla C breve è Bypass e C lungo On/Off. Le modifiche vengono validate e rilette dal dispositivo. Gli editor originali si aprono sul desktop del PC che esegue FX-Kit. Non vengono inviati comandi di salvataggio dei preset alle pedaliere."),
  ],
  loop: [
    "Loop",
    t("Pan L/R sposta il loop a sinistra o destra; il centro C conserva lo stereo originale. Trascinando vicino al centro il knob scatta su C; doppio clic ripristina C. REC/PLAY registra un loop vuoto, chiude REC oppure riavvia una registrazione esistente. DUB aggiunge una sovraincisione; Undo annulla l’ultimo DUB. Clear cancella. C breve mette in pausa e riprende dallo stesso punto, all’istante e fuori battuta; REC/PLAY riparte dalla battuta. C lungo ferma con la sfumatura Fade del Master. Chocolate: A REC/PLAY, A lungo Clear, B DUB, B lungo Undo, C Pause On/Off, C lungo Stop con fade; D cambia contesto."),
  ],
  chocolateSetup: [
    t("Pedaliera"),
    t("Doppio: premi due volte entro 250 ms oppure tocca una volta la terza fila. In Elaborazione ingresso, C doppio avvia o ferma Esercizio sul plugin attivo. Solo i tasti con doppio comando attendono la seconda pressione.") + " " +
    t("Il selettore sceglie il dispositivo MIDI usato come pedaliera. Automatica usa il Chocolate con A–D = CC80–83. Con un altro dispositivo, Learn associa A, B, C e D ai suoi tasti: premi Learn accanto alla lettera, poi il tasto sulla pedaliera entro 15 secondi. Sono riconosciuti Control Change, Program Change e note. Il Program Change non segnala il rilascio: per quei tasti è disponibile solo la pressione breve. La mappa è salvata per ogni dispositivo; Mappa predefinita torna a CC80–83.") + " " +
    t("Per le pedaliere con più tasti e senza rilascio, A lungo … D lungo assegnano a un tasto libero la funzione lunga della lettera.") + " " +
    t("Programma scrive nel Chocolate USB standard (SINCO, modalità U) il profilo FX-Kit: modo Custom CC, canale 1, A–D = CC80–83 momentanei. Prima di scrivere legge e salva le impostazioni attuali; la prima copia resta come originale. Ogni campo viene verificato con una rilettura. Ripristina riscrive le impostazioni originali. Durante la programmazione i tasti del Chocolate sono ignorati. Chocolate Plus e Bluetooth non sono supportati."),
  ],
  loopAudio: [
    t("Audio loop"),
    t("Importa ed esporta solo l’audio di un loop, senza scene né impostazioni. Il loop segue il pannello selezionato. Importa accetta WAV, FLAC, OGG, Opus, MP3 e AIFF: l’audio viene convertito alla frequenza di JACK e, con Sync attivo, troncato a battute intere come una registrazione REC Sync (almeno una battuta); se all’ultima battuta mancano pochi istanti viene completata con silenzio. Ferma il loop prima di importare: resta in pausa, pronto per REC/PLAY. Esporta salva il loop nel formato scelto."),
  ],
  routing: [
    "Routings",
    t("Scegli un ingresso e un’uscita; premi la selezione attiva per disattivarla. Monitor collega il segnale live al mix. Il volume è conservato per ogni destinazione. Master Out somma loop, batteria, Monitor e ciò che gli colleghi nella Matrice JACK, per esempio l’audio del PC, e lo manda a tutte le uscite accese, col proprio volume. Le altre applicazioni audio mantengono i propri collegamenti."),
  ],
};
function notice(text) {
  setText($("status"), text);
  localNoticeUntil = Date.now() + 5000;
}
async function api(path, payload) {
  const response = await fetch("/api/" + path, {
    method: payload === undefined ? "GET" : "POST",
    keepalive: payload !== undefined,
    headers: {
      Authorization: "Bearer " + token,
      ...(payload === undefined ? {} : { "Content-Type": "application/json" }),
    },
    ...(payload === undefined ? {} : { body: JSON.stringify(payload) }),
  });
  const data = await response.json();
  if (!response.ok) throw Error(translateStatus(data.error) || t("Il motore non risponde"));
  return data;
}
async function command(payload) {
  if (payload.kind === "scene") payload = { name: "", confirmed: false, ...payload };
  try {
    await api("command", payload);
    return true;
  } catch (error) {
    notice(error.message);
    return false;
  }
}
function wireDialog(dialog) {
  dialog.querySelector('[data-dialog-part="modal-close"]').onclick = closeDialog;
  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    closeDialog();
  });
}
function showDialog(title, kind, nested = false, ...content) {
  pendingParameters = null;
  if (parameterSession && kind !== "parameters") { parameterSession.close(); parameterSession = null; }
  if (nested) {
    dialogStack.push({ dialog: activeDialog, kind: modalKind });
    activeDialog = dialogTemplate.cloneNode(true);
    activeDialog.id = "detail-dialog-" + ++dialogSequence;
    for (const node of activeDialog.querySelectorAll("[id]")) node.id = activeDialog.id + "-" + node.id;
    activeDialog.setAttribute("aria-labelledby", activeDialog.querySelector("h2").id);
    document.body.append(activeDialog);
    wireDialog(activeDialog);
  }
  modalKind = kind;
  setText($("modal-title"), title);
  $("modal-body").replaceChildren(...content);
  if (!activeDialog.open) {
    if (panelKind === kind && popupSizes.has(kind) && !dialogStack.length) activeDialog.show();
    else activeDialog.showModal();
  }
  if (panelKind && !dialogStack.length) document.title = title + " · FX-Kit";
}
function closeDialog() {
  pendingParameters = null;
  if (parameterSession) { parameterSession.close(); parameterSession = null; }
  if (modalKind === "tuner") command({ kind: "tuner", client: tunerClient, enabled: false });
  if (modalKind === "pedal-learn" && lastPedal?.learning) command({ kind: "pedal-learn", letter: "" });
  activeDialog.close();
  if (dialogStack.length) {
    activeDialog.remove();
    const parent = dialogStack.pop();
    activeDialog = parent.dialog;
    modalKind = parent.kind;
    return;
  }
  modalKind = null;
  if (panelKind) window.close();
}
wireDialog(activeDialog);
document
  .querySelectorAll("[data-help]")
  .forEach((node) => (node.onclick = () => info(node.dataset.help)));
function info(key) {
  if (openPanel("help", { help: key })) return;
  const [title, text] = helpers[key];
  showDialog(title, "help");
  $("modal-body").append(...(typeof text === "function" ? text() : [make("p", text)]));
}
document
  .querySelectorAll("[data-context]")
  .forEach(
    (node) =>
      (node.onclick = () =>
        command({ kind: "context", context: context(node.dataset.context) })),
  );
function context(value) {
  return /^\d+$/.test(value) ? Number(value) : value;
}
function options(select, items, selected) {
  const focused = document.activeElement === select;
  const key = JSON.stringify(items);
  if (select.dataset.options !== key) {
    select.replaceChildren(
      ...items.map(([value, label, disabled]) => {
        const option = make("option", label);
        option.value = value;
        option.disabled = !!disabled;
        return option;
      }),
    );
    select.dataset.options = key;
  }
  if (!focused && selected !== undefined) select.value = String(selected);
}
function syncValue(node, value) {
  if (document.activeElement !== node) node.value = value;
}
/** Writes a text only when it changes. Rewriting it replaces the text node,
 * and WebKit drops a click whose mousedown landed on the replaced node: the
 * state refresh every 150 ms made buttons need several clicks. */
function setText(node, value) {
  const text = String(value ?? "");
  if (node.textContent !== text) node.textContent = text;
}
function pressed(node, value) {
  node.setAttribute("aria-pressed", String(!!value));
}
function cycle(node, data) {
  const length = Number(data.loop_seconds || 0),
    position = Number(data.loop_pos || 0);
  node._cycle = {
    length,
    position,
    at: performance.now(),
    moving: data.ready && [4, 5].includes(data.state),
    code: data.state,
    ready: data.ready,
  };
}
function animate(now) {
  for (const node of cycles) {
    const data = node._cycle || {};
    let position = data.position || 0;
    if (data.moving && connected && data.length && now - data.at < 1200)
      position = (position + (now - data.at) / 1000) % data.length;
    node.style.setProperty(
      "--progress",
      String(data.length ? Math.min(1, position / data.length) : 0),
    );
  }
  requestAnimationFrame(animate);
}
cycles.push($("master-cycle"));
if (!panelKind) requestAnimationFrame(animate);
for (const key of ["kit", "pattern", "tempo", "bars", "intro", "fills"])
  $(key).onchange = () =>
    command({
      kind: "drum-settings",
      settings: {
        [key]: ["kit", "pattern"].includes(key)
          ? $(key).value
          : Number($(key).value),
      },
    });
$("genre").onchange = () => {
  const pattern = Object.entries(catalog.patterns).find(
    ([, v]) => v.genre === $("genre").value,
  );
  if (pattern)
    command({ kind: "drum-settings", settings: { pattern: pattern[0] } });
};
$("sync").onclick = () =>
  command({
    kind: "drum-settings",
    settings: { quantized: !state?.drums.settings.quantized },
  });
// Buttons B, L1…L6 of the Master Loop Control: the parts the Master Play
// starts. While the Master plays they start a part at the next bar or stop it.
function renderMasterParts(settings, loops) {
  const box = $("master-parts");
  if (box.childElementCount !== loops.length + 1) {
    box.replaceChildren(...["B", ...loops.map((_, i) => `L${i + 1}`)].map((label, part) => {
      const node = button(label, () => command({
        kind: "master-part", part, enabled: node.getAttribute("aria-pressed") !== "true",
      }), "master-part");
      node.setAttribute("aria-label", part ? `${t("Loop")} ${part}` : t("Batteria"));
      return node;
    }));
  }
  [...box.children].forEach((node, part) => pressed(node,
    part ? !(settings.master_loops_off || []).includes(part) : settings.master_drums !== false));
}
// The drum volume, shared by the drum panel and its box in the Routings.
function drumVolumeKnob(db = -18) {
  return volumeKnob({
    db, label: t("Batteria"), min: -40, mute: false,
    payload: db => ({ kind: "drum-settings", settings: { db } }),
  });
}
const drumVolume = drumVolumeKnob();
$("drum-volume").append(drumVolume.box);
$("fade").onchange = () =>
  command({
    kind: "drum-settings",
    settings: { stop_fade_seconds: Number($("fade").value) },
  });
$("device").onchange = () =>
  command({ kind: "device", device: $("device").value });
$("patch").onchange = () =>
  command({
    kind: "effect",
    command: { op: "patch-select", number: Number($("patch").value) },
  });
$("native-editor").onclick = () => command({ kind: "native-editor" });
$("patch-save").onclick = () =>
  command({ kind: "effect", command: { op: "patch-save" } });
// One tab for each input switched on in the routings: all of them play, the
// selected one receives the controls of the Input panel and of the Chocolate.
const channelName = (channel, index) =>
  channel?.name || (channel?.input_label ? t(channel.input_label) : t("Ingresso ") + (index + 1));
const selectedChannel = () => state?.selected_channel ?? 0;
// Hysteresis: a noise floor near the threshold must not make the dot flicker.
const channelSignalOn = new Map();
function channelSignal(channel, index) {
  if (channel.muted) return ["muted", t("Muto")];
  const level = channel.peak_db ?? -120;
  const on = level > (channelSignalOn.get(index) ? -48 : -40);
  channelSignalOn.set(index, on);
  return on ? ["signal", t("Segnale")] : ["quiet", t("Silenzio")];
}
let channelKey = "";
function renderChannels(data) {
  const channels = data.channels || [];
  const selected = data.selected_channel ?? 0;
  const key = JSON.stringify([channels.map((c) => [c.name, c.muted, c.device, c.input_label, c.pre_off, c.active]),
    selected]);
  const tabs = $("channel-tabs");
  if (key !== channelKey) {
    channelKey = key;
    const active = channels.map((channel, index) => [channel, index]).filter(([channel]) => channel.active);
    // With no input on, the effect chain below says so.
    tabs.replaceChildren(...active.map(([channel, index]) => {
      const tab = make("div", undefined, "channel-tab" + (index === selected ? " selected" : ""));
      const pick = make("button", undefined, "channel-pick");
      pick.type = "button";
      pick.setAttribute("role", "tab");
      pick.setAttribute("aria-selected", String(index === selected));
      pick.onclick = () => command({ kind: "channel-select", channel: index });
      const meter = make("span", undefined, "channel-meter");
      meter.append(make("span", undefined, "channel-meter-fill"));
      pick.append(make("span", undefined, "channel-dot"), make("span", channelName(channel, index), "channel-label"), meter);
      tab.dataset.channel = String(index);
      tab.append(pick);
      return tab;
    }));
    drawInputLink();
  }
  tabs.querySelectorAll(".channel-tab").forEach((tab) => {
    const index = Number(tab.dataset.channel);
    const channel = channels[index];
    if (!channel) return;
    const [kind, text] = channelSignal(channel, index);
    tab.dataset.signal = kind;
    const description = [channelName(channel, index), t(channel.input_label || "Nessun ingresso"),
      channelEffects(channel), text].join(" · ");
    const pick = tab.querySelector(".channel-pick");
    pick.title = description;
    pick.setAttribute("aria-label", description);
    const level = channel.muted ? 0 : Math.min(1, Math.max(0, ((channel.peak_db ?? -120) + 60) / 60));
    tab.querySelector(".channel-meter-fill").style.width = (100 * level).toFixed(0) + "%";
  });
  const current = channels[selected] || {};
  const name = $("channel-name");
  name.disabled = !current.active;
  if (document.activeElement !== name) {
    name.value = current.name || "";
    name.placeholder = current.input_label ? t(current.input_label) : channelName(null, selected);
  }
  const device = catalog.devices.find((item) => item.id === current.device);
  const preSwitch = $("channel-pre");
  preSwitch.disabled = !device?.switchable || !current.active;
  setText(preSwitch, device?.switchable && current.pre_off ? "Off" : "On");
  pressed(preSwitch, !!device?.switchable && !current.pre_off);
  preSwitch.title = device?.switchable ? t("Effetti PRE On/Off: spenti, l’ingresso passa diretto")
    : t("Gli effetti di questo dispositivo non si spengono da FX-Kit");
  renderChannelVolume(current, selected);
}
// No active effect: the input passes straight (bypass).
function channelBypassed(channel) {
  const device = catalog.devices.find((item) => item.id === channel?.device);
  return !!channel && (!!device?.bypass || (!!device?.switchable && channel.pre_off));
}
function channelEffects(channel) {
  const device = catalog.devices.find((item) => item.id === channel.device);
  return channelBypassed(channel) ? "Bypass" : t(device?.label || channel.device);
}
$("channel-name").onchange = () =>
  command({ kind: "channel-rename", channel: selectedChannel(), name: $("channel-name").value });
// Volume after the PRE effects of the selected input: the same control sits on
// each PRE in the Routings.
function channelVolumeKnob(index, channel) {
  return volumeKnob({
    db: channel?.db ?? 0, label: channelName(channel, index) + " · " + t("Effetti PRE"), step: 0.1,
    active: !!channel?.active,
    payload: db => ({ kind: "channel-volume", channel: index, db }),
  });
}
let channelVolume = null;
function renderChannelVolume(current, selected) {
  if (channelVolume?.index !== selected) {
    channelVolume = { index: selected, ...channelVolumeKnob(selected, current) };
    $("channel-volume").replaceChildren(channelVolume.box);
  }
  channelVolume.knob.disabled = !current.active;
  channelVolume.sync(current.db ?? 0);
  channelVolume.peak(current.muted ? -60 : current.peak_db);
}
$("channel-pre").onclick = () => {
  const channel = state?.channels?.[selectedChannel()];
  if (channel) command({ kind: "channel-pre", channel: selectedChannel(), enabled: !!channel.pre_off });
};
$("carla-project").onclick = () => pickCarlaProject();
$("carla-save").onclick = () => saveCarlaProject();
let carlaProjectBusy = false;
function pickCarlaProject() {
  const chooser = $("carla-project-file");
  chooser.value = "";
  chooser.onchange = () => {
    const file = chooser.files[0];
    if (file) void loadCarlaProject(file);
  };
  chooser.click();
}
async function loadCarlaProject(file) {
  if (carlaProjectBusy) return;
  if (!file.name.toLowerCase().endsWith(".carxp")) {
    notice(t("Scegli un progetto Carla (.carxp)"));
    return;
  }
  carlaProjectBusy = true;
  notice(t("Caricamento progetto Carla…"));
  try {
    const response = await fetch("/api/carla/project/pre", {
      method: "POST",
      headers: { Authorization: "Bearer " + token, "Content-Type": "application/octet-stream" },
      body: file,
    });
    if (!response.ok) throw Error(translateStatus((await response.json()).error));
    notice(t("Progetto Carla caricato") + " · " + file.name);
  } catch (error) {
    notice(error.message);
  } finally {
    carlaProjectBusy = false;
  }
}
function chooseExportDestination(filename, description, extension) {
  return window.showSaveFilePicker?.({ suggestedName: filename,
    types: [{ description, accept: { "application/octet-stream": [extension] } }] });
}
async function saveDownload(blob, filename, destination) {
  if (destination) {
    const output = await destination.createWritable();
    try { await output.write(blob); await output.close(); }
    catch (error) { await output.abort().catch(() => {}); throw error; }
    return;
  }
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url; link.download = filename;
  document.body.append(link); link.click(); link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}
async function saveCarlaProject() {
  if (carlaProjectBusy) return;
  carlaProjectBusy = true;
  const filename = "carla-pre.carxp";
  try {
    const destination = await chooseExportDestination(filename, t("Progetto Carla"), ".carxp");
    notice(t("Salvataggio progetto Carla…"));
    const response = await fetch("/api/carla/project/pre", {
      headers: { Authorization: "Bearer " + token },
    });
    if (!response.ok) throw Error(translateStatus((await response.json()).error));
    await saveDownload(await response.blob(), filename, destination);
    notice(t(destination ? "Progetto Carla salvato" : "Progetto Carla pronto per il download") +
      " · " + (destination?.name || filename));
  } catch (error) {
    if (error.name !== "AbortError") notice(error.message);
  } finally {
    carlaProjectBusy = false;
  }
}
function syncCarlaProjects(owner, effects, ...controls) {
  for (const control of controls) {
    control.hidden = owner.device !== "carla";
    control.disabled = carlaProjectBusy || owner.busy || !effects?.connected;
  }
}
let sceneTransferBusy = false;
// The list always holds every saved loop; the name is also free for a new save.
function syncSceneList() {
  const name = $("scene-name").value.trim();
  $("scene-list").value = state?.scenes.some((s) => s.name === name) ? name : "";
}
function setSceneName(name) {
  $("scene-name").value = name;
  syncSceneList();
}
$("scene-list").onchange = () => {
  if ($("scene-list").value) setSceneName($("scene-list").value);
};
$("scene-name").oninput = syncSceneList;
async function transferScene(action, file) {
  if (sceneTransferBusy) return;
  const filename = state?.scenes.find(s => s.name === $("scene-name").value.trim())?.export_name || "master-loop.fxloop";
  let destination;
  if (action === "export") {
    try {
      destination = await chooseExportDestination(filename, "FX-Kit Master Loop", ".fxloop");
    } catch (error) {
      if (error.name !== "AbortError") notice(error.message);
      return;
    }
  }
  sceneTransferBusy = true;
  for (const node of $("scene-actions").children) node.disabled = true;
  notice(t(action === "import" ? "Importazione loop…" : "Esportazione loop…"));
  try {
    const response = await fetch("/api/scene/" + action, {
      method: "POST",
      headers: { Authorization: "Bearer " + token,
        "Content-Type": file ? "application/octet-stream" : "application/json" },
      body: file || JSON.stringify({ name: $("scene-name").value.trim() }),
    });
    if (!response.ok) throw Error(translateStatus((await response.json()).error));
    if (action === "export") {
      await saveDownload(await response.blob(), filename, destination);
      if (destination) notice(t("Loop esportato"));
    } else {
      // Let the shared engine status report validation and the import result.
      localNoticeUntil = 0;
    }
  } catch (error) { notice(error.message); }
  finally {
    sceneTransferBusy = false;
    for (const node of $("scene-actions").children) node.disabled = !!state?.scenes_busy;
  }
}
// Loop audio: only the audio of one loop, through SooperLooper load_loop/save_loop.
const loopAudioFormats = [["wav", "WAV"], ["flac", "FLAC"], ["ogg", "OGG Vorbis"],
  ["opus", "Opus"], ["mp3", "MP3"], ["aiff", "AIFF"]];
let loopAudioBusy = false,
  loopAudioContext = null;
options($("loop-audio-format"), loopAudioFormats,
  localStorage.getItem("fx-kit-loop-format") || "wav");
$("loop-audio-format").onchange = () =>
  localStorage.setItem("fx-kit-loop-format", $("loop-audio-format").value);
$("loop-audio-help").onclick = () => info("loopAudio");
// The link with IntervalsMaster.
const linkText = (link) => t(!link.linked ? "Non collegato" : !link.online ? "Senza Internet" : "Collegato");
let lastLink = {};
function linkContent(link) {
  const nodes = [make("p", t("Il collegamento mostra al tuo account IntervalsMaster BPM, batteria e loop, e gli permette di ricevere i loop per il DAW. Non può suonare, registrare o cambiare nulla in FX-Kit."))];
  const siteLabel = make("label", t("Sito")), site = make("input");
  Object.assign(site, { id: "link-site", type: "url", maxLength: 200, autocomplete: "off", spellcheck: false, value: link.site || "", disabled: link.linked || link.pairing });
  siteLabel.append(site);
  nodes.push(siteLabel);
  const state = make("p", link.pairing ? t("Verifica del codice…") : link.error ? t(link.error) : linkText(link), "link-message");
  state.setAttribute("role", "status");
  state.tabIndex = 0;
  const actions = make("div", undefined, "actions");
  if (link.linked) {
    actions.append(button(t("Scollega"), () => command({ kind: "link", command: { op: "unlink" } }), undefined, "close"));
  } else {
    const label = make("label", t("Codice mostrato da IntervalsMaster"));
    const code = make("input");
    code.id = "link-code";
    Object.assign(code, { maxLength: 12, autocomplete: "off", placeholder: "XXXX-XXXX", disabled: link.pairing });
    label.append(code);
    nodes.push(label);
    const send = () => code.value.trim() && command({ kind: "link", command: { op: "pair", code: code.value, site: site.value } });
    code.onkeydown = (event) => { if (event.key === "Enter") send(); };
    const pair = button(t("Collega"), send, undefined, "link");
    pair.disabled = link.pairing;
    actions.append(pair);
  }
  nodes.push(state, actions);
  return nodes;
}
$("link-open").onclick = () => {
  showDialog("IntervalsMaster", "link", false, ...linkContent(lastLink));
  activeDialog.querySelector("#link-code")?.focus();
};
function renderLink(data) {
  const link = data.link || {};
  const changed = JSON.stringify([link.linked, link.online, link.pairing, link.error, link.site]);
  if (changed !== JSON.stringify([lastLink.linked, lastLink.online, lastLink.pairing, lastLink.error, lastLink.site])) {
    if (modalKind === "link") $("modal-body").replaceChildren(...linkContent(link));
  }
  lastLink = link;
  setText($("link-state"), " · " + linkText(link));
  $("link-open").title = linkText(link);
  $("link-open").dataset.link = link.linked ? link.online ? "on" : "wait" : "off";
}
$("chocolate-help").onclick = () => info("chocolateSetup");
function syncLoopAudio(data) {
  const select = $("loop-audio-target");
  options(select, Array.from({ length: catalog.instances }, (_, i) => [i + 1, contextLabel(i + 1)]));
  // The target follows the selected loop panel; it can still be changed by hand.
  if (data.selected !== loopAudioContext) {
    loopAudioContext = data.selected;
    if (typeof data.selected === "number" && data.selected > 0) select.value = String(data.selected);
  }
  const loop = data.loops[Number(select.value) - 1] || {};
  const stopped = [0, 14].includes(loop.state) && !loop.transport_busy && !loop.record_waiting;
  $("loop-audio-import").disabled = loopAudioBusy || !stopped;
  $("loop-audio-export").disabled = loopAudioBusy || !(loop.loop_seconds > 0) || [1, 2, 3, 5].includes(loop.state);
}
async function exportLoopAudio() {
  const number = Number($("loop-audio-target").value);
  const format = $("loop-audio-format").value;
  const filename = `loop-${number}.${format}`;
  let destination;
  try {
    destination = await chooseExportDestination(filename, t("Audio loop"), "." + format);
  } catch (error) {
    if (error.name !== "AbortError") notice(error.message);
    return;
  }
  loopAudioBusy = true;
  notice(contextLabel(number) + " · " + t("Esportazione audio…"));
  try {
    const response = await fetch(`/api/loop/audio/${number}?format=${format}`, {
      headers: { Authorization: "Bearer " + token },
    });
    if (!response.ok) throw Error(translateStatus((await response.json()).error));
    await saveDownload(await response.blob(), filename, destination);
    notice(contextLabel(number) + " · " + t(destination ? "audio esportato" : "audio pronto per il download") +
      " · " + (destination?.name || filename));
  } catch (error) { notice(error.message); }
  finally { loopAudioBusy = false; }
}
async function importLoopAudio(file) {
  const number = Number($("loop-audio-target").value);
  loopAudioBusy = true;
  notice(contextLabel(number) + " · " + t("Importazione audio…") + " · " + file.name);
  try {
    const response = await fetch(`/api/loop/audio/${number}`, {
      method: "POST",
      headers: { Authorization: "Bearer " + token, "Content-Type": "application/octet-stream" },
      body: file,
    });
    if (!response.ok) throw Error(translateStatus((await response.json()).error));
    // The engine status reports bars and length of the imported loop.
    localNoticeUntil = 0;
  } catch (error) { notice(error.message); }
  finally { loopAudioBusy = false; }
}
$("loop-audio-export").onclick = exportLoopAudio;
$("loop-audio-import").onclick = () => $("loop-audio-file").click();
$("loop-audio-file").onchange = () => {
  const file = $("loop-audio-file").files[0];
  $("loop-audio-file").value = "";
  if (file) importLoopAudio(file);
};
$("scene-import").onchange = () => {
  const file = $("scene-import").files[0];
  $("scene-import").value = "";
  if (file) transferScene("import", file);
};
$("scene-actions").addEventListener("click", (event) => {
  const action = event.target.dataset.scene;
  if (!action) return;
  if (action === "import") { $("scene-import").click(); return; }
  if (action === "export") { transferScene(action); return; }
  if (action === "new") {
    confirmDialog(t("Azzerare tutti i loop?"), t("Le registrazioni correnti di tutti i loop verranno cancellate. I loop salvati restano disponibili."), async () => {
      if (await command({ kind: "scene", action, confirmed: true })) {
        setSceneName("");
        closeDialog();
      }
    });
    return;
  }
  const name = $("scene-name").value.trim();
  if (action === "delete") {
    confirmDialog(t("Eliminare il loop salvato?"), name, async () => {
      if (await command({ kind: "scene", action, name, confirmed: true })) {
        setSceneName("");
        closeDialog();
      }
    });
  } else command({ kind: "scene", action, name });
});
function programChocolate(restore) {
  const [title, text] = restore
    ? [t("Ripristinare il Chocolate?"), t("Vengono riscritte le impostazioni Custom CC salvate prima della prima programmazione.")]
    : [t("Programmare il Chocolate?"), t("Viene scritto il profilo FX-Kit: modo Custom CC, canale 1, A–D = CC80–83 momentanei. Le impostazioni attuali vengono salvate prima della scrittura.")];
  confirmDialog(title, text, async () => {
    if (await command({ kind: "chocolate-program", restore })) closeDialog();
  });
}
$("chocolate-program").onclick = () => programChocolate(false);
$("pedal-device").onchange = () => command({ kind: "pedal-device", device: $("pedal-device").value });
$("pedal-learn").onclick = () => {
  showDialog(t("Learn pedaliera"), "pedal-learn");
  $("modal-body").dataset.state = "";
  renderPedalLearn(lastPedal);
};
let lastPedal = null;
// One row per switch: binding learned from the device, or the CC80–83 default.
function renderPedalLearn(pedal) {
  const body = $("modal-body");
  const key = JSON.stringify(pedal);
  if (!pedal || body.dataset.state === key) return;
  body.dataset.state = key;
  const table = make("table", undefined, "pedal-map");
  const head = make("tr");
  for (const label of [t("Tasto"), t("Messaggio"), t("Lungo"), ""]) head.append(make("th", label));
  table.append(make("thead"));
  table.tHead.append(head);
  const rows = make("tbody");
  // A..D, then the dedicated long switches for pedals without a release message.
  ["A", "B", "C", "D", "A-long", "B-long", "C-long", "D-long"].forEach((key, index) => {
    const binding = pedal.map[index];
    const learning = pedal.learning === key;
    const row = make("tr");
    const action = button(learning ? t("Annulla") : "Learn", () =>
      command({ kind: "pedal-learn", letter: learning ? "" : key }), undefined, learning ? "close" : "learn");
    pressed(action, learning);
    const long = index < 4
      ? (binding?.hold ? t("Sì") : pedal.map[index + 4] ? t("Tasto dedicato") : binding ? t("No") : "—")
      : "—";
    row.append(make("td", index < 4 ? key : key[0] + " " + t("lungo")),
      make("td", learning ? t("In attesa del tasto…") : binding?.label ?? "—"),
      make("td", long), make("td"));
    row.lastChild.append(action);
    rows.append(row);
  });
  table.append(rows);
  const actions = make("div", undefined, "actions");
  const reset = button(t("Mappa predefinita"), () => command({ kind: "pedal-reset" }), undefined, "restart");
  reset.disabled = pedal.default_map;
  actions.append(reset);
  body.replaceChildren(make("p", (pedal.device || "—")), table, actions);
}
$("chocolate-restore").onclick = () => programChocolate(true);
function confirmDialog(title, text, yes) {
  showDialog(title, "confirm");
  $("modal-body").append(make("p", text, "confirm-text"));
  const row = make("div", undefined, "actions");
  row.append(button(t("Annulla"), closeDialog, undefined, "close"), button(t("Conferma"), yes, "stop", "confirm"));
  $("modal-body").append(row);
}
function renderEngine(phase, error) {
  const running = phase === "running";
  const power = $("engine-power");
  const changed = enginePhase !== phase;
  enginePhase = phase;
  power.dataset.phase = phase;
  power.disabled = phase !== "stopped" && (stageView || phase !== "running");
  setText(power, {
    running: t("Motore · Attivo"),
    stopped: t("Motore · Spento"),
    starting: t("Motore · Avvio…"),
    stopping: t("Motore · Arresto…"),
    disconnected: t("Motore · Connessione…"),
  }[phase]);
  power.title = running ? t("Spegni il motore audio") : t("Avvia il motore audio");
  $("engine-controls").disabled = !running;
  $("routing-open").disabled = !running;
  $("tuner-open").disabled = !running;
  if (!running) renderJackTiming();
  if (!running && changed) {
    for (const control of $("chocolate-legend").querySelectorAll("button")) {
      control.disabled = true;
      control.classList.remove("pedal-pressed");
    }
    if (modalKind && !panelKind) closeDialog();
    if (panelKind) $("modal-body").inert = true;
    const masterRing = $("master-cycle");
    const drumRing = $("drum-cycle");
    cycle(masterRing, {});
    renderCycleState(masterRing, "", t("Ciclo Master"));
    drumRing.style.setProperty("--progress", "0");
    renderCycleState(drumRing, "", t("Batteria"));
    if (phase === "stopped") {
      setText($("drum-activity"), t("Batteria · Ferma"));
      setText($("beat"), "— / —");
      setText($("connections"), "FX · —");
      setText($("chocolate-connection"), "Chocolate · —");
    }
    setText($("status"), translateStatus(error));
  }
}
async function setEnginePower(starting) {
  // Immediate feedback: the request may take a moment (JACK, loopers).
  closeDialog();
  renderEngine(starting ? "starting" : "stopping");
  notice(t(starting ? "Avvio del motore…" : "Arresto del motore…"));
  if (!(await command({ kind: starting ? "engine-start" : "engine-stop" }))) {
    renderEngine(starting ? "stopped" : "running");
  }
}
$("engine-power").onclick = () => {
  if (enginePhase === "stopped") return setEnginePower(true);
  if (enginePhase !== "running") return;
  confirmDialog(
    t("Spegnere il motore audio?"),
    t("L’audio si fermerà per entrambi i client. I loop non salvati andranno persi."),
    () => setEnginePower(false),
  );
};
function buildLoops() {
  const columns = catalog.loop_columns || catalog.instances;
  $("loops").style.setProperty("--loop-columns", columns);
  $("loops").style.setProperty("--loop-rows-columns", Math.ceil(columns / 2));
  for (let i = 1; i <= catalog.instances; i++) {
    const card = make("section", undefined, "panel loop");
    const heading = make("div", undefined, "panel-heading");
    const title = button(
      contextLabel(i),
      () => command({ kind: "context", context: i }),
      "context-title",
    );
    const help = button("i", () => info("loop"), "help");
    help.setAttribute("aria-label", t("Informazioni loop ") + i);
    const time = make("span", "0.00 / 0.00 s", "time");
    heading.append(title, help, time);
    const readings = make("div", undefined, "readings module-controls");
    const ring = make("span", undefined, "cycle");
    ring.append(make("span", undefined, "cycle-icon"));
    ring.setAttribute("role", "img");
    cycles.push(ring);
    const status = make("span", t("Non pronto"), "loop-state");
    const volume = loopVolumeKnob(i);
    const pan = panKnob(i);
    readings.append(ring, status, pan.box, volume.box);
    card.append(heading, readings);
    $("loops").append(card);
    loopViews.push({
      card,
      title,
      time,
      ring,
      status,
      volume,
      pan,
      data: {},
    });
  }
}
const effectCards = (container) => [...container.querySelectorAll(".effect-card")];
// An arrow between two boxes { x, y, width, height }: rightwards when the second
// one is beside the first, otherwise down to it.
function linkArrow(from, to) {
  const beside = from.x + from.width <= to.x;
  let points;
  if (beside) {
    const x1 = from.x + from.width, y2 = to.y + to.height / 2;
    const center = from.y + from.height / 2;
    // Boxes level within a few pixels get a straight line.
    const y1 = Math.abs(center - y2) < 4 ? y2 : center, middle = (x1 + to.x - 7) / 2;
    points = [[x1, y1], [middle, y1], [middle, y2], [to.x, y2]];
  } else {
    const x1 = from.x + from.width / 2, y1 = from.y + from.height;
    const x2 = to.x + to.width / 2, middle = (y1 + to.y) / 2;
    points = [[x1, y1], [x1, middle], [x2, middle], [x2, to.y]];
  }
  const [x, y] = points.at(-1);
  const arrow = beside ? [[x - 7, y - 4], [x, y], [x - 7, y + 4]] : [[x - 4, y - 7], [x, y], [x + 4, y - 7]];
  const link = document.createElementNS("http://www.w3.org/2000/svg", "path");
  link.setAttribute("d", [points, arrow].map(line => "M" + line.join(" L")).join(" "));
  return link;
}
function drawEffectLinks(container) {
  if (container.id === "effect-chain") drawInputLink();
  const links = container.querySelector(".effect-links");
  if (!links) return;
  const cards = effectCards(container);
  links.style.height = Math.max(container.clientHeight, ...cards.map(card => card.offsetTop + card.offsetHeight)) + "px";
  const boxes = cards.map(card => ({ x: card.offsetLeft, y: card.offsetTop, width: card.offsetWidth, height: card.offsetHeight }));
  links.replaceChildren(...boxes.slice(1).map((box, index) => linkArrow(boxes[index], box)));
}
// From the selected input to the first effect of its chain, while both show;
// an empty chain has no arrow.
function drawInputLink() {
  const links = $("input-link"), chain = $("effect-chain");
  const tab = $("channel-tabs").querySelector(".channel-tab.selected");
  const first = chain.querySelector(".effect-card");
  const origin = links.getBoundingClientRect();
  const box = (node) => {
    const { x, y, width, height } = node.getBoundingClientRect();
    return { x: x - origin.x, y: y - origin.y, width, height };
  };
  const shown = tab && first && origin.width && chain.scrollTop < 4;
  links.replaceChildren(...(shown ? [linkArrow(box(tab), box(first))] : []));
}
$("effect-chain").addEventListener("scroll", drawInputLink, { passive: true });
// Every redraw of the chain moves its first box, also with one effect; with none the arrow goes.
new MutationObserver(drawInputLink).observe($("effect-chain"), { childList: true });
const effectResize = new ResizeObserver(() =>
  document.querySelectorAll(".effect-chain").forEach(drawEffectLinks)
);
effectResize.observe(document.querySelector("main"));
effectResize.observe($("modal"));

function renderEffects(container, data, emptyText = "") {
  data ||= {};
  // Redrawing keeps the position; an effect just added comes into view.
  const scroll = container.scrollTop, before = effectCards(container).length;
  requestAnimationFrame(() => {
    const added = before && effectCards(container).length === before + 1;
    container.scrollTop = added ? container.scrollHeight : scroll;
  });
  container.replaceChildren();
  // A chain the user composes: Carla. The other devices have their own order.
  const editable = data.connected && data.editable === true;
  if (!data.effects?.length) {
    container.append(
      make(
        "p",
        t(emptyText) || (data.connected ? t("Nessun effetto nel preset.") : t("Nessun effetto disponibile. Collega il dispositivo oppure apri l’editor desktop.")),
        "muted",
      ),
    );
    return;
  }
  for (const effect of data.effects) {
    const card = make(
      "div",
      undefined,
      "effect-card" + (effect.slot === data.effect_slot ? " selected" : ""),
    );
    const name = button(
      effect.name,
      () => requestParameters(data, effect),
      "effect-name",
    );
    const actions = make("div", undefined, "effect-actions");
    card.append(name, actions);
    if (editable) {
      // On/Off and bypass are two commands in Carla: off mutes the chain.
      const action = (icon, cls, label, hint, op) => {
        const control = button(undefined, () => chainCommand(op, data, effect), cls);
        control.append(lineIcon("effect-icon", functionIcons[icon]));
        control.setAttribute("aria-label", effect.name + " · " + t(label));
        control.title = t(hint);
        actions.append(control);
        return control;
      };
      const power = action("power", "toggle", "On/Off", effect.active
        ? "On. Premi per spegnere: il plug-in si ferma e la catena resta muta."
        : "Off: il plug-in è fermo e la catena resta muta. Premi per accendere.", "active");
      pressed(power, effect.active);
      const bypass = action("bypass", "effect-bypass", "Bypass", effect.toggle_available === false
        ? "Questo plug-in non offre il bypass."
        : effect.bypassed ? "Bypass attivo: il suono passa senza questo effetto. Premi per risentirlo."
        : "Bypass: il suono passa senza questo effetto.", "bypass");
      bypass.disabled = effect.toggle_available === false;
      pressed(bypass, effect.bypassed);
      // The plug-in's own window opens on the computer of the engine.
      const gui = action("window", "effect-gui", "Apri GUI", effect.has_native_ui !== true
        ? "Il plugin non ha una GUI nativa"
        : catalog.desktop_editors === false ? "Le finestre dei plug-in non si aprono da questo dispositivo."
        : "Apri la finestra del plug-in.", "plugin-editor");
      gui.disabled = effect.has_native_ui !== true || catalog.desktop_editors === false;
      action("clear", "effect-remove", "Rimuovi", "Rimuovi dalla catena", "remove-plugin");
      name.setAttribute("aria-keyshortcuts", "Alt+ArrowLeft Alt+ArrowRight");
      movable(container, card, data, effect);
    } else {
      const toggle = button(effect.enabled ? "On" : "Off", () => chainCommand("toggle", data, effect), "toggle");
      toggle.disabled = effect.toggle_available === false;
      toggle.setAttribute("aria-label", effect.name + " · On/Off");
      pressed(toggle, effect.enabled);
      actions.append(toggle);
    }
    container.append(card);
  }
  if (movedEffect !== null) {
    const index = data.effects.findIndex(effect => effect.id === movedEffect);
    movedEffect = null;
    if (index >= 0) {
      effectCards(container)[index].scrollIntoView({ block: "nearest" });
      effectCards(container)[index].querySelector(".effect-name").focus({ preventScroll: true });
    }
  }
  if (data.effects.length > 1) {
    const links = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    links.classList.add("effect-links");
    links.setAttribute("aria-hidden", "true");
    container.append(links);
    drawEffectLinks(container);
  }
}
// The chain commands name the effect they saw: the engine refuses them if the
// chain changed meanwhile.
const chainCommand = (op, data, effect, values = {}) => command({ kind: "effect",
  command: { op, patch: data.patch_number, slot: effect.slot, effect_id: effect.id, ...values } });
let recoveredPlugin = null;
let chainDrag = null;
let movedEffect = null;
async function moveEffect(data, effect, to) {
  const from = data.effects.indexOf(effect);
  if (to < 0 || to >= data.effects.length || to === from) return;
  movedEffect = effect.id;
  if (!await chainCommand("move-plugin", data, effect, { to })) movedEffect = null;
}
/// Place, among the cards, where a card dropped at this point would go.
function dropIndex(cards, x, y) {
  const boxes = cards.map(card => card.getBoundingClientRect());
  const distance = box => Math.max(box.top - y, y - box.bottom, 0);
  const nearest = Math.min(...boxes.map(distance));
  const top = boxes.find(box => distance(box) === nearest).top;
  const row = boxes.map((box, index) => [box, index]).filter(([box]) => Math.abs(box.top - top) < 2);
  const next = row.find(([box]) => x < box.left + box.width / 2);
  return next ? next[1] : row.at(-1)[1] + 1;
}
// Drag with the mouse at once, with a finger after a short hold, so that a
// swipe still scrolls; Alt + arrows from the keyboard.
function movable(container, card, data, effect) {
  const from = data.effects.indexOf(effect);
  card.classList.add("movable");
  card.addEventListener("keydown", event => {
    if (!event.altKey || !["ArrowLeft", "ArrowRight"].includes(event.key)) return;
    event.preventDefault();
    void moveEffect(data, effect, from + (event.key === "ArrowRight" ? 1 : -1));
  });
  card.addEventListener("contextmenu", event => { if (chainDrag) event.preventDefault(); });
  card.addEventListener("pointerdown", event => {
    if (event.button || chainDrag || data.effects.length < 2) return;
    const start = [event.clientX, event.clientY];
    const line = make("div", undefined, "effect-drop");
    let target = from, active = false;
    const begin = () => {
      active = true;
      chainDrag = card;
      card.classList.add("dragging");
      container.append(line);
      scroll = setInterval(edge, 30);
      place(start[0], start[1]);
    };
    // Held near the top or bottom of a wrapped chain, it scrolls.
    let point = start, scroll = 0;
    const edge = () => {
      const box = container.getBoundingClientRect(), before = container.scrollTop;
      if (point[1] < box.top + 14) container.scrollTop -= 6;
      else if (point[1] > box.bottom - 14) container.scrollTop += 6;
      if (container.scrollTop !== before) place(point[0], point[1]);
    };
    const hold = event.pointerType === "mouse" ? null : setTimeout(begin, 280);
    const place = (x, y) => {
      point = [x, y];
      const cards = effectCards(container);
      const index = dropIndex(cards, x, y);
      target = index > from ? index - 1 : index;
      // On a chain that wraps, the line stays on the row under the pointer.
      const after = index === cards.length ||
        (index > 0 && y < cards[index].getBoundingClientRect().top);
      const beside = cards[after ? index - 1 : index];
      const gap = after ? beside.offsetLeft + beside.offsetWidth + 7 : beside.offsetLeft - 10;
      line.style.left = Math.max(0, gap) + "px";
      line.style.top = beside.offsetTop + "px";
      line.style.height = beside.offsetHeight + "px";
    };
    const move = next => {
      if (next.pointerId !== event.pointerId) return;
      const far = Math.hypot(next.clientX - start[0], next.clientY - start[1]) > 6;
      if (!active) {
        if (!far) return;
        if (hold !== null) return end();
        begin();
      }
      next.preventDefault();
      place(next.clientX, next.clientY);
    };
    const still = next => { if (active) next.preventDefault(); };
    const end = () => {
      clearTimeout(hold);
      clearInterval(scroll);
      line.remove();
      card.classList.remove("dragging");
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", drop);
      window.removeEventListener("pointercancel", end);
      window.removeEventListener("keydown", escape, true);
      card.removeEventListener("touchmove", still);
      if (active) {
        // The click that follows a drag must not open the parameters.
        window.addEventListener("click", stop, { capture: true, once: true });
        setTimeout(() => window.removeEventListener("click", stop, { capture: true }), 50);
      }
      chainDrag = null;
    };
    const stop = click => { click.preventDefault(); click.stopPropagation(); };
    const drop = next => {
      if (next.pointerId !== event.pointerId) return;
      const moved = active && target !== from;
      end();
      if (moved) void moveEffect(data, effect, target);
    };
    const escape = key => { if (key.key === "Escape" && active) { key.stopPropagation(); end(); } };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", drop);
    window.addEventListener("pointercancel", end);
    window.addEventListener("keydown", escape, true);
    card.addEventListener("touchmove", still, { passive: false });
  });
}
$("effect-add").onclick = () => pluginDialog();
$("effect-undo").onclick = () => command({ kind: "effect", command: { op: "undo-remove" } });
const pluginCategories = [
  ["amp", "Ampli e casse"], ["distortion", "Distorsione"], ["dynamics", "Dinamica"],
  ["eq", "Equalizzatore"], ["filter", "Filtro"], ["modulation", "Modulazione"],
  ["pitch", "Intonazione"], ["delay", "Delay"], ["reverb", "Riverbero"],
  ["utility", "Utilità"], ["instrument", "Strumenti"], ["other", "Altro"],
];
const pluginFormats = { internal: "Carla", ladspa: "LADSPA", dssi: "DSSI", lv2: "LV2",
  vst2: "VST2", vst3: "VST3", sf2: "SF2", sfz: "SFZ", jsfx: "JSFX" };
// What a plug-in does to the signal of the chain.
const pluginSignals = {
  effect: ["green", "Elabora il suono dell’ingresso"],
  source: ["yellow", "Genera suono: si somma all’ingresso"],
  silent: ["grey", "Senza uscita audio: l’ingresso passa invariato"],
};
const pluginSignal = plugin => !plugin.audio_outs ? "silent" : plugin.audio_ins ? "effect" : "source";
const pluginPageSize = 12;
// Kept between openings, for a chain built one plug-in at a time.
const pluginFilter = { text: "", show: "all", category: "", format: "" };
async function pluginDialog() {
  let plugins = [], favourites = new Set(), recent = [], page = 0, loading = true;
  const search = make("input");
  search.type = "search";
  search.value = pluginFilter.text;
  search.autocomplete = "off";
  const field = (text, control) => {
    const label = make("label", t(text));
    label.append(control);
    return label;
  };
  const show = make("select"), category = make("select"), format = make("select");
  const filters = make("div", undefined, "plugin-filters");
  filters.append(field("Cerca", search), field("Mostra", show), field("Categoria", category), field("Formato", format));
  const position = make("span", undefined, "plugin-position");
  position.setAttribute("role", "status");
  const previous = button("‹", () => { page--; render(); });
  previous.setAttribute("aria-label", t("Pagina precedente"));
  const next = button("›", () => { page++; render(); });
  next.setAttribute("aria-label", t("Pagina successiva"));
  const pages = make("div", undefined, "plugin-pages");
  pages.append(previous, position, next);
  const table = make("table", undefined, "plugin-table");
  const head = make("tr");
  for (const [text, cls] of [["", "favourite"], ["Effetto", "name"], ["Autore", "maker"], ["Categoria", "category"], ["Formato", "format"]]) {
    const cell = make("th", t(text), "plugin-" + cls);
    if (!text) cell.setAttribute("aria-label", t("Preferiti"));
    head.append(cell);
  }
  const top = make("thead"), rows = make("tbody");
  top.append(head);
  table.append(top, rows);
  const legend = make("div", undefined, "plugin-legend");
  for (const [color, text] of Object.values(pluginSignals)) {
    const item = make("span");
    item.append(make("i", undefined, "plugin-dot " + color), t(text));
    legend.append(item);
  }
  function choices() {
    options(show, [["all", t("Tutti")], ["favourites", t("Preferiti")], ["recent", t("Usati di recente")]], pluginFilter.show);
    options(category, [["", t("Tutte")], ...pluginCategories.map(([id, text]) => [id, t(text)])], pluginFilter.category);
    const present = Object.entries(pluginFormats).filter(([id]) => plugins.some(p => p.format === id));
    if (!loading && pluginFilter.format && !present.some(([id]) => id === pluginFilter.format)) pluginFilter.format = "";
    options(format, [["", t("Tutti")], ...present], pluginFilter.format);
  }
  function matching() {
    const words = pluginFilter.text.toLowerCase().split(/\s+/).filter(Boolean);
    const list = pluginFilter.show === "recent"
      ? recent.map(id => plugins.find(p => p.id === id)).filter(Boolean)
      : plugins.filter(p => pluginFilter.show === "all" || favourites.has(p.id));
    return list.filter(p => (!pluginFilter.category || p.category === pluginFilter.category) &&
      (!pluginFilter.format || p.format === pluginFilter.format) &&
      words.every(word => (p.name + " " + p.maker).toLowerCase().includes(word)));
  }
  function row(plugin) {
    const line = make("tr");
    const star = button("", async () => {
      const enabled = !favourites.has(plugin.id);
      if (!await command({ kind: "plugin-favourite", plugin: plugin.id, enabled })) return;
      if (enabled) favourites.add(plugin.id); else favourites.delete(plugin.id);
      mark();
    }, "plugin-star");
    const mark = () => {
      setText(star, favourites.has(plugin.id) ? "★" : "☆");
      pressed(star, favourites.has(plugin.id));
    };
    star.setAttribute("aria-label", t("Preferito") + " · " + plugin.name);
    mark();
    const signal = pluginSignals[pluginSignal(plugin)];
    const dot = make("i", undefined, "plugin-dot " + signal[0]);
    dot.setAttribute("role", "img");
    dot.setAttribute("aria-label", t(signal[1]));
    const add = button("", async () => {
      if (await command({ kind: "effect", command: { op: "add-plugin", plugin: plugin.id } })) closeDialog();
    }, "plugin-add");
    add.append(dot, make("span", plugin.name));
    add.title = plugin.name;
    const category = pluginCategories.find(([id]) => id === plugin.category)?.[1] || "Altro";
    for (const [content, cls] of [[star, "favourite"], [add, "name"], [plugin.maker || "—", "maker"],
      [t(category), "category"], [pluginFormats[plugin.format], "format"]]) {
      const cell = make("td", undefined, "plugin-" + cls);
      cell.append(content);
      line.append(cell);
    }
    return line;
  }
  function render() {
    const found = matching();
    const last = Math.max(0, Math.ceil(found.length / pluginPageSize) - 1);
    page = Math.min(Math.max(page, 0), last);
    const first = page * pluginPageSize;
    rows.replaceChildren(...found.slice(first, first + pluginPageSize).map(row));
    previous.disabled = page === 0;
    next.disabled = page === last;
    setText(position, loading ? t("Ricerca dei plugin…")
      : !found.length ? t("Nessun effetto trovato")
        : `${first + 1}–${Math.min(first + pluginPageSize, found.length)} ${t("di")} ${found.length}`);
  }
  const change = (key, control) => () => { pluginFilter[key] = control.value; page = 0; render(); };
  search.oninput = change("text", search);
  show.onchange = change("show", show);
  category.onchange = change("category", category);
  format.onchange = change("format", format);
  choices();
  render();
  const body = make("div", undefined, "plugin-browser");
  const list = make("div", undefined, "plugin-list");
  list.append(table);
  body.append(filters, pages, list, legend);
  showDialog(t("Aggiungi effetto"), "plugins", false, body);
  search.focus();
  try {
    const reply = await api("plugins");
    plugins = reply.plugins;
    favourites = new Set(reply.favourites);
    recent = reply.recent;
    loading = false;
    choices();
    render();
  } catch (error) {
    notice(error.message);
    loading = false;
    render();
  }
}
async function requestParameters(data, effect) {
  const panel = state.effects;
  // Too many parameters for a panel (ToneLib GFX): the plug-in's own window.
  if (effect.window_only) {
    await chainCommand("plugin-editor", data, effect);
    return;
  }
  if (openPanel("parameters", { slot: effect.slot })) return;
  const pending = { device: panel.device, revision: panel.revision,
    patch: data.patch_number, slot: effect.slot, effectId: effect.id };
  pendingParameters = pending;
  const accepted = await command({
    kind: "effect",
    command: {
      op: "parameters",
      patch: data.patch_number,
      slot: effect.slot,
      effect_id: effect.id,
    },
  });
  if (!accepted && pendingParameters === pending) pendingParameters = null;
}
let pendingParameters = null;
let parameterSession = null;
let pluginFileSequence = 0;
// Display text of an effect parameter: one decimal, none for integer steps.
// Only the shown text is rounded; the controls keep the full value.
function parameterNumber(parameter, value) {
  return Number(value).toFixed(parameter.step >= 1 ? 0 : 1);
}
// A plug-in file property (e.g. the NAM model): library choice and import.
// The engine reads the current file from the plug-in state, so a file chosen
// in the native GUI shows here too.
function pluginFileControl(file, context) {
  const row = make("div", undefined, "plugin-file");
  const select = make("select");
  select.id = "plugin-file-" + ++pluginFileSequence;
  const label = make("label", file.name, "plugin-file-name");
  label.htmlFor = select.id;
  const chooser = make("input");
  chooser.type = "file";
  chooser.hidden = true;
  chooser.accept = (file.extensions || []).map(extension => "." + extension).join(",");
  let busy = false, current = file;
  function render(next) {
    current = next;
    const items = (next.choices || []).map(name => [name, name]);
    if (next.value && !next.choices?.includes(next.value)) items.unshift([next.value, next.value]);
    if (!next.value) items.unshift(["", t("Nessun file")]);
    options(select, items, next.value || "");
    select.disabled = busy || !next.choices?.length;
    importButton.disabled = busy;
  }
  async function choose(name) {
    busy = true; render(current);
    notice(t("Caricamento file del plugin") + " · " + name);
    const accepted = await command({ kind: "effect",
      command: { ...context, op: "set-file", id: current.id, name } });
    busy = false;
    if (!accepted) select.value = current.value || "";
    render(current);
  }
  select.onchange = () => { if (select.value) void choose(select.value); };
  const importButton = button(t("Importa"), () => { chooser.value = ""; chooser.click(); }, undefined, "import");
  chooser.onchange = async () => {
    const upload = chooser.files[0];
    if (!upload) return;
    const extension = upload.name.split(".").pop().toLowerCase();
    if (file.extensions?.length && !file.extensions.includes(extension)) {
      notice(t("Formato file non supportato") + " · " + upload.name);
      return;
    }
    busy = true; render(current);
    notice(t("Importazione file…") + " · " + upload.name);
    try {
      const response = await fetch("/api/plugin-files/" + encodeURIComponent(upload.name), {
        method: "POST",
        headers: { Authorization: "Bearer " + token, "Content-Type": "application/octet-stream" },
        body: upload,
      });
      const reply = await response.json();
      if (!response.ok) throw Error(translateStatus(reply.error));
      busy = false;
      render({ ...current, choices: [...new Set([...(current.choices || []), reply.name])].sort() });
      await choose(reply.name);
    } catch (error) {
      busy = false; render(current);
      notice(error.message);
    }
  };
  row.append(label, select, importButton, chooser);
  render(file);
  return { id: file.id, row, sync(next) { if (!busy) render(next); } };
}
function parameterDialog(definition) {
  parameterSession?.close();
  const grid = make("div", undefined, "parameter-grid");
  const panel = state.effects;
  const device = panel.device;
  const controls = new Map();
  let dirty = {}, sending = false, timer = null, closed = false;
  let baseline = panel.revision;
  const context = { op: "set-parameters", patch: definition.patch, slot: definition.slot,
    effect_id: definition.effect_id, device };
  let guiRevision = null;
  const nativeGui = catalog.desktop_editors !== false && definition.has_native_ui === true
    ? button(t("Apri GUI"), async () => {
        const owner = state.effects;
        guiRevision = owner.revision;
        nativeGui.disabled = true;
        if (!await command({ kind: "effect", command: { ...context, op: "plugin-editor" } })) {
          guiRevision = null;
          nativeGui.disabled = false;
        }
      }, "plugin-gui", "window")
    : null;
  const files = (definition.files || []).map(file => pluginFileControl(file, context));
  async function send() {
    if (sending || !Object.keys(dirty).length) return;
    if (timer !== null) clearTimeout(timer);
    timer = null;
    const values = dirty; dirty = {}; sending = true;
    baseline = state.effects?.revision || 0;
    const accepted = await command({ kind: "effect", command: { ...context, values } });
    sending = false;
    if (!accepted && !closed) for (const [id] of Object.entries(values)) {
      if (!(id in dirty)) controls.get(String(id)).restore();
    }
    if (Object.keys(dirty).length) schedule();
  }
  function schedule() {
    if (sending || timer !== null) return;
    timer = setTimeout(send, 60);
  }
  function changed(parameter, value) {
    if (closed || parameter.readonly || !Number.isFinite(value)) return;
    if (parameter.options?.length ? !parameter.options.some(option => option.value === value)
        : value < parameter.min || value > parameter.max) return;
    dirty[String(parameter.id)] = value;
    schedule();
  }
  for (const parameter of definition.parameters) {
    const field = make("div", undefined, "parameter-control");
    field.dataset.parameter = String(parameter.id);
    const name = make("div", parameter.name, "parameter-name");
    name.tabIndex = 0;
    let input, dial, confirmed = parameter.value;
    const format = value => parameterNumber(parameter, value) + (parameter.unit ? " " + parameter.unit : "");
    const choices = parameter.options?.length ? parameter.options :
      parameter.min === 0 && parameter.max === 1 && parameter.step === 1
        ? [{ value: 0, label: "Off" }, { value: 1, label: "On" }] : null;
    const readout = make("div", undefined, "parameter-readout");
    function paint(value) {
      if (dial) {
        dial.paint(value);
        if (document.activeElement !== input) input.value = parameterNumber(parameter, value);
      } else if (choices.length === 2) {
        input.dataset.value = String(value);
        input.setAttribute("aria-checked", String(value === choices[1].value));
        setText(readout, t(choices.find(option => option.value === value)?.label || String(value)));
      } else { syncValue(input, value); }
    }
    if (choices?.length === 2) {
      input = button("", () => {
        const value = Number(input.dataset.value) === choices[1].value ? choices[0].value : choices[1].value;
        paint(value); changed(parameter, value);
      }, "parameter-switch");
      input.setAttribute("role", "switch");
      input.append(make("span", undefined, "parameter-switch-thumb"));
      input.disabled = !!parameter.readonly;
      field.append(name, input, readout);
    } else if (choices?.length) {
      input = make("select");
      options(input, choices.map(option => [option.value, option.label]), parameter.value);
      input.disabled = !!parameter.readonly;
      input.onchange = () => changed(parameter, Number(input.value));
      readout.append(input);
      const icon = lineIcon("parameter-choice-icon",
        { line: "M7 6v20M16 6v20M25 6v20M4 12h6M13 21h6M22 10h6" }, 32);
      field.append(name, icon, readout);
    } else {
      input = make("input", undefined, "parameter-value");
      input.type = "number"; input.min = parameter.min; input.max = parameter.max;
      input.step = parameter.step > 0 ? parameter.step : "any";
      input.readOnly = !!parameter.readonly;
      const step = parameter.step > 0 ? parameter.step : parameter.ui_step > 0 ? parameter.ui_step : (parameter.max - parameter.min) / 200 || 1;
      dial = rotaryKnob({ value: parameter.value, label: parameter.name, min: parameter.min,
        max: parameter.max, step, active: !parameter.readonly && parameter.max > parameter.min, format,
        onChange: value => { input.value = parameterNumber(parameter, value); changed(parameter, value); },
        onCommit: () => { void send(); } });
      input.onchange = () => {
        if (!input.checkValidity() || !Number.isFinite(input.valueAsNumber)) { paint(confirmed); return; }
        dial.paint(input.valueAsNumber); changed(parameter, input.valueAsNumber); void send();
      };
      readout.append(input);
      field.append(name, dial.knob, readout);
    }
    input.setAttribute("aria-label", parameter.name + (parameter.unit ? " · " + parameter.unit : ""));
    controls.set(String(parameter.id), { restore: () => paint(confirmed), sync(value) {
      confirmed = value;
      if (!dial?.knob.hasAttribute("data-adjusting") && document.activeElement !== input) paint(value);
    } });
    paint(parameter.value); grid.append(field);
  }
  parameterSession = { definition, device,
    close() { if (timer !== null) clearTimeout(timer); timer = null; closed = true; void send(); },
    syncGui(owner, effect) {
      if (!nativeGui) return;
      if (guiRevision !== null && !owner.busy && owner.revision > guiRevision) {
        guiRevision = null;
        if (owner.error) notice(translateStatus(owner.error));
      }
      nativeGui.disabled = owner.busy || guiRevision !== null || effect?.has_native_ui !== true;
    },
    sync(next, owner) {
      if (!closed && !owner.busy) for (const file of next.files || []) files.find(item => item.id === file.id)?.sync(file);
      if (closed || sending || timer !== null || Object.keys(dirty).length || owner.busy || owner.revision <= baseline) return;
      baseline = owner.revision;
      for (const parameter of next.parameters) controls.get(String(parameter.id))?.sync(parameter.value);
    }
  };
  showDialog(definition.name, "parameters", false,
    ...(nativeGui ? [nativeGui] : []), ...files.map(file => file.row), grid);
}
function update(data) {
  state = data;
  connected = true;
  const settings = data.drums.settings;
  const active = data.selected;
  syncLoopAudio(data);
  document
    .querySelectorAll(".context-title[data-context]")
    .forEach((node) =>
      node
        .closest(".panel")
        .classList.toggle("selected", context(node.dataset.context) === active),
    );
  const genres = new Map(
    Object.values(catalog.patterns).map((p) => [p.genre, p.genreLabel || p.genre]),
  );
  const selectedPattern = catalog.patterns[settings.pattern];
  options($("genre"), [...genres], selectedPattern.genre);
  options(
    $("pattern"),
    Object.entries(catalog.patterns)
      .filter(([, p]) => p.genre === selectedPattern.genre)
      .map(([k, p]) => [k, p.title.replace(p.genreLabel + " · ", "")]),
    settings.pattern,
  );
  options(
    $("kit"),
    Object.entries(catalog.kits).map(([key, item]) => [
      key,
      item.label || item.title || item.name || key,
    ]),
    settings.kit,
  );
  for (const key of ["tempo", "bars", "intro", "fills"])
    syncValue($(key), settings[key]);
  drumVolume.sync(settings.db);
  drumVolume.peak(data.drums.output_db);
  syncValue($("fade"), settings.stop_fade_seconds);
  pressed($("sync"), settings.quantized);
  setText($("sync"), settings.quantized ? "On" : "Off");
  renderMasterParts(settings, data.loops || []);
  renderChannels(data);
  const fx = data.effects;
  const availableDevices = new Set(fx.available_devices || catalog.devices.map(device => device.id));
  // One instance only (Zoom G Series, Pocket Master…): busy while another input that is on uses it.
  const selectedIndex = data.selected_channel ?? 0;
  const usedBy = (device) => device.bypass || device.switchable || device.shared ? null : (data.channels || [])
    .map((channel, index) => [channel, index])
    .find(([channel, index]) => index !== selectedIndex && channel.active && channel.device === device.id);
  options($("device"), deviceOptions(catalog.devices.filter(device => availableDevices.has(device.id)))
    .map(([id, label]) => {
      const owner = usedBy(catalog.devices.find((device) => device.id === id));
      return owner ? [id, label + " · " + t("in uso su ") + channelName(owner[0], owner[1]), true] : [id, label];
    }),
    fx.pending || fx.device);
  const deviceProfile = catalog.devices.find((device) => device.id === fx.device);
  const patchSelector = deviceProfile?.patch_selector !== false;
  $("patch").closest("label").hidden = !patchSelector;
  $("native-editor").disabled = deviceProfile?.native_editor === false;
  $("patch-save").hidden = !deviceProfile?.patch_save;
  $("patch-save").disabled = !fx.state.connected || !!fx.pending;
  syncCarlaProjects(fx, fx.state, $("carla-project"), $("carla-save"));
  options(
    $("patch"),
    (fx.state.patches || []).map((p) => [
      p.number,
      String(p.number).padStart(3, "0") + " · " + (fx.device === "carla" ? t(p.name) : p.name),
    ]),
    fx.state.patch_number,
  );
  $("patch").disabled = !fx.state.connected || !!fx.pending ||
    !patchSelectionAvailable(deviceProfile, fx.state);
  const channel = data.channels?.[data.selected_channel ?? 0];
  // Without an active effect the panel shows the input itself, in bypass.
  const bypassed = channelBypassed(channel);
  setText($("patch-name"), !channel?.active ? "—" : bypassed
    ? channelName(channel, data.selected_channel ?? 0) + " · Bypass"
    : (patchSelector && (fx.device === "carla" ? t(fx.state.patch_name) : fx.state.patch_name)) ||
      t(deviceProfile?.label || "—"));
  const key = JSON.stringify([
    bypassed, channel?.active,
    fx.device,
    fx.state.effects,
    fx.state.effect_slot,
    fx.state.patch_number,
    fx.state.connected,
    fx.state.editable,
    fx.error,
  ]);
  $("effect-undo").hidden = bypassed || fx.state.editable !== true;
  $("effect-add").hidden = $("effect-undo").hidden;
  $("effect-add").disabled = !fx.state.connected;
  $("effect-undo").disabled = !fx.state.removed || fx.busy;
  $("effect-undo").title = fx.state.removed || "";
  if (fx.state.recovered && fx.state.recovered !== recoveredPlugin)
    notice(t("Plugin escluso: aveva fermato Carla") + " · " + fx.state.recovered);
  recoveredPlugin = fx.state.recovered;
  // A card being dragged keeps its place until it is dropped.
  if (key !== effectKey && !chainDrag) {
    effectKey = key;
    renderEffects($("effect-chain"), bypassed ? {} : fx.state,
      !channel?.active ? "Nessun ingresso acceso: accendilo nei Routings."
        : bypassed ? "Bypass: l’ingresso arriva a loop e monitor senza effetti."
        : deviceProfile?.empty_text);
  }
  const sceneList = JSON.stringify(data.scenes);
  if (sceneKey !== sceneList) {
    sceneKey = sceneList;
    options($("scene-list"), [["", t("Seleziona un loop salvato")], ...data.scenes.map((s) => [s.name, s.name])]);
    syncSceneList();
  }
  for (const node of $("scene-actions").children)
    node.disabled = data.scenes_busy || sceneTransferBusy;
  data.loops.forEach((loop, index) => {
    const view = loopViews[index];
    if (!view) return;
    view.data = loop;
    view.card.classList.toggle("selected", active === index + 1);
    view.time.textContent =
      fixed(loop.loop_pos) + " / " + fixed(loop.loop_seconds) + " s";
    cycle(view.ring, loop);
    renderLoopState(view, loop, index + 1);
    view.volume.knob.disabled = !loop.ready || !Number.isFinite(loop.volume_db);
    view.volume.sync(loop.volume_db ?? 0);
    view.pan.knob.disabled = !loop.ready || !Number.isFinite(loop.pan);
    view.pan.sync(loop.pan ?? 0);
    view.volume.peak(loop.output_db);
  });
  const masterRing = $("master-cycle");
  cycle(masterRing, data.master);
  const masterPlaying = data.drums.activity === "playing" ||
    data.loops.some((loop) => loop.ready && [2, 3, 4, 5].includes(loop.state));
  const masterKind = masterPlaying ? "play" :
    data.master.paused ? "pause" : data.master.loop_seconds > 0 ? "stop" : "empty";
  renderCycleState(masterRing, data.master.ready ? masterKind : "", t("Ciclo Master"));
  const clock = data.drums.clock;
  const drumRing = $("drum-cycle");
  const drumActivity = data.drums.activity;
  const drumKind = { playing: "play", paused: "pause", stopped: data.drums.settings.kit ? "stop" : "empty" }[drumActivity] || "";
  const drumNotice = { starting: t("Avvio"), error: t("Errore") }[drumActivity];
  drumRing.style.setProperty("--progress", String(["play", "pause"].includes(drumKind) ? (clock.fraction || 0) : 0));
  renderCycleState(drumRing, drumKind, t("Batteria"), drumNotice);
  $("beat").textContent =
    (clock.bar ?? "—") +
    "/" +
    (clock.bars ?? "—") +
    " · " +
    (clock.beat ?? "—") +
    "/" +
    clock.meter;
  setText($("drum-activity"), drumNotice ? t("Batteria · ") + drumNotice : "");
  $("connections").textContent =
    "FX · " +
    (fx.state.connected ? t("Collegato") : t("In attesa"));
  const pedalState = data.connections.pedal;
  lastPedal = pedalState;
  setText($("chocolate-connection"), (pedalState?.device || "Chocolate") + " · " +
    (data.connections.chocolate_connected ? t("Collegata") : t("Non collegata")));
  const choices = [["", t("Automatica (Chocolate)")],
    ...(pedalState?.devices || []).map(name => [name, name])];
  if (pedalState?.device && !pedalState.devices.includes(pedalState.device))
    choices.push([pedalState.device, pedalState.device + " · " + t("non collegata")]);
  options($("pedal-device"), choices);
  syncValue($("pedal-device"), pedalState?.device || "");
  $("pedal-device").disabled = !pedalState;
  $("pedal-learn").disabled = !pedalState?.device;
  $("pedal-learn").title = pedalState?.device ? "" : t("Scegli prima la pedaliera");
  // Shown only while a programmable pedal is connected (today the USB Chocolate).
  const pedal = data.connections.pedal_programmable;
  for (const [id, label] of [["chocolate-program", "Programma"], ["chocolate-restore", "Ripristina"]]) {
    $(id).hidden = !pedal;
    $(id).disabled = !pedal || !!data.connections.chocolate_programming;
    $(id).title = pedal ? t(label) + " " + pedal : "";
  }
  renderChocolate(active);
  updateDialog(data);
}
// One short line on what is playing, shown in the status bar whenever no
// message is pending: information only.
function activitySummary(data) {
  if (data.engine?.phase !== "running") return data.engine?.phase === "stopped" ? t("Motore spento") : "";
  const parts = [];
  if (data.drums?.activity === "playing") parts.push(`${t("Batteria")} ▶ ${data.drums.settings.tempo} BPM`);
  else if (data.drums?.activity === "paused") parts.push(`${t("Batteria")} ${t("in pausa")}`);
  const names = { 2: "REC", 3: "REC", 4: "Play", 5: "Dub" };
  (data.loops || []).forEach((loop, index) => {
    const label = !loop.ready ? null : loop.record_waiting ? t("attesa Sync") : names[loop.state];
    if (label) parts.push(`L${index + 1} ${label}`);
  });
  return parts.length ? parts.join(" · ") : t("Fermo");
}
function updateDialog(data) {
  if (Date.now() > localNoticeUntil)
    setText($("status"), data.status ? translateStatus(data.status) : activitySummary(data));
  const fx = data.effects;
  const current = fx.state;
  if (modalKind === "parameters" && parameterSession) {
    const session = parameterSession;
    if (fx.device !== session.device || current?.patch_number !== session.definition.patch) {
      closeDialog(); notice(t("Patch cambiata: riapri i parametri"));
    } else {
      const effect = current?.effects?.find(item =>
        item.slot === session.definition.slot && item.id === session.definition.effect_id);
      session.syncGui(fx, effect);
      const next = current?.parameter_editor;
      if (next && next.patch === session.definition.patch && next.slot === session.definition.slot &&
          next.effect_id === session.definition.effect_id) session.sync(next, fx);
    }
  }
  if (pendingParameters) {
    const request = pendingParameters;
    const definition = current?.parameter_editor;
    if (fx.device !== request.device || current?.patch_number !== request.patch) {
      pendingParameters = null;
      notice(t("Patch cambiata: riapri i parametri"));
    } else if (!fx.busy && fx.revision > request.revision) {
      if (fx.error) {
        pendingParameters = null;
        notice(translateStatus(fx.error));
      } else if (definition?.patch === request.patch && definition.slot === request.slot &&
                 String(definition.effect_id) === String(request.effectId)) {
        parameterDialog(definition);
      }
    }
  }
  if (modalKind === "tuner") {
    renderTuner(data.tuner);
  }
  if (modalKind === "pedal-learn") renderPedalLearn(data.connections.pedal);
}

function renderCycleState(ring, kind, label, fallback, countdown) {
  const descriptions = {
    empty: t("Vuoto"), rec: "REC", "rec-wait": t("REC: attesa Sync"),
    "play-wait": t("Play: attesa Sync"), play: "Play",
    dub: "DUB", pause: t("Pausa"), stop: "Stop",
  };
  let description = descriptions[kind] || fallback || t("Non pronto");
  const icon = ring.firstChild;
  ring.dataset.kind = kind;
  icon.dataset.kind = kind;
  const marks = { rec: "REC", "rec-wait": "REC", "play-wait": "WAIT", dub: "DUB" };
  // A scheduled REC or restart shows the beats left instead of REC/WAIT.
  const counting = (kind === "play-wait" || kind === "rec-wait") && Number.isInteger(countdown);
  setText(icon, counting ? String(countdown) : marks[kind] || "");
  icon.classList.toggle("countdown", counting);
  if (counting) description += " · " + t("battiti mancanti") + ": " + countdown;
  ring.setAttribute("aria-label", label + " · " + description);
  ring.title = description;
}

function renderLoopState(view, loop, number) {
  const stopped = !loop.loop_seconds ? "empty" : loop.paused ? "pause" : "stop";
  const states = { 0: "empty", 2: "rec", 3: "rec", 4: "play", 5: "dub", 14: stopped };
  // A loop that already holds a track waits to restart, not to record.
  const waiting = loop.loop_seconds > 0 ? "play-wait" : "rec-wait";
  const kind = loop.ready ? (loop.record_waiting ? waiting : states[loop.state] || "") : "";
  view.card.classList.toggle("record-waiting", kind === "rec-wait");
  view.card.classList.toggle("play-waiting", kind === "play-wait");
  const notice = loop.ready ? t(loop.state === 1 ? "Attesa REC" : "Attesa") : t("Non pronto");
  view.status.hidden = !!kind;
  setText(view.status, kind ? "" : notice);
  renderCycleState(view.ring, kind, t("Ciclo loop ") + number, notice, loop.wait_beats);
}

const centsFormat = new Intl.NumberFormat(language, {
  maximumFractionDigits: 1, minimumFractionDigits: 1, signDisplay: "exceptZero",
});
function renderTuner(tuner) {
  const pitch = tuner?.pitch;
  const cents = pitch?.cents ?? 0;
  const direction = cents < -5 ? "low" : cents > 5 ? "high" : "center";
  $("tuner-reading").dataset.pitch = pitch ? direction : "idle";
  $("tuner-reading").classList.toggle("held", Boolean(pitch?.held));
  setText($("tuner-note"), pitch?.note ?? "—");
  setText($("tuner-octave"), pitch?.octave ?? "");
  $("tuner-scale").style.setProperty("--needle", `${50 + Math.max(-50, Math.min(50, cents))}%`);
  setText($("tuner-value"), pitch ? `${fixed(pitch.frequency)} Hz · ${centsFormat.format(cents)} cent` : "");
  const status = pitch
    ? { low: t("Alza l’intonazione"), center: t("Accordata"), high: t("Abbassa l’intonazione") }[direction]
    : tuner?.selected === false ? t("Attiva PLAY su un ingresso") : t("Suona una corda");
  if ($("tuner-status").textContent !== status) $("tuner-status").textContent = status;
}

$("tuner-open").onclick = async () => {
  if (openPanel("tuner")) return;
  showDialog(t("Accordatore · A4 440 Hz"), "tuner");
  const box = make("div", undefined, "tuner-reading");
  box.id = "tuner-reading";
  const note = make("span", "—", "tuner-note");
  note.id = "tuner-note";
  const octave = make("span", undefined, "tuner-octave");
  octave.id = "tuner-octave";
  const face = make("div", undefined, "tuner-face");
  face.append(note, octave);
  const scale = make("div", undefined, "tuner-scale");
  scale.id = "tuner-scale";
  scale.setAttribute("aria-hidden", "true");
  const track = make("div", undefined, "tuner-track");
  track.append(make("span", undefined, "tuner-needle"));
  const ticks = make("div", undefined, "tuner-ticks");
  for (const label of ["−50", "−25", "0", "+25", "+50"]) ticks.append(make("span", label));
  scale.append(track, ticks);
  const status = make("div", undefined, "tuner-status");
  status.id = "tuner-status";
  status.setAttribute("role", "status");
  const value = make("div", undefined, "tuner-cents");
  value.id = "tuner-value";
  box.append(face, scale, status, value);
  $("modal-body").append(box);
  renderTuner();
  leaseLast = Date.now();
  await command({ kind: "tuner", client: tunerClient, enabled: true });
};
// Windows and macOS only: the cards of the JACK server FX-Kit starts. Both are applied
// together, so JACK restarts once.
let audioCards = null;
$("cards-open").onclick = () => {
  const cards = audioCards;
  if (!cards) return;
  const rate = new Intl.NumberFormat(language, { maximumFractionDigits: 1 });
  const field = (label, devices, chosen) => {
    const select = make("select");
    const items = [["", t("Predefinita del sistema")], ...devices.map(({ name, label, rate: hz }) =>
      [name, label + (hz ? " · " + rate.format(hz / 1000) + " kHz" : "")])];
    if (chosen && !devices.some(({ name }) => name === chosen))
      items.push([chosen, chosen.replace(/^.*?::/, "") + " · " + t("non collegata")]);
    options(select, items, chosen || "");
    select.value = chosen || "";
    const box = make("label", label);
    box.append(select);
    return [box, select];
  };
  const [inputBox, input] = field(t("Ingresso"), cards.inputs, cards.input);
  const [outputBox, output] = field(t("Uscita"), cards.outputs, cards.output);
  const fields = make("div", undefined, "card-fields");
  fields.append(inputBox, outputBox);
  const actions = make("div", undefined, "actions");
  actions.append(button(t("Annulla"), closeDialog, undefined, "close"), button(t("Applica"), async () => {
    const payload = { kind: "audio-cards", input: input.value, output: output.value };
    closeDialog();
    notice(t("Schede audio: applicazione in corso…"));
    await command(payload);
  }, undefined, "confirm"));
  showDialog(t("Schede audio"), "cards", false, fields,
    make("p", t("Le due schede devono avere la stessa frequenza. Applica riavvia l’audio: ferma prima le registrazioni. Se una scheda scelta viene scollegata si usa quella predefinita del sistema finché non torna.")),
    actions);
};
// A phone or tablet as remote control: access from the network is off until asked.
function phoneContent(access) {
  const nodes = [make("p", t("Inquadra il codice con la fotocamera del telefono o del tablet, collegato alla stessa rete: si apre la vista da palco con batteria, loop e pedaliera."))];
  const box = make("div", undefined, "phone-code");
  if (access.qr) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    const path = document.createElementNS(svg.namespaceURI, "path");
    // Four light modules around the code, as readers require.
    svg.setAttribute("viewBox", `-4 -4 ${access.qr.size + 8} ${access.qr.size + 8}`);
    svg.setAttribute("shape-rendering", "crispEdges");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", t("Codice QR per il telefono"));
    path.setAttribute("d", access.qr.path);
    svg.append(path);
    box.append(svg);
  } else box.append(make("span", t(access.enabled ? "Nessuna rete collegata" : "Accesso dal telefono spento")));
  const address = make("p", access.origin || "—", "phone-address");
  const actions = make("div", undefined, "actions");
  actions.append(button(t(access.enabled ? "Spegni l’accesso" : "Accendi l’accesso"), async () => {
    for (const control of actions.children) control.disabled = true;
    try {
      const next = await api(access.enabled ? "stage/off" : "stage/on", {});
      if (modalKind === "phone") $("modal-body").replaceChildren(...phoneContent(next));
    } catch (error) {
      notice(error.message);
      for (const control of actions.children) control.disabled = false;
    }
  }, undefined, "power"));
  nodes.push(box, address,
    make("p", t("Chi inquadra il codice può suonare con la pedaliera, ma non vede file, collegamenti e impostazioni. Usalo su una rete fidata: il collegamento non è cifrato. Spegnendo l’accesso il codice scade.")),
    actions);
  return nodes;
}
$("phone-open").onclick = async () => {
  try {
    showDialog(t("Telefono"), "phone", false, ...phoneContent(await api("stage")));
  } catch (error) {
    notice(error.message);
  }
};
let routes,
  routeLast = 0,
  leaseLast = 0;
$("routing-open").onclick = async () => {
  if (openPanel("routing")) return;
  routingView = "diagram";
  showDialog("Routings", "routing");
  await refreshRouting();
};
let routingRenderKey = "";
let routingView = "diagram";
async function refreshRouting(force = false) {
  try {
    const data = await api(routingView === "matrix" ? "routing?matrix=1" : "routing");
    if (modalKind !== "routing") return;
    routes = data;
    const key = JSON.stringify([data.layout, data.endpoints, data.monitor, data.bypass_sources, data.bypassed,
      routingView === "matrix" ? [data.matrix, data.matrix_volumes] : routingView === "graph" ? data.graph : null]);
    const body = $("modal-body");
    const adjusting = body.querySelector("[data-adjusting], .dial-knob[aria-busy=true]");
    if (!adjusting && (force || (!body.querySelector(".routing-views") || routingRenderKey !== key) &&
        !document.activeElement?.matches(".routing-node-toggle"))) {
      routingRenderKey = key;
      renderRouting();
    }
  } catch (error) {
    notice(error.message);
  }
}
function liveValue(control, initial, payload, restore) {
  let latest = initial;
  let applied = initial;
  let pending = false;
  let timer = null;
  let lastSent = -Infinity;

  function schedule(immediate = false) {
    if (pending) return;
    if (timer !== null) clearTimeout(timer);
    timer = null;
    if (latest === applied) {
      control.removeAttribute("aria-busy");
      return;
    }
    control.setAttribute("aria-busy", "true");
    const delay = immediate ? 0 : Math.max(0, 50 - (performance.now() - lastSent));
    if (delay) timer = setTimeout(send, delay);
    else void send();
  }

  async function send() {
    timer = null;
    pending = true;
    const db = latest;
    lastSent = performance.now();
    const accepted = await command(payload(db));
    pending = false;
    if (accepted) applied = db;
    else if (latest === db) {
      latest = applied;
      restore(applied);
    }
    schedule();
  }

  return {
    change(db) {
      latest = db;
      schedule();
    },
    flush() { schedule(true); },
    sync(db) {
      if (pending || timer !== null || control.hasAttribute("data-adjusting") ||
          performance.now() - lastSent < 350) return;
      latest = applied = db;
      restore(db);
    },
  };
}

function outputEndpoint(node) {
  return routes.endpoints.find((item) =>
    item.role === "output" && JSON.stringify(item.ports) === JSON.stringify(node.ports));
}
// The loop volume, shared by the loop panel and its box in the Routings.
function loopVolumeKnob(number, loop) {
  const volume = volumeKnob({
    db: loop?.volume_db ?? 0, label: contextLabel(number), step: 0.1, max: 0,
    payload: db => ({ kind: "loop-volume", loop: number, db }),
  });
  volume.knob.disabled = !loop?.ready || !Number.isFinite(loop?.volume_db);
  return volume;
}
// The volume knob of a box: outputs, Master Out, each input's PRE, monitor, each loop and drums.
function routingKnob(node) {
  if (node.role === "output") {
    const endpoint = outputEndpoint(node);
    if (!endpoint) return null;
    const volume = volumeKnob({
      db: endpoint.db ?? 0, label: t(endpoint.label), step: 0.1,
      payload: db => ({ kind: "output-volume", ports: endpoint.ports, db }),
    });
    volume.box.dataset.outputPorts = JSON.stringify(endpoint.ports);
    volume.knob.dataset.route = "output:" + volume.box.dataset.outputPorts;
    return volume;
  }
  if (String(node.id).startsWith("pre-")) {
    const volume = channelVolumeKnob(node.channel, state?.channels?.[node.channel]);
    volume.box.dataset.channelVolume = String(node.channel);
    volume.knob.dataset.route = "pre-volume:" + node.channel;
    return volume;
  }
  if (node.id === "source-drums") {
    const volume = drumVolumeKnob(state?.drums?.settings?.db ?? -18);
    volume.box.dataset.drumVolume = "";
    volume.knob.dataset.route = "drum-volume";
    return volume;
  }
  if (node.role === "master") {
    const volume = volumeKnob({
      db: routes.master_db ?? 0, label: t(node.label), step: 0.1,
      payload: db => ({ kind: "master-volume", db }),
    });
    volume.box.dataset.masterVolume = "";
    volume.knob.dataset.route = "master-volume";
    return volume;
  }
  if (node.client === "FXKit_Monitor") {
    const volume = volumeKnob({
      db: routes.monitor_db ?? 0, label: t("Monitor"), step: 0.1, active: !!routes.monitor,
      payload: db => ({ kind: "monitor-volume", db }),
    });
    volume.box.dataset.monitorVolume = "";
    volume.knob.dataset.route = "monitor-volume";
    return volume;
  }
  const loopNumber = /^source-(\d+)$/.exec(String(node.id))?.[1];
  if (loopNumber) {
    const number = Number(loopNumber);
    const volume = loopVolumeKnob(number, state?.loops?.[number - 1]);
    volume.box.dataset.loopVolume = loopNumber;
    volume.knob.dataset.route = "loop-volume:" + loopNumber;
    return volume;
  }
  return null;
}
function updateRoutingMeters(levels) {
  if (modalKind !== "routing") return;
  const peaks = new Map((levels?.outputs || []).map((item) =>
    [JSON.stringify(item.ports), item.peaks]));
  const meter = (box, db) => paintDialMeter(box.querySelector(".dial-meter"), db);
  for (const box of document.querySelectorAll(".routing-canvas [data-output-ports]"))
    meter(box, Math.max(-60, ...(peaks.get(box.dataset.outputPorts) || [])));
  for (const box of document.querySelectorAll(".routing-canvas [data-channel-volume]")) {
    const channel = state?.channels?.[Number(box.dataset.channelVolume)];
    meter(box, !channel || channel.muted ? -60 : channel.peak_db);
  }
  for (const box of document.querySelectorAll(".routing-canvas [data-drum-volume]"))
    meter(box, state?.drums?.output_db ?? -60);
  for (const box of document.querySelectorAll(".routing-canvas [data-monitor-volume]"))
    meter(box, levels?.monitor ?? -60);
  for (const box of document.querySelectorAll(".routing-canvas [data-master-volume]"))
    meter(box, levels?.master ?? -60);
  for (const box of document.querySelectorAll(".routing-canvas [data-loop-volume]"))
    meter(box, state?.loops?.[Number(box.dataset.loopVolume) - 1]?.output_db ?? -60);
}
function routingToggle(label, name, payload, active) {
  const control = button(label, async () => {
    control.disabled = true;
    try {
      if (await command(payload)) await refreshRouting(true);
    } finally {
      control.disabled = false;
    }
  }, "routing-node-toggle");
  control.setAttribute("aria-label", name);
  control.title = name;
  if (active !== undefined) pressed(control, active);
  return control;
}
function routingNodeLabel(node) {
  if (!String(node.id).startsWith("pre-")) return t(node.label);
  const channel = state?.channels?.[node.channel];
  return channel ? channelName(channel, node.channel) + " · " + channelEffects(channel) : t(node.label);
}
function routingNodeControls(node) {
  const controls = [];
  if (String(node.id).startsWith("pre-")) {
    // Each input's PRE: On/Off of the effects, then mute.
    const channel = state?.channels?.[node.channel];
    const device = catalog.devices.find((item) => item.id === channel?.device);
    const on = !!device?.switchable && !channel?.pre_off;
    const pre = routingToggle(on ? "On" : "Off", routingNodeLabel(node) + " · " + t("Effetti PRE On/Off"),
      { kind: "channel-pre", channel: node.channel, enabled: !on }, on);
    pre.disabled = !device?.switchable;
    controls.push(pre);
  } else if (node.role === "input" || node.role === "output") {
    if (!node.ports?.length) return controls;
    const endpoint = node.role === "output" ? outputEndpoint(node) : null;
    if (endpoint?.ports.length === 2) controls.push(routingToggle("L↔R", t("Scambia i canali sinistro e destro") + " · " + endpoint.label,
      { kind: "output-order", ports: endpoint.ports, reversed: !endpoint.channels_reversed }, !!endpoint.channels_reversed));
    controls.push(routingToggle(node.selected ? "On" : "Off", node.label + " · PLAY",
      { kind: "routing", role: node.role, ports: node.ports, enabled: !node.selected }, node.selected));
    if (node.role === "input" && node.input_pair?.length) {
      const joined = node.ports.length !== 2;
      const label = joined ? "Stereo" : t("Separa");
      controls.push(routingToggle(label, node.label + " · " + label, {
        kind: "input-pair", ports: node.input_pair, joined,
      }));
    }
  } else if (node.client === "FXKit_Monitor") {
    controls.push(routingToggle(routes.monitor ? "On" : "Off", node.label, {
      kind: "monitor", enabled: !routes.monitor,
    }, routes.monitor));
  } else if (routes.bypass_sources.some((source) => source.client === node.client)) {
    const active = routes.bypassed.includes(node.client);
    controls.push(routingToggle(active ? "Bypass" : "On", node.label + " · Bypass", {
      kind: "bypass", client: node.client, enabled: !active,
    }, !active));
  }
  return controls;
}
function routingDiagram(layout) {
  const ns = "http://www.w3.org/2000/svg";
  const canvas = make("div", undefined, "routing-canvas");
  const svg = document.createElementNS(ns, "svg");
  svg.classList.add("routing-diagram");
  svg.setAttribute("viewBox", `0 0 ${layout.width} ${layout.height}`);
  svg.setAttribute("role", "group");
  svg.setAttribute(
    "aria-label",
    t("Flussi audio: ingressi, effetti, loop, batteria, Master Out e uscite"),
  );
  canvas.append(svg);
  function placeControl(control, x, y, width) {
    const position = make("div", undefined, "routing-control");
    position.style.left = `${100 * x / layout.width}%`;
    position.style.top = `${100 * y / layout.height}%`;
    position.style.width = `${100 * width / layout.width}%`;
    position.append(control);
    canvas.append(position);
  }
  const nodes = new Map(layout.nodes.map((n) => [JSON.stringify(n.id), n]));
  const outputSources = new Set();
  const outputTargets = new Set();
  const middle = (node) => node.y + node.height / 2;
  function wire(d, cls, title) {
    const path = document.createElementNS(ns, "path");
    path.setAttribute("d", d);
    if (cls) path.classList.add(cls);
    if (title) {
      const tip = document.createElementNS(ns, "title");
      setText(tip, title);
      path.append(tip);
    }
    svg.append(path);
  }
  function drawWire(from, to, lane, cls, title) {
    const x = from.x + from.width;
    const y = middle(from);
    const tx = to.x;
    const ty = middle(to);
    const mid = (x + tx) / 2;
    wire(lane == null
      ? `M${x} ${y}H${mid}V${ty}H${tx}`
      : `M${x} ${y}h12V${lane}H${tx - 12}V${ty}H${tx}`, cls, title);
  }
  for (const [a, b, , lane, direct] of layout.edges) {
    const from = nodes.get(JSON.stringify(a));
    const to = nodes.get(JSON.stringify(b));
    if (!from || !to) continue;
    // A link of the JACK matrix gets its own lane below the blocks, to an
    // output (past the FX-Kit mix) or to the Master Out.
    if (direct) {
      drawWire(from, to, lane ?? layout.height - 12, "direct", t("Collegamento diretto (matrice JACK)"));
      continue;
    }
    if (to.role !== "output") {
      drawWire(from, to, lane);
      continue;
    }
    outputSources.add(from);
    outputTargets.add(to);
  }
  if (outputTargets.size) {
    const entries = [...outputSources];
    const exits = [...outputTargets];
    const busX = (Math.max(...entries.map((node) => node.x + node.width)) +
      Math.min(...exits.map((node) => node.x))) / 2;
    const levels = [...entries, ...exits].map(middle);
    wire(`M${busX} ${Math.min(...levels)}V${Math.max(...levels)}`);
    for (const node of entries) wire(`M${node.x + node.width} ${middle(node)}H${busX}`);
    for (const node of outputTargets) wire(`M${busX} ${middle(node)}H${node.x}`);
  }
  for (const [column, title] of Object.entries(layout.headings)) {
    const text = document.createElementNS(ns, "text");
    text.setAttribute("x", layout.column_x[column]);
    text.setAttribute("y", 18);
    text.classList.add("heading");
    setText(text, t(title));
    svg.append(text);
  }
  for (const node of layout.nodes) {
    const rect = document.createElementNS(ns, "rect");
    for (const key of ["x", "y", "width", "height"])
      rect.setAttribute(key, node[key]);
    rect.setAttribute("rx", 8);
    // A PRE in bypass is dashed like the other blocks without processing.
    const bypassed = String(node.id).startsWith("pre-") && channelBypassed(state?.channels?.[node.channel]);
    rect.classList.add(node.connected && !bypassed ? "connected" : "idle");
    if (node.selected) rect.classList.add("selected");
    if (node.muted) rect.classList.add("muted");
    const text = document.createElementNS(ns, "text");
    text.setAttribute("x", node.x + 8);
    // Every box has the same size: name on top, buttons below, knob on the right.
    const knob = routingKnob(node);
    const controls = routingNodeControls(node);
    const side = knob ? 46 : 0;
    const stacked = controls.length > 0 || !!knob;
    text.setAttribute("y", stacked ? node.y + 17 : node.y + node.height / 2 + 4);
    // The PRE sits beside its input: the box shows only its effects.
    const channel = String(node.id).startsWith("pre-") ? state?.channels?.[node.channel] : null;
    setText(text, channel ? channelEffects(channel) : routingNodeLabel(node));
    const title = document.createElementNS(ns, "title");
    setText(title, routingNodeLabel(node) + (node.muted ? " · " + t("Muto") : "") +
      (node.connected ? t(" · collegato") : t(" · scollegato")));
    rect.append(title);
    svg.append(rect, text);
    if (stacked) {
      // Clip long names before the knob, retaining the full name in its tooltip.
      const clip = document.createElementNS(ns, "clipPath");
      const clipId = "routing-label-" + svg.childElementCount;
      clip.id = clipId;
      const area = document.createElementNS(ns, "rect");
      area.setAttribute("x", node.x + 8);
      area.setAttribute("y", node.y);
      area.setAttribute("width", node.width - 16 - side);
      area.setAttribute("height", node.height);
      clip.append(area);
      svg.append(clip);
      text.setAttribute("clip-path", `url(#${clipId})`);
      if (controls.length) {
        const group = make("div", undefined, "routing-node-controls");
        group.append(...controls);
        placeControl(group, node.x + 8, node.y + 24, node.width - 16 - side);
      }
      if (knob) placeControl(knob.box, node.x + node.width - 48, node.y + (node.height - 40) / 2, 40);
    }
  }
  return canvas;
}
// The whole JACK graph, read-only: the engine lays it out in columns. A box
// under the pointer, or chosen with a click or Enter, lights up its path.
let graphPinned = null;
const graphKinds = [["audio", "Audio FX-Kit"], ["direct", "Collegamento diretto"], ["midi", "MIDI"]];
function routingGraph(layout) {
  const ns = "http://www.w3.org/2000/svg";
  const add = (parent, tag, attributes, cls) => {
    const item = document.createElementNS(ns, tag);
    for (const [key, value] of Object.entries(attributes)) item.setAttribute(key, value);
    if (cls) item.setAttribute("class", cls);
    parent.append(item);
    return item;
  };
  const canvas = make("div", undefined, "routing-canvas");
  const svg = add(canvas, "svg", { viewBox: `0 0 ${layout.width} ${layout.height}`, role: "group",
    "aria-label": t("Grafo JACK") }, "routing-diagram routing-graph");
  const name = node => node.label.split(" · ").map(part => {
    const [, word, id] = /^(Effetto|Volume) (.+)$/.exec(part) || [];
    return id ? t(word) + " " + id : t(part);
  }).join(" · ");
  const identity = node => node.client + (node.outputs.length ? ":out" : ":in");
  const wires = layout.wires.map(wire => {
    const path = add(svg, "path", { d: wire.d }, wire.kind);
    setText(add(path, "title", {}), wire.source + " → " + wire.target +
      (Number.isFinite(wire.db) ? " · " + Number(wire.db.toFixed(1)) + " dB" : ""));
    return { ...wire, path };
  });
  const boxes = layout.nodes.map(node => {
    const linked = wires.filter(wire => wire.from === node.id || wire.to === node.id);
    const box = add(svg, "svg", { x: node.x, y: node.y, width: node.width, height: node.height,
      tabindex: "0", role: "button", "aria-pressed": "false",
      "aria-label": name(node) + ": " + linked.map(wire => wire.source + " → " + wire.target).join(", ") }, "graph-node");
    box.dataset.route = "graph:" + identity(node);
    setText(add(box, "title", {}), [name(node), node.title, node.client].filter(Boolean).join("\n"));
    add(box, "rect", { x: 1, y: 1, width: node.width - 2, height: node.height - 2, rx: 8 },
      linked.length ? "connected" : "idle");
    setText(add(box, "text", { x: 9, y: 17 }, "graph-name"), name(node));
    for (const [ports, x, anchor] of [[node.inputs, 9, "start"], [node.outputs, node.width - 9, "end"]])
      ports.forEach((port, row) => setText(add(box, "text", { x, y: node.head + node.row * (row + .5) + 4,
        "text-anchor": anchor }, "graph-port"), port.label));
    return { node, box };
  });
  // Everything that reaches the box and everything it reaches.
  function focus(id) {
    const reached = new Set();
    const follow = (start, here, there) => {
      const seen = new Set([start]);
      const queue = [start];
      while (queue.length) {
        const current = queue.pop();
        for (const wire of wires) if (wire[here] === current) {
          reached.add(wire);
          if (!seen.has(wire[there])) { seen.add(wire[there]); queue.push(wire[there]); }
        }
      }
      return seen;
    };
    const lit = id == null ? null : new Set([...follow(id, "from", "to"), ...follow(id, "to", "from")]);
    for (const wire of wires) wire.path.classList.toggle("dim", !!lit && !reached.has(wire));
    for (const { node, box } of boxes) {
      box.classList.toggle("dim", !!lit && !lit.has(node.id));
      box.setAttribute("aria-pressed", String(identity(node) === graphPinned));
    }
  }
  const pinned = () => boxes.find(({ node }) => identity(node) === graphPinned)?.node.id;
  for (const { node, box } of boxes) {
    const toggle = event => {
      event.stopPropagation();
      graphPinned = graphPinned === identity(node) ? null : identity(node);
      focus(pinned());
    };
    box.addEventListener("click", toggle);
    box.addEventListener("keydown", event => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      toggle(event);
    });
    box.addEventListener("pointerenter", event => { if (event.pointerType === "mouse") focus(node.id); });
    box.addEventListener("pointerleave", () => focus(pinned()));
  }
  svg.addEventListener("click", () => { graphPinned = null; focus(null); });
  focus(pinned());
  return canvas;
}
function routingGraphLegend(layout) {
  const legend = make("div", undefined, "graph-legend");
  for (const [kind, label] of graphKinds) {
    if (!layout.wires.some(wire => wire.kind === kind)) continue;
    const item = make("span", undefined, "graph-legend-item " + kind);
    item.append(make("i"), make("span", t(label)));
    legend.append(item);
  }
  return legend;
}
function matrixPortLabel(name, port) {
  const { client, track, detail } = port.label || {};
  const nameParts = (client || name).split(" · ").map(t);
  const channel = detail ? t(detail[0]) + detail[1] : "";
  return [nameParts.join(" · "), [track, channel].filter(Boolean).join(" · ")];
}

// Stereo pairs in the JACK matrix start joined, one row/column per pair;
// Separa splits a pair into its channels and Stereo joins it again, as the
// input pairs of the Routings. The split pairs are kept by this browser.
const matrixSplitKey = "fx-kit-matrix-split";
const matrixSplit = new Set((() => {
  try { return JSON.parse(localStorage.getItem(matrixSplitKey)) || []; } catch { return []; }
})());
function matrixPairKey(entry) {
  return (entry.port.output ? "out:" : "in:") + JSON.stringify(entry.port.label.stereo[0]);
}
function matrixEndpoints(entries) {
  const candidates = new Map();
  for (const entry of entries) {
    if (!entry.port.label?.stereo) continue;
    const key = matrixPairKey(entry);
    if (!candidates.has(key)) candidates.set(key, []);
    candidates.get(key).push(entry);
  }

  return entries.flatMap(entry => {
    const stereo = entry.port.label?.stereo;
    const key = stereo && matrixPairKey(entry);
    const pair = key && candidates.get(key);
    if (!(pair?.length === 2 && pair[0].port.label.stereo[1] !== pair[1].port.label.stereo[1]))
      return [{ names: [entry.name], label: entry.label }];
    if (matrixSplit.has(key)) return [{ names: [entry.name], label: entry.label, pair: stereo[1] === 0 ? key : null }];
    if (stereo[1] !== 0) return [];
    const track = entry.port.label.track;
    return [{ names: [entry.name, pair.find(member => member !== entry).name], pair: key,
      label: [entry.label[0], [track, t("Stereo")].filter(Boolean).join(" · ")] }];
  });
}

function matrixPortHeading(endpoint, scope) {
  const cell = make("th", undefined, scope === "row" ? "routing-port" : "routing-destination");
  cell.scope = scope;
  cell.title = endpoint.names.join("\n");
  cell.append(make("span", endpoint.label[0]));
  // Destination headings share one layout: name, channel and pair button
  // each in a fixed band, empty when missing, so that the columns line up.
  // Source rows: name on the first line, channel and pair button on the
  // second, in a band of fixed height also when either is missing, so that
  // the button never narrows the name and every row keeps the same height.
  const detail = scope === "row" ? make("div", undefined, "matrix-port-detail") : cell;
  if (scope === "row") cell.append(detail);
  if (endpoint.label[1] || scope === "col") detail.append(make("small", endpoint.label[1] || "\u00a0"));
  if (!endpoint.pair && scope === "col") cell.append(make("span", undefined, "matrix-pair-slot"));
  if (endpoint.pair) {
    const joined = endpoint.names.length === 2;
    const label = joined ? t("Separa") : "Stereo";
    const toggle = button(label, () => {
      if (joined) matrixSplit.add(endpoint.pair); else matrixSplit.delete(endpoint.pair);
      localStorage.setItem(matrixSplitKey, JSON.stringify([...matrixSplit]));
      renderRouting();
    }, "matrix-pair-toggle");
    toggle.setAttribute("aria-label", endpoint.label[0] + " · " + label);
    pressed(toggle, joined);
    detail.append(toggle);
  }
  return cell;
}

function rotaryKnob({ value, label, min, max, step = 1, active = true,
    format = String, valueTooltip = true, detent = null, onChange, onCommit = () => {}, dragScale = (max - min) / 180, pageStep = step * 10 }) {
  const knob = make("button", undefined, "dial-knob");
  knob.type = "button"; knob.disabled = !active;
  knob.setAttribute("role", "slider"); knob.setAttribute("aria-label", label);
  knob.setAttribute("aria-valuemin", String(min)); knob.setAttribute("aria-valuemax", String(max));
  let current = value, startY, startValue, wheelCommit;
  function paint(next) {
    current = Math.min(max, Math.max(min, next));
    knob.style.setProperty("--needle", (current - min) / (max - min || 1) * 270 - 135 + "deg");
    knob.setAttribute("aria-valuenow", String(current)); knob.setAttribute("aria-valuetext", format(current));
    knob.title = valueTooltip ? label + " · " + format(current) : label;
  }
  function change(next, magnetic = false) {
    if (magnetic && detent && Math.abs(next - detent.value) <= detent.radius) next = detent.value;
    const value = Math.min(max, Math.max(min, Number((min + Math.round((next - min) / step) * step).toFixed(9))));
    if (value === current) return;
    paint(value); onChange(value);
  }
  knob.onpointerdown = event => {
    if (event.button !== 0 || knob.disabled) return;
    knob.setPointerCapture(event.pointerId); knob.dataset.adjusting = "";
    startY = event.clientY; startValue = current;
  };
  knob.onpointermove = event => {
    if (knob.hasPointerCapture(event.pointerId)) change(startValue + (startY - event.clientY) * dragScale * (event.shiftKey ? .1 : 1), true);
  };
  knob.onpointerup = event => {
    if (knob.hasPointerCapture(event.pointerId)) knob.releasePointerCapture(event.pointerId);
  };
  knob.onlostpointercapture = () => { delete knob.dataset.adjusting; onCommit(); };
  knob.onkeydown = event => {
    const next = { ArrowUp: current + step, ArrowRight: current + step, ArrowDown: current - step,
      ArrowLeft: current - step, PageUp: current + pageStep, PageDown: current - pageStep, Home: min, End: max };
    if (!Object.hasOwn(next, event.key)) return;
    event.preventDefault(); change(next[event.key]);
  };
  // The mouse wheel turns the knob under the pointer; Shift for fine steps.
  const wheelStep = Math.max(step, Math.round((max - min) / 120 / step) * step);
  knob.addEventListener("wheel", event => {
    // Shift+wheel arrives as a horizontal scroll in WebKit and Chrome.
    const delta = event.deltaY || event.deltaX;
    if (knob.disabled || !delta) return;
    event.preventDefault();
    const amount = event.shiftKey ? step : wheelStep;
    change(current + (delta < 0 ? amount : -amount));
    clearTimeout(wheelCommit); wheelCommit = setTimeout(onCommit, 250);
  }, { passive: false });
  paint(value);
  return { knob, paint };
}

function panKnob(number) {
  const box = make("div", undefined, "pan-dial");
  const label = make("span", "C", "pan-label");
  const direction = value => value === 0 ? "C" : value < 0 ? "L" : "R";
  const format = value => direction(value) + (value === 0 ? "" : " " + Math.round(Math.abs(value)));
  const dial = rotaryKnob({ value: 0, label: "Pan L/R · " + contextLabel(number), min: -100, max: 100,
    step: 1, active: false, detent: { value: 0, radius: 5 }, format, valueTooltip: false,
    onChange: value => { setText(label, direction(value)); live.change(value); },
    onCommit: () => live.flush() });
  const paint = value => { dial.paint(value); setText(label, direction(value)); };
  const live = liveValue(dial.knob, 0, pan => ({ kind: "loop-pan", loop: number, pan }), paint);
  dial.knob.ondblclick = () => { paint(0); live.change(0); live.flush(); };
  box.append(dial.knob, label);
  return { box, knob: dial.knob, sync: live.sync };
}

function volumeKnob({ db, label, payload, active = true, min = -60, max = maxGainDb, mute = true, step = 1 }) {
  const box = make("div", undefined, "volume-dial");
  const meter = make("div", undefined, "dial-meter");
  meter.setAttribute("role", "meter"); meter.setAttribute("aria-label", t("Livello audio") + " · " + label);
  meter.setAttribute("aria-valuemin", "-60"); meter.setAttribute("aria-valuemax", "0"); meter.setAttribute("aria-valuenow", "-60");
  const dial = rotaryKnob({ value: db, label: t("Volume") + " · " + label, min, max, step, active,
    dragScale: .5, pageStep: 6,
    format: value => mute && value <= min ? "−∞ dB" : (value > 0 ? "+" : "") + Number(value.toFixed(1)) + " dB",
    onChange: value => live.change(value), onCommit: () => live.flush() });
  const live = liveValue(dial.knob, db, payload, dial.paint);
  box.append(meter, dial.knob);
  return { box, knob: dial.knob, sync: live.sync, peak: db => paintDialMeter(meter, db) };
}

function paintDialMeter(meter, db) {
  const peak = Math.min(0, Math.max(-60, db ?? -60));
  meter.style.setProperty("--peak", (peak + 60) * 4.5 + "deg");
  meter.style.setProperty("--signal", peak >= -1 ? "#ff6871" : peak >= -9 ? "#edd56b" : "var(--green)");
  meter.setAttribute("aria-valuenow", String(peak));
}

function updateMatrixMeters(levels) {
  if (modalKind !== "routing" || routingView !== "matrix") return;
  const processed = new Map((levels?.routes || []).map(({ pair, peak }) => [JSON.stringify(pair), peak]));
  for (const box of document.querySelectorAll(".routing-matrix .volume-dial")) {
    const cell = box.closest("td");
    const connected = JSON.parse(cell.dataset.connected);
    const peak = Math.max(-60, ...connected.map(pair =>
      processed.get(JSON.stringify(pair)) ?? levels?.sources?.[pair[0]] ?? -60));
    paintDialMeter(box.querySelector(".dial-meter"), peak);
  }
}

function routingMatrix(ports, volumes = []) {
  const frame = make("div", undefined, "routing-frame routing-matrix");
  const entries = Object.entries(ports || {}).map(([name, port]) => ({
    name, port, label: matrixPortLabel(name, port),
  })).sort((a, b) => a.label[0].localeCompare(b.label[0], language) ||
    a.name.localeCompare(b.name, language, { numeric: true }));
  const sources = matrixEndpoints(entries.filter(({ port }) => port.output));
  const targets = matrixEndpoints(entries.filter(({ port }) => !port.output));
  if (!sources.length || !targets.length) {
    frame.append(make("p", t("Porte audio JACK esterne non disponibili")));
    return frame;
  }
  const routeVolumes = new Map(volumes.map(({ pair, db }) => [JSON.stringify(pair), db]));
  const table = make("table");
  const heading = table.createTHead().insertRow();
  const corner = make("th", undefined, "routing-port");
  corner.append(make("span", t("Sorgenti → Destinazioni")),
    make("small", sources.length + t(" sorgenti · ") + targets.length + t(" destinazioni")));
  heading.append(corner);
  for (const target of targets) heading.append(matrixPortHeading(target, "col"));
  const rows = table.createTBody();
  for (const source of sources) {
    const row = rows.insertRow();
    row.append(matrixPortHeading(source, "row"));
    for (const target of targets) {
      const pairs = Array.from({ length: Math.max(source.names.length, target.names.length) },
        (_, index) => [source.names[index] ?? source.names[0], target.names[index] ?? target.names[0]]);
      const connected = pairs.filter(([send, receive]) => ports[send].connections.includes(receive));
      const active = connected.length === pairs.length;
      const partial = connected.length > 0 && !active;
      const label = source.label.filter(Boolean).join(" · ") +
        " → " + target.label.filter(Boolean).join(" · ");
      const control = make("input");
      control.type = "checkbox";
      control.checked = active;
      control.indeterminate = partial;
      control.dataset.route = JSON.stringify(pairs);
      control.setAttribute("aria-label", label);
      control.title = pairs.map(pair => pair.join(" → ")).join("\n");
      control.onclick = event => {
        if (control.getAttribute("aria-disabled") === "true") event.preventDefault();
      };
      control.onchange = async () => {
        control.setAttribute("aria-disabled", "true");
        const enabled = control.checked;
        if (await command({ kind: "jack-connection", pairs, enabled })) {
          await refreshRouting(true);
        } else {
          control.checked = active;
          control.indeterminate = partial;
        }
        control.removeAttribute("aria-disabled");
      };
      const levelPair = (connected.length ? connected : pairs)[0];
      const db = routeVolumes.get(JSON.stringify(levelPair)) ?? 0;
      const cell = row.insertCell();
      cell.dataset.connected = JSON.stringify(connected);
      cell.dataset.link = active ? "on" : partial ? "partial" : "off";
      const controls = make("div", undefined, "matrix-controls");
      const volume = volumeKnob({
        db, label, active: connected.length > 0,
        payload: db => ({ kind: "matrix-volume", pairs, db }),
      });
      volume.knob.dataset.route = "gain:" + control.dataset.route;
      controls.append(control, volume.box);
      cell.append(controls);
    }
  }
  table.style.setProperty("--matrix-targets", targets.length);
  table.style.setProperty("--matrix-sources", sources.length);
  frame.append(table);
  return frame;
}

/* Sizes knobs and check boxes from the space each matrix cell receives. The
   share is computed from the frame, not from the cells, so growing controls
   cannot feed back into the measure. */
let matrixFit = null;
// The whole diagram, knobs included, scales to the window: no scrolling,
// unless a view asks for a smallest readable scale.
function fitDiagram(frame, layout, smallest = 0) {
  const canvas = frame.querySelector(".routing-canvas");
  canvas.style.width = layout.width + "px";
  canvas.style.height = layout.height + "px";
  const fit = () => {
    const scale = Math.max(smallest, Math.min(frame.clientWidth / layout.width, frame.clientHeight / layout.height));
    if (scale > 0) canvas.style.zoom = String(scale);
  };
  matrixFit = new ResizeObserver(fit);
  matrixFit.observe(frame);
  fit();
}
function fitMatrix(frame) {
  matrixFit?.disconnect();
  const table = frame.querySelector("table");
  if (!table) return;
  const fit = () => {
    const corner = table.tHead.rows[0].cells[0];
    const columns = table.tHead.rows[0].cells.length - 1;
    const rows = table.tBodies[0].rows.length;
    const width = (Math.max(frame.clientWidth, table.offsetWidth) - corner.offsetWidth) / columns;
    // From the frame only: a table taller than the frame must not keep its
    // knobs (and so its rows) large.
    const share = (frame.clientHeight - table.tHead.offsetHeight) / rows;
    const height = share;
    table.style.setProperty("--matrix-row", Math.max(53, share) + "px");
    const ring = Math.max(40, Math.min(88, (width - 24) * 0.62, (height - 10) * 0.86));
    table.style.setProperty("--audio-ring-size", ring + "px");
    table.style.setProperty("--matrix-check", Math.max(16, Math.min(26, ring * 0.32)) + "px");
    correctMatrixWindow(frame);
  };
  matrixFit = new ResizeObserver(fit);
  matrixFit.observe(frame);
  fit();
}
/* After the window has taken the requested size, whatever still scrolls
   (fonts, rounding, a scroll bar) is asked once more, a few times at most:
   only after a real change of the window size, never before it. */
let matrixCorrections = 0, matrixRequestSize = "";
function correctMatrixWindow(frame) {
  const size = window.innerWidth + "x" + window.innerHeight;
  if (!matrixCorrections || size === matrixRequestSize) return;
  const width = frame.scrollWidth - frame.clientWidth;
  const height = frame.scrollHeight - frame.clientHeight;
  matrixRequestSize = size;
  if (width <= 1 && height <= 1) {
    matrixCorrections = 0;
    return;
  }
  matrixCorrections--;
  requestWindowFit(() => [Math.max(0, width), Math.max(0, height)]);
}

/* The Routings window takes the size of its content: the diagram at the
   window's width, without empty space below it, and the JACK matrix with
   its cells at their standard size, growing or shrinking the window. A
   browser resizes its popup itself; the FX-Kit desktop window reads the
   difference (fxKitFitRequest: "id,width,height") and resizes
   natively, within the monitor. A view is fitted when it is shown and again
   only when its content changes size (boxes of the diagram, rows and
   columns of the matrix): the periodic refresh and the user's resizing
   are left alone. */
let fitRequestId = 0, fittedKey = "", diagramWidth = null;
// Published at once, in a single step, so that the window does not flicker
// through intermediate sizes; the desktop window ignores resizeBy.
function requestWindowFit(measure) {
  const [width, height] = measure();
  window.fxKitFitRequest = `${++fitRequestId},${width},${height}`;
  if (width || height) try { window.resizeBy(width, height); } catch { /* not allowed */ }
}
function fitDiagramWindow(frame, layout, fromOtherView) {
  requestWindowFit(() => {
    const width = fromOtherView && diagramWidth ? diagramWidth - window.innerWidth : 0;
    return [width, Math.ceil(layout.height * (frame.clientWidth + width) / layout.width - frame.clientHeight)];
  });
}
// Standard cells: the table's minimum width and its natural height with
// knobs and check boxes at their standard size, measured before painting.
function fitMatrixWindow(frame) {
  matrixCorrections = 3;
  matrixRequestSize = window.innerWidth + "x" + window.innerHeight;
  requestWindowFit(() => {
    const table = frame.querySelector("table");
    if (!table) return [0, 0];
    const width = parseFloat(getComputedStyle(table).minWidth) || frame.clientWidth;
    const saved = table.getAttribute("style") || "";
    table.style.height = "auto";
    table.style.minHeight = "0";
    table.style.setProperty("--matrix-row", "0px");
    table.style.setProperty("--audio-ring-size", "40px");
    table.style.setProperty("--matrix-check", "16px");
    const height = table.offsetHeight;
    table.setAttribute("style", saved);
    return [Math.ceil(width - frame.clientWidth), Math.ceil(height - frame.clientHeight)];
  });
}

function renderRouting() {
  if (!routes || modalKind !== "routing") return;
  matrixFit?.disconnect();
  const body = $("modal-body");
  const previousFrame = body.querySelector(".routing-frame");
  const previousScroll = previousFrame?.scrollLeft || 0;
  const previousTop = previousFrame?.scrollTop || 0;
  const previousRoute = document.activeElement?.dataset.route;
  body.replaceChildren();
  const views = make("div", undefined, "routing-views");
  for (const [view, label, icon] of [["diagram", t("Schema"), "routing"], ["matrix", t("Matrice JACK"), "matrix"], ["graph", t("Grafo JACK"), "link"]]) {
    const tab = button(label, () => {
      if (routingView === view) return;
      routingView = view;
      renderRouting();
      $("modal-body").querySelector('.routing-views [aria-pressed="true"]')?.focus();
      void refreshRouting();
    }, undefined, icon);
    pressed(tab, routingView === view);
    views.append(tab);
  }
  body.append(views);
  if (routingView === "matrix") {
    const frame = routingMatrix(routes.matrix, routes.matrix_volumes);
    body.append(frame);
    fitMatrix(frame);
    const table = frame.querySelector("table");
    const key = table ? `matrix:${table.tBodies[0].rows.length}x${table.tHead.rows[0].cells.length}` : "matrix";
    if (panelKind === "routing" && fittedKey !== key) {
      if (fittedKey.startsWith("diagram")) diagramWidth = window.innerWidth;
      fittedKey = key;
      fitMatrixWindow(frame);
    }
    updateMatrixMeters(state?.matrix_levels);
    if (previousFrame?.classList.contains("routing-matrix")) {
      frame.scrollLeft = previousScroll;
      frame.scrollTop = previousTop;
    }
  } else if (routingView === "graph") {
    const layout = routes.graph;
    const frame = make("div", undefined, "routing-frame routing-fit routing-scroll");
    if (!layout?.nodes?.length) {
      frame.append(make("p", t("Nessun collegamento JACK disponibile")));
      body.append(frame);
    } else {
      frame.append(routingGraph(layout));
      body.append(frame, routingGraphLegend(layout));
      fitDiagram(frame, layout, 0.65);
      if (previousFrame?.classList.contains("routing-scroll")) {
        frame.scrollLeft = previousScroll;
        frame.scrollTop = previousTop;
      }
      const key = `graph:${layout.width}x${layout.height}`;
      if (panelKind === "routing" && fittedKey !== key) {
        if (fittedKey.startsWith("diagram")) diagramWidth = window.innerWidth;
        fittedKey = key;
        // Natural size, within the monitor: beyond it the graph scales.
        requestWindowFit(() => [Math.ceil(layout.width - frame.clientWidth), Math.ceil(layout.height - frame.clientHeight)]);
      }
    }
  } else if (routes.layout) {
    const frame = make("div", undefined, "routing-frame routing-fit");
    frame.append(routingDiagram(routes.layout));
    body.append(frame);
    fitDiagram(frame, routes.layout);
    updateRoutingMeters(state?.output_levels || routes.levels);
    const key = `diagram:${routes.layout.width}x${routes.layout.height}`;
    if (panelKind === "routing" && fittedKey !== key) {
      const fromOtherView = !!fittedKey && !fittedKey.startsWith("diagram");
      fittedKey = key;
      fitDiagramWindow(frame, routes.layout, fromOtherView);
    }
  }
  if (previousRoute) {
    Array.from(body.querySelectorAll("[data-route]")).find(control => control.dataset.route === previousRoute)
      ?.focus({ preventScroll: true });
  }
}

async function loadCatalog() {
  const data = await api("catalog");
  $("native-editor").hidden = data.desktop_editors === false;
  options(
    $("device"),
    deviceOptions(data.devices),
  );
  options(
    $("fills"),
    data.fills.map((n) => [n, n === 0 ? t("No") : n + t(" batt.")]),
  );
  catalog = data;
  if (panelKind) return;
  buildLoops();
}
async function poll() {
  try {
    const data = await api("state");
    const phase = data.engine?.phase || "running";
    if (phase === "running" && !catalog) await loadCatalog();
    renderEngine(phase, data.engine?.error);
    // Also with the engine off: another card may be what it needs to start.
    audioCards = data.connections?.audio_cards;
    $("cards-open").hidden = !audioCards;
    if (!panelKind) renderLink(data);
    if (phase !== "running") return;
    renderJackTiming(data.output_levels?.jack);
    if (panelKind) {
      state = data;
      connected = true;
      updateDialog(data);
    } else update(data);
    if (panelKind) $("modal-body").inert = false;
    if (panelKind && !panelInitialized) {
      panelInitialized = true;
      if (panelKind === "routing") await refreshRouting();
      else if (panelKind === "tuner") await $("tuner-open").onclick();
      else if (panelKind === "help" && helpers[panelOptions.get("help")]) info(panelOptions.get("help"));
      else if (panelKind === "parameters") {
        const effects = data.effects.state;
        const effect = effects?.effects?.find(item => String(item.slot) === panelOptions.get("slot"));
        if (effect) await requestParameters(effects, effect);
        else notice(t("Effetto non disponibile"));
      }
    }
    updateRoutingMeters(data.output_levels);
    updateMatrixMeters(data.matrix_levels);
    const now = Date.now();
    if (modalKind === "routing" && now - routeLast > 1500) {
      routeLast = now;
      await refreshRouting();
    }
    if (modalKind === "tuner" && now - leaseLast > 4000) {
      leaseLast = now;
      await command({ kind: "tuner", client: tunerClient, enabled: true });
    }
  } catch (error) {
    connected = false;
    renderEngine("disconnected");
    notice(error.message);
  } finally {
    setTimeout(poll, 150);
  }
}
// Render the popup frame before fetching the engine state and the JACK graph.
if (panelKind === "routing") showDialog("Routings", "routing");
poll();
