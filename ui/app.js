// DubStudio UI — plain JS talking to Python through window.pywebview.api
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (t) => { const m = Math.floor(t / 60), s = (t % 60).toFixed(1).padStart(4, "0"); return `${String(m).padStart(2, "0")}:${s}`; };
const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
let api, LANGS = {}, DEFAULT_CPS = {}, SETTINGS = {};
const state = { view: "videos", jobId: null, lang: null, layout: "total", hideDone: false, leadFilter: "novo" };

// ---------- background tasks ----------
const tasks = {};
window.onTask = (id, kind, payload) => {
  const t = tasks[id];
  if (!t) return;
  if (kind === "progress") { if (t.progress) t.progress(payload); else $("#taskmsg").textContent = payload; return; }
  delete tasks[id];
  if (!Object.keys(tasks).length) $("#taskbox").classList.add("hidden");
  if (kind === "error") { toast(payload, true); t.reject(payload); } else t.resolve(payload);
};
function runTask(promiseOfId, label) {
  return new Promise(async (resolve, reject) => {
    try {
      const id = await promiseOfId;
      tasks[id] = { resolve, reject };
      $("#taskbox").classList.remove("hidden");
      $("#taskmsg").textContent = label;
    } catch (e) { reject(e); }
  });
}
async function call(fn, ...args) {
  try { return await api[fn](...args); } catch (e) { toast(e.message || String(e), true); throw e; }
}
function toast(msg, err = false) {
  const el = $("#toast"); el.textContent = msg; el.className = "toast" + (err ? " err" : "");
  clearTimeout(el._t); el._t = setTimeout(() => el.classList.add("hidden"), err ? 9000 : 3500);
}
function modal(html) { $("#modal-card").innerHTML = html; $("#modal").classList.remove("hidden"); }
function closeModal() { $("#modal").classList.add("hidden"); }
$("#modal").addEventListener("click", (e) => { if (e.target.id === "modal") closeModal(); });

// ---------- smooth dropdowns: every <select> gets a styled button + menu (the select stays as the value holder) ----------
const SELECT_VALUE = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");
function closeDropdowns(except) { $$(".dd.open").forEach((d) => d !== except && d.classList.remove("open")); }
function enhanceSelect(sel) {
  if (sel._dd) return; sel._dd = true;
  const wrap = document.createElement("div");
  wrap.className = "dd"; wrap.style.cssText = sel.style.cssText;
  sel.parentNode.insertBefore(wrap, sel); wrap.appendChild(sel); sel.classList.add("dd-native");
  const btn = document.createElement("button"), menu = document.createElement("div");
  btn.type = "button"; btn.className = "dd-btn"; menu.className = "dd-menu";
  wrap.append(btn, menu);
  const paint = () => { btn.innerHTML = `<span>${esc(sel.options[sel.selectedIndex]?.text || "")}</span><i>⌄</i>`; };
  const pick = (i) => { if (i < 0 || i >= sel.options.length || i === sel.selectedIndex) return; sel.selectedIndex = i; paint(); sel.dispatchEvent(new Event("change", { bubbles: true })); };
  const open = () => {
    closeDropdowns(wrap);
    menu.innerHTML = [...sel.options].map((o, i) => `<div class="dd-opt ${i === sel.selectedIndex ? "on" : ""}" data-i="${i}">${esc(o.text)}</div>`).join("");
    const r = btn.getBoundingClientRect(), below = window.innerHeight - r.bottom;
    Object.assign(menu.style, { left: r.left + "px", minWidth: r.width + "px", top: "", bottom: "" });
    if (below < 200 && r.top > below) menu.style.bottom = window.innerHeight - r.top + 6 + "px"; else menu.style.top = r.bottom + 6 + "px";
    wrap.classList.add("open");
    menu.querySelector(".on")?.scrollIntoView({ block: "nearest" });
  };
  btn.onclick = (e) => { e.stopPropagation(); wrap.classList.contains("open") ? wrap.classList.remove("open") : open(); };
  btn.onkeydown = (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); pick(sel.selectedIndex + (e.key === "ArrowDown" ? 1 : -1)); if (wrap.classList.contains("open")) open(); }
    else if (e.key === "Escape") wrap.classList.remove("open");
  };
  menu.onclick = (e) => { e.stopPropagation(); const o = e.target.closest(".dd-opt"); if (!o) return; pick(+o.dataset.i); wrap.classList.remove("open"); };
  Object.defineProperty(sel, "value", { get() { return SELECT_VALUE.get.call(sel); }, set(v) { SELECT_VALUE.set.call(sel, v); paint(); } });
  paint();
}
document.addEventListener("click", () => closeDropdowns());
window.addEventListener("resize", () => closeDropdowns());
document.addEventListener("scroll", (e) => { if (!e.target.closest?.(".dd-menu")) closeDropdowns(); }, true);
new MutationObserver(() => $$("select:not(.dd-native)").forEach(enhanceSelect)).observe(document.body, { childList: true, subtree: true });

// ---------- navigation ----------
$$("nav button").forEach((b) => b.addEventListener("click", () => go(b.dataset.view, b.dataset.view === "videos" ? { jobId: null } : {})));
function go(view, opts = {}) {
  Object.assign(state, { view }, opts);
  $$("nav button").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  ({ videos: state.jobId ? viewJob : viewVideos, creators: viewCreators, leads: viewLeads, settings: viewSettings })[view]();
}

// ---------- timing (same rule as script_tools.fit in Python) ----------
function fitOf(text, slot, cps) {
  text = (text || "").trim();
  if (!text) return { status: "vazio", est: 0, label: "sem tradução" };
  const est = text.length / cps;
  let status = "verde", hint = "cabe no tempo";
  if (est > slot.max) { status = "vermelho"; hint = "longa: encurte ou corte o vídeo"; }
  else if (est > slot.ideal * 1.1) { status = "amarelo"; hint = "invade a pausa seguinte"; }
  else if (est < slot.ideal * 0.65) { status = "amarelo"; hint = "curta: dá para alongar"; }
  return { status, est, label: `~${est.toFixed(1)}s de ${slot.ideal.toFixed(1)}s · ${hint}` };
}
const STATUS_COLOR = { verde: "var(--green)", amarelo: "var(--yellow)", vermelho: "var(--red)", vazio: "var(--line)" };

// ---------- audio of the original ----------
const player = new Audio();
async function playRange(start, end) {
  try { player.src = await call("clip_audio", state.jobId, start, end); player.play(); } catch (e) { /* toast shown */ }
}

// =====================================================================
// VÍDEOS (lista)
// =====================================================================
const LIGHTS = {
  vermelho: { label: "Não iniciado", icon: "" },
  amarelo: { label: "Em andamento", icon: "" },
  verde: { label: "Concluído", icon: `<svg viewBox="0 0 24 24" width="12" height="12"><path d="M5 12.5l4.5 4.5L19 7.5" fill="none" stroke="currentColor" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/></svg>` },
};
const PERIODS = { tudo: "Todo o período", hoje: "Hoje", "7d": "Últimos 7 dias", "30d": "Últimos 30 dias", mes: "Este mês", mes_passado: "Mês passado", custom: "Personalizado…" };
const ymd = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const brDate = (iso) => (iso ? iso.slice(0, 10).split("-").reverse().join("/") : "");
function periodRange(p) {
  const now = new Date(), today = ymd(now), back = (n) => ymd(new Date(now.getFullYear(), now.getMonth(), now.getDate() - n));
  if (p === "hoje") return [today, today];
  if (p === "7d") return [back(6), today];
  if (p === "30d") return [back(29), today];
  if (p === "mes") return [ymd(new Date(now.getFullYear(), now.getMonth(), 1)), today];
  if (p === "mes_passado") return [ymd(new Date(now.getFullYear(), now.getMonth() - 1, 1)), ymd(new Date(now.getFullYear(), now.getMonth(), 0))];
  if (p === "custom") return [state.vidFrom || "", state.vidTo || "9999-12-31"];
  return null;
}
function periodText(p, range) {
  if (p !== "custom") return { hoje: "hoje", "7d": "nos últimos 7 dias", "30d": "nos últimos 30 dias", mes: "neste mês", mes_passado: "no mês passado" }[p] || "";
  if (state.vidFrom && state.vidTo) return `de ${brDate(state.vidFrom)} a ${brDate(state.vidTo)}`;
  if (state.vidFrom) return `desde ${brDate(state.vidFrom)}`;
  if (state.vidTo) return `até ${brDate(state.vidTo)}`;
  return "todo o período";
}
// a video in review shows the traffic light; one still being processed shows what it is doing
const lightOf = (j) => (j.status === "em revisão" ? j.light : null);
// the period looks at when the video was finished (Concluído) or, for the others, when it was last changed
const dateOf = (j) => ((j.light === "verde" && j.done_at) || j.updated_at || "").slice(0, 10);

