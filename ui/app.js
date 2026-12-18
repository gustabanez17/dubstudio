// DubStudio UI — plain JS talking to Python through window.pywebview.api
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (t) => { const m = Math.floor(t / 60), s = (t % 60).toFixed(1).padStart(4, "0"); return `${String(m).padStart(2, "0")}:${s}`; };
const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
// edits wait a moment before being saved; when the window is hidden or closed, what is still waiting is saved now
const PENDING_SAVES = new Set();
const debounceSave = (fn, ms) => {
  let t, last;
  const run = () => { clearTimeout(t); PENDING_SAVES.delete(run); return fn(...last); };
  return (...a) => { last = a; clearTimeout(t); PENDING_SAVES.add(run); t = setTimeout(run, ms); };
};
const flushSaves = () => [...PENDING_SAVES].forEach((run) => { try { run(); } catch (e) { /* saving the rest */ } });
window.addEventListener("pagehide", flushSaves);
window.addEventListener("beforeunload", flushSaves);
document.addEventListener("visibilitychange", () => { if (document.hidden) flushSaves(); });
let api, LANGS = {}, DEFAULT_CPS = {}, SETTINGS = {};
// set by the open video screen (Texto total / Parágrafos); reset by go() when it closes
let refreshTranslations = () => {}, repaintMarks = () => {};
const state = { view: "videos", jobId: null, lang: null, tab: "tr", langOpen: false, layout: "total", hideDone: false, leadFilter: "novo" };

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
  try { return await api[fn](...args); } catch (e) { pageLog(`${fn}: ${e.message || e}`); toast(e.message || String(e), true); throw e; }
}
// errors the page saw, for the Diagnóstico button (the app's own errors are in its log, see app/diag.py)
const PAGE_LOG = [];
const DIAG_ICON = `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-2px"><path d="M22 12h-4l-3 9L9 3l-3 9H2"/></svg>`;
function pageLog(msg) {
  const t = new Date().toLocaleTimeString("pt-BR");
  if (PAGE_LOG.length && PAGE_LOG[PAGE_LOG.length - 1].endsWith(msg)) return;  // the same error shown twice
  PAGE_LOG.push(`${t} ${String(msg).slice(0, 600)}`); if (PAGE_LOG.length > 80) PAGE_LOG.shift();
}
window.addEventListener("error", (e) => pageLog(`erro na tela: ${e.message} (${(e.filename || "").split("/").pop()}:${e.lineno})`));
window.addEventListener("unhandledrejection", (e) => pageLog(`erro na tela: ${e.reason?.message || e.reason}`));
function toast(msg, err = false) {
  if (err) pageLog(`aviso: ${msg}`);
  const el = $("#toast"); el.textContent = msg; el.className = "toast" + (err ? " err" : "");
  clearTimeout(el._t); el._t = setTimeout(() => el.classList.add("hidden"), err ? 9000 : 3500);
}
function modal(html) { $("#modal-card").className = "modal-card"; $("#modal-card").innerHTML = html; $("#modal").classList.remove("hidden"); }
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
  // the previous video screen is gone: translations that keep arriving only update the data, not old elements
  refreshTranslations = () => {}; repaintMarks = () => {};
  $("#hl-pop")?.remove();
  $$("nav button").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  ({ videos: state.jobId ? viewJob : viewVideos, creators: viewCreators, leads: viewLeads, settings: viewSettings })[view]();
}

