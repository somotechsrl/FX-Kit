"use strict";
const $ = (id) => document.getElementById(id);
const make = (tag, text, cls) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
};
const button = (text, fn, cls) => {
  const node = make("button", text, cls);
  node.type = "button";
  node.addEventListener("click", fn);
  return node;
};
const fixed = (value) => Number(value || 0).toFixed(2);
let token =
  location.hash.slice(1) || sessionStorage.getItem("fx-kit-token") || "";
if (token) sessionStorage.setItem("fx-kit-token", token);
history.replaceState(null, "", location.pathname);
let catalog,
  state,
  connected = false,
  modalKind = null,
  effectTarget = "pre",
  effectKey = "",
  sceneKey = "",
  localNoticeUntil = 0,
  polling = true,
  routingPage = 0;
const loopViews = [],
  cycles = [];
const helpers = {
  drums: [
    "Batteria",
    "Il suono è generato dal motore locale. Sync usa il clock audio per allineare batteria e loop. Kit, genere e groove cambiano la selezione; il nuovo groove si avvia con Start. Il volume agisce anche durante la riproduzione.",
  ],
  master: [
    "Master Loop Control",
    "Play avvia o riprende la performance. Pausa sospende batteria e loop; Stop applica la sfumatura. I salvataggi conservano quattro tracce WAV, batteria, routings e impostazioni degli effetti supportati. Ferma il Master prima di caricare. Nuovo conserva l’audio e prepara un altro nome.",
  ],
  effects: [
    "Effetti PRE",
    "Seleziona un dispositivo e una patch. Premi il nome di un effetto per i parametri, oppure On/Off per attivarlo. Le modifiche vengono validate e rilette dal dispositivo. Gli editor originali si aprono sul desktop del PC che esegue FX-Kit. Non vengono inviati comandi di salvataggio dei preset alle pedaliere.",
  ],
  loop: [
    "Loop",
    "REC/PLAY registra un loop vuoto, chiude REC oppure riavvia una registrazione esistente. DUB aggiunge una sovraincisione; Undo annulla l’ultimo DUB. Stop/Restart ferma o riavvia. Clear cancella. A · Loop sceglie se attendere il prossimo giro per REC Sync, mantenendo la base. Chocolate: A REC/PLAY, B DUB, B lungo Undo, C Stop/Restart, C lungo Clear; D cambia contesto.",
  ],
  routing: [
    "Routings",
    "Scegli un ingresso e un’uscita; premi la selezione attiva per disattivarla. Monitor collega il segnale live al mix. Il volume è conservato per ogni destinazione. Le altre applicazioni audio mantengono i propri collegamenti.",
  ],
};
function notice(text) {
  $("status").textContent = text;
  localNoticeUntil = Date.now() + 5000;
}
async function api(path, payload) {
  const response = await fetch("/api/" + path, {
    method: payload === undefined ? "GET" : "POST",
    headers: {
      Authorization: "Bearer " + token,
      ...(payload === undefined ? {} : { "Content-Type": "application/json" }),
    },
    ...(payload === undefined ? {} : { body: JSON.stringify(payload) }),
  });
  const data = await response.json();
  if (!response.ok) throw Error(data.error || "Il motore non risponde");
  return data;
}
async function command(payload) {
  try {
    await api("command", payload);
    return true;
  } catch (error) {
    notice(error.message);
    return false;
  }
}
function showDialog(title, kind) {
  modalKind = kind;
  $("modal").append(document.querySelector(".status-bar"));
  $("modal-title").textContent = title;
  $("modal-body").replaceChildren();
  if (!$("modal").open) $("modal").showModal();
}
function closeDialog() {
  if (modalKind === "tuner") command({ kind: "tuner", enabled: false });
  modalKind = null;
  $("modal").close();
  document.body.append(document.querySelector(".status-bar"));
}
$("modal-close").onclick = closeDialog;
$("modal").addEventListener("cancel", (event) => {
  event.preventDefault();
  closeDialog();
});
document
  .querySelectorAll("[data-help]")
  .forEach((node) => (node.onclick = () => info(node.dataset.help)));