async function viewVideos() {
  const [jobs, creators] = await Promise.all([call("list_jobs"), call("list_creators")]);
  state.vidStatus ||= "todos"; state.vidPeriod ||= "tudo"; state.vidCreator ||= "todos";
  const range = periodRange(state.vidPeriod);
  // youtuber + period first; the status counts are shown for what is left
  const base = jobs.filter((j) => (state.vidCreator === "todos" || String(j.creator_id) === state.vidCreator)
    && (!range || (dateOf(j) >= range[0] && dateOf(j) <= range[1])));
  const statusOf = (j) => lightOf(j) || "processando";
  const count = (s) => base.filter((j) => statusOf(j) === s).length;
  const shown = base.filter((j) => state.vidStatus === "todos" || statusOf(j) === state.vidStatus);
  const STATUS_OPTS = { todos: "Todos", vermelho: "🔴 Não iniciado", amarelo: "🟡 Em andamento", verde: "🟢 Concluído", processando: "⏳ Em processamento" };
  const filtered = state.vidStatus !== "todos" || state.vidPeriod !== "tudo" || state.vidCreator !== "todos";
  const creatorName = (creators.find((c) => String(c.id) === state.vidCreator) || {}).name;
  const statusCell = (j) => {
    const l = lightOf(j);
    if (!l) return `<span class="pill">⏳ ${esc(j.status)}</span>`;
    return `<span class="light l-${l}">${LIGHTS[l].icon ? `<b>${LIGHTS[l].icon}</b>` : "<i></i>"}${LIGHTS[l].label}</span>`;
  };
  const langsCell = (j) => Object.entries(j.done || {}).map(([l, n]) => {
    const full = j.phrases && n === j.phrases;
    return `<span class="lg ${full ? "full" : n ? "part" : ""}">${esc(LANGS[l] || l)} ${full ? "✓" : `${n}/${j.phrases}`}</span>`;
  }).join("") || "-";
  const summary = () => {
    const parts = [`${shown.length} vídeo(s)`];
    if (creatorName) parts.push(`de ${esc(creatorName)}`);
    let s = parts.join(" ");
    if (range) s += ` · ${count("verde")} concluído(s) ${periodText(state.vidPeriod, range)}`;
    return s + ".";
  };

  $("#main").innerHTML = `
    <div class="row spread"><div><h1>Vídeos</h1><p class="sub">Cole o link do YouTube (ou o roteiro): o app transcreve, encaixa no tempo e adapta a tradução para cada idioma. Você revisa lado a lado e exporta para o Premiere.</p></div>
    <button class="btn primary" id="new-job">+ Novo vídeo</button></div>
    ${jobs.length ? `<div class="vfilters">
      <label class="vf"><span class="muted small">Youtuber</span>
        <select id="v-creator"><option value="todos">Todos</option>${creators.map((c) => `<option value="${c.id}" ${String(c.id) === state.vidCreator ? "selected" : ""}>${esc(c.name)}</option>`).join("")}</select></label>
      <label class="vf"><span class="muted small">Status</span>
        <select id="v-status">${Object.entries(STATUS_OPTS).filter(([k]) => k !== "processando" || count(k) || state.vidStatus === k)
          .map(([k, v]) => `<option value="${k}" ${k === state.vidStatus ? "selected" : ""}>${v} (${k === "todos" ? base.length : count(k)})</option>`).join("")}</select></label>
      <label class="vf"><span class="muted small">Período</span>
        <select id="v-period">${Object.entries(PERIODS).map(([k, v]) => `<option value="${k}" ${k === state.vidPeriod ? "selected" : ""}>${v}</option>`).join("")}</select></label>
      ${state.vidPeriod === "custom" ? `<div class="vf dates"><input type="date" id="v-from" value="${esc(state.vidFrom || "")}"><span class="muted small">até</span><input type="date" id="v-to" value="${esc(state.vidTo || "")}"></div>` : ""}
      ${filtered ? `<button class="btn small" id="v-clear">Limpar filtros</button>` : ""}
    </div>
    ${filtered ? `<p class="small muted vsummary">${summary()}</p>` : ""}` : ""}
    <div class="card">${!jobs.length ? `<div class="empty">Nenhum vídeo ainda. ${creators.length ? "Clique em “Novo vídeo”." : "Comece cadastrando um youtuber na aba Youtubers."}</div>`
      : !shown.length ? `<div class="empty">Nenhum vídeo com esse filtro.</div>`
      : `<table><tr><th>Vídeo</th><th>Youtuber</th><th>Status</th><th>Prontos por idioma</th><th>Concluído em</th><th>Atualizado</th></tr>
      ${shown.map((j) => `<tr class="clickable" data-id="${j.id}"><td>${esc(j.title)}</td><td>${esc(j.creator || "-")}</td>
        <td>${statusCell(j)}</td>
        <td class="small langs">${langsCell(j)}</td>
        <td class="time">${j.light === "verde" ? brDate(j.done_at) : "—"}</td>
        <td class="time">${esc((j.updated_at || "").replace("T", " ").slice(0, 16))}</td></tr>`).join("")}</table>`}</div>`;
  $$("tr[data-id]").forEach((tr) => tr.addEventListener("click", () => go("videos", { jobId: +tr.dataset.id, lang: null })));
  $("#new-job").addEventListener("click", () => newJobModal(creators));
  for (const [id, key] of [["#v-creator", "vidCreator"], ["#v-status", "vidStatus"], ["#v-period", "vidPeriod"], ["#v-from", "vidFrom"], ["#v-to", "vidTo"]]) {
    const el = $(id); if (el) el.onchange = () => { state[key] = el.value; viewVideos(); };
  }
  const clear = $("#v-clear");
  if (clear) clear.onclick = () => { Object.assign(state, { vidCreator: "todos", vidStatus: "todos", vidPeriod: "tudo", vidFrom: "", vidTo: "" }); viewVideos(); };
}

function langChecks(selected) {
  return `<div class="langchecks">${Object.entries(LANGS).map(([k, v]) => `<label><input type="checkbox" value="${k}" ${selected.includes(k) ? "checked" : ""}>${esc(v)}</label>`).join("")}</div>`;
}

function newJobModal(creators) {
  if (!creators.length) return toast("Cadastre um youtuber primeiro (aba Youtubers).", true);
  modal(`<h2>Novo vídeo</h2>
    <label>Youtuber</label><select id="nj-creator">${creators.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("")}</select>
    <label>Link do YouTube ou arquivo do vídeo</label>
    <div class="row"><input id="nj-src" placeholder="https://www.youtube.com/watch?v=…  (ou escolha o arquivo)" style="flex:1;width:auto"><button class="btn" id="nj-pick">Arquivo…</button></div>
    <label>Roteiro em português <span class="muted">(opcional: se colar, ele é usado no lugar da transcrição e encaixado no tempo do vídeo)</span></label>
    <textarea id="nj-script" rows="6" placeholder="Cole aqui o roteiro corrigido…"></textarea>
    <button class="btn small" id="nj-doc" style="margin-top:6px">Importar do Word…</button>
    <label>Traduzir para</label><div id="nj-langs"></div>
    <label>Título</label><input id="nj-title" placeholder="Opcional: usa o título do vídeo">
    <div class="row" style="margin-top:18px;justify-content:flex-end"><button class="btn" onclick="closeModal()">Cancelar</button><button class="btn primary" id="nj-ok">Criar e traduzir</button></div>`);
  const langsFor = () => (creators.find((c) => c.id === +$("#nj-creator").value)?.languages || ["en"]);
  const paintLangs = () => ($("#nj-langs").innerHTML = langChecks(langsFor()));
  paintLangs();
  $("#nj-creator").onchange = paintLangs;
  $("#nj-pick").onclick = async () => { const f = await call("pick_files", "video"); if (f[0]) $("#nj-src").value = f[0]; };
  $("#nj-doc").onclick = async () => { const f = await call("pick_files", "docx"); if (f[0]) $("#nj-script").value = await call("read_script_file", f[0]); };
  $("#nj-ok").onclick = async () => {
    const src = $("#nj-src").value.trim(), script = $("#nj-script").value.trim();
    const langs = $$("#nj-langs input:checked").map((i) => i.value);
    if (!src && !script) return toast("Informe o link/arquivo do vídeo ou cole o roteiro.", true);
    if (!langs.length) return toast("Escolha pelo menos um idioma.", true);
    const id = await call("create_job", +$("#nj-creator").value, $("#nj-title").value, src, script, langs);
    closeModal();
    startProcessing(id);
    go("videos", { jobId: id, lang: langs[0] });
  };
}

const RUNNING = {};
function startProcessing(id) {
  RUNNING[id] = true;
  runTask(call("process_job", id), "Preparando o vídeo…").then((r) => {
    toast(`${r.paragraphs} parágrafos prontos${r.glossary_fixes ? ` · ${r.glossary_fixes} correções do glossário` : ""}.`);
    if (r.warning) toast(r.warning, true);
  }).catch(() => {}).finally(() => { delete RUNNING[id]; if (state.view === "videos" && state.jobId === id) viewJob(); });
}

// =====================================================================
// VÍDEO (área de trabalho): português à esquerda, idioma à direita
// =====================================================================
let JOB = null, CREATOR = null;
const busy = {}; // lang -> translating now