// ---------- timing (same rule as script_tools.fit in Python; spokenLength comes from speech.js) ----------
// A short line is fine (the voice just ends earlier): it is never padded. Only a very short one is flagged,
// because it may have left something out.
function fitOf(text, slot, cps, lang) {
  text = (text || "").trim();
  if (!text) return { status: "vazio", est: 0, label: "sem tradução" };
  const est = spokenLength(text, lang) / cps;
  let status = "verde", hint = "cabe no tempo";
  if (est > slot.max) { status = "vermelho"; hint = "passa do tempo: acelere a voz ou ajuste o corte"; }
  else if (est > slot.ideal * 1.1) { status = "amarelo"; hint = "invade a pausa seguinte"; }
  else if (est < slot.ideal * 0.5) { status = "amarelo"; hint = "bem curta: confira se não faltou nada"; }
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
    if (j.prep) return `<div data-prep="${j.id}" data-size="compact">${prepHtml(j.prep, true, j.id)}</div>`;
    if (j.status === "pausado" || j.status === "cancelado") return `<span class="pill">${j.status === "pausado" ? "⏸ Pausado" : "⏹ Cancelado"}</span> <button class="btn small" data-q="resume" data-jid="${j.id}">▶ ${j.status === "pausado" ? "Retomar" : "Preparar"}</button>`;
    if (j.status === "falhou") return `<span class="pill err" title="${esc(j.error || "")}">⚠ Falhou · abra para tentar de novo</span>`;
    if (!l) return `<span class="pill" title="O app foi fechado antes de terminar. Abra o vídeo para continuar.">⏸ Preparo parado</span>`;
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
  $$("tr[data-id]").forEach((tr) => tr.addEventListener("click", (e) => { if (!e.target.closest("[data-q]")) go("videos", { jobId: +tr.dataset.id, lang: null }); }));
  bindQueue($("#main"));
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

// ---------- preparing a video (download -> transcription -> translation): one bar with the percentage ----------
// p = Prep.state from Python: {stage, label, step, steps, pct, detail, waiting, error}
function queueButtons(p, jid, compact) {
  if (!jid || p.stage === "erro") return "";
  const b = (q, label, title) => `<button class="btn small${q === "cancel" ? " danger" : ""}" data-q="${q}" data-jid="${jid}" title="${title}">${label}</button>`;
  const front = p.queue > 1 ? b("front", compact ? "⤒" : "⤒ Passar na frente", "Começa assim que o vídeo atual terminar") : "";
  return `<span class="qbtns">${front}${b("pause", compact ? "⏸" : "⏸ Pausar", "Para agora e deixa para depois (retoma de onde der)")}${b("cancel", compact ? "✕" : "Cancelar", "Para o preparo deste vídeo")}</span>`;
}
function prepHtml(p, compact = false, jid = null) {
  const bar = `<div class="pbar ${p.waiting ? "wait" : ""}"><i style="width:${p.pct}%"></i></div>`;
  const label = p.queue ? `Na fila · ${p.queue}º` : p.label;
  if (compact) return `<div class="prep-mini" title="${esc(p.detail || p.label)}">${bar}<b>${p.pct}%</b><span>${esc(label)}</span>${queueButtons(p, jid, true)}</div>`;
  return `<div class="prep-head"><h3>${esc(label)}${p.queue ? "" : "…"}</h3>${p.steps > 1 && p.step ? `<span class="muted small">etapa ${p.step} de ${p.steps}</span>` : ""}<b class="prep-pct">${p.pct}%</b></div>
    ${bar}<p class="small muted prep-detail">${esc(p.detail || "Começando…")}</p>
    <div class="row spread"><p class="small muted">Pode usar o resto do app enquanto isso. Os vídeos são preparados um de cada vez, na ordem da fila.</p>${queueButtons(p, jid, false)}</div>`;
}
// pause / cancel / move to the front (Python stops the video within a few seconds) and resume
function bindQueue(root) {
  $$("[data-q]", root).forEach((btn) => (btn.onclick = async (e) => {
    e.stopPropagation();
    const jid = +btn.dataset.jid, q = btn.dataset.q;
    if (q === "cancel" && !confirm("Cancelar o preparo deste vídeo? O que já ficou pronto é mantido.")) return;
    if (q === "resume") { startProcessing(jid); return state.jobId === jid ? viewJob() : viewVideos(); }
    if (q === "front") { await call("prioritize_job", jid); return toast("Vai ser o próximo da fila."); }
    btn.disabled = true;
    await call("stop_job", jid, q === "pause" ? "pausado" : "cancelado");
    toast(q === "pause" ? "Pausando… (para em alguns segundos)" : "Cancelando…");
  }));
}
const QUEUED = { stage: "", label: "Na fila", step: 0, steps: 0, pct: 0, detail: "", waiting: true };
function prepBlock() {
  const p = JOB.prep || (RUNNING[JOB.id] ? QUEUED : null);
  if (p) return `<div class="card prep-card" data-prep="${JOB.id}">${prepHtml(p, false, JOB.id)}</div>`;
  if (JOB.status === "pausado" || JOB.status === "cancelado") return `<div class="card prep-card"><h3>${JOB.status === "pausado" ? "⏸ Preparo pausado" : "⏹ Preparo cancelado"}</h3>
    <p class="small muted">${JOB.segments.length ? "O que já ficou pronto continua aqui." : "Ainda não foi transcrito."} Ele volta para o fim da fila (use “Passar na frente” se quiser).</p>
    <div class="row"><button class="btn primary" data-q="resume" data-jid="${JOB.id}">▶ ${JOB.status === "pausado" ? "Retomar" : "Preparar de novo"}</button></div></div>`;
  if (JOB.status !== "falhou") return "";
  return `<div class="card prep-card fail"><h3>⚠ Não deu para preparar o vídeo</h3><p>${esc(JOB.error || "Erro desconhecido.")}</p>
    <div class="row"><button class="btn primary" data-retry>Tentar de novo</button><button class="btn" data-swap>Trocar o vídeo</button></div></div>`;
}
function bindPrep() {
  bindQueue($("#main"));
  $$("[data-retry]").forEach((b) => (b.onclick = () => { startProcessing(JOB.id); viewJob(); }));
  $$("[data-swap]").forEach((b) => (b.onclick = addVideoModal));
}
function paintPrep() {
  if (!JOB.segments.length) return renderProcessing();
  const slot = $("#prep-slot"); if (slot) { slot.innerHTML = prepBlock(); bindPrep(); }
}
function onPrep(jid, st) {
  if (st && st.stage !== "erro") {
    const els = $$(`[data-prep="${jid}"]`);
    els.forEach((el) => { el.innerHTML = prepHtml(st, el.dataset.size === "compact", jid); bindQueue(el); });
    if (!els.length && JOB && JOB.id === jid && state.view === "videos" && state.jobId === jid) { JOB.prep = st; paintPrep(); }
    return;
  }
  // finished or failed: the video page is redrawn by startProcessing; the list needs its status column again
  if (state.view === "videos" && !state.jobId) viewVideos();
}

const RUNNING = {};
function startProcessing(id, call_ = () => call("process_job", id)) {
  RUNNING[id] = true;
  runTask(call_(), "Preparando o vídeo…").then((r) => {
    if (r.stopped) return toast(r.stopped === "pausado" ? "Vídeo pausado: retome quando quiser." : "Preparo cancelado.");
    toast(`${r.paragraphs} parágrafos prontos${r.glossary_fixes ? ` · ${r.glossary_fixes} correções do glossário` : ""}.`);
    if (r.warning) toast(r.warning, true);
  }).catch(() => {}).finally(() => { delete RUNNING[id]; if (state.view === "videos" && state.jobId === id) viewJob(); else if (state.view === "videos" && !state.jobId) viewVideos(); });
}

// ---------- ↻ Refazer: the whole video again with the current settings (e.g. after switching to ChatGPT) ----------
function redoModal() {
  const hasVideo = !!(JOB.video_path || JOB.source_url);
  const transcribed = JOB.script_pasted === 0;  // the Portuguese came from the transcription (not pasted by her)
  const opt = (v, title, text, on) => `<label class="redo-opt"><input type="radio" name="redo" value="${v}" ${on ? "checked" : ""}><span><b>${title}</b><br><span class="muted small">${text}</span></span></label>`;
  modal(`<h2>↻ Refazer este vídeo</h2>
    <p class="small muted">Usa as configurações de agora (motor de tradução: <b>${esc(JOB.engine || "")}</b>). Para trocar o motor, mude em Configurações antes.</p>
    ${opt("translate", "Só a tradução", "Traduz de novo todos os idiomas. O português fica como está.", true)}
    ${hasVideo ? opt("transcribe", "Transcrição e tradução", "Transcreve o áudio de novo e usa essa transcrição como português (substitui o texto atual)." + (transcribed ? "" : " <b>Seu roteiro colado será trocado pela transcrição.</b>"), false) : ""}
    ${hasVideo ? opt("retime", "Reencaixar meu português e traduzir", "Transcreve o áudio de novo só para acertar o tempo de cada parágrafo; o texto em português continua o seu.", false) : ""}
    <p class="small txt-yellow">⚠ As traduções atuais e as marcas de “pronto / voz gerada” deste vídeo serão apagadas.</p>
    <div class="row" style="margin-top:14px;justify-content:flex-end"><button class="btn" onclick="closeModal()">Cancelar</button><button class="btn primary" id="redo-ok">Refazer</button></div>`);
  $("#redo-ok").onclick = () => {
    const mode = $('input[name="redo"]:checked').value;
    closeModal();
    startProcessing(JOB.id, () => call("redo_job", JOB.id, mode));
    setTimeout(viewJob, 300);
  };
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
  if (!langs.includes(state.lang)) state.lang = langs[0] || null;
  const n = JOB.segments.length;
  const doneOf = (l) => JOB.segments.filter((s) => JOB.parts_done[`${l}:${s.id}`]).length;
  $("#main").innerHTML = `
    <div class="row spread"><div><a class="muted small" href="#" id="back">← Vídeos</a><h1>${esc(JOB.title)}</h1>
      <p class="sub">${esc(CREATOR.name)} · <span class="pill">${esc(JOB.status)}</span> · ${n} parágrafos ·
        ${JOB.video_path ? "🎬 com vídeo" : JOB.source_url ? "🎬 vídeo na fila" : `📄 só roteiro <a href="#" id="add-video">+ adicionar vídeo</a>`}</p></div>
      <div class="row"><button class="btn small" id="redo-job" title="Transcrever e/ou traduzir de novo com as configurações atuais">↻ Refazer…</button><button class="btn danger small" id="del-job">Excluir</button></div></div>
    <div id="prep-slot">${n ? prepBlock() : ""}</div>
    <div class="modes">
      <div class="lang-acc ${state.langOpen ? "open" : ""}">
        <button class="lang-cur" id="lang-toggle" ${state.lang ? `data-lang="${state.lang}"` : ""} title="Trocar de idioma">
          <span class="lang-arrow" aria-hidden="true">›</span>${state.lang ? `${esc(LANGS[state.lang] || state.lang)} <span class="muted">${doneOf(state.lang)}/${n} prontos</span>` : "Idioma"}</button>
        <div class="lang-list">${langs.filter((l) => l !== state.lang).map((l) => `<button data-pick="${l}">${esc(LANGS[l] || l)} <span class="muted">${doneOf(l)}/${n}</span></button>`).join("")}<button id="add-lang">+ Idioma</button></div>
      </div>
      <span class="modes-sep"></span>
      <button data-tab="tr" class="${state.tab === "tr" ? "active" : ""}">Tradução</button>
      <button data-tab="edit" class="${state.tab === "edit" ? "active" : ""}" ${n ? "" : "disabled"} title="Anexe os áudios do ElevenLabs e compile o vídeo dublado">🎬 Edição</button>
      <button data-tab="export" class="${state.tab === "export" ? "active" : ""}" ${n ? "" : "disabled"} style="margin-left:auto">Exportar</button>
    </div>
    <div id="work"></div>`;
  $("#back").onclick = (e) => { e.preventDefault(); go("videos", { jobId: null }); };
  $("#del-job").onclick = async () => { if (confirm("Excluir este vídeo do app? (os arquivos exportados continuam na pasta)")) { await call("delete_job", JOB.id); go("videos", { jobId: null }); } };
  $("#lang-toggle").onclick = () => { state.langOpen = !state.langOpen; $(".lang-acc").classList.toggle("open", state.langOpen); };
  $$("[data-pick]").forEach((b) => (b.onclick = () => { state.lang = b.dataset.pick; state.langOpen = false; if (state.tab === "export") state.tab = "tr"; viewJob(); }));
  $$("[data-tab]").forEach((b) => (b.onclick = () => { state.tab = b.dataset.tab; viewJob(); }));
  $("#add-lang").onclick = addLanguageModal;
  $("#redo-job").onclick = redoModal;
  if ($("#add-video")) $("#add-video").onclick = (e) => { e.preventDefault(); addVideoModal(); };
  bindPrep();
  if (!n) return renderProcessing();
  if (state.tab === "export") return renderExport();
  if (state.tab === "edit") return renderEdit(state.lang);
  renderWork();
}

function renderProcessing() {
  const block = prepBlock();
  if (block) { $("#work").innerHTML = block; return bindPrep(); }
  $("#work").innerHTML = `<div class="card empty"><h2>Preparo parado</h2>
    <p>O app foi fechado antes de terminar de baixar e transcrever este vídeo.</p>
    <button class="btn primary" id="go-proc">Continuar agora</button>
    <p class="small muted" style="margin-top:12px">Na 1ª vez o app baixa o modelo de transcrição (~3 GB).</p></div>`;
  $("#go-proc").onclick = () => { startProcessing(JOB.id); renderProcessing(); };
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
    closeModal(); state.lang = l; state.langOpen = false; state.tab = "tr"; await viewJob();
    if (JOB.segments.length) translateIds(l, null);
  };
}

// ---------- helpers for the work area ----------
const seg = (id) => JOB.segments.find((s) => s.id === +id);
const trOf = (lang) => (JOB.translations[lang] ||= {});
const isDone = (lang, id) => !!JOB.parts_done[`${lang}:${id}`];
const isStale = (lang, id) => { const t = (trOf(lang)[id] || "").trim(); return !!t && (JOB.tr_src[lang] || {})[id] !== seg(id).text; };
const notesOf = (lang) => ((JOB.tr_notes ||= {})[lang] ||= {});
const clearNote = (lang, id) => { delete notesOf(lang)[id]; };
const cpsOf = (lang) => +(CREATOR.cps?.[lang] || DEFAULT_CPS[lang] || 14);
const needs = (lang) => JOB.segments.filter((s) => s.text.trim() && !isDone(lang, s.id) && (!(trOf(lang)[s.id] || "").trim() || isStale(lang, s.id))).map((s) => s.id);
const PLACEHOLDERS = ["(traduzindo…)", "(sem tradução ainda)"];
const placeholder = (lang) => (busy[lang] || RUNNING[JOB.id] ? PLACEHOLDERS[0] : PLACEHOLDERS[1]);
const TR_ERR = {};  // "jobId:lang" -> {msg, engine}: last translation error, shown with "Tentar de novo"

// ---------- "Traduzido + voz gerada": counts and the marker on the paragraphs already voiced ----------
async function setDone(lang, id, on) {
  JOB.parts_done = await call("set_part_done", JOB.id, `${lang}:${id}`, on);
  paintDoneCounts(lang);
  repaintMarks();
}
function paintDoneCounts(lang) {
  const n = JOB.segments.length, d = JOB.segments.filter((s) => isDone(lang, s.id)).length;
  const tab = $(`.modes [data-lang="${lang}"] .muted`); if (tab) tab.textContent = `${d}/${n} prontos`;
  const pill = $("#done-pill"); if (pill) pill.textContent = `✓ ${d}/${n} com voz`;
}
const HL_COLORS = { Amarelo: "#facc15", Verde: "#34d399", Rosa: "#f472b6", Azul: "#60a5fa", Laranja: "#fb923c", Roxo: "#a78bfa" };
// ---------- tema claro / escuro ----------
const THEMES = [["dark", "Escuro"], ["light", "Claro"], ["system", "Igual ao Windows"]];
const SUN = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>`;
const MOON = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5Z"/></svg>`;
const lightQuery = matchMedia("(prefers-color-scheme: light)");
function themeMode() { return (SETTINGS && SETTINGS.theme) || localStorage.getItem("dub_theme") || "dark"; }
function applyTheme() {
  const mode = themeMode(), shown = mode === "system" ? (lightQuery.matches ? "light" : "dark") : mode;
  localStorage.setItem("dub_theme", mode);
  document.documentElement.dataset.theme = shown;
  const b = $("#theme-btn");
  if (b) b.innerHTML = shown === "light" ? `${MOON}<span>Tema escuro</span>` : `${SUN}<span>Tema claro</span>`;
}
lightQuery.addEventListener("change", () => { if (themeMode() === "system") applyTheme(); });
$("#theme-btn").onclick = toggleTheme;
$("#diag-btn").onclick = diagnostics;
applyTheme();
async function toggleTheme() {
  const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
  const loaded = "theme" in SETTINGS;  // before login the choice lives only in this PC's browser storage
  localStorage.setItem("dub_theme", next);
  if (loaded) SETTINGS.theme = next;
  applyTheme();
  if (loaded) await call("save_settings", { theme: next }, {});
  if (state.view === "settings" && $("[data-k=theme]")) viewSettings();
}

