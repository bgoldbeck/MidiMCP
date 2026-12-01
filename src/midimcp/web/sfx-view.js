// Sound effects page: browse saved sounds, create one from a template, tweak its
// controls, play it, download it (WAV/MP3) or a pack of seeded variations.
// The helpers at the top are pure so they can be tested without a DOM.
import { ApiError } from "./api.js";

const RANDOM_SOURCES = new Set(["noise", "modes", "droplets", "impulses"]);
const STYLE_ORDER = ["retro", "realistic"];
export const MAX_VARIATIONS = 12;

/** Templates grouped by style, then category, in a stable order. */
export function groupTemplates(templates) {
  const styles = [...new Set(templates.map((t) => t.style))]
    .sort((a, b) => (STYLE_ORDER.indexOf(a) + 1 || 99) - (STYLE_ORDER.indexOf(b) + 1 || 99));
  return styles.map((style) => {
    const own = templates.filter((t) => t.style === style);
    const categories = [...new Set(own.map((t) => t.category))].sort();
    return { style, categories: categories.map((category) => ({ category, templates: own.filter((t) => t.category === category) })) };
  });
}

/** Slider step: whole numbers for small integer ranges, else a hundredth of the range. */
export function controlStep(control) {
  const whole = [control.min, control.max, control.default].every(Number.isInteger);
  if (whole && control.max - control.min >= 4 && control.max - control.min <= 24) return 1;
  const raw = (control.max - control.min) / 100;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  return Number((Math.round(raw / magnitude) * magnitude).toPrecision(2));
}

export function formatControl(value, step) {
  const digits = step >= 1 ? 0 : Math.min(4, Math.ceil(-Math.log10(step)));
  return Number(value).toFixed(digits);
}

/** True when the seed changes the sound (noise, struck modes, pitch wander or reverb). */
export function usesRandom(patch) {
  return Boolean(patch?.effects?.reverb) || (patch?.layers || []).some((l) => RANDOM_SOURCES.has(l.source) || (l.jitter || 0) > 0);
}

/** Controls whose value differs from the saved one, or null when nothing changed. */
export function changedControls(saved, edited) {
  const out = {};
  for (const [name, value] of Object.entries(edited)) {
    if (Math.abs(value - (saved?.[name] ?? NaN)) > 1e-9 || !(name in (saved || {}))) out[name] = value;
  }
  return Object.keys(out).length ? out : null;
}

const toKhz = (hz) => (hz >= 1000 ? `${(hz / 1000).toFixed(1)} kHz` : `${Math.round(hz)} Hz`);

/** One line from ``render_sfx``'s analysis. */
export function describeAnalysis(a) {
  if (!a) return "";
  const parts = [
    `${a.audibleSeconds.toFixed(2)} s audible`,
    `peak ${a.peakDbfs} dBFS`,
    `loudness ${a.rmsDbfs} dBFS RMS`,
    `attack ${Math.round(a.attackSeconds * 1000)} ms`,
    `brightness ${toKhz(a.spectralCentroidHz)}`,
  ];
  if (a.clippedSamples) parts.push(`${a.clippedSamples} clipped samples`);
  return parts.join(" · ");
}