async function viewJob() {
  JOB = await call("get_job", state.jobId);
  CREATOR = (await call("list_creators")).find((c) => c.id === JOB.creator_id) || { name: "", cps: {}, languages: [] };
  const langs = Object.keys(JOB.translations);
  if (state.lang !== "export" && !langs.includes(state.lang)) state.lang = langs[0] || null;
  const n = JOB.segments.length;
  const doneOf = (l) => JOB.segments.filter((s) => JOB.parts_done[`${l}:${s.id}`]).length;
  $("#main").innerHTML = `
    <div class="row spread"><div><a class="muted small" href="#" id="back">← Vídeos</a><h1>${esc(JOB.title)}</h1>
      <p class="sub">${esc(CREATOR.name)} · <span class="pill">${esc(JOB.status)}</span> · ${n} parágrafos ·
        ${JOB.video_path ? "🎬 com vídeo" : JOB.source_url ? "🎬 vídeo na fila" : `📄 só roteiro <a href="#" id="add-video">+ adicionar vídeo</a>`}</p></div>
      <button class="btn danger small" id="del-job">Excluir</button></div>
    <div class="modes">
      ${langs.map((l) => `<button data-lang="${l}" class="${state.lang === l ? "active" : ""}">${esc(LANGS[l] || l)} <span class="muted">${doneOf(l)}/${n} prontos</span></button>`).join("")}
      <button id="add-lang">+ Idioma</button>
      <button data-lang="export" class="${state.lang === "export" ? "active" : ""}" ${n ? "" : "disabled"} style="margin-left:auto">Exportar</button>
    </div>
    <div id="work"></div>`;
  $("#back").onclick = (e) => { e.preventDefault(); go("videos", { jobId: null }); };
  $("#del-job").onclick = async () => { if (confirm("Excluir este vídeo do app? (os arquivos exportados continuam na pasta)")) { await call("delete_job", JOB.id); go("videos", { jobId: null }); } };
  $$("[data-lang]").forEach((b) => (b.onclick = () => { state.lang = b.dataset.lang; viewJob(); }));
  $("#add-lang").onclick = addLanguageModal;
  if ($("#add-video")) $("#add-video").onclick = (e) => { e.preventDefault(); addVideoModal(); };
  if (!n) return renderProcessing();
  if (state.lang === "export") return renderExport();
  renderWork();
}

function renderProcessing() {
  const running = RUNNING[JOB.id];
  $("#work").innerHTML = `<div class="card empty"><h2>${running ? "Preparando o vídeo…" : "Vídeo na fila"}</h2>
    <p>${running ? "Baixando, transcrevendo e adaptando a tradução. Acompanhe no canto inferior esquerdo; pode usar o resto do app enquanto isso." : "O preparo não terminou (o app pode ter sido fechado)."}</p>
    ${running ? "" : `<button class="btn primary" id="go-proc">Preparar agora</button>`}
    <p class="small muted" style="margin-top:12px">Na 1ª vez o app baixa o modelo de transcrição (~3 GB).</p></div>`;
  if ($("#go-proc")) $("#go-proc").onclick = () => { startProcessing(JOB.id); renderProcessing(); };
}

function addVideoModal() {
  modal(`<h2>Adicionar o vídeo</h2>
    <p class="small muted">O roteiro continua o mesmo: o vídeo é transcrito só para encaixar cada parágrafo no tempo da fala.</p>
    <label>Link do YouTube ou arquivo</label><div class="row"><input id="av-src" style="flex:1;width:auto"><button class="btn" id="av-pick">Arquivo…</button></div>
    <div class="row" style="margin-top:18px;justify-content:flex-end"><button class="btn" onclick="closeModal()">Cancelar</button><button class="btn primary" id="av-ok">Adicionar</button></div>`);
  $("#av-pick").onclick = async () => { const f = await call("pick_files", "video"); if (f[0]) $("#av-src").value = f[0]; };
  $("#av-ok").onclick = async () => {
    const src = $("#av-src").value.trim(); if (!src) return;
    await call("attach_source", JOB.id, src); closeModal(); startProcessing(JOB.id); viewJob();
  };
}

function addLanguageModal() {
  const have = Object.keys(JOB.translations);
  const suggested = (CREATOR.languages || []).filter((l) => !have.includes(l));
  modal(`<h2>Adicionar idioma</h2>
    ${suggested.length ? `<p class="small muted">Idiomas do ${esc(CREATOR.name)}: ${suggested.map((l) => `<a href="#" data-l="${l}">${esc(LANGS[l])}</a>`).join(", ")}</p>` : ""}
    <label>Idioma</label><select id="al-lang">${Object.entries(LANGS).filter(([k]) => !have.includes(k)).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select>
    <div class="row" style="margin-top:18px;justify-content:flex-end"><button class="btn" onclick="closeModal()">Cancelar</button><button class="btn primary" id="al-ok">Adicionar e traduzir</button></div>`);
  $$("[data-l]", $("#modal")).forEach((a) => (a.onclick = (e) => { e.preventDefault(); $("#al-lang").value = a.dataset.l; }));
  $("#al-ok").onclick = async () => {
    const l = $("#al-lang").value;
    await call("save_translations", JOB.id, l, {});
    closeModal(); state.lang = l; await viewJob();
    if (JOB.segments.length) translateIds(l, null);
  };
}

// ---------- helpers for the work area ----------
const seg = (id) => JOB.segments.find((s) => s.id === +id);
const trOf = (lang) => (JOB.translations[lang] ||= {});
const isDone = (lang, id) => !!JOB.parts_done[`${lang}:${id}`];
const isStale = (lang, id) => { const t = (trOf(lang)[id] || "").trim(); return !!t && (JOB.tr_src[lang] || {})[id] !== seg(id).text; };
const cpsOf = (lang) => +(CREATOR.cps?.[lang] || DEFAULT_CPS[lang] || 14);
const needs = (lang) => JOB.segments.filter((s) => s.text.trim() && !isDone(lang, s.id) && (!(trOf(lang)[s.id] || "").trim() || isStale(lang, s.id))).map((s) => s.id);
const PLACEHOLDER = "(traduzindo…)";

function translateIds(lang, ids, force = false) {
  if (busy[lang]) { busy[lang] = "again"; return; }
  busy[lang] = true; paintBusy();
  runTask(call("translate", JOB.id, lang, ids, force), `Adaptando para ${LANGS[lang]}…`)
    .catch(() => {})
    .finally(() => {
      const again = busy[lang] === "again"; delete busy[lang]; paintBusy();
      if (again && JOB && state.lang === lang && SETTINGS.auto_translate !== false) { const ids2 = needs(lang); if (ids2.length) translateIds(lang, ids2); }
    });
}
const autoTranslate = debounce(() => {
  const lang = state.lang;
  if (!lang || lang === "export" || SETTINGS.auto_translate === false) return;
  const ids = needs(lang); if (ids.length) translateIds(lang, ids);
}, 1500);

function paintBusy() {
  const el = $("#tr-status"); if (!el) return;
  el.innerHTML = busy[state.lang] ? `<span class="spin"></span> adaptando…` : `<span class="muted">${esc(JOB.engine || "")}</span>`;
}

// pushed by Python while a translation runs
window.onEvent = (name, jid, lang, chunk, used) => {
  if (name !== "translated" || !JOB || JOB.id !== jid) return;
  Object.assign(trOf(lang), chunk);
  Object.assign((JOB.tr_src[lang] ||= {}), used);
  if (lang === state.lang) refreshTranslations(Object.keys(chunk));
};
let refreshTranslations = () => {};

async function saveScript(texts) {
  const r = await call("save_script", JOB.id, texts);
  const structural = r.segments.length !== JOB.segments.length || r.segments.some((s, i) => s.id !== JOB.segments[i].id);
  Object.assign(JOB, r);
  if (structural) { const sub = $(".sub"); if (sub) sub.innerHTML = sub.innerHTML.replace(/\d+ parágrafos/, `${JOB.segments.length} parágrafos`); }
  autoTranslate();
  return structural;
}

function workToolbar(lang) {
  const all = JOB.segments.map((s) => fitOf(trOf(lang)[s.id], JOB.slots[s.id], cpsOf(lang)).status);
  const c = (st) => all.filter((x) => x === st).length;
  const done = JOB.segments.filter((s) => isDone(lang, s.id)).length;
  return `<div class="toolbar">
    <div class="seg"><button data-layout="total" class="${state.layout === "total" ? "active" : ""}">Texto total</button><button data-layout="paras" class="${state.layout === "paras" ? "active" : ""}">Parágrafos</button></div>
    <span class="pill st-verde">🟢 ${c("verde")}</span><span class="pill st-amarelo">🟡 ${c("amarelo")}</span><span class="pill st-vermelho">🔴 ${c("vermelho")}</span>
    <span class="pill">✓ ${done}/${JOB.segments.length} com voz</span>
    <span class="small muted" style="margin-left:8px">Ritmo da voz</span><input id="cps" type="number" step="0.5" min="3" max="30" value="${cpsOf(lang)}" style="width:70px" title="caracteres por segundo"><a href="#" id="cps-help" class="muted small">?</a>
    <span style="margin-left:auto"></span>
    <button class="btn small" id="readapt">↻ Readaptar</button>
    <button class="btn small" id="copy-all" title="Traduções dos parágrafos ainda não marcados, separadas por linha em branco">📋 Copiar p/ ElevenLabs</button>
    <button class="btn small" id="glossary" title="Aplica as correções do glossário no português">Glossário</button>
    <button class="btn small" id="rm-lang">Remover idioma</button>
  </div>`;
}