function applyHighlight() { document.documentElement.style.setProperty("--hl", SETTINGS.highlight_color || HL_COLORS.Amarelo); }
function highlightPicker() {
  $("#hl-pop")?.remove();
  const btn = $("#hl-pick"), r = btn.getBoundingClientRect(), cur = SETTINGS.highlight_color || HL_COLORS.Amarelo;
  const pop = document.createElement("div");
  pop.id = "hl-pop"; pop.className = "hl-pop";
  pop.style.left = r.left + "px"; pop.style.top = r.bottom + 6 + "px";
  pop.innerHTML = `<div class="small muted">Cor do marca-texto dos parágrafos com voz</div>
    <div class="hl-swatches">${Object.entries(HL_COLORS).map(([n, c]) => `<button class="${c === cur ? "on" : ""}" data-hl="${c}" title="${n}" style="background:${c}"></button>`).join("")}
    <label class="hl-custom" title="Outra cor"><input type="color" value="${esc(cur)}">+</label></div>`;
  document.body.appendChild(pop);
  const pick = async (c) => {
    SETTINGS.highlight_color = c; applyHighlight();
    $$("[data-hl]", pop).forEach((b) => b.classList.toggle("on", b.dataset.hl === c));
    await call("save_settings", { highlight_color: c }, {});
  };
  $$("[data-hl]", pop).forEach((b) => (b.onclick = () => { pick(b.dataset.hl); pop.remove(); }));
  $("input", pop).oninput = (e) => document.documentElement.style.setProperty("--hl", e.target.value);  // preview
  $("input", pop).onchange = (e) => pick(e.target.value);
  setTimeout(() => document.addEventListener("click", function off(e) {
    if (pop.contains(e.target)) return;
    pop.remove(); applyHighlight(); document.removeEventListener("click", off);
  }), 0);
}
// A textarea cannot color part of its text: a copy of the text sits behind it (transparent), with <mark> on
// the paragraphs already voiced. Returns paint(), to call when the text or the marks change.
function highlighter(ta, isOn) {
  const back = document.createElement("div");
  back.className = "hl-back"; back.setAttribute("aria-hidden", "true");
  ta.parentNode.insertBefore(back, ta);
  const cs = getComputedStyle(ta);
  for (const p of ["fontFamily", "fontSize", "fontWeight", "lineHeight", "letterSpacing", "wordSpacing", "tabSize", "textIndent",
    "paddingTop", "paddingRight", "paddingBottom", "paddingLeft", "borderTopWidth", "borderRightWidth", "borderBottomWidth", "borderLeftWidth"]) back.style[p] = cs[p];
  const paint = () => {
    let i = -1;
    back.innerHTML = ta.value.split(/(\n+)/).map((t) => (!t.trim() ? esc(t) : (++i, isOn(i) ? `<mark>${esc(t)}</mark>` : esc(t)))).join("") + "\n ";
    back.scrollTop = ta.scrollTop;
  };
  ta.addEventListener("input", paint);
  ta.addEventListener("scroll", () => { back.scrollTop = ta.scrollTop; });
  paint();
  return paint;
}

function translateIds(lang, ids, force = false) {
  if (busy[lang]) { busy[lang] = "again"; return; }
  busy[lang] = true; delete TR_ERR[`${JOB.id}:${lang}`]; paintBusy();
  const jid = JOB.id, engine = JOB.engine;
  runTask(call("translate", JOB.id, lang, ids, force), `Adaptando para ${LANGS[lang]}…`)
    .then((r) => {
      const msg = [r?.issues ? `${r.issues} parágrafo(s) com aviso ⚠ para conferir.` : "", r?.warning || ""].filter(Boolean).join(" ");
      if (msg) toast(msg, !!r.warning);
    })
    .catch((e) => { TR_ERR[`${jid}:${lang}`] = { msg: String(e?.message || e), engine }; })
    .finally(() => {
      const again = busy[lang] === "again"; delete busy[lang]; paintBusy();
      if (again && JOB && state.lang === lang && SETTINGS.auto_translate !== false) { const ids2 = needs(lang); if (ids2.length) translateIds(lang, ids2); }
    });
}
const autoTranslate = debounce(() => {
  const lang = state.lang;
  if (!lang || state.tab !== "tr" || SETTINGS.auto_translate === false) return;
  const ids = needs(lang); if (ids.length) translateIds(lang, ids);
}, 1500);

function paintBusy() {
  const el = $("#tr-status"); if (!el) return;
  const err = TR_ERR[`${JOB.id}:${state.lang}`];
  el.innerHTML = busy[state.lang] ? `<span class="spin"></span> adaptando…`
    : err ? `<span class="txt-red" title="${esc(err.msg)}">❌ não traduziu</span> <button class="btn small" id="tr-retry">Tentar de novo</button> <button class="btn small" id="tr-cfg">Configurações</button>`
    : `<span class="muted">${esc(JOB.engine || "")}</span>`;
  if (err) {
    $("#tr-retry").onclick = async () => {  // reads the engine again: a setting changed meanwhile counts
      JOB.engine = (await call("get_job", JOB.id)).engine;
      const ids = needs(state.lang); if (ids.length) translateIds(state.lang, ids);
    };
    $("#tr-cfg").onclick = () => go("settings");
  }
  const R = $("#tr-all");  // empty paragraphs say "traduzindo" only while it is translating
  if (R && document.activeElement !== R) {
    const now = busy[state.lang] ? PLACEHOLDERS[0] : PLACEHOLDERS[1], old = busy[state.lang] ? PLACEHOLDERS[1] : PLACEHOLDERS[0];
    const v = R.value.split(old).join(now); if (v !== R.value) R.value = v;
  }
}

// pushed by Python while a translation runs
window.onEvent = (name, jid, lang, chunk, used) => {
  if (name === "prep") return onPrep(jid, lang);  // here the 3rd argument is the progress state
  if (!JOB || JOB.id !== jid) return;
  // the data is kept up to date; the screen only when this video's tab for that language is open
  const shown = state.view === "videos" && state.jobId === jid && state.lang === lang && !!$("#area");
  if (name === "translated") {
    Object.assign(trOf(lang), chunk);
    Object.assign((JOB.tr_src[lang] ||= {}), used);
    if (shown) refreshTranslations(Object.keys(chunk));
  } else if (name === "notes") {  // chunk = {id: reason} still to check; used = ids that were translated
    used.forEach((id) => clearNote(lang, id));
    Object.assign(notesOf(lang), chunk);
    if (shown) { refreshTranslations(used.map(String)); const tb = $(".toolbar"); if (tb) { tb.outerHTML = workToolbar(lang); bindToolbar(lang); paintBusy(); } }
  }
};

async function saveScript(texts) {
  const r = await call("save_script", JOB.id, texts);
  const structural = r.segments.length !== JOB.segments.length || r.segments.some((s, i) => s.id !== JOB.segments[i].id);
  Object.assign(JOB, r);
  if (structural) { const sub = $(".sub"); if (sub) sub.innerHTML = sub.innerHTML.replace(/\d+ parágrafos/, `${JOB.segments.length} parágrafos`); }
  autoTranslate();
  return structural;
}

function workToolbar(lang) {
  const all = JOB.segments.map((s) => fitOf(trOf(lang)[s.id], JOB.slots[s.id], cpsOf(lang), lang).status);
  const c = (st) => all.filter((x) => x === st).length;
  const done = JOB.segments.filter((s) => isDone(lang, s.id)).length;
  const warns = JOB.segments.filter((s) => notesOf(lang)[s.id]).length;
  return `<div class="toolbar">
    <div class="seg"><button data-layout="total" class="${state.layout === "total" ? "active" : ""}">Texto total</button><button data-layout="paras" class="${state.layout === "paras" ? "active" : ""}">Parágrafos</button></div>
    <span class="pill st-verde">🟢 ${c("verde")}</span><span class="pill st-amarelo">🟡 ${c("amarelo")}</span><span class="pill st-vermelho">🔴 ${c("vermelho")}</span>
    ${warns ? `<span class="pill st-amarelo" title="Parágrafos que a tradução não conseguiu deixar certos: veja o ⚠ em cada um">⚠ ${warns} para conferir</span>` : ""}
    <span class="pill" id="done-pill">✓ ${done}/${JOB.segments.length} com voz</span>
    <button class="btn small hl-btn" id="hl-pick" title="Cor do marca-texto dos parágrafos com voz"><i></i>Marca-texto</button>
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
  $("#hl-pick").onclick = (e) => { e.stopPropagation(); if ($("#hl-pop")) $("#hl-pop").remove(); else highlightPicker(); };
  $("#cps").onchange = async (e) => {
    const v = +e.target.value; if (!(v > 0)) return;
    await call("set_cps", CREATOR.id, lang, v); CREATOR.cps = { ...(CREATOR.cps || {}), [lang]: v }; renderWork();
  };
  $("#cps-help").onclick = (e) => { e.preventDefault(); modal(`<h2>Ritmo da voz</h2>
    <p>O app calcula quantos caracteres cabem em cada parágrafo pelo ritmo da voz (caracteres por segundo), e a tradução é adaptada para esse tamanho.</p>
    <p class="small muted">Números e símbolos contam como são falados (“2026” conta como “twenty twenty-six”). A IA nunca encompride uma fala para encher o tempo: se sobrar, a voz só termina antes.</p>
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
  const f = fitOf(t, slot, cps, lang), scale = Math.max(slot.max, f.est) || 1;
  const chars = spokenLength(t, lang), target = Math.round(slot.ideal * cps), note = notesOf(lang)[id];
  return { status: f.status, html: `<div class="bar wide"><i style="width:${Math.min(100, (f.est / scale) * 100)}%;background:${STATUS_COLOR[f.status]}"></i><b style="left:${(slot.ideal / scale) * 100}%"></b></div>
    <span class="${f.status === "vermelho" ? "txt-red" : f.status === "amarelo" ? "txt-yellow" : "muted"}" title="caracteres falados (números e símbolos contam como são ditos)">${chars}/${target} car. · ${esc(f.label)}${slot.estimated ? " · sem vídeo: tempo estimado" : ""}</span>
    ${isStale(lang, id) ? `<span class="stale"> · ⚠ português mudou${isDone(lang, id) ? " (marcado como pronto: não readapta sozinho)" : ""}</span>` : ""}
    ${note ? `<div class="txt-yellow small">⚠ ${esc(note)}</div>` : ""}` };
}