function info(key) {
  const [title, text] = helpers[key];
  showDialog(title, "help");
  $("modal-body").append(make("p", text));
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
      ...items.map(([value, label]) => {
        const option = make("option", label);
        option.value = value;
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
requestAnimationFrame(animate);
function transport(container, kind) {
  for (const [text, action, cls] of [
    ["A · Play", "start", "play"],
    ["B · Pausa", "pause", ""],
    ["C · Stop", "stop", "stop"],
  ])
    container.append(button(text, () => command({ kind, action }), cls));
}
transport($("master-transport"), "master");
transport($("drum-transport"), "drums");
$("drum-transport").firstChild.textContent = "A · Start";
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
$("drum-volume").oninput = () => {
  $("drum-db").textContent = fixed($("drum-volume").value) + " dB";
};
$("drum-volume").onchange = () =>
  command({
    kind: "drum-settings",
    settings: { db: Number($("drum-volume").value) },
  });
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
$("patch-prev").onclick = () =>
  command({ kind: "effect", command: { op: "patch-previous" } });
$("patch-next").onclick = () =>
  command({ kind: "effect", command: { op: "patch-next" } });
$("native-editor").onclick = () => command({ kind: "native-editor" });
$("scene-actions").addEventListener("click", (event) => {
  const action = event.target.dataset.scene;
  if (!action) return;
  if (action === "new") {
    $("scene-name").value = "";
    command({ kind: "scene", action });
    return;
  }
  const name = $("scene-name").value.trim();
  if (action === "delete") {
    confirmDialog("Eliminare il loop salvato?", name, async () => {
      if (await command({ kind: "scene", action, name, confirmed: true })) {
        $("scene-name").value = "";
        closeDialog();
      }
    });
  } else command({ kind: "scene", action, name });
});
function confirmDialog(title, text, yes) {
  showDialog(title, "confirm");
  $("modal-body").append(make("p", text, "confirm-text"));
  const row = make("div", undefined, "actions");
  row.append(button("Annulla", closeDialog), button("Conferma", yes, "stop"));
  $("modal-body").append(row);
}
$("exit").onclick = () =>
  confirmDialog(
    "Chiudere FX-Kit?",
    "Il motore audio verrà fermato. Chiudendo soltanto la scheda del browser la performance continua.",
    async () => {
      if (await command({ kind: "shutdown" })) {
        polling = false;
        notice("FX-Kit chiuso");
        closeDialog();
        document
          .querySelectorAll("main button,main input,main select")
          .forEach((n) => (n.disabled = true));
      }
    },
  );
function buildLoops() {
  for (let i = 1; i <= catalog.instances; i++) {
    const card = make("section", undefined, "panel loop");
    const heading = make("div", undefined, "panel-heading");
    const title = button(
      "SooperLooper " + i,
      () => command({ kind: "context", context: i }),
      "context-title",
    );
    const help = button("i", () => info("loop"), "help");
    help.setAttribute("aria-label", "Informazioni loop " + i);
    const time = make("span", "0.00 / 0.00 s", "time");
    heading.append(title, help, time);
    const readings = make("div", undefined, "readings");
    const ring = make("span", undefined, "cycle");
    ring.append(make("span"));
    ring.setAttribute("aria-label", "Ciclo loop " + i);
    cycles.push(ring);
    const status = make("span", "Non pronto", "loop-state");
    const volume = make("label", undefined, "volume");
    const slider = make("input");
    slider.type = "range";
    slider.min = -60;
    slider.max = 0;
    slider.step = 0.1;
    slider.value = 0;
    slider.setAttribute("aria-label", "Volume loop " + i);
    const db = make("output", "0.00 dB");
    slider.oninput = () =>
      (db.textContent =
        Number(slider.value) <= -60 ? "−∞ dB" : fixed(slider.value) + " dB");
    slider.onchange = () =>
      command({ kind: "loop-volume", loop: i, db: Number(slider.value) });
    volume.append(slider, db);
    readings.append(ring, status, volume);
    const meter = make("div", undefined, "meter");
    const level = make("span");
    meter.append(level);
    const actions = make("div", undefined, "loop-options");
    const wait = button("A · Loop", () =>
      command({
        kind: "loop-record-mode",
        loop: i,
        enabled: !loopViews[i - 1].data.wait_loop,
      }),
    );
    wait.setAttribute("aria-label", "Attendi giro loop " + i);
    const undo = button("Undo", () =>
      command({ kind: "loop", loop: i, action: "undo" }),
    );
    const clear = button(
      "Clear",
      () =>
        confirmDialog(
          "Cancellare il loop " + i + "?",
          "La registrazione corrente verrà cancellata.",
          async () => {
            if (await command({ kind: "loop", loop: i, action: "clear" }))
              closeDialog();
          },
        ),
      "stop",
    );
    const post = button("POST FX", () => postDialog(i), "post");
    actions.append(wait, undo, clear, post);
    const controls = make("div", undefined, "transport");
    const commands = [];
    for (const [label, action, cls] of [
      ["A · REC/PLAY", "record_play", "play"],
      ["B · DUB", "overdub", ""],
      ["C · Stop", "pause", "stop"],
    ]) {
      const btn = button(
        label,
        () => command({ kind: "loop", loop: i, action }),
        cls,
      );
      commands.push(btn);
      controls.append(btn);
    }
    card.append(heading, readings, meter, actions, controls);
    $("loops").append(card);
    loopViews.push({
      card,
      title,
      time,
      ring,
      status,
      slider,
      db,
      wait,
      undo,
      clear,
      post,
      commands,
      level,
      data: {},
    });
  }
}
function renderEffects(container, data, target = "pre") {
  container.replaceChildren();
  if (!data.effects?.length) {
    container.append(
      make(
        "p",
        "Nessun effetto disponibile. Collega il dispositivo oppure apri l’editor desktop.",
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
      () => requestParameters(target, data, effect),
      "effect-name",
    );
    const toggle = button(
      effect.enabled ? "On" : "Off",
      () =>
        command({
          kind: "effect",
          target,
          command: {
            op: "toggle",
            patch: data.patch_number,
            slot: effect.slot,
            effect_id: effect.id,
          },
        }),
      "toggle",
    );
    toggle.disabled = effect.toggle_available === false;
    pressed(toggle, effect.enabled);
    card.append(name, toggle);
    container.append(card);
  }
}
async function requestParameters(target, data, effect) {
  parameterBaseline =
    (target === "pre"
      ? state.effects.revision
      : state.post_fx[target]?.revision) || 0;
  effectTarget = target;
  showDialog(effect.name, "parameters-wait");
  $("modal-body").append(make("p", ""));
  await command({
    kind: "effect",
    target,
    command: {
      op: "parameters",
      patch: data.patch_number,
      slot: effect.slot,
      effect_id: effect.id,
    },
  });
}
function parameterDialog(definition) {
  showDialog(definition.name, "parameters");
  const grid = make("div", undefined, "parameter-grid");
  const controls = [];
  for (const p of definition.parameters) {
    const label = make("label", p.name);
    let input;
    if (p.options?.length) {
      input = make("select");
      options(
        input,
        p.options.map((o) => [o.value, o.label]),
        p.value,
      );
    } else {
      input = make("input");
      input.type = "number";
      input.min = p.min;
      input.max = p.max;
      input.step = p.step ?? 1;
      input.value = p.value;
    }
    input.disabled = !!p.readonly;
    input.setAttribute("aria-label", p.name);
    label.append(input);
    grid.append(label);
    controls.push([p, input]);
  }
  const row = make("div", undefined, "actions");
  row.append(
    button("Annulla", closeDialog),
    button("Applica", async () => {
      const values = {};
      for (const [p, input] of controls) {
        const val = Number(input.value);
        if (!p.readonly && val !== p.value) values[p.id] = val;
      }
      if (!Object.keys(values).length) {
        closeDialog();
        return;
      }
      if (
        await command({
          kind: "effect",
          target: effectTarget,
          command: {
            op: "set-parameters",
            patch: definition.patch,
            slot: definition.slot,
            effect_id: definition.effect_id,
            values,
          },
        })
      )
        closeDialog();
    }),
  );
  $("modal-body").append(grid, row);
}
let parameterBaseline = null;
function postDialog(target) {
  effectTarget = target;
  showDialog(
    (target === "drums" ? "Batteria" : "Loop " + target) + " · POST FX",
    "post",
  );
  const owner = state.post_fx[target];
  const controls = make("div", undefined, "post-controls");
  const power = button(owner.enabled ? "POST FX On" : "POST FX Off", () =>
    command({
      kind: "post-fx",
      target,
      enabled: !state.post_fx[target].enabled,
    }),
  );
  power.id = "post-power";
  const label = make("label", "Dispositivo");
  const select = make("select");
  select.id = "post-device";
  options(
    select,
    owner.devices.map((d) => [d.id, d.label]),
    owner.device,
  );
  select.onchange = () =>
    command({ kind: "device", target, device: select.value });
  label.append(select);
  controls.append(
    power,
    label,
    button("Apri editor desktop", () =>
      command({ kind: "native-editor", target }),
    ),
  );
  const chain = make("div", undefined, "effect-chain");
  chain.id = "post-chain";
  $("modal-body").append(controls, chain);
  renderEffects(chain, owner.effects, target);
}
$("post-drums").onclick = () => postDialog("drums");
function update(data) {
  state = data;
  connected = true;
  const settings = data.drums.settings;
  const active = data.selected;
  document
    .querySelectorAll("[data-context]")
    .forEach((node) =>
      node
        .closest(".panel")
        .classList.toggle("selected", context(node.dataset.context) === active),
    );
  const genres = new Map(
    Object.values(catalog.patterns).map((p) => [p.genre, p.genreLabel]),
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
  syncValue($("drum-volume"), settings.db);
  if (document.activeElement !== $("drum-volume"))
    $("drum-db").textContent = fixed(settings.db) + " dB";
  syncValue($("fade"), settings.stop_fade_seconds);
  pressed($("sync"), settings.quantized);
  $("sync").textContent = settings.quantized ? "On" : "Off";
  for (const node of $("drum-transport").children)
    node.disabled = active !== "drums";
  for (const node of $("master-transport").children)
    node.disabled = active !== 0;
  const fx = data.effects;
  syncValue($("device"), fx.pending || fx.device);
  options(
    $("patch"),
    (fx.state.patches || []).map((p) => [
      p.number,
      String(p.number).padStart(3, "0") + " · " + p.name,
    ]),
    fx.state.patch_number,
  );
  $("patch").disabled = !fx.state.connected || !!fx.pending;
  $("patch-name").textContent =
    fx.state.patch_name ||
    catalog.devices.find((d) => d.id === fx.device)?.label ||
    "—";
  const key = JSON.stringify([
    fx.device,
    fx.state.effects,
    fx.state.effect_slot,
  ]);
  if (key !== effectKey) {
    effectKey = key;
    renderEffects($("effect-chain"), fx.state);
  }
  for (const id of ["patch-prev", "patch-next"])
    $(id).disabled =
      active !== "editor" || !fx.state.patch_count || fx.state.patch_count < 2;
  const sceneList = JSON.stringify(data.scenes);
  if (sceneKey !== sceneList) {
    sceneKey = sceneList;
    $("scene-names").replaceChildren(
      ...data.scenes.map((s) => {
        const option = make("option");
        option.value = s.name;
        return option;
      }),
    );
  }
  for (const node of $("scene-actions").children)
    node.disabled = data.scenes_busy;
  const names = {
    0: "Vuoto",
    1: "Attesa REC",
    2: "REC",
    3: "REC",
    4: "Play",
    5: "DUB",
    14: "Stop",
  };
  data.loops.forEach((loop, index) => {
    const view = loopViews[index];
    if (!view) return;
    view.data = loop;
    view.card.classList.toggle("selected", active === index + 1);
    view.time.textContent =
      fixed(loop.loop_pos) + " / " + fixed(loop.loop_seconds) + " s";
    view.status.textContent = loop.ready
      ? names[loop.state] || "Attesa"
      : "Non pronto";
    cycle(view.ring, loop);
    view.ring.firstChild.textContent = [2, 3].includes(loop.state)
      ? "REC"
      : loop.state === 5
        ? "DUB"
        : "";
    pressed(view.wait, loop.wait_loop !== false);
    view.wait.disabled = !loop.ready || loop.transport_busy;
    view.slider.disabled = !loop.ready || !("wet" in loop);
    view.level.parentElement.setAttribute("role", "meter");
    view.level.parentElement.setAttribute("aria-label", "Uscita audio · " + (loop.output_label || "—"));
    pressed(view.post, data.post_fx[index + 1]?.enabled);
    syncValue(view.slider, loop.volume_db ?? 0);
    if (document.activeElement !== view.slider)
      view.db.textContent =
        (loop.volume_db ?? 0) <= -60
          ? "−∞ dB"
          : fixed(loop.volume_db ?? 0) + " dB";
    for (const node of view.commands)
      node.disabled = !loop.ready || active !== index + 1;
    view.undo.disabled =
      !loop.ready || !loop.can_undo_dub || active !== index + 1;
    view.clear.disabled = !loop.ready || active !== index + 1;
    view.level.style.setProperty(
      "--level",
      Math.max(0, Math.min(100, (Number(loop.output_meter) || 0) * 100)) +
        "%",
    );
  });
  cycle($("master-cycle"), data.master);
  pressed($("post-drums"), data.post_fx.drums?.enabled);
  const clock = data.drums.clock;
  $("beat").textContent =
    (clock.bar ?? "—") +
    "/" +
    (clock.bars ?? "—") +
    " · " +
    (clock.beat ?? "—") +
    "/" +
    clock.meter;
  $("drum-activity").textContent =
    "Batteria · " +
    ({
      playing: "Play",
      paused: "Pausa",
      starting: "Avvio",
      error: "Errore",
      stopped: "Ferma",
    }[data.drums.activity] || "Ferma");
  $("connections").textContent =
    "FX · " +
    (fx.state.connected ? "Collegato" : "In attesa") +
    "   Chocolate · " +
    (data.connections.chocolate_connected ? "Collegata" : "Non collegata");
  $("chocolate-guide").textContent =
    "Chocolate · " +
    (catalog.contexts.find((c) => c.id === active)?.label || "Loop") +
    " · D breve: avanti · D lungo: indietro";
  if (Date.now() > localNoticeUntil)
    $("status").textContent = data.status || "";
  const current =
    effectTarget === "pre" ? fx.state : data.post_fx[effectTarget]?.effects;
  if (
    modalKind === "parameters-wait" &&
    current?.parameter_editor &&
    (effectTarget === "pre"
      ? fx.revision
      : data.post_fx[effectTarget]?.revision) > parameterBaseline
  ) {
    parameterDialog(current.parameter_editor);
  }
  if (modalKind === "post") {
    const owner = data.post_fx[effectTarget];
    $("post-power").textContent = owner.enabled ? "POST FX On" : "POST FX Off";
    pressed($("post-power"), owner.enabled);
    syncValue($("post-device"), owner.device);
    $("post-device").disabled = !owner.enabled;
    const next = JSON.stringify(owner.effects);
    if ($("post-chain").dataset.state !== next) {
      renderEffects($("post-chain"), owner.effects, effectTarget);
      $("post-chain").dataset.state = next;
    }
  }
  if (modalKind === "tuner") {
    const pitch = data.tuner.pitch;
    $("tuner-note").textContent = pitch ? pitch.note + pitch.octave : "—";
    $("tuner-value").textContent = pitch
      ? fixed(pitch.frequency) + " Hz · " + fixed(pitch.cents) + " cent"
      : "— Hz · — cent";
  }
}

$("tuner-open").onclick = async () => {
  showDialog("Tuner · A4 440 Hz", "tuner");
  const box = make("div", undefined, "tuner-reading");
  const note = make("div", "—", "tuner-note");
  note.id = "tuner-note";
  const value = make("div", "— Hz · — cent", "tuner-cents");
  value.id = "tuner-value";
  box.append(
    note,
    value,
    make("p", "Usa PLAY su un ingresso pulito, prima degli effetti.", "muted"),
  );
  $("modal-body").append(box);
  await command({ kind: "tuner", enabled: true });
};
let routes,
  routeLast = 0,
  leaseLast = 0;
$("routing-open").onclick = async () => {
  showDialog("Routings", "routing");
  routingPage = 0;
  await refreshRouting();
};
function table(container, headers, rows, page, onPage) {
  container.replaceChildren();
  const count = Math.max(1, Math.ceil(rows.length / 8));
  page = Math.min(page, count - 1);
  const pagination = make("div", undefined, "pagination");
  const prev = button("Precedente", () => onPage(page - 1));
  prev.disabled = page === 0;
  const next = button("Successiva", () => onPage(page + 1));
  next.disabled = page >= count - 1;
  pagination.append(prev, make("span", `${page + 1} / ${count}`), next);
  const wrap = make("div", undefined, "table-wrap"),
    grid = make("table"),
    head = make("thead"),
    line = make("tr");
  headers.forEach((h) => line.append(make("th", h)));
  head.append(line);
  grid.append(head);
  const body = make("tbody");
  rows.slice(page * 8, (page + 1) * 8).forEach((items) => {
    const row = make("tr");
    items.forEach((item) => {
      const cell = make("td");
      cell.append(
        typeof item === "string" ? document.createTextNode(item) : item,
      );
      row.append(cell);
    });
    body.append(row);
  });
  grid.append(body);
  wrap.append(grid);
  container.append(pagination, wrap);
  return page;
}
async function refreshRouting() {
  try {
    const data = await api("routing");
    if (modalKind !== "routing") return;
    routes = data;
    if (!document.activeElement?.classList.contains("routing-level"))
      renderRouting();
  } catch (error) {
    notice(error.message);
  }
}
function routingDiagram(layout) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.classList.add("routing-diagram");
  svg.setAttribute("viewBox", `0 0 ${layout.width} ${layout.height}`);
  svg.setAttribute("role", "img");
  svg.setAttribute(
    "aria-label",
    "Flussi audio: ingressi, effetti, loop, batteria e uscite",
  );
  const nodes = new Map(layout.nodes.map((n) => [JSON.stringify(n.id), n]));
  for (const [a, b] of layout.edges) {
    const from = nodes.get(JSON.stringify(a)),
      to = nodes.get(JSON.stringify(b));
    if (!from || !to) continue;
    const path = document.createElementNS(ns, "path");
    const x = from.x + from.width,
      y = from.y + from.height / 2,
      tx = to.x,
      ty = to.y + to.height / 2,
      mid = (x + tx) / 2;
    path.setAttribute("d", `M${x} ${y}H${mid}V${ty}H${tx}`);
    svg.append(path);
  }
  for (const [column, title] of Object.entries(layout.headings)) {
    const text = document.createElementNS(ns, "text");
    text.setAttribute("x", layout.column_x[column]);
    text.setAttribute("y", 22);
    text.classList.add("heading");
    text.textContent = title;
    svg.append(text);
  }
  for (const node of layout.nodes) {
    const rect = document.createElementNS(ns, "rect");
    for (const key of ["x", "y", "width", "height"])
      rect.setAttribute(key, node[key]);
    rect.setAttribute("rx", 5);
    rect.classList.add(node.connected ? "connected" : "idle");
    const text = document.createElementNS(ns, "text");
    text.setAttribute("x", node.x + 8);
    text.setAttribute("y", node.y + node.height / 2 + 4);
    text.textContent = node.label;
    const title = document.createElementNS(ns, "title");
    title.textContent =
      node.label + (node.connected ? " · collegato" : " · scollegato");
    rect.append(title);
    svg.append(rect, text);
  }
  return svg;
}
function renderRouting() {
  if (!routes || modalKind !== "routing") return;
  const body = $("modal-body");
  body.replaceChildren();
  const top = make("div", undefined, "routing-top");
  const monitor = button(
    routes.monitor ? "Monitor On" : "Monitor Off",
    async () => {
      await command({ kind: "monitor", enabled: !routes.monitor });
      await refreshRouting();
    },
  );
  pressed(monitor, routes.monitor);
  top.append(
    monitor,
    button("i", () => info("routing"), "help"),
  );
  const content = make("div");
  body.append(top);
  if (routes.layout) body.append(routingDiagram(routes.layout));
  body.append(content);
  const rows = routes.endpoints.map((item) => {
    const select = button(item.selected ? "✓ Attivo" : "Attiva", async () => {
      await command({
        kind: "routing",
        role: item.role,
        ports: item.selected ? [] : item.ports,
      });
      await refreshRouting();
    });
    pressed(select, item.selected);
    const dot = make("span", undefined, "dot" + (item.selected ? " on" : ""));
    const title = make("span");
    title.append(dot, document.createTextNode(item.label));
    const details = button(
      "i",
      () => {
        showDialog(item.label, "endpoint");
        $("modal-body").append(
          make("p", item.ports.join("\n")),
          button("Torna a Routings", () => {
            showDialog("Routings", "routing");
            renderRouting();
          }),
        );
      },
      "help",
    );
    details.setAttribute("aria-label", "Dettagli " + item.label);
    const level = make("div");
    if (item.role === "output") {
      const input = make("input");
      input.type = "range";
      input.min = -60;
      input.max = 0;
      input.step = 0.1;
      input.value = item.db;
      input.className = "routing-level";
      input.setAttribute("aria-label", "Volume " + item.label);
      input.onchange = () =>
        command({
          kind: "output-volume",
          ports: item.ports,
          db: Number(input.value),
        });
      const output = make("output", fixed(item.db) + " dB");
      input.oninput = () =>
        (output.textContent =
          Number(input.value) <= -60 ? "−∞ dB" : fixed(input.value) + " dB");
      level.append(input, output);
    } else if (item.input_pair?.length) {
      level.append(
        button(item.ports.length === 2 ? "Separa" : "Stereo", async () => {
          await command({
            kind: "input-pair",
            ports: item.input_pair,
            joined: item.ports.length !== 2,
          });
          await refreshRouting();
        }),
      );
    }
    return [
      item.role === "input" ? "IN" : "OUT",
      title,
      select,
      level,
      details,
    ];
  });
  routingPage = table(
    content,
    ["Tipo", "Porta", "PLAY", "Livello / Stereo", "Info"],
    rows,
    routingPage,
    (page) => {
      routingPage = page;
      renderRouting();
    },
  );
  const legend = make("div", undefined, "table-legend");
  for (const [cls, text] of [
    ["on", "✓ Attivo: collegato al kit"],
    ["", "Inattivo: nessun collegamento selezionato"],
  ]) {
    const item = make("span");
    item.append(
      make("span", undefined, "dot " + cls),
      document.createTextNode(text),
    );
    legend.append(item);
  }
  body.append(legend);
  const sources = make("div", undefined, "routing-module-controls");
  for (const source of routes.bypass_sources || []) {
    const active = routes.bypassed.includes(source.client);
    const control = button(
      source.label + " · Bypass " + (active ? "On" : "Off"),
      async () => {
        await command({
          kind: "bypass",
          client: source.client,
          enabled: !active,
        });
        await refreshRouting();
      },
    );
    pressed(control, active);
    sources.append(control);
  }
  body.append(sources);
}
async function poll() {
  if (!polling) return;
  try {
    update(await api("state"));
    const now = Date.now();
    if (modalKind === "routing" && now - routeLast > 1500) {
      routeLast = now;
      await refreshRouting();
    }
    if (modalKind === "tuner" && now - leaseLast > 4000) {
      leaseLast = now;
      await command({ kind: "tuner", enabled: true });
    }
  } catch (error) {
    connected = false;
    notice(error.message);
    document
      .querySelectorAll(".transport button")
      .forEach((node) => (node.disabled = true));
  } finally {
    if (polling) setTimeout(poll, 150);
  }
}
async function start() {
  try {
    catalog = await api("catalog");
    options(
      $("device"),
      catalog.devices.map((d) => [d.id, d.label]),
    );
    options(
      $("fills"),
      catalog.fills.map((n) => [n, n === 0 ? "No" : n + " batt."]),
    );
    buildLoops();
    await poll();
  } catch (error) {
    notice(error.message);
  }
}
start();