function bindToolbar(lang) {
  $$("[data-layout]").forEach((b) => (b.onclick = () => { state.layout = b.dataset.layout; renderWork(); }));
  $("#cps").onchange = async (e) => {
    const v = +e.target.value; if (!(v > 0)) return;
    await call("set_cps", CREATOR.id, lang, v); CREATOR.cps = { ...(CREATOR.cps || {}), [lang]: v }; renderWork();
  };
  $("#cps-help").onclick = (e) => { e.preventDefault(); modal(`<h2>Ritmo da voz</h2>
    <p>O app calcula quantos caracteres cabem em cada parágrafo pelo ritmo da voz (caracteres por segundo), e a tradução é adaptada para esse tamanho.</p>
    <ol><li>Gere no ElevenLabs um parágrafo traduzido mais longo.</li><li>Divida os caracteres pelos segundos do áudio (ex.: 150 ÷ 9,6 = 15,6).</li><li>Coloque aqui. Fica salvo para ${esc(CREATOR.name)} neste idioma.</li></ol>
    <div class="row" style="justify-content:flex-end"><button class="btn primary" onclick="closeModal()">Entendi</button></div>`); };
  $("#readapt").onclick = () => {
    const ids = JOB.segments.filter((s) => !isDone(lang, s.id)).map((s) => s.id);
    if (!ids.length) return toast("Todos os parágrafos estão marcados como prontos.");
    if (confirm(`Readaptar ${ids.length} parágrafos não marcados como prontos? As edições feitas neles serão substituídas.`)) translateIds(lang, ids, true);
  };
  $("#copy-all").onclick = async () => {
    const lines = JOB.segments.filter((s) => !isDone(lang, s.id)).map((s) => (trOf(lang)[s.id] || "").trim()).filter(Boolean);
    if (!lines.length) return toast("Nada para copiar.", true);
    await call("copy_text", lines.join("\n\n")); toast(`${lines.length} parágrafos copiados.`);
  };
  $("#glossary").onclick = async () => { const n = await call("apply_glossary", JOB.id); toast(`${n} correções aplicadas.`); await viewJob(); autoTranslate(); };
  $("#rm-lang").onclick = async () => { if (confirm(`Remover a tradução para ${LANGS[lang]}?`)) { await call("remove_language", JOB.id, lang); state.lang = null; viewJob(); } };
}

function fitHtml(lang, id) {
  const s = seg(id), slot = JOB.slots[id], cps = cpsOf(lang), t = trOf(lang)[id] || "";
  const f = fitOf(t, slot, cps), scale = Math.max(slot.max, f.est) || 1;
  const chars = t.trim().length, target = Math.round(slot.ideal * cps);
  return { status: f.status, html: `<div class="bar wide"><i style="width:${Math.min(100, (f.est / scale) * 100)}%;background:${STATUS_COLOR[f.status]}"></i><b style="left:${(slot.ideal / scale) * 100}%"></b></div>
    <span class="${f.status === "vermelho" ? "txt-red" : f.status === "amarelo" ? "txt-yellow" : "muted"}">${chars}/${target} car. · ${esc(f.label)}${slot.estimated ? " · sem vídeo: tempo estimado" : ""}</span>
    ${isStale(lang, id) ? `<span class="stale"> · ⚠ português mudou${isDone(lang, id) ? " (marcado como pronto: não readapta sozinho)" : ""}</span>` : ""}` };
}

function renderWork() {
  const lang = state.lang;
  if (!lang) {
    $("#work").innerHTML = `<div class="card empty">Adicione um idioma (+ Idioma) para ver a tradução ao lado do roteiro.</div>`;
    return;
  }
  state.layout ||= "total";
  $("#work").innerHTML = workToolbar(lang) + `<div id="area"></div>`;
  bindToolbar(lang);
  (state.layout === "total" ? renderTotal : renderParas)(lang);
  paintBusy();
  if (needs(lang).length && !busy[lang] && SETTINGS.auto_translate !== false && !RUNNING[JOB.id]) autoTranslate();
}

// ---------- Texto total ----------
function renderTotal(lang) {
  const name = LANGS[lang] || lang;
  const rightText = () => JOB.segments.map((s) => (trOf(lang)[s.id] || "").trim() || PLACEHOLDER).join("\n\n");
  $("#area").innerHTML = `<div class="split">
      <div class="pane"><div class="pane-head">Português <span class="muted small">roteiro completo · um parágrafo por bloco</span></div>
        <textarea class="big" id="pt-all" spellcheck="true">${esc(JOB.segments.map((s) => s.text).join("\n\n"))}</textarea></div>
      <div class="pane"><div class="pane-head">${esc(name)} <span class="muted small">adaptado ao tempo</span><span class="tr-status" id="tr-status"></span></div>
        <textarea class="big" id="tr-all" spellcheck="false">${esc(rightText())}</textarea></div>
    </div>
    <div class="infobar" id="info"></div>`;
  const L = $("#pt-all"), R = $("#tr-all");
  // keep both sides at the same relative scroll
  let syncing = false;
  const sync = (a, b) => a.addEventListener("scroll", () => {
    if (syncing) { syncing = false; return; }
    syncing = true; b.scrollTop = (a.scrollTop / Math.max(1, a.scrollHeight - a.clientHeight)) * (b.scrollHeight - b.clientHeight);
  });
  sync(L, R); sync(R, L);

  const paraAt = (ta) => {
    const before = ta.value.slice(0, ta.selectionStart), n = before.split(/\n+/).filter((p) => p.trim()).length;
    return /\n\s*$/.test(before) ? n : Math.max(0, n - 1);
  };
  let cur = 0;
  const info = () => {
    const s = JOB.segments[Math.max(0, Math.min(cur, JOB.segments.length - 1))]; if (!s) return;
    const f = fitHtml(lang, s.id);
    $("#info").innerHTML = `<b>Parágrafo ${JOB.segments.indexOf(s) + 1} de ${JOB.segments.length}</b>
      ${s.start != null ? `<button class="play" id="info-play" title="Ouvir o original (Alt+P)">▶</button> ${fmt(s.start)} · ${(s.end - s.start).toFixed(1)}s` : `<span class="muted">sem vídeo</span>`}
      <span style="flex:1;min-width:220px">${f.html}</span>
      <label class="checkline"><input type="checkbox" id="info-done" ${isDone(lang, s.id) ? "checked" : ""}> Traduzido + voz gerada</label>`;
    if ($("#info-play")) $("#info-play").onclick = () => playRange(s.start, s.end);
    $("#info-done").onchange = async (e) => { JOB.parts_done = await call("set_part_done", JOB.id, `${lang}:${s.id}`, e.target.checked); };
  };
  const track = (ta) => () => { cur = paraAt(ta); info(); };
  ["click", "keyup"].forEach((ev) => { L.addEventListener(ev, track(L)); R.addEventListener(ev, track(R)); });
  info();

  L.addEventListener("input", debounce(async () => {
    const texts = L.value.split(/\n+/).map((p) => p.trim()).filter(Boolean);
    const structural = await saveScript(texts);
    if (structural && document.activeElement !== R) R.value = rightText();
    info();
  }, 1000));
  R.addEventListener("input", debounce(async () => {
    const parts = R.value.split(/\n+/).map((p) => p.trim()).filter(Boolean);
    if (parts.length !== JOB.segments.length) {
      $("#info").innerHTML = `<span class="txt-yellow">⚠ O português tem ${JOB.segments.length} parágrafos e a tradução ${parts.length}. Mantenha um parágrafo por bloco para salvar.</span>`;
      return;
    }
    const changed = {};
    JOB.segments.forEach((s, i) => { const t = parts[i] === PLACEHOLDER ? "" : parts[i]; if (t !== (trOf(lang)[s.id] || "")) changed[s.id] = t; });
    if (!Object.keys(changed).length) return;
    Object.assign(trOf(lang), changed);
    Object.keys(changed).forEach((id) => ((JOB.tr_src[lang] ||= {})[id] = seg(id).text));
    await call("save_translations", JOB.id, lang, changed);
    info();
  }, 800));
  R.addEventListener("blur", () => { if (R._pending) { R.value = rightText(); R._pending = false; } });
  L.addEventListener("keydown", (e) => { if (e.altKey && (e.key === "p" || e.key === "P")) { e.preventDefault(); $("#info-play")?.click(); } });
  refreshTranslations = () => { if (document.activeElement === R) R._pending = true; else R.value = rightText(); info(); };
}