function renderWork() {
  const lang = state.lang;
  if (!lang) {
    $("#work").innerHTML = `<div class="card empty">Adicione um idioma (+ Idioma) para ver a tradução ao lado do roteiro.</div>`;
    return;
  }
  state.layout ||= "total";
  repaintMarks = () => {};  // Texto total sets it; in Parágrafos the row itself shows the marker
  $("#work").innerHTML = workToolbar(lang) + `<div id="area"></div>`;
  bindToolbar(lang);
  (state.layout === "total" ? renderTotal : renderParas)(lang);
  paintBusy();
  // after an error, it tries again by itself only once the engine changed (e.g. another one picked in Configurações)
  const err = TR_ERR[`${JOB.id}:${lang}`];
  if (err && err.engine !== JOB.engine) delete TR_ERR[`${JOB.id}:${lang}`];
  if (needs(lang).length && !busy[lang] && SETTINGS.auto_translate !== false && !RUNNING[JOB.id] && !TR_ERR[`${JOB.id}:${lang}`]) autoTranslate();
}

// ---------- Texto total ----------
function renderTotal(lang) {
  const name = LANGS[lang] || lang;
  const rightText = () => JOB.segments.map((s) => (trOf(lang)[s.id] || "").trim() || placeholder(lang)).join("\n\n");
  $("#area").innerHTML = `<div class="split">
      <div class="pane"><div class="pane-head">Português <span class="muted small">roteiro completo · um parágrafo por bloco</span></div>
        <div class="hl-wrap"><textarea class="big" id="pt-all" spellcheck="true">${esc(JOB.segments.map((s) => s.text).join("\n\n"))}</textarea></div></div>
      <div class="pane"><div class="pane-head">${esc(name)} <span class="muted small">tradução completa</span><span class="tr-status" id="tr-status"></span></div>
        <div class="hl-wrap"><textarea class="big" id="tr-all" spellcheck="false">${esc(rightText())}</textarea></div></div>
    </div>
    <div class="infobar" id="info"></div>`;
  const L = $("#pt-all"), R = $("#tr-all");
  const voiced = (i) => !!JOB.segments[i] && isDone(lang, JOB.segments[i].id);  // i-th paragraph of the text
  const markL = highlighter(L, voiced), markR = highlighter(R, voiced);
  repaintMarks = () => { markL(); markR(); };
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
    const s = JOB.segments[Math.max(0, Math.min(cur, JOB.segments.length - 1))]; if (!s || !$("#info")) return;
    const f = fitHtml(lang, s.id);
    $("#info").innerHTML = `<b>Parágrafo ${JOB.segments.indexOf(s) + 1} de ${JOB.segments.length}</b>
      ${s.start != null ? `<button class="play" id="info-play" title="Ouvir o original (Alt+P)">▶</button> ${fmt(s.start)} · ${(s.end - s.start).toFixed(1)}s` : `<span class="muted">sem vídeo</span>`}
      <span style="flex:1;min-width:220px">${f.html}</span>
      <label class="checkline"><input type="checkbox" id="info-done" ${isDone(lang, s.id) ? "checked" : ""}> Traduzido + voz gerada</label>`;
    if ($("#info-play")) $("#info-play").onclick = () => playRange(s.start, s.end);
    $("#info-done").onchange = (e) => setDone(lang, s.id, e.target.checked);
  };
  const track = (ta) => () => { cur = paraAt(ta); info(); };
  ["click", "keyup"].forEach((ev) => { L.addEventListener(ev, track(L)); R.addEventListener(ev, track(R)); });
  info();

  L.addEventListener("input", debounceSave(async () => {
    const texts = L.value.split(/\n+/).map((p) => p.trim()).filter(Boolean);
    const structural = await saveScript(texts);
    if (structural && document.activeElement !== R) R.value = rightText();
    repaintMarks();
    info();
  }, 1000));
  R.addEventListener("input", debounceSave(async () => {
    const parts = R.value.split(/\n+/).map((p) => p.trim()).filter(Boolean);
    if (parts.length !== JOB.segments.length) {
      $("#info").innerHTML = `<span class="txt-yellow">⚠ O português tem ${JOB.segments.length} parágrafos e a tradução ${parts.length}. Mantenha um parágrafo por bloco para salvar.</span>`;
      return;
    }
    const changed = {};
    JOB.segments.forEach((s, i) => { const t = PLACEHOLDERS.includes(parts[i]) ? "" : parts[i]; if (t !== (trOf(lang)[s.id] || "")) changed[s.id] = t; });
    if (!Object.keys(changed).length) return;
    Object.assign(trOf(lang), changed);
    Object.keys(changed).forEach((id) => { (JOB.tr_src[lang] ||= {})[id] = seg(id).text; clearNote(lang, id); });
    await call("save_translations", JOB.id, lang, changed);
    info();
  }, 800));
  R.addEventListener("blur", () => { if (R._pending) { R.value = rightText(); R._pending = false; markR(); } });
  L.addEventListener("keydown", (e) => { if (e.altKey && (e.key === "p" || e.key === "P")) { e.preventDefault(); $("#info-play")?.click(); } });
  refreshTranslations = () => { if (document.activeElement === R) R._pending = true; else { R.value = rightText(); markR(); } info(); };
}