export function setupSfx({ api, el, showError, saveToComputer }) {
  const $ = (id) => document.getElementById(id);
  let templates = [];
  let current = null; // the open sound's view (GET /api/sfx/{id})
  let chosenTemplate = null;
  let style = "all";
  let listRequest = 0;
  const own = new Set(); // "id@revision" saved from this page
  let saving = 0; // saves in flight: their own events can arrive before the response

  async function loadTemplates() {
    if (!templates.length) templates = (await api.sfxTemplates()).templates;
    return templates;
  }

  async function refreshList() {
    const request = ++listRequest;
    const search = $("sfx-search").value.trim();
    const [{ sfx }] = await Promise.all([api.sfxList({ style: style === "all" ? "" : style, search }), loadTemplates()]);
    if (request !== listRequest) return;
    $("sfx-filters").replaceChildren(...[["all", "All"], ["retro", "Retro"], ["realistic", "Realistic"]].map(([id, label]) =>
      el("button", { class: `chip${style === id ? " active" : ""}`, "data-style": id, "aria-pressed": String(style === id), onclick: () => { style = id; refreshList().catch(showError); } }, label)));
    const items = sfx.map((s) => el("li", {
      class: s.sfxId === current?.sfxId ? "active" : "",
      "data-sfx": s.sfxId,
      onclick: () => open(s.sfxId).catch(showError),
    },
    el("span", { class: "title" }, s.title, el("span", { class: "badge", text: s.style })),
    el("span", { class: "sub", text: `${s.category} · ${s.durationSeconds.toFixed(2)} s · revision ${s.revision}` })));
    if (!items.length) items.push(el("li", { class: "group", text: search || style !== "all" ? "No sounds match" : "No sounds yet" }));
    $("sfx-list").replaceChildren(...items);
    renderTemplatePicker();
  }

  function renderTemplatePicker() {
    const groups = groupTemplates(templates);
    $("sfx-templates").replaceChildren(...groups.map((g) => el("div", { class: "sfx-style" },
      el("h4", { text: g.style === "retro" ? "Retro (8/16-bit)" : g.style === "realistic" ? "Realistic" : g.style }),
      ...g.categories.map((c) => el("div", { class: "sfx-category" },
        el("span", { class: "hint", text: c.category }),
        ...c.templates.map((t) => el("button", {
          class: `chip${chosenTemplate?.id === t.id ? " active" : ""}`,
          "data-template": t.id,
          title: t.summary,
          onclick: () => chooseTemplate(t),
        }, t.name)))))));
  }

  function chooseTemplate(template) {
    chosenTemplate = template;
    $("sfx-new-title").value = template.name;
    $("sfx-new-summary").textContent = template.summary;
    $("sfx-create").disabled = false;
    renderTemplatePicker();
  }

  async function create() {
    if (!chosenTemplate) return;
    $("sfx-create").disabled = true;
    saving++;
    try {
      const view = await api.createSfx({ title: $("sfx-new-title").value.trim() || chosenTemplate.name, templateId: chosenTemplate.id }).finally(() => { saving--; });
      own.add(`${view.sfxId}@${view.revision}`);
      show(view);
      await refreshList();
      await play();
    } finally {
      $("sfx-create").disabled = false;
    }
  }

  async function open(sfxId) {
    show(await api.sfx(sfxId));
    for (const li of $("sfx-list").children) li.classList.toggle("active", li.dataset.sfx === sfxId);
  }

  function status(text) { const s = $("sfx-status"); if (s) s.textContent = text; }

  function show(view) {
    current = view;
    const patch = view.patch;
    const template = templates.find((t) => t.id === view.templateId);
    const from = template ? `from ${template.name}` : view.templateId ? `from ${view.templateId}` : "hand-made";
    const actions = el("div", { class: "buttons" },
      el("button", { id: "sfx-play", onclick: () => play().catch(showError) }, "▶ Play"),
      usesRandom(patch) ? el("button", { id: "sfx-new-take", class: "secondary", title: "Same settings with a new random seed (noise, ring and reverb)", onclick: () => save({ seed: (patch.seed + 1) % 2147483647 }, "new take").catch(showError) }, "New take") : null,
      el("button", { id: "sfx-download-wav", class: "secondary", onclick: () => download("wav").catch(showError) }, "⬇ WAV"),
      el("button", { id: "sfx-download-mp3", class: "secondary", onclick: () => download("mp3").catch(showError) }, "⬇ MP3"),
      el("span", { id: "sfx-status", class: "hint", role: "status" }));
    const parts = [
      el("div", { class: "section-head" }, el("h2", { text: view.title }), el("span", { class: "hint", text: `revision ${view.revision}` })),
      el("p", { class: "meta", text: `${view.style} · ${view.category} · ${from} · ${view.durationSeconds.toFixed(2)} s` }),
      actions,
      el("audio", { id: "sfx-audio", controls: true, preload: "none" }),
      el("p", { id: "sfx-analysis", class: "hint" }),
    ];
    if (template?.controls?.length) parts.push(controlsPanel(template, patch.controls || {}));
    else parts.push(el("p", { class: "hint", text: "This sound has no template controls. Ask your AI client to change its layers with update_sfx_layer." }));
    parts.push(variationsPanel());
    $("sfx-empty").hidden = true;
    $("sfx-detail").hidden = false;
    $("sfx-detail").replaceChildren(...parts);
  }

  function controlsPanel(template, saved) {
    const inputs = {};
    const rows = template.controls.map((c) => {
      const step = controlStep(c);
      const value = saved[c.name] ?? c.default;
      const out = el("output", { text: formatControl(value, step) });
      const input = el("input", { type: "range", min: c.min, max: c.max, step, value, "data-control": c.name, "aria-label": c.name });
      input.oninput = () => { out.textContent = formatControl(input.value, step); refreshSave(); };
      inputs[c.name] = input;
      return el("div", { class: "sfx-control" },
        el("label", { text: c.name }), input, out, el("span", { class: "hint", text: c.description }));
    });
    const apply = el("button", { id: "sfx-apply", disabled: true, onclick: () => applyControls().catch(showError) }, "Save and play");
    const reset = el("button", { class: "secondary", onclick: () => {
      for (const c of template.controls) { inputs[c.name].value = c.default; inputs[c.name].dispatchEvent(new Event("input")); }
    } }, "Defaults");
    function edited() { return Object.fromEntries(Object.entries(inputs).map(([k, i]) => [k, Number(i.value)])); }
    function refreshSave() { apply.disabled = !changedControls(saved, edited()); }
    async function applyControls() {
      apply.disabled = true;
      await save({ controls: edited() }, "controls saved");
    }
    return el("section", { class: "sfx-controls", "aria-label": "Controls" },
      el("h3", { text: "Controls" }),
      ...rows,
      el("div", { class: "buttons" }, apply, reset),
      el("p", { class: "hint", text: "Saving controls rebuilds the sound from its template (a new revision); hand-made layer edits are replaced." }));
  }

  function variationsPanel() {
    const count = el("input", { id: "sfx-var-count", type: "number", min: 1, max: MAX_VARIATIONS, value: 4, "aria-label": "Number of variations" });
    const amount = el("input", { id: "sfx-var-amount", type: "range", min: 0, max: 1, step: 0.05, value: 0.5, "aria-label": "How different" });
    const amountOut = el("output", { text: "0.50" });
    amount.oninput = () => { amountOut.textContent = Number(amount.value).toFixed(2); };
    const format = el("select", { id: "sfx-var-format", "aria-label": "Format" }, el("option", { value: "wav", text: "WAV" }), el("option", { value: "mp3", text: "MP3" }));
    const list = el("ul", { id: "sfx-var-list", class: "exports" });
    const make = el("button", { id: "sfx-make-pack", class: "secondary", onclick: async () => {
      make.disabled = true;
      status("making variations…");
      try {
        const n = Math.min(MAX_VARIATIONS, Math.max(1, Math.round(Number(count.value) || 1)));
        const result = await api.exportSfx(current.sfxId, { format: format.value, variations: n, amount: Number(amount.value), revision: current.revision });
        list.replaceChildren(...result.variations.map((v) => el("li", {},
          el("audio", { controls: true, preload: "none", src: api.url(v.downloadPath) }),
          el("a", { href: api.url(v.downloadPath), download: v.file, text: v.file }))));
        status(`${result.variations.length} variations ready`);
      } catch (error) {
        status("");
        showError(error);
      } finally {
        make.disabled = false;
      }
    } }, "Make variations");
    return el("section", { class: "sfx-variations", "aria-label": "Variations" },
      el("h3", { text: "Variation pack" }),
      el("p", { class: "hint", text: "Slightly different takes (pitch, level, timing, tone and noise) so a sound repeated in a game does not sound mechanical. The saved sound is not changed." }),
      el("div", { class: "buttons" }, el("label", {}, "Takes ", count), el("label", {}, "How different ", amount, amountOut), format, make),
      list);
  }

  async function save(changes, done) {
    const view = current;
    status("saving…");
    saving++;
    try {
      let next;
      try {
        next = await api.updateSfx(view.sfxId, { expectedRevision: view.revision, ...changes });
      } finally {
        saving--;
      }
      own.add(`${next.sfxId}@${next.revision}`);
      show(next);
      status(done);
      refreshList().catch(() => {});
      await play();
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        show(await api.sfx(view.sfxId));
        status("");
        showError(new Error("This sound changed meanwhile; reloaded the latest version. Please try again."));
        return;
      }
      status("");
      throw error;
    }
  }

  async function play() {
    const view = current;
    status("rendering…");
    const result = await api.renderSfx(view.sfxId, view.revision);
    if (current !== view) return;
    $("sfx-analysis").textContent = describeAnalysis(result.analysis);
    const audio = $("sfx-audio");
    audio.src = api.url(result.downloadPath);
    status("");
    await audio.play().catch(() => { /* autoplay blocked: the player is ready to click */ });
  }

  async function download(format) {
    status(`preparing ${format.toUpperCase()}…`);
    const result = await api.exportSfx(current.sfxId, { format, revision: current.revision });
    saveToComputer(result);
    status(`downloaded: ${result.file}`);
  }

  function onEvent(event) {
    if (event.type !== "sfx.updated") return;
    if ($("sfx-view").hidden) return;
    refreshList().catch(() => {});
    if (saving || current?.sfxId !== event.sfxId || event.revision <= current.revision) return;
    if (own.has(`${event.sfxId}@${event.revision}`)) return;
    open(event.sfxId).then(() => status(`updated by ${event.author === "agent" ? "an AI agent" : event.author}`)).catch(() => {});
  }

  $("sfx-search").oninput = () => refreshList().catch(showError);
  $("sfx-create").onclick = () => create().catch(showError);
  return { refreshList, onEvent, open };
}