// ---------- Parágrafos ----------
function renderParas(lang) {
  const name = LANGS[lang] || lang;
  const rows = JOB.segments.filter((s) => !(state.hideDone && isDone(lang, s.id)));
  $("#area").innerHTML = `
    <div class="row small" style="margin:0 0 8px"><label class="checkline" style="margin:0 !important"><input type="checkbox" id="hide-done" ${state.hideDone ? "checked" : ""}> Esconder prontos</label>
      <span class="muted">Enter num parágrafo em português divide em dois · Ctrl+Enter vai para o próximo · Alt+P ouve o original</span><span class="tr-status" id="tr-status" style="margin-left:auto"></span></div>
    <div class="plist"><div class="phead"><span></span><span>Português</span><span>${esc(name)} (adaptado ao tempo)</span></div>
    ${rows.map((s) => `<div class="prow ${isDone(lang, s.id) ? "is-done" : ""}" data-row="${s.id}">
      <div class="pmeta"><label class="done" title="Marque quando a tradução estiver revisada e a voz gerada no ElevenLabs"><input type="checkbox" data-done="${s.id}" ${isDone(lang, s.id) ? "checked" : ""}> pronto</label>
        <span>#${JOB.segments.indexOf(s) + 1}</span>
        ${s.start != null ? `<span><button class="play" data-play="${s.id}" title="Ouvir o original">▶</button> ${fmt(s.start)}</span><span>${(s.end - s.start).toFixed(1)}s</span>` : `<span>sem vídeo</span>`}</div>
      <div><textarea data-pt="${s.id}">${esc(s.text)}</textarea>
        <div class="pacts"><button class="btn small" data-merge="${s.id}" title="Junta com o parágrafo de baixo">⤵ juntar</button></div></div>
      <div><textarea data-tr="${s.id}" placeholder="${busy[lang] ? "adaptando…" : "sem tradução"}">${esc(trOf(lang)[s.id] || "")}</textarea>
        <div class="fit" data-fit="${s.id}"></div>
        <div class="pacts"><button class="btn small" data-copy="${s.id}">📋 copiar</button><button class="btn small" data-redo="${s.id}" title="Pede uma nova adaptação deste parágrafo">↻ readaptar</button></div></div>
    </div>`).join("")}</div>`;
  const paint = (id) => {
    const f = fitHtml(lang, id), row = $(`.prow[data-row="${id}"]`); if (!row) return;
    $(`[data-fit="${id}"]`).innerHTML = f.html;
    row.classList.remove("st-verde", "st-amarelo", "st-vermelho", "st-vazio"); row.classList.add("st-" + f.status);
  };
  rows.forEach((s) => paint(s.id));
  const grow = (t) => { t.style.height = "auto"; t.style.height = t.scrollHeight + 4 + "px"; };
  $$(".prow textarea").forEach((t) => { grow(t); t.addEventListener("input", () => grow(t)); });
  $("#hide-done").onchange = (e) => { state.hideDone = e.target.checked; renderParas(lang); paintBusy(); };

  const ptSave = debounce(async () => {
    const texts = JOB.segments.flatMap((s) => { const ta = $(`[data-pt="${s.id}"]`); return (ta ? ta.value : s.text).split(/\n+/); });
    const structural = await saveScript(texts);
    if (structural) { renderParas(lang); paintBusy(); } else JOB.segments.forEach((s) => paint(s.id));
  }, 1000);
  $$("[data-pt]").forEach((t) => {
    t.addEventListener("input", ptSave);
    t.addEventListener("keydown", (e) => keyNav(e, t, "[data-pt]", +t.dataset.pt));
  });
  const trSave = {};
  $$("[data-tr]").forEach((t) => {
    const id = t.dataset.tr;
    t.addEventListener("input", () => {
      trOf(lang)[id] = t.value; (JOB.tr_src[lang] ||= {})[id] = seg(id).text; paint(id);
      (trSave[id] ||= debounce(() => call("save_translations", JOB.id, lang, { [id]: trOf(lang)[id] }), 600))();
    });
    t.addEventListener("keydown", (e) => keyNav(e, t, "[data-tr]", +id));
  });
  $$("[data-done]").forEach((c) => (c.onchange = async () => {
    JOB.parts_done = await call("set_part_done", JOB.id, `${lang}:${c.dataset.done}`, c.checked);
    if (state.hideDone && c.checked) { renderParas(lang); paintBusy(); }
    else { c.closest(".prow").classList.toggle("is-done", c.checked); paint(c.dataset.done); }
  }));
  $$("[data-play]").forEach((b) => (b.onclick = () => { const s = seg(b.dataset.play); playRange(s.start, s.end); }));
  $$("[data-copy]").forEach((b) => (b.onclick = async () => { const t = (trOf(lang)[b.dataset.copy] || "").trim(); if (!t) return toast("Sem tradução.", true); await call("copy_text", t); toast("Parágrafo copiado."); }));
  $$("[data-redo]").forEach((b) => (b.onclick = () => translateIds(lang, [+b.dataset.redo], true)));
  $$("[data-merge]").forEach((b) => (b.onclick = async () => {
    const i = JOB.segments.findIndex((s) => s.id === +b.dataset.merge); if (i < 0 || i === JOB.segments.length - 1) return;
    const texts = JOB.segments.map((s) => s.text); texts.splice(i, 2, `${texts[i]} ${texts[i + 1]}`);
    await saveScript(texts); renderParas(lang); paintBusy();
  }));
  refreshTranslations = (ids) => ids.forEach((id) => {
    const t = $(`[data-tr="${id}"]`); if (t && document.activeElement !== t) { t.value = trOf(lang)[id] || ""; grow(t); } paint(id);
  });
}

function keyNav(e, t, selector, id) {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
    e.preventDefault();
    const all = $$(selector), i = all.indexOf(t);
    if (all[i + 1]) all[i + 1].focus();
  } else if (e.altKey && (e.key === "p" || e.key === "P")) {
    e.preventDefault();
    const s = seg(id); if (s && s.start != null) playRange(s.start, s.end);
  }
}

// =====================================================================
// EXPORTAR
// =====================================================================
function renderExport() {
  const langs = Object.keys(JOB.translations);
  const btns = (lang) => ["premiere", "srt", "docx", "txt"].filter((k) => lang || k !== "premiere")
    .map((k) => `<button class="btn small ${k === "premiere" ? "primary" : ""}" data-exp="${k}" data-l="${lang || ""}">${{ premiere: "Premiere (XML + SRT)", srt: "Legenda SRT", docx: "Word", txt: "Texto" }[k]}</button>`).join(" ");
  $("#work").innerHTML = `
    <div class="card"><h2>Levar para o Premiere</h2>
      <ol class="small">
        <li><b>Premiere (XML + SRT)</b> cria uma sequência com o vídeo, o áudio original e <b>um marcador por parágrafo</b>, cobrindo o tempo da fala. O comentário de cada marcador tem a tradução e o português. Parágrafos para conferir aparecem como <code>[AJUSTAR]</code> ou <code>[LONGA]</code>.</li>
        <li>No Premiere: <b>Arquivo → Importar</b> → o <code>.xml</code>. Importe também o <code>.srt</code> e arraste para a timeline (vira uma faixa de legenda alinhada às falas).</li>
        <li>Solte cada áudio do ElevenLabs no início do marcador correspondente.</li>
      </ol>${JOB.video_path ? "" : `<p class="txt-yellow small">Este roteiro ainda não tem vídeo: Premiere e legenda precisam dele para saber o tempo.</p>`}</div>
    <div class="card"><table>
      <tr><td><b>Português (roteiro)</b></td><td style="text-align:right">${btns(null)}</td></tr>
      ${langs.map((l) => `<tr><td><b>${esc(LANGS[l] || l)}</b> <span class="muted small">${Object.values(JOB.translations[l]).filter((t) => t.trim()).length}/${JOB.segments.length} parágrafos</span></td><td style="text-align:right">${btns(l)}</td></tr>`).join("")}
    </table></div>`;
  $$("[data-exp]").forEach((b) => (b.onclick = async () => {
    const r = await call("export", JOB.id, b.dataset.l || null, b.dataset.exp);
    toast("Arquivo salvo."); call("open_path", r.folder);
  }));
}

// =====================================================================
// CRIADORES
// =====================================================================
async function viewCreators(editId) {
  const creators = await call("list_creators");
  $("#main").innerHTML = `
    <div class="row spread"><div><h1>Youtubers</h1><p class="sub">Cada youtuber atendido: idiomas, glossário (correções automáticas e termos) e estilo. O glossário corrige a transcrição e orienta a tradução adaptada; o estilo define o tom.</p></div>
    <button class="btn primary" id="new-c">+ Novo youtuber</button></div>
    <div class="grid2"><div class="card">${creators.length ? `<table>${creators.map((c) => `<tr class="clickable" data-id="${c.id}"><td><b>${esc(c.name)}</b><div class="muted small">${c.languages.map((l) => esc(LANGS[l] || l)).join(", ") || "sem idiomas"}</div></td></tr>`).join("")}</table>` : `<div class="empty">Nenhum criador.</div>`}</div>
    <div class="card" id="c-form"><div class="muted">Selecione ou cadastre um youtuber.</div></div></div>`;
  $("#new-c").onclick = () => creatorForm({ name: "", languages: ["en", "es"], glossary: "", style_notes: "" });
  $$("tr[data-id]").forEach((tr) => (tr.onclick = () => creatorForm(creators.find((c) => c.id === +tr.dataset.id))));
  if (editId) creatorForm(creators.find((c) => c.id === editId));
}