// ---------- Parágrafos ----------
function renderParas(lang) {
  const name = LANGS[lang] || lang;
  const rows = JOB.segments.filter((s) => !(state.hideDone && isDone(lang, s.id)));
  $("#area").innerHTML = `
    <div class="row small" style="margin:0 0 8px"><label class="checkline" style="margin:0 !important"><input type="checkbox" id="hide-done" ${state.hideDone ? "checked" : ""}> Esconder prontos</label>
      <span class="muted">Enter num parágrafo em português divide em dois · Ctrl+Enter vai para o próximo · Alt+P ouve o original</span><span class="tr-status" id="tr-status" style="margin-left:auto"></span></div>
    <div class="plist"><div class="phead"><span></span><span>Português</span><span>${esc(name)} (tradução completa)</span></div>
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

  const ptSave = debounceSave(async () => {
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
      trOf(lang)[id] = t.value; (JOB.tr_src[lang] ||= {})[id] = seg(id).text; clearNote(lang, id); paint(id);
      (trSave[id] ||= debounceSave(() => call("save_translations", JOB.id, lang, { [id]: trOf(lang)[id] }), 600))();
    });
    t.addEventListener("keydown", (e) => keyNav(e, t, "[data-tr]", +id));
  });
  $$("[data-done]").forEach((c) => (c.onchange = async () => {
    await setDone(lang, c.dataset.done, c.checked);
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
// EDIÇÃO: áudios do ElevenLabs -> vídeo dublado
// =====================================================================
const DUB_SPEEDS = [0, 0.05, 0.1, 0.15, 0.2, 0.25];
const DUB_CAPTIONS = { "": "Sem legenda", limpa: "Limpa (frase em branco)", destaque: "Destaque (palavra em amarelo)", pop: "Pop (colorida, pulando)" };
const DUB_MUSIC_DB = { "-22": "baixa", "-14": "média", "-9": "alta" };
const DUB_TIGHTEN = { 0: "manter todas", 3: "cortar acima de 3s", 2: "cortar acima de 2s", 1: "cortar acima de 1s" };
const DUB_FORMATS = { original: "Original", vertical: "Vertical 9:16 (Shorts, TikTok, Reels)" };
function dubFinish() {
  const S = SETTINGS, music = (S.dub_music || "").trim();
  const opt = (map, cur) => Object.entries(map).map(([k, v]) => `<option value="${k}" ${String(cur) === k ? "selected" : ""}>${esc(v)}</option>`).join("");
  return `<div class="card efinish">
    <label title="Legenda gravada no vídeo, no ritmo da voz (estilos do claude-shorts). Um .srt com o tempo do vídeo dublado é salvo junto sempre.">Legenda
      <select data-dset="dub_captions">${opt(DUB_CAPTIONS, S.dub_captions || "")}</select></label>
    <label title="Uma trilha por baixo das vozes; ela abaixa sozinha enquanto alguém fala (como o ffmpeg-skill faz) e repete até o fim do vídeo.">Música de fundo
      <span class="row" style="gap:6px;align-items:center">${music
        ? `<span class="ename" title="${esc(music)}">🎵 ${esc(music.split(/[\\/]/).pop())}</span><select data-dset="dub_music_db" style="width:auto" title="Volume da música">${opt(DUB_MUSIC_DB, String(S.dub_music_db ?? -14))}</select><button class="btn small" id="ed-music">Trocar</button><button class="btn small" id="ed-nomusic" title="Sem música">✕</button>`
        : `<button class="btn small" id="ed-music">🎵 Escolher música…</button>`}</span></label>
    <label title="Quando a voz dublada termina bem antes da próxima fala, o vídeo fica parado em silêncio. Aqui essas pausas são cortadas do vídeo (fica um respiro curto).">Pausas longas depois da fala
      <select data-dset="dub_tighten">${opt(DUB_TIGHTEN, String(S.dub_tighten ?? 0))}</select></label>
    <label title="Vertical: o vídeo inteiro no meio, com ele mesmo desfocado atrás preenchendo a tela (1080x1920).">Formato
      <select data-dset="dub_format">${opt(DUB_FORMATS, S.dub_format || "original")}</select></label>
  </div>`;
}
let LAST_DUB = {};  // "jobId:lang" -> result of the last compilation (path of the video)
function voiceFit(id, secs) {
  const slot = JOB.slots[id], room = slot.max + 0.1, speed = +(SETTINGS.dub_max_speed ?? 0.15);
  if (secs <= room) return { status: "verde", label: `cabe (${secs.toFixed(1)}s de ${room.toFixed(1)}s)` };
  const need = secs / room - 1;
  if (need <= speed + 1e-6) return { status: "amarelo", label: `${secs.toFixed(1)}s de ${room.toFixed(1)}s · a voz acelera ${Math.ceil(need * 100)}%` };
  const extra = secs / (1 + speed) - room;
  return { status: "vermelho", label: `${secs.toFixed(1)}s de ${room.toFixed(1)}s · o vídeo estica ${extra.toFixed(1)}s aqui` };
}
function renderEdit(lang) {
  if (!lang) { $("#work").innerHTML = `<div class="card empty">Adicione um idioma (+ Idioma) e traduza antes de editar o vídeo.</div>`; return; }
  const name = LANGS[lang] || lang, voices = (JOB.dubs || {})[lang] || {}, n = JOB.segments.length;
  const timed = JOB.video_path && JOB.segments.every((s) => s.start != null);
  const have = JOB.segments.filter((s) => voices[s.id]).length;
  const speed = +(SETTINGS.dub_max_speed ?? 0.15), last = LAST_DUB[`${JOB.id}:${lang}`];
  $("#work").innerHTML = `
    ${timed ? "" : `<div class="card txt-yellow small">Para compilar, o vídeo precisa estar no PC e transcrito (o tempo de cada parágrafo vem dele). ${JOB.video_path ? "" : "Use “+ adicionar vídeo” acima."}</div>`}
    <div class="toolbar">
      <span class="pill ${have === n ? "st-verde" : ""}">🎙 ${have}/${n} com áudio</span>
      <button class="btn small" id="ed-many" title="Escolha vários arquivos: vão em ordem de nome para os parágrafos ainda sem áudio">＋ Anexar vários…</button>
      <button class="btn small" id="ed-split" title="Um arquivo com todos os parágrafos sem áudio, lidos em ordem: o app corta nas pausas entre eles">✂ Um áudio com tudo…</button>
      <span class="small muted" style="margin-left:8px" title="Se a voz passar do tempo do parágrafo, ela é acelerada até este limite; o que ainda faltar alonga o vídeo naquele trecho">Acelerar a voz até</span>
      <select id="ed-speed" style="width:auto">${DUB_SPEEDS.map((v) => `<option value="${v}" ${Math.abs(v - speed) < 1e-6 ? "selected" : ""}>${v ? Math.round(v * 100) + "%" : "nunca"}</option>`).join("")}</select>
      <span style="margin-left:auto"></span>
      <button class="btn primary" id="ed-compile" ${timed && have ? "" : "disabled"}>🎬 Compilar vídeo em ${esc(name)}</button>
    </div>
    ${dubFinish()}
    ${last ? `<div class="card"><div class="row" style="gap:10px;align-items:center"><span style="flex:1 1 0;min-width:0">✅ Vídeo dublado pronto: <b>${esc(last.path.split(/[\\/]/).pop())}</b> <span class="muted small">${last.seconds}s${last.slowed ? ` · ${last.slowed} trecho(s) do vídeo alongado(s)` : ""}${last.trimmed ? ` · ${last.trimmed}s de pausa cortados` : ""} · legenda .srt salva junto</span></span>
      <span style="display:flex;gap:6px;flex-shrink:0"><button class="btn small primary" id="ed-open">▶ Abrir vídeo</button><button class="btn small" id="ed-folder">Abrir pasta</button></span></div>
      ${(last.checks || []).length ? `<ul class="echecks">${last.checks.map((c) => `<li class="${c.ok ? "" : "txt-yellow"}">${c.ok ? "✓" : "⚠"} ${esc(c.text)}</li>`).join("")}</ul>` : ""}</div>` : ""}
    <div class="elist">
      <div class="ehead"><span>#</span><span>Fala em ${esc(name)} (último texto salvo)</span><span>Áudio do ElevenLabs</span></div>
      ${JOB.segments.map((s, i) => {
        const v = voices[s.id], t = (trOf(lang)[s.id] || "").trim(), f = v ? voiceFit(s.id, v.seconds) : null;
        const changed = v && v.text && t && v.text.trim() !== t;
        return `<div class="erow ${f ? "st-" + f.status : ""}" data-erow="${s.id}">
          <div class="emeta"><b>${i + 1}</b>${s.start != null ? `<span class="time">${fmt(s.start)}</span><button class="play" data-play="${s.id}" title="Ouvir o original">▶</button>` : ""}</div>
          <div class="etext">${t ? esc(t) : `<span class="muted">(sem tradução)</span>`}${changed ? `<div class="txt-yellow small">⚠ a tradução mudou depois que este áudio foi anexado</div>` : ""}</div>
          <div class="evoice">${v ? `<button class="play" data-vplay="${s.id}" title="Ouvir o áudio anexado">▶</button>
              <span class="ename" title="${esc(v.name)}">${esc(v.name)}</span>
              <span class="small ${f.status === "verde" ? "muted" : f.status === "amarelo" ? "txt-yellow" : "txt-red"}">${esc(f.label)}</span>
              <span class="eacts"><button class="btn small" data-vpick="${s.id}" title="Trocar o áudio">Trocar</button><button class="btn small" data-vdel="${s.id}" title="Tirar o áudio">✕</button></span>`
            : `<button class="btn small" data-vpick="${s.id}">＋ Anexar áudio</button>`}</div>
        </div>`;
      }).join("")}
    </div>`;
  const reload = async () => { JOB.dubs = (await call("get_job", JOB.id)).dubs; renderEdit(lang); };
  $("#ed-speed").onchange = async (e) => { SETTINGS.dub_max_speed = +e.target.value; await call("save_settings", { dub_max_speed: +e.target.value }, {}); renderEdit(lang); };
  const saveDub = async (patch) => { Object.assign(SETTINGS, patch); await call("save_settings", patch, {}); renderEdit(lang); };
  $$("[data-dset]").forEach((el) => (el.onchange = () => {
    const k = el.dataset.dset;
    saveDub({ [k]: ["dub_music_db", "dub_tighten"].includes(k) ? +el.value : el.value });
  }));
  $("#ed-music").onclick = async () => { const f = await call("pick_files", "audio", false); if (f.length) saveDub({ dub_music: f[0] }); };
  if ($("#ed-nomusic")) $("#ed-nomusic").onclick = () => saveDub({ dub_music: "" });
  $("#ed-many").onclick = async () => {
    const files = await call("pick_files", "audio", true); if (!files.length) return;
    const r = await call("attach_voices", JOB.id, lang, files, null);
    toast(`${r.assigned} áudio(s) anexado(s) em ordem de nome.${r.left ? ` ${r.left} sobraram: todos os parágrafos já tinham áudio.` : ""}`, !!r.left);
    reload();
  };
  $("#ed-split").onclick = async () => {
    const files = await call("pick_files", "audio", false); if (!files.length) return;
    const missing = JOB.segments.filter((s) => !voices[s.id]).length;
    if (!confirm(`Cortar este áudio em ${missing} parte(s), uma para cada parágrafo ainda sem áudio, nas pausas entre eles? Confira ouvindo cada um depois.`)) return;
    const r = await call("split_voice", JOB.id, lang, files[0], null);
    toast(`${r.assigned} parágrafo(s) receberam um trecho do áudio. Ouça (▶) para conferir os cortes.`); reload();
  };
  $$("[data-vpick]").forEach((b) => (b.onclick = async () => {
    const files = await call("pick_files", "audio", false); if (!files.length) return;
    await call("attach_voices", JOB.id, lang, files, +b.dataset.vpick); reload();
  }));
  $$("[data-vdel]").forEach((b) => (b.onclick = async () => { await call("remove_voice", JOB.id, lang, +b.dataset.vdel); reload(); }));
  $$("[data-vplay]").forEach((b) => (b.onclick = async () => { try { player.src = await call("voice_audio", JOB.id, lang, +b.dataset.vplay); player.play(); } catch (e) { /* toast shown */ } }));
  $$("[data-play]").forEach((b) => (b.onclick = () => { const s = seg(b.dataset.play); playRange(s.start, s.end); }));
  if ($("#ed-open")) { $("#ed-open").onclick = () => call("open_path", last.path); $("#ed-folder").onclick = () => call("open_path", last.folder); }
  $("#ed-compile").onclick = () => {
    const missing = n - have;
    if (missing && !confirm(`${missing} parágrafo(s) ainda sem áudio vão ficar em silêncio no vídeo. Compilar mesmo assim?`)) return;
    const jid = JOB.id, btn = $("#ed-compile"); btn.disabled = true; btn.textContent = "Compilando…";
    runTask(call("compile_dub", jid, lang), `Compilando o vídeo em ${name}…`)
      .then((r) => { LAST_DUB[`${jid}:${lang}`] = r; toast("Vídeo dublado pronto."); })
      .catch(() => {})
      .finally(() => { if (state.view === "videos" && JOB && JOB.id === jid && state.tab === "edit" && state.lang === lang) renderEdit(lang); });
  };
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
// ---------- channel photo (Youtubers and Leads) ----------
const avImg = (url) => `<img src="${esc(url)}" alt="" referrerpolicy="no-referrer" loading="lazy" onerror="this.remove()">`;
function channelAvatar(row, kind) {
  const initial = esc(((row.title || row.name || "?").trim()[0] || "?").toUpperCase());
  return `<span class="ch-av" data-av="${kind}:${row.id}">${row.avatar ? avImg(row.avatar) : ""}<i>${initial}</i></span>`;
}
async function fillAvatars(rows, kind) {  // rows without a photo yet: looked up one by one, in the background
  for (const r of rows.filter((r) => !r.avatar)) {
    let url = "";
    try { url = await api.channel_avatar(kind, r.id); } catch { /* offline: the initial stays */ }
    const el = $(`.ch-av[data-av="${kind}:${r.id}"]`);
    if (url && el && !el.querySelector("img")) { r.avatar = url; el.insertAdjacentHTML("afterbegin", avImg(url)); }
  }
}

async function viewCreators(editId) {
  const creators = await call("list_creators");
  $("#main").innerHTML = `
    <div class="row spread"><div><h1>Youtubers</h1><p class="sub">Cada youtuber atendido: idiomas, glossário (correções automáticas e termos) e estilo. O glossário corrige a transcrição e orienta a tradução adaptada; o estilo define o tom.</p></div>
    <button class="btn primary" id="new-c">+ Novo youtuber</button></div>
    <div class="grid2"><div class="card">${creators.length ? `<table>${creators.map((c) => `<tr class="clickable" data-id="${c.id}"><td><b>${esc(c.name)}</b><div class="muted small">${c.languages.map((l) => esc(LANGS[l] || l)).join(", ") || "sem idiomas"}</div></td><td class="c-av">${channelAvatar(c, "creator")}</td></tr>`).join("")}</table>` : `<div class="empty">Nenhum criador.</div>`}</div>
    <div class="card" id="c-form"><div class="muted">Selecione ou cadastre um youtuber.</div></div></div>`;
  $("#new-c").onclick = () => creatorForm({ name: "", languages: ["en", "es"], glossary: "", style_notes: "" });
  $$("tr[data-id]").forEach((tr) => (tr.onclick = () => creatorForm(creators.find((c) => c.id === +tr.dataset.id))));
  if (editId) creatorForm(creators.find((c) => c.id === editId));
  fillAvatars(creators, "creator");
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
  const [all, conf] = await Promise.all([call("list_leads", null), call("get_settings")]);
  const start = conf.secrets.youtube_api_key ? "" : `<div class="card leads-start"><div style="flex:1"><b>Comece aqui</b>
    <div class="muted small">Para o app achar canais, conecte o YouTube uma vez (grátis, uns 5 minutos, com passo a passo).</div></div>
    <button class="btn primary" id="leads-start">⚙ Configurar agora</button></div>`;
  const f = state.leadFilter;
  const leads = all.filter((l) => f === "todos" || l.status === f);
  const count = (s) => all.filter((l) => l.status === s).length;
  $("#main").innerHTML = `
    <div class="row spread"><div><h1>Leads</h1><p class="sub">Canais brasileiros com áudio só em português (até ${SETTINGS.leads_per_day} por dia, sem repetir). Busca automática ao abrir o app, 1× por dia.</p></div>
    <div class="row" style="flex-wrap:nowrap"><button class="btn primary" id="find">🔎 Buscar leads agora</button>
      <button class="btn gear-btn" id="leads-set" title="Configurar a busca de leads (YouTube, Gmail, canais e e-mail)" aria-label="Configurar a busca de leads">⚙</button></div></div>
    ${start}
    <div class="tabs">${["novo", "enviado", "respondeu", "cliente", "descartado", "todos"].map((s) => `<button data-f="${s}" class="${s === f ? "active" : ""}">${s}${s !== "todos" ? ` (${count(s)})` : ""}</button>`).join("")}</div>
    ${leads.length ? leads.map((l) => `<div class="card lead">
      <div class="lead-main">${channelAvatar(l, "lead")}<div><a data-url="${esc(l.url)}">${esc(l.title)}</a> <span class="pill" title="${(l.subscribers || 0).toLocaleString("pt-BR")} inscritos">${subsShort(l.subscribers)} inscritos</span> <span class="pill">${esc(l.category)}</span> <span class="score ${l.score >= 60 ? "good" : "low"}" title="Nota do lead (0 a 100): ${l.score >= 60 ? "60 ou mais" : "abaixo de 60"}">${l.score}</span>
        <div class="small" style="margin-top:6px">${esc(l.reason)}</div>
        <div class="small muted" style="margin-top:4px"><span data-mailinfo="${l.id}">${leadMailInfo(l)}</span> · achado em ${esc(l.found_on)}${l.contacted_on ? " · contatado em " + esc(l.contacted_on) : ""}</div></div></div>
      <div class="row" style="align-items:flex-start"><button class="btn small primary" data-mail="${l.id}">Enviar e-mail</button>
        <select data-status="${l.id}" style="width:auto">${["novo", "enviado", "respondeu", "cliente", "descartado"].map((s) => `<option ${s === l.status ? "selected" : ""}>${s}</option>`).join("")}</select></div></div>`).join("")
      : `<div class="card empty">Nenhum lead aqui. ${f === "novo" ? "Clique em “Buscar leads agora”." : ""}</div>`}`;
  $$("[data-f]").forEach((b) => (b.onclick = () => { state.leadFilter = b.dataset.f; viewLeads(); }));
  $$("[data-url]").forEach((a) => (a.onclick = () => call("open_url", a.dataset.url)));
  $$("[data-status]").forEach((s) => (s.onchange = async () => { await call("update_lead", +s.dataset.status, { status: s.value }); viewLeads(); }));
  $$("[data-mail]").forEach((b) => (b.onclick = () => mailModal(all.find((l) => l.id === +b.dataset.mail))));
  fillAvatars(leads, "lead").then(() => checkHiddenEmails(leads));
  $$(".lead").forEach((card) => card.addEventListener("click", (e) => {  // the cards are new on every render
    const a = e.target.closest("[data-about]");
    if (a) call("open_url", a.dataset.about.replace(/\/+$/, "") + "/about");
  }));
  $("#leads-set").onclick = () => leadsSettings();
  if ($("#leads-start")) $("#leads-start").onclick = () => leadsSettings();
  $("#find").onclick = () => runTask(call("find_leads"), "Procurando canais…").then((r) => { toast(r.message); state.leadFilter = "novo"; viewLeads(); }).catch(() => {});
}

// ---------- Leads: ⚙ settings, in three plain steps (for people with little technical knowledge) ----------
const SUBS_PRESETS = [[10000, "10 mil"], [50000, "50 mil"], [100000, "100 mil"], [250000, "250 mil"], [500000, "500 mil"], [1000000, "1 milhão"]];

function chipEditor(el, list, placeholder) {  // tags you add with Enter and remove with ×
  const paint = () => {
    el.innerHTML = `${list.map((w, i) => `<span class="chip-tag">${esc(w)}<button type="button" data-rm="${i}" title="Remover">×</button></span>`).join("")}
      <input class="chip-input" placeholder="${esc(placeholder)}">`;
    const inp = el.querySelector(".chip-input");
    inp.onkeydown = (e) => {
      if ((e.key === "Enter" || e.key === ",") && inp.value.trim()) {
        e.preventDefault();
        const v = inp.value.trim().replace(/,$/, "");
        if (!list.some((x) => x.toLowerCase() === v.toLowerCase())) list.push(v);
        paint(); el.querySelector(".chip-input").focus();
      } else if (e.key === "Backspace" && !inp.value && list.length) { list.pop(); paint(); el.querySelector(".chip-input").focus(); }
    };
    inp.onblur = () => { if (inp.value.trim()) { list.push(inp.value.trim()); paint(); } };
  };
  el.onclick = (e) => {
    if (e.target.dataset.rm !== undefined) { list.splice(+e.target.dataset.rm, 1); paint(); }
    else if (e.target === el) el.querySelector(".chip-input").focus();
  };
  paint();
  return list;
}

async function leadsSettings(step = 1) {
  const r = await call("get_settings");
  const s = r.settings, sec = r.secrets;
  const terms = [...s.leads_query_terms], exclude = [...s.leads_exclude_words], files = [...(s.portfolio_files || [])];
  const status = (ok, yes, no) => `<span class="pill ${ok ? "st-verde" : ""}">${ok ? "✓ " + yes : no}</span>`;
  const subsOpts = SUBS_PRESETS.some(([v]) => v === s.leads_min_subscribers) ? SUBS_PRESETS : [...SUBS_PRESETS, [s.leads_min_subscribers, (s.leads_min_subscribers || 0).toLocaleString("pt-BR")]];
  modal(`<div class="ls">
    <div class="ls-head"><h2>⚙ Configurar a busca de leads</h2><button class="btn small" id="ls-x" title="Fechar">✕</button></div>
    <div class="ls-steps">${["Conectar contas", "Quais canais procurar", "O e-mail que vai"].map((t, i) =>
      `<button data-step="${i + 1}"><b>${i + 1}</b>${t}</button>`).join("")}</div>

    <section data-pane="1">
      <p class="ls-intro">Duas ligações, feitas uma vez só: o YouTube (para achar os canais) e o seu Gmail (para enviar os e-mails). As duas são grátis.</p>
      <div class="ls-box">
        <div class="ls-box-head"><b>YouTube</b>${status(sec.youtube_api_key, "conectado", "falta a chave")}</div>
        <label>Chave da YouTube Data API v3</label>
        <input type="password" id="ls-yt" placeholder="${sec.youtube_api_key ? "•••••••• já salva (cole outra só se quiser trocar)" : "cole aqui a chave, começa com AIza"}">
        <div class="row" style="margin-top:8px"><button class="btn small" id="ls-yt-test">Testar chave</button><span class="small" id="ls-yt-out"></span></div>
        <details class="ls-how"><summary>Como conseguir a chave (5 minutos)</summary><ol>
          <li><a data-link="https://console.cloud.google.com/projectcreate">Crie um projeto no Google Cloud</a> (pode chamar de “Dubstudio”).</li>
          <li><a data-link="https://console.cloud.google.com/apis/library/youtube.googleapis.com">Abra a YouTube Data API v3</a> e clique em <b>Ativar</b>.</li>
          <li><a data-link="https://console.cloud.google.com/apis/credentials">Em Credenciais</a>, clique em <b>Criar credenciais → Chave de API</b>.</li>
          <li>Na chave, em <b>Restrições de API</b>, marque só “YouTube Data API v3” e salve.</li>
          <li>Copie a chave, cole acima e clique em <b>Testar chave</b>.</li></ol></details>
      </div>
      <div class="ls-box">
        <div class="ls-box-head"><b>Gmail</b>${status(s.gmail_address && sec.gmail_app_password, "conectado", "falta configurar")}</div>
        <label>Seu endereço do Gmail</label><input id="ls-gmail" value="${esc(s.gmail_address)}" placeholder="voce@gmail.com">
        <label>Senha de app do Gmail <span class="muted">(não é a sua senha normal)</span></label>
        <input type="password" id="ls-gpass" placeholder="${sec.gmail_app_password ? "•••••••• já salva" : "16 letras que o Google mostra"}">
        <details class="ls-how"><summary>Como conseguir a senha de app</summary><ol>
          <li>Ative a <a data-link="https://myaccount.google.com/signinoptions/twosv">verificação em duas etapas</a> da sua conta Google.</li>
          <li><a data-link="https://myaccount.google.com/apppasswords">Abra Senhas de app</a>, dê o nome “Dubstudio” e clique em <b>Criar</b>.</li>
          <li>Copie as 16 letras e cole acima.</li></ol></details>
      </div>
    </section>

    <section data-pane="2">
      <p class="ls-intro">O app procura sozinho, uma vez por dia, canais brasileiros que ainda não têm áudio em outros idiomas.</p>
      <div class="ls-grid">
        <div><label>Quantos canais novos por dia</label>
          <div class="ls-range"><input type="range" id="ls-per-day" min="1" max="30" value="${s.leads_per_day}"><b id="ls-per-day-v">${s.leads_per_day}</b></div>
          <div class="muted small">Cada busca gasta parte da cota grátis do YouTube; até 15 por dia é tranquilo.</div></div>
        <div><label>Tamanho mínimo do canal</label>
          <select id="ls-min-subs">${subsOpts.map(([v, t]) => `<option value="${v}" ${v === s.leads_min_subscribers ? "selected" : ""}>${t} inscritos ou mais</option>`).join("")}</select>
          <div class="muted small">Canais menores que isso são ignorados.</div></div>
      </div>
      <label>Assuntos para procurar</label>
      <div class="chips-edit" id="ls-terms"></div>
      <div class="muted small">Escreva um assunto e aperte <b>Enter</b>. Ex.: minecraft, roblox, vlog. Clique no × para tirar.</div>
      <label>Descartar canais que falam de</label>
      <div class="chips-edit" id="ls-exclude"></div>
      <div class="muted small">Canais com essas palavras nos títulos ou na descrição são pulados (react, cortes, canal dark…).</div>
    </section>

    <section data-pane="3">
      <p class="ls-intro">Este é o texto que já vem pronto em cada lead. Você ainda pode mudar antes de enviar.</p>
      <label>Seu nome (assina os e-mails)</label><input id="ls-sender" value="${esc(s.sender_name)}" placeholder="Ex.: Ana Souza">
      <label>Assunto</label><input id="ls-subj" value="${esc(s.email_template_subject)}">
      <label>Mensagem</label>
      <div class="ls-vars">Inserir no texto: <button type="button" data-var="{canal}">nome do canal</button><button type="button" data-var="{video}">último vídeo</button><button type="button" data-var="{remetente}">seu nome</button></div>
      <textarea id="ls-body" rows="10">${esc(s.email_template_body)}</textarea>
      <label>Portfólio (vai anexado em todo e-mail)</label><div id="ls-files"></div>
      <button class="btn small" id="ls-add-file" style="margin-top:6px">+ Anexar arquivo</button>
    </section>

    <div class="ls-foot"><button class="btn" id="ls-prev">← Voltar</button><span class="muted small" id="ls-pos"></span>
      <div class="row"><button class="btn" id="ls-next">Próximo →</button><button class="btn primary" id="ls-save">Salvar</button></div></div>
  </div>`);
  $("#modal-card").classList.add("wide");
  chipEditor($("#ls-terms"), terms, "novo assunto…");
  chipEditor($("#ls-exclude"), exclude, "nova palavra…");
  const renderFiles = () => ($("#ls-files").innerHTML = files.length ? files.map((f, i) => `<div class="row small">📎 ${esc(f.split(/[\\/]/).pop())} <a href="#" data-rmf="${i}" class="muted">remover</a></div>`).join("") : `<span class="muted small">Nenhum arquivo.</span>`);
  renderFiles();
  $("#ls-files").onclick = (e) => { if (e.target.dataset.rmf) { e.preventDefault(); files.splice(+e.target.dataset.rmf, 1); renderFiles(); } };
  $("#ls-add-file").onclick = async () => { files.push(...(await call("pick_files", "any", true))); renderFiles(); };
  $("#ls-per-day").oninput = (e) => ($("#ls-per-day-v").textContent = e.target.value);
  $$(".ls [data-link]").forEach((a) => (a.onclick = (e) => { e.preventDefault(); call("open_url", a.dataset.link); }));
  $$(".ls-vars [data-var]").forEach((b) => (b.onclick = () => {
    const ta = $("#ls-body"), v = b.dataset.var, at = ta.selectionStart ?? ta.value.length;
    ta.value = ta.value.slice(0, at) + v + ta.value.slice(ta.selectionEnd ?? at);
    ta.focus(); ta.selectionStart = ta.selectionEnd = at + v.length;
  }));
  const show = (n) => {
    step = n;
    $$(".ls [data-pane]").forEach((p) => p.classList.toggle("hidden", +p.dataset.pane !== n));
    $$(".ls-steps button").forEach((b) => b.classList.toggle("on", +b.dataset.step === n));
    $("#ls-prev").style.visibility = n > 1 ? "visible" : "hidden";
    $("#ls-next").classList.toggle("hidden", n === 3);
    $("#ls-pos").textContent = `Passo ${n} de 3`;
  };
  $$(".ls-steps button").forEach((b) => (b.onclick = () => show(+b.dataset.step)));
  $("#ls-prev").onclick = () => show(step - 1);
  $("#ls-next").onclick = () => show(step + 1);
  $("#ls-x").onclick = closeModal;
  const save = async (quiet) => {
    const out = {
      gmail_address: $("#ls-gmail").value.trim(), sender_name: $("#ls-sender").value.trim(),
      leads_per_day: +$("#ls-per-day").value, leads_min_subscribers: +$("#ls-min-subs").value,
      leads_query_terms: terms, leads_exclude_words: exclude,
      email_template_subject: $("#ls-subj").value, email_template_body: $("#ls-body").value, portfolio_files: files,
    };
    const secrets = { youtube_api_key: $("#ls-yt").value.trim(), gmail_app_password: $("#ls-gpass").value.replace(/\s+/g, "") };
    const res = await call("save_settings", out, secrets);
    SETTINGS = res.settings;
    if (!quiet) { toast("Configurações dos leads salvas."); closeModal(); if (state.view === "leads") viewLeads(); }
    return res;
  };
  $("#ls-save").onclick = () => save(false);
  $("#ls-yt-test").onclick = async () => {
    const out = $("#ls-yt-out");
    out.innerHTML = `<span class="spin"></span> testando…`;
    try {
      if ($("#ls-yt").value.trim()) { await save(true); $("#ls-yt").value = ""; }
      await api.test_youtube_key();
      out.innerHTML = `<span class="txt-green">✅ Funcionando! O YouTube aceitou a chave.</span>`;
    } catch (e) { out.innerHTML = `<span class="txt-red">❌ ${esc(e.message || e)}</span>`; }
  };
  show(step);
}

// subscriber count the way YouTube shows it in Portuguese: 366 mil, 1,25 mi, 12,3 mi (3 significant digits)
const SUBS_FMT = new Intl.NumberFormat("pt-BR", { notation: "compact", compactDisplay: "short", maximumSignificantDigits: 3, roundingMode: "trunc" });
function subsShort(n) { return SUBS_FMT.format(n || 0).replace(/\s+/g, " "); }

// where the lead's e-mail is: in the description, hidden behind YouTube's "Não sou um robô", or nowhere on YouTube
function leadMailInfo(l) {
  if (l.email) return "✉️ " + esc(l.email);
  if (l.email_hidden) return `<span class="mail-hidden">🔒 E-mail comercial escondido pelo YouTube</span> <a class="mail-open" data-about="${esc(l.url)}">Abrir aba Sobre</a>
    <span class="muted">(clique em “Ver endereço de e-mail”, confirme que não é robô e cole em “Enviar e-mail”)</span>`;
  if (l.email_hidden === 0) return "Sem e-mail no canal: veja o Instagram ou outras redes na aba Sobre.";
  return "Sem e-mail na descrição: veja a aba Sobre do canal ou o Instagram.";
}
async function checkHiddenEmails(rows) {  // leads not checked yet (older ones): one by one, in the background
  for (const l of rows.filter((l) => !l.email && (l.email_hidden === null || l.email_hidden === undefined))) {
    try { l.email_hidden = (await api.check_hidden_email(l.id)) ? 1 : 0; } catch { continue; }
    const el = $(`[data-mailinfo="${l.id}"]`);
    if (el) el.innerHTML = leadMailInfo(l);
  }
}

function mailModal(l) {
  const files = [...(SETTINGS.portfolio_files || [])];
  const render = () => ($("#mm-files").innerHTML = files.length ? files.map((f, i) => `<div class="row small">📎 ${esc(f.split(/[\\/]/).pop())} <a href="#" data-rm="${i}" class="muted">remover</a></div>`).join("") : `<span class="muted small">Sem anexos. Defina o portfólio padrão no ⚙ da tela Leads (passo 3).</span>`);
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
  $("#main").innerHTML = `<h1>Configurações</h1><p class="sub">Tudo aqui é gratuito, menos o ChatGPT e o Claude (opcionais, pagos por uso). As chaves ficam no Gerenciador de Credenciais do Windows. As mudanças são salvas sozinhas.</p>
    ${conta}
    <div class="grid2"><div class="card">
      <div class="leads-moved"><div><b>Leads e e-mail</b><div class="muted small">Chave do YouTube, Gmail, quais canais procurar e o modelo do e-mail ficam agora na tela Leads, no botão ⚙ ao lado de “Buscar leads agora”.</div></div><button class="btn small" id="go-leads-set">Abrir</button></div>
      <h2 style="margin-top:22px">Aparência</h2>
      <label>Tema</label><select data-k="theme">${THEMES.map(([v, t]) => `<option value="${v}" ${v === themeMode() ? "selected" : ""}>${t}</option>`).join("")}</select>
      <h2 style="margin-top:22px">Atualizações</h2>
      <div class="row small"><span>Versão instalada: <b>${esc(r.version || "?")}</b></span><button class="btn small" id="upd-check">Verificar atualizações</button></div>
      <div id="upd-out" class="small" style="margin-top:8px"></div>
      <h2 style="margin-top:22px">Transcrição</h2>
      <label>Transcrição (Whisper, no próprio PC)</label><div class="row"><select data-k="whisper_model" style="flex:1">${[["large-v3", "large-v3 (mais preciso)"], ["large-v3-turbo", "large-v3-turbo (mais rápido, usa menos memória)"], ["medium", "medium"], ["small", "small (PC fraco)"]].map(([v, t]) => `<option value="${v}" ${v === s.whisper_model ? "selected" : ""}>${t}</option>`).join("")}</select>
        <select data-k="whisper_device" style="flex:1">${[["auto", "placa de vídeo se der"], ["cuda", "só placa de vídeo"], ["cpu", "só processador"]].map(([v, t]) => `<option value="${v}" ${v === s.whisper_device ? "selected" : ""}>${t}</option>`).join("")}</select></div>
    </div>
    <div class="card"><h2>Tradução adaptada</h2>
      <label>Motor de tradução <span class="pill" id="engine-now">em uso: ${esc(r.engine)}</span></label>
      <select data-k="translate_engine">${[["auto", "Automático: o primeiro com chave (ChatGPT, Gemini, Claude)"], ["openai", "ChatGPT (pago por uso, adapta gírias e tempo)"], ["gemini", "Gemini (chave grátis, adapta gírias e tempo)"], ["claude", "Claude (pago por uso, adapta gírias e tempo)"], ["ollama", "Ollama no próprio PC (offline, mais lento)"]].map(([v, t]) => `<option value="${v}" ${v === (s.translate_engine === "google" ? "auto" : s.translate_engine) ? "selected" : ""}>${t}</option>`).join("")}</select>
      <label>Revisão cruzada</label>
      <select data-k="review_engine">${[["auto", "Automático: outro motor revisa se tiver chave (com um motor só, sem revisão)"], ["openai", "ChatGPT revisa"], ["gemini", "Gemini revisa"], ["claude", "Claude revisa"], ["ollama", "Ollama revisa"], ["off", "Sem revisão (mais rápido, gasta menos)"]].map(([v, t]) => `<option value="${v}" ${v === (s.review_engine || "auto") ? "selected" : ""}>${t}</option>`).join("")}</select>
      <div class="muted small">Antes de traduzir, o app monta um guia do vídeo (termos, gírias e tom). Os parágrafos vão em blocos ao mesmo tempo; cada fala vem em versões de tamanhos diferentes e o app escolhe a que cabe no tempo. Com duas chaves, outro motor revisa e as falas reprovadas são refeitas. O que não ficar certo aparece com ⚠.</div>
      ${keyField("openai_api_key", "Chave da API do ChatGPT (paga por uso)", "platform.openai.com → API keys → “Create new secret key”. A API é cobrada à parte da assinatura ChatGPT Plus/Pro: precisa de crédito em platform.openai.com → Billing.")}
      ${keyField("gemini_api_key", "Chave grátis do Gemini", "aistudio.google.com/apikey → “Create API key” (conta Google, sem cartão). O Gemini sempre precisa dela, mesmo no plano grátis.")}
      ${keyField("anthropic_api_key", "Chave da API do Claude (opcional, paga por uso)", "platform.claude.com → API Keys.")}
      <div class="grid2"><div><label>Modelo do ChatGPT</label><input data-k="openai_model" value="${esc(s.openai_model || "gpt-6.2-sol")}"></div>
        <div><label>Modelo do Gemini</label><input data-k="gemini_model" value="${esc(s.gemini_model)}"></div></div>
      <div class="grid2"><div><label>Modelo do Claude</label><input data-k="claude_model" value="${esc(s.claude_model || "claude-opus-5-5")}"></div>
        <div><label>Modelo do Ollama</label><input data-k="ollama_model" value="${esc(s.ollama_model)}"></div></div>
      <label>Blocos traduzidos ao mesmo tempo</label>
      <select data-k="translate_parallel" data-num>${[[1, "1 (mais lento, para limites baixos da API)"], [2, "2"], [4, "4 (recomendado)"], [6, "6 (mais rápido, se a API permitir)"]].map(([v, t]) => `<option value="${v}" ${v === (+s.translate_parallel || 4) ? "selected" : ""}>${t}</option>`).join("")}</select>
      <label class="checkline" style="margin:12px 0 0 !important"><input type="checkbox" data-k="auto_translate" ${s.auto_translate !== false ? "checked" : ""}> Readaptar sozinho quando eu mudar o português</label>
      <div class="row" style="margin-top:10px"><button class="btn small" id="test-tr">Testar tradução</button><span class="small" id="test-out"></span></div>
      <p class="muted small" style="margin-top:18px">Dados do app: ${esc(r.data_dir)}</p>
    </div></div>
    <div class="row" style="justify-content:flex-end"><button class="btn primary" id="save-set">Salvar configurações</button></div>`;
  $("#upd-check").onclick = () => checkUpdate(true);
  $("#go-leads-set").onclick = () => { go("leads"); setTimeout(leadsSettings, 0); };
  if ($("#logout")) $("#logout").onclick = async () => { if (!confirm("Sair desta conta? Na próxima vez será preciso entrar de novo.")) return; await call("logout"); location.reload(); };
  if (UPDATE && UPDATE.available) showUpdate(UPDATE);
  $("#test-tr").onclick = async () => {
    $("#test-out").innerHTML = `<span class="spin"></span> testando (salve antes se mudou algo)…`;
    try { const t = await call("test_translation"); $("#test-out").innerHTML = `✅ ${esc(t.engine)}: “${esc(t.sample)}”${t.note ? `<div class="txt-yellow">⚠ ${esc(t.note)}</div>` : ""}`; }
    catch (e) { $("#test-out").textContent = "❌ " + (e.message || e); }
  };
  const saveAll = async (quiet) => {
    const out = {};
    $$("[data-k]").forEach((el) => {
      let v = el.value;
      if (el.type === "number" || el.dataset.num !== undefined) v = +v;
      if (el.type === "checkbox") v = el.checked;
      if (el.dataset.lines !== undefined) v = v.split("\n").map((x) => x.trim()).filter(Boolean);
      out[el.dataset.k] = v;
    });
    const secrets = Object.fromEntries($$("[data-secret]").map((el) => [el.dataset.secret, el.value.trim()]));
    const res = await call("save_settings", out, secrets);
    SETTINGS = res.settings; applyHighlight(); applyTheme();
    if (quiet) { const p = $("#engine-now"); if (p) p.textContent = "em uso: " + res.engine; toast("Salvo · tradução: " + res.engine); }
    else { toast("Configurações salvas."); viewSettings(); }
  };
  $("#save-set").onclick = () => saveAll(false);
  // a changed choice counts right away: the next translation (or ↻ Readaptar) already uses it
  $$("#main [data-k], #main [data-secret]").forEach((el) => el.addEventListener("change", () => saveAll(!el.dataset.secret)));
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
      <button class="btn small login-diag" id="lg-diag" title="Copia os erros recentes para enviar a quem está ajudando">${DIAG_ICON} Diagnóstico</button>
    </div>`;
  $$("[data-p]", el).forEach((b) => (b.onclick = () => oauthLogin(b.dataset.p)));
  $("#lg-email").onclick = emailForm;
  $("#lg-diag").onclick = diagnostics;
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
  LANGS = r.languages; DEFAULT_CPS = r.default_cps; SETTINGS = r.settings; applyHighlight(); applyTheme();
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

// ---------- Diagnóstico ----------
// On every screen (sidebar, and the login screen): gathers the app's error log, its setup (never a key) and the
// errors this page saw, copies it and shows it, to paste in a chat with whoever is helping.
async function diagnostics() {
  let text;
  try { text = await api.diagnostics(PAGE_LOG); }
  catch (e) { text = `Dubstudio — diagnóstico (só da tela: o app não respondeu: ${e.message || e})

` + (PAGE_LOG.join("\n") || "(nenhum erro na tela)"); }
  let copied = false;
  try { await api.copy_text(text); copied = true; }
  catch (e) { try { await navigator.clipboard.writeText(text); copied = true; } catch (e2) { /* shown below to copy by hand */ } }
  modal(`<h2>Diagnóstico</h2>
    <p class="muted small">${copied ? "✅ Copiado. Cole na conversa com quem está ajudando (Ctrl+V)." : "Selecione o texto abaixo e copie (Ctrl+A, Ctrl+C)."}
      Não vai nenhuma chave nem senha: só se cada chave está salva ou não.</p>
    <textarea id="diag-text" readonly style="width:100%;height:340px;font-family:Consolas,monospace;font-size:12px">${esc(text)}</textarea>
    <div class="row" style="justify-content:flex-end;margin-top:10px"><button class="btn" id="diag-copy">Copiar de novo</button><button class="btn primary" id="diag-close">Fechar</button></div>`);
  $("#diag-close").onclick = closeModal;
  $("#diag-copy").onclick = async () => { const ta = $("#diag-text"); ta.select(); try { await api.copy_text(text); } catch (e) { document.execCommand("copy"); } toast("Diagnóstico copiado."); };
  if (copied) toast("Diagnóstico copiado.");
}