function creatorForm(c) {
  const el = $("#c-form");
  el.innerHTML = `<h2>${c.id ? esc(c.name) : "Novo youtuber"}</h2>
    <label>Nome</label><input id="cf-name" value="${esc(c.name)}">
    <label>Canal (link)</label><input id="cf-url" value="${esc(c.channel_url || "")}" placeholder="https://www.youtube.com/@...">
    <label>Idiomas que ele quer</label><div class="checks">${Object.entries(LANGS).map(([k, v]) => `<label><input type="checkbox" value="${k}" ${c.languages?.includes(k) ? "checked" : ""}>${esc(v)}</label>`).join("")}</div>
    <label>Glossário</label>
    <div class="small muted" style="margin-bottom:4px"><code>errado =&gt; certo</code> corrige a transcrição automaticamente. <code>termo = explicação</code> orienta a tradução (ex.: o que não traduzir, como adaptar um bordão).</div>
    <textarea id="cf-gloss" rows="9" placeholder="Minicraft => Minecraft&#10;Clube Brookies => Clube Brookhaven&#10;Robux = moeda do Roblox, não traduzir&#10;mano do céu = bordão de surpresa, adaptar">${esc(c.glossary || "")}</textarea>
    <label>Estilo (tom, público, o que evitar)</label><textarea id="cf-style" rows="3" placeholder="Fala rápida e animada, público infantil-adolescente, sem palavrões">${esc(c.style_notes || "")}</textarea>
    <div class="row" style="margin-top:14px;justify-content:space-between">${c.id ? `<button class="btn danger small" id="cf-del">Excluir</button>` : "<span></span>"}<button class="btn primary" id="cf-save">Salvar</button></div>`;
  $("#cf-save").onclick = async () => {
    const data = { id: c.id, name: $("#cf-name").value.trim(), channel_url: $("#cf-url").value.trim(),
      languages: $$("#c-form .checks input:checked").map((i) => i.value), glossary: $("#cf-gloss").value, style_notes: $("#cf-style").value };
    if (!data.name) return toast("Informe o nome.", true);
    const id = await call("save_creator", data); toast("Youtuber salvo."); viewCreators(id);
  };
  if ($("#cf-del")) $("#cf-del").onclick = async () => { if (confirm("Excluir youtuber?")) { await call("delete_creator", c.id); viewCreators(); } };
}

// =====================================================================
// LEADS
// =====================================================================
async function viewLeads() {
  const all = await call("list_leads", null);
  const f = state.leadFilter;
  const leads = all.filter((l) => f === "todos" || l.status === f);
  const count = (s) => all.filter((l) => l.status === s).length;
  $("#main").innerHTML = `
    <div class="row spread"><div><h1>Leads</h1><p class="sub">Canais brasileiros com áudio só em português (até ${SETTINGS.leads_per_day} por dia, sem repetir). Busca automática ao abrir o app, 1× por dia.</p></div>
    <button class="btn primary" id="find">🔎 Buscar leads agora</button></div>
    <div class="tabs">${["novo", "enviado", "respondeu", "cliente", "descartado", "todos"].map((s) => `<button data-f="${s}" class="${s === f ? "active" : ""}">${s}${s !== "todos" ? ` (${count(s)})` : ""}</button>`).join("")}</div>
    ${leads.length ? leads.map((l) => `<div class="card lead">
      <div><a data-url="${esc(l.url)}">${esc(l.title)}</a> <span class="pill">${(l.subscribers || 0).toLocaleString("pt-BR")} inscritos</span> <span class="pill">${esc(l.category)}</span> <span class="pill">nota ${l.score}</span>
        <div class="small" style="margin-top:6px">${esc(l.reason)}</div>
        <div class="small muted" style="margin-top:4px">${l.email ? "✉️ " + esc(l.email) : "Sem e-mail na descrição: veja a aba Sobre do canal ou o Instagram."} · achado em ${esc(l.found_on)}${l.contacted_on ? " · contatado em " + esc(l.contacted_on) : ""}</div></div>
      <div class="row" style="align-items:flex-start"><button class="btn small primary" data-mail="${l.id}">Enviar e-mail</button>
        <select data-status="${l.id}" style="width:auto">${["novo", "enviado", "respondeu", "cliente", "descartado"].map((s) => `<option ${s === l.status ? "selected" : ""}>${s}</option>`).join("")}</select></div></div>`).join("")
      : `<div class="card empty">Nenhum lead aqui. ${f === "novo" ? "Clique em “Buscar leads agora”." : ""}</div>`}`;
  $$("[data-f]").forEach((b) => (b.onclick = () => { state.leadFilter = b.dataset.f; viewLeads(); }));
  $$("[data-url]").forEach((a) => (a.onclick = () => call("open_url", a.dataset.url)));
  $$("[data-status]").forEach((s) => (s.onchange = async () => { await call("update_lead", +s.dataset.status, { status: s.value }); viewLeads(); }));
  $$("[data-mail]").forEach((b) => (b.onclick = () => mailModal(all.find((l) => l.id === +b.dataset.mail))));
  $("#find").onclick = () => runTask(call("find_leads"), "Procurando canais…").then((r) => { toast(r.message); state.leadFilter = "novo"; viewLeads(); }).catch(() => {});
}

function mailModal(l) {
  const files = [...(SETTINGS.portfolio_files || [])];
  const render = () => ($("#mm-files").innerHTML = files.length ? files.map((f, i) => `<div class="row small">📎 ${esc(f.split(/[\\/]/).pop())} <a href="#" data-rm="${i}" class="muted">remover</a></div>`).join("") : `<span class="muted small">Sem anexos. Defina o portfólio padrão em Configurações.</span>`);
  modal(`<h2>E-mail para ${esc(l.title)}</h2>
    <label>Para</label><input id="mm-to" value="${esc(l.email)}" placeholder="email@do-canal.com">
    <label>Assunto</label><input id="mm-subj" value="${esc(l.email_draft_subject)}">
    <label>Mensagem</label><textarea id="mm-body" rows="12">${esc(l.email_draft_body)}</textarea>
    <label>Anexos</label><div id="mm-files"></div><button class="btn small" id="mm-add" style="margin-top:6px">+ Anexar arquivo</button>
    <div class="row" style="margin-top:18px;justify-content:space-between"><button class="btn small" id="mm-save">Salvar rascunho</button>
      <div class="row"><button class="btn" onclick="closeModal()">Cancelar</button><button class="btn primary" id="mm-send">Enviar pelo Gmail</button></div></div>`);
  render();
  $("#mm-files").onclick = (e) => { if (e.target.dataset.rm) { e.preventDefault(); files.splice(+e.target.dataset.rm, 1); render(); } };
  $("#mm-add").onclick = async () => { files.push(...(await call("pick_files", "any", true))); render(); };
  const fields = () => ({ email: $("#mm-to").value.trim(), email_draft_subject: $("#mm-subj").value, email_draft_body: $("#mm-body").value });
  $("#mm-save").onclick = async () => { await call("update_lead", l.id, fields()); toast("Rascunho salvo."); };
  $("#mm-send").onclick = async () => {
    const v = fields();
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v.email)) return toast("E-mail de destino inválido.", true);
    $("#mm-send").disabled = true; $("#mm-send").textContent = "Enviando…";
    try { await call("send_lead_email", l.id, v.email, v.email_draft_subject, v.email_draft_body, files); toast("E-mail enviado!"); closeModal(); viewLeads(); }
    finally { const b = $("#mm-send"); if (b) { b.disabled = false; b.textContent = "Enviar pelo Gmail"; } }
  };
}

// =====================================================================
// CONFIGURAÇÕES
// =====================================================================
async function viewSettings() {
  const r = await call("get_settings");
  const s = r.settings, sec = r.secrets;
  const keyField = (k, label, help) => `<label>${label} ${sec[k] ? "<span class='pill st-verde'>configurada</span>" : "<span class='pill'>não configurada</span>"}</label>
    <input type="password" data-secret="${k}" placeholder="${sec[k] ? "•••••••• (deixe vazio para manter)" : "cole aqui"}"><div class="muted small">${help}</div>`;
  const conta = ME ? `<div class="card account">${ME.avatar ? `<img src="${esc(ME.avatar)}" alt="">` : `<span class="avatar big">${esc((ME.name || "?")[0].toUpperCase())}</span>`}
      <div style="flex:1"><b>${esc(ME.name)}</b><div class="muted small">${esc(ME.email)} · entrou com ${esc(ME.provider)}</div>
        <div class="muted small">Os vídeos, youtubers, leads e chaves desta tela são só desta conta.</div></div>
      <button class="btn" id="logout">Sair da conta</button></div>`
    : AUTH.configured ? "" : `<div class="card account"><div style="flex:1"><b>Login desativado</b><div class="muted small">Sem login, todos que usam este PC veem os mesmos dados. Para ativar Google, Discord e e-mail, siga “Login” no README do projeto.</div></div></div>`;
  $("#main").innerHTML = `<h1>Configurações</h1><p class="sub">Tudo aqui é gratuito. As chaves ficam no Gerenciador de Credenciais do Windows.</p>
    ${conta}
    <div class="grid2"><div class="card"><h2>Leads e e-mail</h2>
      ${keyField("youtube_api_key", "Chave da YouTube Data API v3", "Grátis: console.cloud.google.com → ativar “YouTube Data API v3” → Credenciais → Criar chave de API.")}
      <label>Seu Gmail</label><input data-k="gmail_address" value="${esc(s.gmail_address)}">
      ${keyField("gmail_app_password", "Senha de app do Gmail", "myaccount.google.com/apppasswords (precisa da verificação em 2 etapas). Não é a senha normal.")}
      <label>Nome que assina os e-mails</label><input data-k="sender_name" value="${esc(s.sender_name)}">
      <label>Portfólio (anexos padrão)</label><div id="pf"></div><button class="btn small" id="pf-add">+ Adicionar arquivo</button>
      <div class="grid2"><div><label>Leads por dia</label><input type="number" data-k="leads_per_day" value="${s.leads_per_day}"></div>
        <div><label>Mínimo de inscritos</label><input type="number" data-k="leads_min_subscribers" value="${s.leads_min_subscribers}"></div></div>
      <label>Termos de busca (um por linha)</label><textarea data-k="leads_query_terms" data-lines rows="4">${esc(s.leads_query_terms.join("\n"))}</textarea>
      <label>Palavras que descartam um canal (react, cortes…)</label><textarea data-k="leads_exclude_words" data-lines rows="4">${esc(s.leads_exclude_words.join("\n"))}</textarea>
      <label>Assunto padrão</label><input data-k="email_template_subject" value="${esc(s.email_template_subject)}">
      <label>Modelo de e-mail — use {canal}, {video} (último vídeo) e {remetente}</label><textarea data-k="email_template_body" rows="9">${esc(s.email_template_body)}</textarea>
    </div>
    <div class="card"><h2>Tradução adaptada (grátis)</h2>
      <label>Motor de tradução <span class="pill">em uso: ${esc(r.engine)}</span></label>
      <select data-k="translate_engine">${[["auto", "Automático: Gemini se tiver chave, senão Google Tradutor"], ["gemini", "Gemini (grátis, adapta gírias e tempo)"], ["ollama", "Ollama no próprio PC (offline)"], ["google", "Google Tradutor (literal, sem chave)"]].map(([v, t]) => `<option value="${v}" ${v === s.translate_engine ? "selected" : ""}>${t}</option>`).join("")}</select>
      ${keyField("gemini_api_key", "Chave grátis do Gemini", "aistudio.google.com/apikey → “Create API key” (conta Google, sem cartão). É o que faz a adaptação de gírias e o encaixe no tempo.")}
      <div class="grid2"><div><label>Modelo do Gemini</label><input data-k="gemini_model" value="${esc(s.gemini_model)}"></div>
        <div><label>Modelo do Ollama</label><input data-k="ollama_model" value="${esc(s.ollama_model)}"></div></div>
      <label class="checkline" style="margin:12px 0 0 !important"><input type="checkbox" data-k="auto_translate" ${s.auto_translate !== false ? "checked" : ""}> Readaptar sozinho quando eu mudar o português</label>
      <div class="row" style="margin-top:10px"><button class="btn small" id="test-tr">Testar tradução</button><span class="small" id="test-out"></span></div>
      <h2 style="margin-top:22px">Atualizações</h2>
      <div class="row small"><span>Versão instalada: <b>${esc(r.version || "?")}</b></span><button class="btn small" id="upd-check">Verificar atualizações</button></div>
      <div id="upd-out" class="small" style="margin-top:8px"></div>
      <h2 style="margin-top:22px">Transcrição</h2>
      <label>Transcrição (Whisper, no próprio PC)</label><div class="row"><select data-k="whisper_model" style="flex:1">${[["large-v3", "large-v3 (mais preciso)"], ["large-v3-turbo", "large-v3-turbo (mais rápido, usa menos memória)"], ["medium", "medium"], ["small", "small (PC fraco)"]].map(([v, t]) => `<option value="${v}" ${v === s.whisper_model ? "selected" : ""}>${t}</option>`).join("")}</select>
        <select data-k="whisper_device" style="flex:1">${[["auto", "placa de vídeo se der"], ["cuda", "só placa de vídeo"], ["cpu", "só processador"]].map(([v, t]) => `<option value="${v}" ${v === s.whisper_device ? "selected" : ""}>${t}</option>`).join("")}</select></div>
      <p class="muted small" style="margin-top:18px">Dados do app: ${esc(r.data_dir)}</p>
    </div></div>
    <div class="row" style="justify-content:flex-end"><button class="btn primary" id="save-set">Salvar configurações</button></div>`;
  const pf = [...s.portfolio_files];
  const renderPf = () => ($("#pf").innerHTML = pf.map((f, i) => `<div class="row small">📎 ${esc(f.split(/[\\/]/).pop())} <a href="#" data-rm="${i}" class="muted">remover</a></div>`).join("") || `<span class="muted small">Nenhum.</span>`);
  renderPf();
  $("#pf").onclick = (e) => { if (e.target.dataset.rm) { e.preventDefault(); pf.splice(+e.target.dataset.rm, 1); renderPf(); } };
  $("#pf-add").onclick = async () => { pf.push(...(await call("pick_files", "any", true))); renderPf(); };
  $("#upd-check").onclick = () => checkUpdate(true);
  if ($("#logout")) $("#logout").onclick = async () => { if (!confirm("Sair desta conta? Na próxima vez será preciso entrar de novo.")) return; await call("logout"); location.reload(); };
  if (UPDATE && UPDATE.available) showUpdate(UPDATE);
  $("#test-tr").onclick = async () => {
    $("#test-out").innerHTML = `<span class="spin"></span> testando (salve antes se mudou algo)…`;
    try { const t = await call("test_translation"); $("#test-out").innerHTML = `✅ ${esc(t.engine)}: “${esc(t.sample)}”`; }
    catch (e) { $("#test-out").textContent = "❌ " + (e.message || e); }
  };
  $("#save-set").onclick = async () => {
    const out = { portfolio_files: pf };
    $$("[data-k]").forEach((el) => {
      let v = el.value;
      if (el.type === "number") v = +v;
      if (el.type === "checkbox") v = el.checked;
      if (el.dataset.lines !== undefined) v = v.split("\n").map((x) => x.trim()).filter(Boolean);
      out[el.dataset.k] = v;
    });
    const secrets = Object.fromEntries($$("[data-secret]").map((el) => [el.dataset.secret, el.value.trim()]));
    const res = await call("save_settings", out, secrets);
    SETTINGS = res.settings; toast("Configurações salvas."); viewSettings();
  };
}

// ---------- updates ----------
// The app checks GitHub on start and every 30 min. A new version opens a pop-up: "Atualizar agora" downloads the
// small update package, installs it and restarts the app by itself (waiting for any video still processing).
// It only says a new version exists: what changed stays out of the pop-up.
let UPDATE = null, UPD_LATER = null, UPD_BUSY = false;
const UPDATE_EVERY = 30 * 60 * 1000;
async function checkUpdate(manual) {
  const out = $("#upd-out");
  if (out && manual) out.innerHTML = `<span class="spin"></span> verificando…`;
  try { UPDATE = await api.check_update(); }
  catch (e) { if (out && manual) out.textContent = "❌ Não deu para verificar agora (sem internet?)."; return; }
  const badge = $('[data-view="settings"]');
  if (badge) badge.classList.toggle("has-update", !!UPDATE.available);
  if (out) { if (UPDATE.available) showUpdate(UPDATE); else if (manual) out.innerHTML = `✅ Você já está na versão mais nova (${esc(UPDATE.current)}).`; }
  if (UPDATE.available && (manual || UPD_LATER !== UPDATE.latest)) updatePopup(UPDATE);
}
function showUpdate(u) {
  const out = $("#upd-out"); if (!out) return;
  out.innerHTML = `<b>Nova versão ${esc(u.latest)} disponível.</b> <button class="btn primary small" id="upd-install">Atualizar agora</button>`;
  $("#upd-install").onclick = () => updatePopup(u, true);
}
function updatePopup(u, startNow = false) {
  if (UPD_BUSY) return;
  $("#upd-pop")?.remove();
  const el = document.createElement("div");
  el.id = "upd-pop"; el.className = "modal upd-pop";
  el.innerHTML = `<div class="modal-card upd-card">
    <div class="upd-head"><img src="img/icon.png" alt=""><div><h3>Nova versão disponível</h3>
      <div class="muted">Versão ${esc(u.current)} → <b>${esc(u.latest)}</b></div></div></div>
    <p class="upd-text">Há uma nova versão do Dubstudio pronta para instalar. Leva poucos segundos e o app reinicia sozinho.</p>
    <div class="upd-progress hidden"><div class="upd-bar"><i></i></div><div class="upd-msg muted"></div></div>
    <div class="upd-actions"><button class="btn" id="upd-later">Depois</button><button class="btn primary" id="upd-now">Atualizar agora</button></div>
  </div>`;
  document.body.appendChild(el);
  $("#upd-later", el).onclick = () => { UPD_LATER = u.latest; el.remove(); };
  $("#upd-now", el).onclick = () => installUpdate(el);
  if (startNow) installUpdate(el);
}
async function installUpdate(el) {
  UPD_BUSY = true;
  const msg = $(".upd-msg", el), bar = $(".upd-bar i", el), acts = $(".upd-actions", el);
  $(".upd-progress", el).classList.remove("hidden"); acts.classList.add("hidden");
  const say = (m) => { msg.textContent = m; const pct = /(\d+)%/.exec(m); if (pct) bar.style.width = pct[1] + "%"; };
  say("Preparando…"); bar.style.width = "2%";
  try {
    const id = await api.install_update();
    await new Promise((resolve, reject) => { tasks[id] = { resolve, reject, progress: say }; });
  } catch (e) {
    UPD_BUSY = false;
    say("❌ " + (e.message || e)); bar.style.width = "0";
    acts.innerHTML = `<button class="btn" id="upd-close">Fechar</button><button class="btn primary" id="upd-retry">Tentar de novo</button>`;
    acts.classList.remove("hidden");
    $("#upd-close", el).onclick = () => el.remove();
    $("#upd-retry", el).onclick = () => installUpdate(el);
    return;
  }
  bar.style.width = "100%";
  const restart = () => { say("Pronto! Reiniciando o Dubstudio…"); setTimeout(() => call("restart"), 1200); };
  if (!Object.keys(RUNNING).length) return restart();
  say("Atualização instalada. O app reinicia sozinho quando o vídeo em processamento terminar.");
  const wait = setInterval(() => { if (!Object.keys(RUNNING).length) { clearInterval(wait); restart(); } }, 2000);
}

// ---------- boot ----------
// ---------- login ----------
let ME = null, AUTH = { configured: false, user: null };
const ICONS = {
  google: `<svg viewBox="0 0 48 48" width="20" height="20"><path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.4-.4-3.5z"/><path fill="#FF3D00" d="m6.3 14.7 6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z"/><path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-7.9l-6.5 5C9.5 39.6 16.2 44 24 44z"/><path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.4-.4-3.5z"/></svg>`,
  discord: `<svg viewBox="0 0 24 24" width="20" height="20"><path fill="#fff" d="M20.3 4.4A19.8 19.8 0 0 0 15.4 3l-.6 1.3a18.4 18.4 0 0 0-5.5 0L8.7 3a19.7 19.7 0 0 0-4.9 1.5C.7 9.1-.2 13.6.3 18.1a19.9 19.9 0 0 0 6 3l1.3-2.1c-.7-.3-1.4-.6-2-1l.5-.4a14.2 14.2 0 0 0 12.2 0l.5.4c-.6.4-1.3.7-2 1l1.3 2.1a19.8 19.8 0 0 0 6-3c.5-5.2-.9-9.7-3.8-13.7zM8.5 15.3c-1.2 0-2.2-1.1-2.2-2.4s1-2.4 2.2-2.4 2.2 1.1 2.2 2.4-1 2.4-2.2 2.4zm7 0c-1.2 0-2.2-1.1-2.2-2.4s1-2.4 2.2-2.4 2.2 1.1 2.2 2.4-1 2.4-2.2 2.4z"/></svg>`,
  email: `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="#c9b8ff" stroke-width="1.8"><rect x="3" y="5" width="18" height="14" rx="3"/><path d="m4 7 8 6 8-6"/></svg>`,
};

function showLogin(msg = "") {
  document.body.classList.add("locked");
  let el = $("#login");
  if (!el) { el = document.createElement("div"); el.id = "login"; document.body.appendChild(el); }
  el.innerHTML = `<div class="login-card">
      <img class="login-mark" src="img/logo.png" alt=""><img class="login-word" src="img/wordmark.png" alt="Dubstudio">
      <p class="muted">Entre para acessar os seus vídeos, youtubers e leads.<br>Cada conta tem os próprios dados.</p>
      <div id="login-body">
        <button class="login-btn google" data-p="google">${ICONS.google}<span>Entrar com Google</span></button>
        <button class="login-btn discord" data-p="discord">${ICONS.discord}<span>Entrar com Discord</span></button>
        <button class="login-btn email" id="lg-email">${ICONS.email}<span>Entrar com e-mail</span></button>
      </div>
      <div class="login-msg ${msg ? "" : "hidden"}" id="login-msg">${esc(msg)}</div>
    </div>`;
  $$("[data-p]", el).forEach((b) => (b.onclick = () => oauthLogin(b.dataset.p)));
  $("#lg-email").onclick = emailForm;
}
function loginWaiting(text, onCancel) {
  $("#login-body").innerHTML = `<div class="login-wait"><span class="spin"></span> ${esc(text)}</div>
    <button class="btn small" id="lg-cancel" style="margin-top:12px">Cancelar</button>`;
  $("#lg-cancel").onclick = async () => { await call("login_cancel"); onCancel(); };
}
function loginDone(user) { if (!user || ME) return; ME = user; AUTH.user = user; $("#login")?.remove(); document.body.classList.remove("locked"); startApp(); }
function loginFailed(e) { if (ME) return; showLogin(typeof e === "string" ? e : (e?.message || "Não foi possível entrar.")); }

function oauthLogin(provider) {
  loginWaiting(`Continue no navegador: entre com sua conta ${provider === "google" ? "Google" : "Discord"}…`, () => showLogin());
  runTask(call("login", provider), "Aguardando login…").then(loginDone).catch(loginFailed);
}
function emailForm() {
  $("#login-body").innerHTML = `<input id="lg-addr" type="email" placeholder="seu@email.com" autocomplete="email">
    <button class="btn primary" id="lg-send" style="width:100%;margin-top:10px">Enviar link de acesso</button>
    <a href="#" class="small muted" id="lg-back" style="display:block;margin-top:12px">← outras opções</a>`;
  $("#lg-addr").focus();
  $("#lg-back").onclick = (e) => { e.preventDefault(); showLogin(); };
  const send = () => {
    const addr = $("#lg-addr").value.trim();
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(addr)) return toast("Digite um e-mail válido.", true);
    $("#login-body").innerHTML = `<div class="login-wait"><span class="spin"></span> Enviamos um e-mail para <b>${esc(addr)}</b>.</div>
      <p class="small muted">Abra o link neste computador, ou digite o código que veio no e-mail:</p>
      <div class="row"><input id="lg-code" inputmode="numeric" maxlength="10" placeholder="código" style="flex:1;width:auto;text-align:center;letter-spacing:4px">
        <button class="btn primary" id="lg-ok">Entrar</button></div>
      <button class="btn small" id="lg-cancel" style="margin-top:12px">Cancelar</button>`;
    $("#lg-cancel").onclick = async () => { await call("login_cancel"); showLogin(); };
    const verify = async () => { const code = $("#lg-code").value.trim(); if (!code) return; try { loginDone(await call("login_email_code", addr, code)); } catch (e) { /* toast shown */ } };
    $("#lg-ok").onclick = verify;
    $("#lg-code").onkeydown = (e) => { if (e.key === "Enter") verify(); };
    runTask(call("login_email", addr), "Aguardando o link do e-mail…").then(loginDone).catch((e) => { if (!ME && !String(e).includes("cancelado")) loginFailed(e); });
  };
  $("#lg-send").onclick = send;
  $("#lg-addr").onkeydown = (e) => { if (e.key === "Enter") send(); };
}
function paintMe() {
  const el = $("#me"); if (!el) return;
  if (!ME) { el.classList.add("hidden"); return; }
  el.classList.remove("hidden");
  el.innerHTML = `${ME.avatar ? `<img src="${esc(ME.avatar)}" alt="">` : `<span class="avatar">${esc((ME.name || "?")[0].toUpperCase())}</span>`}
    <div><b>${esc(ME.name)}</b><span>${esc(ME.provider)}</span></div>`;
  el.onclick = () => go("settings");
}

// ---------- boot ----------
window.addEventListener("pywebviewready", async () => {
  api = window.pywebview.api;
  AUTH = await call("auth_status");
  if (AUTH.configured && !AUTH.user) return showLogin();
  ME = AUTH.user;
  startApp();
});

async function startApp() {
  const r = await call("get_settings");
  LANGS = r.languages; DEFAULT_CPS = r.default_cps; SETTINGS = r.settings;
  paintMe();
  go("videos");
  if (api.check_update) { setTimeout(() => checkUpdate(false), 3000); setInterval(() => checkUpdate(false), UPDATE_EVERY); }
  // Daily leads: the first time the app opens each day, search in the background (needs the free YouTube key).
  const today = new Date().toISOString().slice(0, 10);
  if (r.secrets.youtube_api_key && SETTINGS.last_leads_run !== today) {
    await call("save_settings", { last_leads_run: today }, {});
    runTask(call("find_leads"), "Buscando os leads de hoje…").then((res) => toast("Leads do dia: " + res.message)).catch(() => {});
  }
}
