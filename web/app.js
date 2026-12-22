"use strict";

/* ---------- utilidades ---------- */

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

async function api(url, { method = "GET", json } = {}) {
  const options = { method, headers: {} };
  if (json !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(json);
  }
  let response;
  try {
    response = await fetch(url, options);
  } catch (error) {
    const failure = new Error("Sem conexão com a Mesa. Ela está aberta?");
    failure.status = 0;
    throw failure;
  }
  let data = {};
  try {
    data = await response.json();
  } catch (error) {
    data = {};
  }
  if (!response.ok) {
    if (response.status === 401) {
      sessaoExpirada();
      const expired = new Error("Sessão expirada — recarregue a página.");
      expired.status = 401;
      throw expired;
    }
    const failure = new Error(data.error || `Falha (${response.status})`);
    failure.status = response.status;
    throw failure;
  }
  return data;
}

let sessaoAviso = null;

function sessaoExpirada() {
  if (sessaoAviso) return;
  sessaoAviso = el("div", "sessao-banner");
  sessaoAviso.setAttribute("role", "alert");
  sessaoAviso.append(el("span", "", "Sessão expirada — recarregue a página."));
  const again = el("button", "", "Recarregar");
  again.type = "button";
  again.addEventListener("click", () => location.reload());
  sessaoAviso.append(again);
  document.body.append(sessaoAviso);
}

/* Aviso curto no canto (no lugar de alert, que trava a página e o acompanhamento dos trabalhos). */
function toast(message, { bad = true, ms = 8000 } = {}) {
  const box = document.getElementById("toasts");
  if (!box) return;
  const item = el("div", `toast${bad ? " is-bad" : ""}`);
  item.append(el("span", "", String(message || "Algo deu errado.")));
  const close = el("button", "", "×");
  close.type = "button";
  close.setAttribute("aria-label", "Fechar aviso");
  close.addEventListener("click", () => item.remove());
  item.append(close);
  box.append(item);
  while (box.children.length > 3) box.firstChild.remove();
  setTimeout(() => item.remove(), ms);
}

window.addEventListener("unhandledrejection", (event) => {
  const reason = event.reason;
  if (reason && reason.status === 401) return;
  toast(`Algo deu errado: ${(reason && reason.message) || "erro sem detalhe"}`);
});

/* Confirmação no mesmo diálogo bonito de apagar. Resolve true/false. */
function confirmar({ titulo, texto, codigo, ok = "Confirmar", perigo = false }) {
  return new Promise((resolve) => {
    const before = document.activeElement;
    const dialog = el("dialog", "apagar-dialog");
    dialog.setAttribute("aria-label", titulo);
    dialog.append(el("strong", "", titulo));
    if (texto) dialog.append(el("p", "", texto));
    if (codigo) dialog.append(el("pre", "", codigo));
    let closed = false;
    const done = (value) => {
      if (closed) return;
      closed = true;
      dialog.close();
      dialog.remove();
      if (before && before.isConnected && before.focus) before.focus();
      resolve(value);
    };
    const actions = el("div", "apagar-acoes");
    const cancel = button("Cancelar", () => done(false));
    actions.append(button(ok, () => done(true), perigo ? "danger" : ""), cancel);
    dialog.append(actions);
    dialog.addEventListener("cancel", (event) => {
      event.preventDefault();
      done(false);
    });
    document.body.append(dialog);
    dialog.showModal();
    cancel.focus();
  });
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

function button(label, onClick, className = "") {
  const node = el("button", className, label);
  node.type = "button";
  node.addEventListener("click", onClick);
  return node;
}

function clock(ms) {
  const total = Math.max(0, Math.floor((ms || 0) / 1000));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = String(total % 60).padStart(2, "0");
  return hours ? `${hours}:${String(minutes).padStart(2, "0")}:${seconds}` : `${minutes}:${seconds}`;
}

function localWhen(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return String(iso);
  const now = new Date();
  const dayStart = (value) => new Date(value.getFullYear(), value.getMonth(), value.getDate()).getTime();
  const diff = Math.round((dayStart(now) - dayStart(date)) / 86400000);
  const hm = date.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
  if (diff <= 0) return hm;
  if (diff === 1) return `Ontem, ${hm}`;
  const year = date.getFullYear() === now.getFullYear() ? {} : { year: "numeric" };
  return date.toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", ...year, hour: "2-digit", minute: "2-digit" });
}

/* "Hoje", "Ontem" ou "Antes", para agrupar listas. */
function dayLabel(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "Antes";
  const now = new Date();
  const dayStart = (value) => new Date(value.getFullYear(), value.getMonth(), value.getDate()).getTime();
  const diff = Math.round((dayStart(now) - dayStart(date)) / 86400000);
  return diff <= 0 ? "Hoje" : diff === 1 ? "Ontem" : "Antes";
}

function isCtrlEnter(event) {
  return event.key === "Enter" && (event.ctrlKey || event.metaKey);
}

/* ---------- trava de envio: um clique (ou Ctrl+Enter) = um trabalho ---------- */

const sendLocks = new Set();
const sendClientIds = new Map();

function newClientId() {
  try {
    return crypto.randomUUID();
  } catch (error) {
    return `c-${Date.now().toString(16)}-${Math.random().toString(16).slice(2)}`;
  }
}

/* A trava é ligada ANTES do primeiro await: um segundo Ctrl+Enter no mesmo instante não passa.
 * O client_id fica preso à trava: se o mesmo envio for repetido (rede/teclado), o servidor devolve o mesmo job. */
async function withSendLock(key, fn) {
  if (sendLocks.has(key)) return undefined;
  sendLocks.add(key);
  if (!sendClientIds.has(key)) sendClientIds.set(key, newClientId());
  try {
    return await fn();
  } finally {
    sendLocks.delete(key);
    sendClientIds.delete(key);
  }
}

function startJob(body, lockKey) {
  const client_id = body.client_id || (lockKey && sendClientIds.get(lockKey)) || newClientId();
  return api("/api/jobs", { method: "POST", json: { ...body, client_id } });
}

/* ---------- navegação: resposta atrasada de uma seção antiga não pinta por cima da atual ---------- */

let navSeq = 0;
const beginNav = () => ++navSeq;
const stillNav = (token) => token === navSeq;

/* ---------- rascunhos (localStorage, com try/catch) ---------- */

const DRAFT_PREFIX = "mesa.rascunho.";
const draftTimers = {};

function readDraft(key) {
  try {
    return localStorage.getItem(DRAFT_PREFIX + key) || "";
  } catch (error) {
    return "";
  }
}

function saveDraft(key, value) {
  clearTimeout(draftTimers[key]);
  draftTimers[key] = setTimeout(() => {
    try {
      if (value) localStorage.setItem(DRAFT_PREFIX + key, value);
      else localStorage.removeItem(DRAFT_PREFIX + key);
    } catch (error) {
      /* armazenamento bloqueado */
    }
  }, 400);
}

function clearDraft(key) {
  clearTimeout(draftTimers[key]);
  try {
    localStorage.removeItem(DRAFT_PREFIX + key);
  } catch (error) {
    /* armazenamento bloqueado */
  }
}

function keepDraft(textarea, key) {
  if (!textarea.value) textarea.value = readDraft(key);
  textarea.addEventListener("input", () => saveDraft(key, textarea.value));
}

async function copyText(text, trigger) {
  try {
    await navigator.clipboard.writeText(text);
  } catch (error) {
    const area = el("textarea");
    area.value = text;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    try {
      document.execCommand("copy");
    } catch (ignored) {
      /* sem cópia */
    }
    area.remove();
  }
  if (trigger) {
    const before = trigger.textContent;
    trigger.textContent = "Copiado";
    trigger.classList.add("is-done");
    setTimeout(() => {
      trigger.textContent = before;
      trigger.classList.remove("is-done");
    }, 1400);
  }
}

/* ---------- preferências ---------- */

const PREFS_KEY = "mesa.prefs";

function readPrefs() {
  try {
    return JSON.parse(localStorage.getItem(PREFS_KEY) || "{}") || {};
  } catch (error) {
    return {};
  }
}

function savePrefs() {
  const prefs = {
    mode,
    provider: $("#provider").value,
    model: $("#model").value,
    effort: $("#effort").value,
    first: $("#first").value,
    second: $("#second").value,
  };
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
  } catch (error) {
    /* armazenamento bloqueado */
  }
}

function setSelect(select, value) {
  if (value != null && [...select.options].some((option) => option.value === value)) select.value = value;
}

/* ---------- modelos ---------- */

const fallbackModels = {
  auto: [["", "eu escolho"]],
  cursor: [["grok-4.7", "Grok 4.7 · este chat"]],
  claude: [
    ["claude-haiku-5-5", "Haiku 5.5"],
    ["claude-sonnet-5-5", "Sonnet 5.5"],
    ["claude-opus-5-5", "Opus 5.5"],
    ["claude-fable-5-1", "Fable 5.1"],
  ],
  codex: [
    ["gpt-6-astra", "GPT-6-Astra"],
    ["gpt-6.1-sol", "GPT-6.1-Sol"],
    ["gpt-6-sol", "GPT-6-Sol"],
    ["gpt-6-luna", "GPT-6-Luna"],
  ],
};
const preferredModel = {
  claude: "claude-sonnet-5-5",
  codex: "gpt-6-astra",
  cursor: "grok-4.7",
};
let catalogs = null;

function modelOptions(provider) {
  const remote = catalogs && catalogs[provider];
  if (remote && remote.length) return remote.map((item) => [item.id, item.name]);
  return fallbackModels[provider] || [];
}

function fillModelSelect(select, provider, wanted) {
  const current = wanted ?? select.value;
  select.innerHTML = "";
  for (const [value, name] of modelOptions(provider)) {
    const option = el("option", "", name);
    option.value = value;
    select.appendChild(option);
  }
  const values = [...select.options].map((option) => option.value);
  if (values.includes(current)) select.value = current;
  else if (values.includes(preferredModel[provider])) select.value = preferredModel[provider];
}

function fillModels(wanted) {
  fillModelSelect($("#model"), $("#provider").value, wanted);
}

async function loadModels() {
  try {
    catalogs = await api("/api/models");
  } catch (error) {
    catalogs = null;
  }
}

/* ---------- estado das IAs ---------- */

const lamps = $("#lamps");

function renderLamps(providers) {
  const sig = JSON.stringify(providers.map((item) => [item.id, item.label, item.available, item.detail]));
  if (lamps.dataset.sig === sig) return; // nada mudou: não redesenha
  lamps.dataset.sig = sig;
  lamps.innerHTML = "";
  for (const item of providers) {
    // O Grok é opcional: sem ele, vira uma ficha cinza discreta, sem cara de erro.
    const opcional = item.id === "grok" && !item.available;
    const quebrada = !item.available && !opcional;
    const node = el("article", `lamp${opcional ? " is-opt" : ""}${quebrada ? " is-bad" : ""}`);
    node.title = item.detail || "";
    if (opcional) node.tabIndex = 0;
    const text = el("div");
    text.append(el("strong", "", item.label));
    if (opcional) text.append(el("span", "lamp-opt", "opcional"));
    if (quebrada) text.append(el("span", "lamp-detail", item.detail || "indisponível"));
    else text.append(el("span", "sr-only", ` ${item.detail || ""}`));
    node.append(el("div", `dot ${item.available ? "on" : ""}`), text);
    lamps.appendChild(node);
  }
}

async function loadStatus() {
  try {
    const data = await api("/api/status");
    renderLamps(data.providers || []);
  } catch (error) {
    delete lamps.dataset.sig;
    lamps.innerHTML = `<p class="err">${escapeHtml(error.message)}</p>`;
  }
}

/* ---------- markdown seguro ---------- */

function renderInline(escaped) {
  const keep = [];
  const stash = (html) => {
    keep.push(html);
    return `\u0001${keep.length - 1}\u0001`;
  };
  let text = escaped.replace(/`([^`\n]+)`/g, (match, code) => stash(`<code>${code}</code>`));
  text = text.replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, (match, label, url) =>
    stash(`<a href="${url}" target="_blank" rel="noopener noreferrer">${label}</a>`),
  );
  text = text.replace(/(^|[\s(])(https?:\/\/[^\s<)]+?)([.,;:!?]*)(?=$|[\s)<])/g, (match, lead, url, tail) =>
    `${lead}${stash(`<a href="${url}" target="_blank" rel="noopener noreferrer">${url}</a>`)}${tail}`,
  );
  text = text.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
  text = text.replace(/(^|[^*\w])\*(\S(?:[^*\n]*\S)?)\*(?!\w)/g, "$1<em>$2</em>");
  return text.replace(/\u0001(\d+)\u0001/g, (match, index) => keep[Number(index)]);
}

function renderMarkdown(source) {
  const blocks = [];
  const raw = String(source ?? "").replace(/\r\n?/g, "\n");
  const withBlocks = raw.replace(/```[^\n`]*\n?([\s\S]*?)(?:```|$)/g, (match, code) => {
    blocks.push(`<pre class="md-code"><code>${escapeHtml(code.replace(/\n$/, ""))}</code></pre>`);
    return `\n\u0000${blocks.length - 1}\u0000\n`;
  });
  const lines = escapeHtml(withBlocks).split("\n");
  const out = [];
  let paragraph = [];
  let list = null;

  const flushParagraph = () => {
    if (paragraph.length) out.push(`<p>${paragraph.map(renderInline).join("<br>")}</p>`);
    paragraph = [];
  };
  const flushList = () => {
    if (list) out.push(`<${list.tag}>${list.items.map((item) => `<li>${renderInline(item)}</li>`).join("")}</${list.tag}>`);
    list = null;
  };

  for (const line of lines) {
    const block = line.match(/^\u0000(\d+)\u0000$/);
    if (block) {
      flushParagraph();
      flushList();
      out.push(blocks[Number(block[1])]);
      continue;
    }
    if (!line.trim()) {
      flushParagraph();
      flushList();
      continue;
    }
    const heading = line.match(/^(#{1,4})\s+(.*)$/);
    if (heading) {
      flushParagraph();
      flushList();
      const level = heading[1].length + 2;
      out.push(`<h${level} class="md-h">${renderInline(heading[2])}</h${level}>`);
      continue;
    }
    const bullet = line.match(/^\s*[-*•]\s+(.*)$/);
    const number = line.match(/^\s*\d+[.)]\s+(.*)$/);
    if (bullet || number) {
      flushParagraph();
      const tag = bullet ? "ul" : "ol";
      if (!list || list.tag !== tag) {
        flushList();
        list = { tag, items: [] };
      }
      list.items.push((bullet || number)[1]);
      continue;
    }
    if (/^\s*(-{3,}|\*{3,})\s*$/.test(line)) {
      flushParagraph();
      flushList();
      out.push("<hr>");
      continue;
    }
    flushList();
    paragraph.push(line);
  }
  flushParagraph();
  flushList();
  return out.join("");
}

/* ---------- cartões de resposta ---------- */

const results = $("#results");

const EFFORT_OPTIONS = [
  ["", "padrão"],
  ["low", "baixo"],
  ["medium", "médio"],
  ["high", "alto"],
  ["xhigh", "muito alto"],
  ["max", "máximo"],
];

function effortSelect(value, className = "") {
  const select = el("select", className);
  select.setAttribute("aria-label", "Esforço");
  for (const [key, name] of EFFORT_OPTIONS) {
    const option = el("option", "", name);
    option.value = key;
    select.append(option);
  }
  setSelect(select, value || "");
  return select;
}

function modelSelect(provider, value, className = "") {
  const select = el("select", className);
  select.setAttribute("aria-label", `Modelo do ${label(provider)}`);
  fillModelSelect(select, provider, value || undefined);
  if (value && ![...select.options].some((option) => option.value === value)) {
    const option = el("option", "", value);
    option.value = value;
    select.prepend(option);
    select.value = value;
  }
  return select;
}

function readPart(key) {
  try {
    return JSON.parse(localStorage.getItem(key) || "{}") || {};
  } catch (error) {
    return {};
  }
}

function savePart(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch (error) {
    /* armazenamento bloqueado */
  }
}

function label(provider) {
  if (provider === "cursor") return "Cursor";
  if (provider === "codex" || provider === "gpt") return "Codex";
  if (provider === "grok" || provider === "xai") return "Grok";
  return "Claude";
}

function horaLibera(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
}

function assumiuNota(item) {
  const de = item && item.assumiu_de;
  if (!de || !de.provider) return null;
  const hora = horaLibera(de.libera_em);
  const note = el(
    "p",
    "assumiu",
    `${label(de.provider)} atingiu o limite${hora ? ` (libera às ${hora})` : ""} → ${label(item.provider)} assumiu`,
  );
  if (Array.isArray(de.avisos) && de.avisos.length) note.append(el("small", "", de.avisos.join(" ")));
  return note;
}

function title(op) {
  return (
    {
      conversa: "Conversa",
      council: "Juntas",
      chain: "Depois",
      dispatch: "Divisão",
      continuar: "Continuação",
      seguir: "Seguimento",
      orquestrar: "Equipe",
    }[op] || "Resposta"
  );
}

function previewImages(item) {
  const found = [...(item.images || [])];
  // Imagens que a IA produziu (inventário), mesmo em tentativas cortadas ou canceladas.
  for (const path of (item.inventario && item.inventario.imagens) || []) {
    found.push(`/api/previa?path=${encodeURIComponent(path)}`);
  }
  const text = item.text || "";
  const paths = text.match(/[A-Za-z]:\\(?:[^\\\r\n:*?"<>|]+\\)*[^\\\r\n:*?"<>|]+\.(?:png|jpe?g|webp|gif)/gi) || [];
  for (const path of paths) found.push(`/api/previa?path=${encodeURIComponent(path)}`);
  return [...new Set(found)];
}

function appendImages(card, item) {
  const sources = previewImages(item);
  const target = sources.length > 2 ? el("div", "gallery") : card;
  for (const src of sources) {
    const link = el("a");
    link.href = src;
    link.target = "_blank";
    link.rel = "noopener";
    const image = el("img");
    image.src = src;
    image.alt = "Imagem gerada";
    image.loading = "lazy";
    link.append(image);
    target.append(link);
  }
  if (target !== card) card.append(target);
}

function outputCard(item, opts = {}) {
  const card = el("article", "card");
  const header = el("header");
  const who = item.task_id ? `${label(item.provider)} · ${item.task_id}` : label(item.provider);
  const meta = [
    item.model,
    item.effort,
    item.ms != null ? clock(item.ms) : "",
    typeof item.cost_usd === "number" ? `US$ ${item.cost_usd.toFixed(4)}` : "",
  ]
    .filter(Boolean)
    .join(" · ");
  header.append(el("span", `who ${item.provider || ""}`, who));
  const right = el("span", "card-meta");
  right.append(el("span", "", meta));
  if (item.ok && item.text) {
    right.append(button("Copiar", (event) => copyText(item.text, event.currentTarget), "copy"));
  }
  header.append(right);
  card.append(header);
  const troca = assumiuNota(item);
  if (troca) card.append(troca);
  if (item.ok) {
    const body = el("div", "md");
    body.innerHTML = renderMarkdown(item.text || "");
    card.append(body);
    appendImages(card, item);
  } else {
    card.append(el("p", "err", item.error || "Erro sem detalhe."));
    // Parou no meio: mostra o que ela chegou a escrever e as imagens que já tinha gerado.
    if (item.text) {
      const partial = el("div", "md partial");
      partial.innerHTML = renderMarkdown(item.text);
      card.append(el("small", "partial-label", "Até onde chegou:"), partial);
    }
    appendImages(card, item);
    if (opts.onResume && (item.provider === "claude" || item.provider === "codex")) {
      const again = button(
        item.error === "Cancelado." || item.interrupted ? "Continuar de onde parou" : "Tentar de novo nesta conversa",
        () => opts.onResume(item.provider),
        "resume-btn",
      );
      card.append(again);
    }
  }
  return card;
}

/* ---------- fio: a tarefa vira uma conversa continuável ---------- */

const thread = {
  raiz: null,
  lastId: null,
  runs: [],
  job: null,
  watcher: null,
  ticker: null,
  baseMs: 0,
  baseAt: 0,
};

/* Imagens de uma tentativa que nenhuma resposta guardou (achadas pelo horário): a Mesa lembra delas. */
function extraGallery(extra) {
  const card = el("article", "card extra-gallery");
  const header = el("header");
  header.append(el("span", "who codex", "Codex · tentativa anterior"), el("span", "card-meta", `${(extra.imagens || []).length} imagens já feitas`));
  card.append(header, el("p", "partial-label", "A continuação reaproveita estas imagens em vez de gerar de novo."));
  const grid = el("div", "gallery");
  for (const path of extra.imagens || []) {
    const src = `/api/previa?path=${encodeURIComponent(path)}`;
    const link = el("a");
    link.href = src;
    link.target = "_blank";
    link.rel = "noopener";
    link.title = path;
    const image = el("img");
    image.src = src;
    image.alt = "Imagem já gerada";
    image.loading = "lazy";
    link.append(image);
    grid.append(link);
  }
  card.append(grid);
  return card;
}

function threadProviders(runs) {
  const found = [];
  for (const run of runs) {
    for (const item of run.outputs || []) {
      if ((item.provider === "claude" || item.provider === "codex") && !found.includes(item.provider)) {
        found.push(item.provider);
      }
    }
  }
  return found;
}

function stopThreadJob() {
  if (thread.watcher) thread.watcher.stop();
  thread.watcher = null;
  clearInterval(thread.ticker);
  thread.ticker = null;
}

async function openFio(runId, fallbackRun, opts = {}) {
  const token = beginNav();
  let runs;
  try {
    runs = (await api(`/api/history/${encodeURIComponent(runId)}/fio`)).runs || [];
  } catch (error) {
    if (fallbackRun && stillNav(token)) renderRun(fallbackRun);
    return;
  }
  if (!stillNav(token)) return; // a pessoa já foi para outra tela enquanto carregava
  if (!runs.length) {
    if (fallbackRun) renderRun(fallbackRun);
    return;
  }
  const keep = Boolean(opts.keepJob && thread.job && thread.job.status === "running" && thread.raiz === runs[0].id);
  renderFio(runs, { keepJob: keep });
  if (keep) followThreadJob(thread.job);
}

function renderFio(runs, { keepJob = false } = {}) {
  if (!keepJob) stopThreadJob();
  main.showing = false;
  thread.runs = runs;
  thread.raiz = runs[0].id;
  thread.lastId = runs[runs.length - 1].id;
  results.classList.remove("is-chat");
  results.innerHTML = "";
  const root = runs[0];
  results.append(el("h2", "", runs.length > 1 ? `${title(root.op)} · conversa` : title(root.op)));
  results.append(fixadasBox(runs));
  const onResume = (provider) => startSeguir("", provider);
  const ultimaEquipe = [...runs].reverse().find((run) => run.op === "orquestrar" && (run.plano || []).length);
  runs.forEach((run, index) => {
    const pedido = el("div", index === 0 ? "fio-ask" : "fio-ask is-me");
    pedido.append(...promptNodes(run.prompt || "", index === 0 ? "empty asked" : "fio-me"));
    if (run.prompt) pedido.append(button("📌 Fixar", () => fixar(run.prompt), "fix-btn"));
    results.append(pedido);
    for (const item of run.outputs || []) results.append(outputCard(item, { onResume }));
    if (run === ultimaEquipe) results.append(planoFeito(run));
    if (!(run.outputs || []).length) results.append(el("p", "empty", "Sem respostas guardadas."));
    const box = resumoBox(run);
    if (box) results.append(box);
    for (const extra of run.inventario_extra || []) results.append(extraGallery(extra));
  });
  const live = el("div", "fio-live");
  results.append(live);
  results.append(fioDock(runs));
  scrollResultsToEnd();
  if (!keepJob) reattachThread(root.id);
  syncAgentsContext();
  if (thread.refocus) {
    thread.refocus = false;
    const again = $(".fio-text", results);
    if (again && (document.activeElement === document.body || !document.activeElement)) again.focus({ preventScroll: true });
  }
}

// Reabrir uma conversa não pode esconder a IA que ainda está trabalhando nela.
async function reattachThread(raiz) {
  let job = thread.job && thread.job.status === "running" && thread.job.raiz === raiz ? thread.job : null;
  if (!job) {
    try {
      const data = await api("/api/jobs");
      job = (data.jobs || []).find((item) => item.status === "running" && item.kind === "seguir" && item.raiz === raiz) || null;
    } catch (error) {
      job = null;
    }
  }
  if (job && thread.raiz === raiz && $(".fio-live", results)) followThreadJob(job);
}

function showRunningJob(job) {
  activeRunId = job.kind === "seguir" && job.raiz != null ? job.raiz : null;
  $$("#history li").forEach((node) => node.classList.remove("is-on"));
  stopChatLive();
  if (job.kind === "seguir" && job.raiz != null) {
    openFio(job.raiz);
    return;
  }
  main.baseMs = job.elapsed_ms || 0;
  main.baseAt = Date.now();
  followMainJob(job);
}

/* ---------- instruções fixadas: valem para todas as etapas desta conversa ---------- */

function fixadasBox(runs) {
  const items = runs[0].fixadas || [];
  const box = el("section", "fixadas");
  const head = el("header");
  head.append(el("strong", "", "📌 Instruções fixadas"));
  head.append(el("small", "", items.length ? "valem em toda continuação desta conversa" : "nenhuma ainda. Fixe uma regra que não pode se perder"));
  box.append(head);
  if (items.length) {
    const list = el("ul");
    items.forEach((text, index) => {
      const li = el("li");
      li.append(el("span", "", text));
      li.append(
        button("×", () => salvarFixadas(items.filter((_, i) => i !== index)), "fix-del"),
      );
      list.append(li);
    });
    box.append(list);
  }
  const add = el("form", "fix-add");
  const input = el("input");
  input.placeholder = "Ex.: vídeo de no máximo 60 s, público infantil";
  input.setAttribute("aria-label", "Nova instrução fixada");
  const ok = el("button", "", "Fixar");
  ok.type = "submit";
  add.append(input, ok);
  add.addEventListener("submit", (event) => {
    event.preventDefault();
    const text = input.value.trim();
    if (text) salvarFixadas([...items, text]);
  });
  box.append(add);
  return box;
}

async function salvarFixadas(items) {
  const raiz = thread.raiz;
  if (raiz == null) return;
  await withSendLock("fixar", async () => {
    try {
      await api("/api/history/fixar", { method: "POST", json: { id: raiz, fixadas: items } });
      if (thread.raiz === raiz) await openFio(raiz, null, { keepJob: true });
    } catch (error) {
      toast(error.message);
    }
  });
}

function fixar(text) {
  const atuais = (thread.runs[0] && thread.runs[0].fixadas) || [];
  const limpo = String(text || "").trim().slice(0, 2000);
  if (!limpo || atuais.includes(limpo)) return;
  salvarFixadas([...atuais, limpo]);
}

/* ---------- equipe já terminada: refazer só uma etapa ---------- */

function planoFeito(run) {
  const box = el("section", "plano-feito");
  box.append(el("strong", "", "Etapas da equipe"));
  const list = el("ol", "plano-lista");
  for (const tarefa of run.plano || []) {
    const item = el("li", `tarefa ${tarefa.estado}`);
    const top = el("div", "tarefa-top");
    top.append(
      el("span", `tarefa-estado ${tarefa.estado}`, ESTADO_PLANO[tarefa.estado] || tarefa.estado),
      el("strong", "", `${tarefa.indice + 1}. ${tarefa.emoji ? `${tarefa.emoji} ` : ""}${tarefa.agente}`),
    );
    if (tarefa.refeita) top.append(el("small", "", `refeita ${tarefa.refeita}x`));
    item.append(top, el("span", "tarefa-titulo", tarefa.titulo));
    const ajuste = el("input", "tarefa-ajuste");
    ajuste.placeholder = "Ajuste opcional (ex.: mais curto)";
    ajuste.setAttribute("aria-label", `Ajuste para refazer ${tarefa.titulo}`);
    const redo = button(tarefa.estado === "desatualizada" ? "Refazer (desatualizada)" : "Refazer só esta etapa", () =>
      refazerEtapa(run, tarefa.indice, ajuste.value.trim(), redo),
    "tarefa-redo");
    const row = el("div", "tarefa-acoes");
    row.append(ajuste, redo);
    item.append(row);
    list.append(item);
  }
  box.append(list);
  box.append(
    el("small", "fio-note", "Refazer mantém as outras etapas como estão. As que dependem dela ficam marcadas como desatualizadas."),
  );
  return box;
}

async function refazerEtapa(run, indice, ajuste, trigger) {
  if (main.job && main.job.status === "running") {
    toast("Já tem uma tarefa rodando. Espere ou cancele.");
    return;
  }
  await withSendLock("orq", async () => {
    if (trigger) trigger.disabled = true;
    try {
      const data = await startJob({ kind: "refazer_etapa", run_id: run.id, indice, ajuste }, "orq");
      main.baseMs = 0;
      main.baseAt = Date.now();
      followMainJob(data.job);
    } catch (error) {
      if (trigger) trigger.disabled = false;
      toast(error.message);
    }
  });
}

/* ---------- contexto enviado: o que cada IA vai receber se continuar agora ---------- */

function contextoBox(getBody, url) {
  const box = el("details", "ctx-box");
  box.append(el("summary", "", "Contexto enviado"));
  const body = el("div", "ctx-body");
  body.append(el("small", "", "Abra para ver exatamente o que vai junto."));
  box.append(body);
  let timer = null;
  const refresh = async () => {
    if (!box.open) return;
    const payload = getBody();
    if (!payload) return;
    body.innerHTML = "";
    body.append(el("small", "", "Montando…"));
    try {
      const data = await api(url, { method: "POST", json: payload });
      body.innerHTML = "";
      const ias = data.ias || [{ ia: "", modo: "texto", texto: data.texto || "" }];
      for (const item of ias) {
        const part = el("div", "ctx-part");
        if (item.modo === "real") {
          part.append(
            el("strong", "", `${label(item.ia)} · conversa real`),
            el("small", "", "Ela já lembra da conversa. Só isto vai acrescentado ao seu pedido:"),
          );
          part.append(el("pre", "ctx-pre", item.acrescentado || "(nada além do seu pedido)"));
        } else {
          part.append(
            el("strong", "", `${item.ia ? `${label(item.ia)} · ` : ""}só texto · ${(item.texto || "").length.toLocaleString("pt-BR")} caracteres`),
            el("small", "", "Esta IA não guarda a conversa: recebe este texto inteiro."),
          );
          part.append(el("pre", "ctx-pre", item.texto || ""));
        }
        body.append(part);
      }
    } catch (error) {
      body.innerHTML = "";
      body.append(el("p", "err", error.message));
    }
  };
  box.addEventListener("toggle", refresh);
  box.refresh = () => {
    clearTimeout(timer);
    timer = setTimeout(refresh, 500);
  };
  return box;
}

function fioDock(runs) {
  const present = threadProviders(runs);
  const dock = el("form", "fio-dock");
  dock.autocomplete = "off";
  const head = el("div", "fio-dock-head");
  head.append(el("strong", "", "Continuar esta conversa"));
  const alvo = el("select", "fio-alvo");
  alvo.setAttribute("aria-label", "Quem responde");
  const options = [];
  if (present.length > 1) options.push(["todos", "Os dois"]);
  options.push(["claude", present.includes("claude") ? "Só Claude" : "Claude (entra agora)"]);
  options.push(["codex", present.includes("codex") ? "Só Codex" : "Codex (entra agora)"]);
  for (const [value, text] of options) {
    const option = el("option", "", text);
    option.value = value;
    alvo.append(option);
  }
  alvo.value = present.length > 1 ? "todos" : present[0] || "claude";
  head.append(alvo);
  const models = el("div", "fio-models");
  const paintModels = () => {
    models.innerHTML = "";
    const quem = alvo.value === "todos" ? present : [alvo.value];
    const saved = readPart(FIO_MODELS_KEY);
    for (const provider of quem) {
      const last = lastUsed(runs, provider);
      const pick = { ...(saved[provider] || {}), ...(last.model ? last : {}) };
      const row = el("div", "fio-model-row");
      row.dataset.provider = provider;
      row.append(
        el("span", `who ${provider}`, label(provider)),
        modelSelect(provider, pick.model, "fio-model"),
        effortSelect(pick.effort, "fio-effort"),
      );
      models.append(row);
    }
  };
  alvo.addEventListener("change", paintModels);
  paintModels();
  const text = el("textarea", "fio-text");
  text.rows = 3;
  text.placeholder = "Escreva para seguir daqui. Vazio = continuar de onde parou. Ctrl+Enter envia.";
  keepDraft(text, `fio.${runs[0].id}`);
  const ctx = contextoBox(() => ({ run_id: thread.lastId, prompt: text.value.trim(), alvo: alvo.value }), "/api/contexto");
  text.addEventListener("input", () => ctx.refresh());
  alvo.addEventListener("change", () => ctx.refresh());
  const actions = el("div", "fio-actions");
  const sendBtn = el("button", "fio-send", "Enviar");
  sendBtn.type = "submit";
  const stopBtn = button("Cancelar", async () => {
    if (!thread.job) return;
    stopBtn.disabled = true;
    stopBtn.textContent = "Cancelando…";
    try {
      await cancelJob(thread.job.id);
    } catch (error) {
      stopBtn.disabled = false;
      stopBtn.textContent = "Cancelar";
      toast(`Não consegui cancelar: ${error.message}`);
    }
  }, "fio-cancel hidden");
  const resumoBtn = resumoButton(() => thread.job, () => thread.watcher);
  resumoBtn.classList.add("fio-resumo", "hidden");
  const timer = el("span", "fio-clock");
  actions.append(sendBtn, stopBtn, resumoBtn, timer);
  const note = el("small", "fio-note", "Vai para a mesma conversa de cada IA e também aparece em Chats. Ctrl+Enter envia.");
  if (fioAttRaiz !== thread.raiz) {
    fioAtt.clear();
    fioAttRaiz = thread.raiz;
  }
  dock.append(head, models, text, fioAtt.root, actions, ctx, note);
  dock.addEventListener("submit", (event) => {
    event.preventDefault();
    startSeguir(text.value.trim(), alvo.value, fioModelos(dock), true);
  });
  text.addEventListener("keydown", (event) => {
    if (isCtrlEnter(event)) {
      event.preventDefault();
      if (sendLocks.has("fio")) return;
      dock.requestSubmit();
    }
  });
  return dock;
}

const FIO_MODELS_KEY = "mesa.fio.modelos";
const fioAtt = attachBox({ lockKey: "fio-att" });
let fioAttRaiz = null;

/* Modelo e esforço que aquela IA usou por último neste fio. */
function lastUsed(runs, provider) {
  for (const run of [...(runs || [])].reverse()) {
    for (const item of [...(run.outputs || [])].reverse()) {
      if (item.provider === provider && item.model && item.model !== "cursor") {
        return { model: item.model, effort: item.effort || "" };
      }
    }
  }
  return {};
}

function fioModelos(dock) {
  const modelos = {};
  const saved = readPart(FIO_MODELS_KEY);
  for (const row of $$(".fio-model-row", dock)) {
    const choice = { model: $(".fio-model", row).value, effort: $(".fio-effort", row).value };
    modelos[row.dataset.provider] = choice;
    saved[row.dataset.provider] = choice;
  }
  savePart(FIO_MODELS_KEY, saved);
  return modelos;
}

function threadBusy(on) {
  const dock = $(".fio-dock", results);
  if (!dock) return;
  $(".fio-send", dock).disabled = on;
  $(".fio-alvo", dock).disabled = on;
  $$(".fio-models select", dock).forEach((item) => {
    item.disabled = on;
  });
  const resumoBtn = $(".fio-resumo", dock);
  if (resumoBtn) {
    resumoBtn.classList.toggle("hidden", !on);
    syncResumoButton(resumoBtn, thread.job);
  }
  const stopBtn = $(".fio-cancel", dock);
  stopBtn.classList.toggle("hidden", !on);
  stopBtn.disabled = false;
  stopBtn.textContent = "Cancelar";
  $$(".resume-btn", results).forEach((item) => {
    item.disabled = on;
  });
  clearInterval(thread.ticker);
  const timer = $(".fio-clock", dock);
  if (on) {
    const paint = () => {
      if (document.hidden) return;
      timer.textContent = `Rodando… ${clock(thread.baseMs + (thread.baseAt ? Date.now() - thread.baseAt : 0))}`;
    };
    paint();
    thread.ticker = setInterval(paint, 1000);
  } else {
    timer.textContent = "";
  }
}

function startSeguir(prompt, alvo, modelos, comAnexos = false) {
  return withSendLock("fio", async () => {
    if (thread.job && thread.job.status === "running" && thread.job.raiz === thread.raiz) return;
    if (!thread.lastId) return;
    const raiz = thread.raiz;
    const dock = $(".fio-dock", results);
    if (!modelos) modelos = dock ? fioModelos(dock) : undefined;
    const sendBtn = dock && $(".fio-send", dock);
    if (sendBtn) sendBtn.disabled = true;
    let data;
    try {
      const anexos = comAnexos ? await fioAtt.upload() : [];
      const body = { kind: "seguir", run_id: thread.lastId, prompt, alvo, modelos };
      if (anexos.length) body.anexos = anexos;
      data = await startJob(body, "fio");
      if (anexos.length) fioAtt.clear();
    } catch (error) {
      if (sendBtn) sendBtn.disabled = false;
      const live = $(".fio-live", results);
      if (live) live.append(el("p", "err", error.message));
      return;
    }
    clearDraft(`fio.${raiz}`);
    const text = $(".fio-text", results);
    if (text) {
      text.value = "";
      if (document.activeElement === text || document.activeElement === document.body) thread.refocus = true;
      text.focus({ preventScroll: true });
    }
    followThreadJob(data.job);
  });
}

function followThreadJob(job) {
  stopThreadJob();
  thread.job = job;
  const live = $(".fio-live", results);
  if (!live) return;
  live.innerHTML = "";
  live.append(...promptNodes(job.prompt || "", "fio-me"));
  const pending = pendingCard();
  live.append(pending);
  scrollResultsToEnd();
  let shown = 0;
  thread.baseMs = job.elapsed_ms || 0;
  thread.baseAt = Date.now();
  threadBusy(job.status === "running");
  thread.watcher = watchJob(
    job,
    (current) => {
      thread.job = current;
      thread.baseMs = current.elapsed_ms || 0;
      thread.baseAt = Date.now();
      const outputs = current.outputs || [];
      for (; shown < outputs.length; shown += 1) live.insertBefore(outputCard(outputs[shown]), pending);
      paintResumo(live, current, pending);
      syncResumoButton($(".fio-resumo", results), current);
    },
    async (current) => {
      thread.job = current;
      thread.watcher = null;
      threadBusy(false);
      pending.remove();
      if (current.error) live.append(el("p", "err note", current.error));
      const anchor = current.raiz || (current.run && current.run.id) || thread.raiz;
      if (current.run && current.run.id != null) activeRunId = current.run.id;
      await loadHistory();
      if (anchor != null) await openFio(anchor);
      // Parou no meio: o resumo automático chega depois; reabre o fio quando ele estiver pronto.
      waitResumo(current, () => {
        if (thread.raiz === anchor && !main.showing) openFio(anchor);
      });
    },
  );
}

function resultsHeader(op, prompt) {
  results.classList.remove("is-chat");
  results.innerHTML = "";
  results.append(el("h2", "", title(op)));
  results.append(...promptNodes(prompt || "", "empty asked"));
}

function renderRun(run) {
  resultsHeader(run.op || run.kind, run.prompt);
  for (const item of run.outputs || []) results.append(outputCard(item));
  if (!(run.outputs || []).length) results.append(el("p", "empty", "Sem respostas guardadas."));
}

/* ---------- jobs ---------- */

/*
 * Acompanha um job. onUpdate a cada consulta; onDone uma vez quando ele para.
 * Depois de parar, continua consultando enquanto o resumo estiver "gerando" e chama onResumo quando ele chega.
 */
function watchJob(job, onUpdate, onDone, onResumo) {
  let stopped = false;
  let finished = false;
  let timer = null;
  let failures = 0;
  const finish = (current) => {
    if (finished) return;
    finished = true;
    onDone(current);
  };
  const keepGoing = (current) =>
    current.status === "running" || current.ended === false || current.resumo_estado === "gerando";
  const tick = async () => {
    if (stopped) return;
    try {
      const data = await api(`/api/jobs/${encodeURIComponent(job.id)}`);
      failures = 0;
      const before = job;
      job = data.job;
      if (!finished) onUpdate(job, null);
      // "cancelled" chega antes do fim de verdade: espera o job terminar (run salvo) para fechar.
      if (job.status !== "running" && job.ended !== false) finish(job);
      if (finished && before.resumo_estado === "gerando" && job.resumo_estado !== "gerando" && onResumo) onResumo(job);
      if (!keepGoing(job)) {
        stopped = true;
        return;
      }
    } catch (error) {
      failures += 1;
      if (error.status === 404 || failures >= 30) {
        stopped = true;
        finish({ ...job, status: "error", error: error.status === 404 ? "A Mesa perdeu este trabalho (foi reiniciada?)." : error.message });
        return;
      }
      if (!finished) onUpdate(job, error);
    }
    const wait = failures ? Math.min(5000, 1000 * failures) : finished ? 2000 : 1000;
    timer = setTimeout(tick, document.hidden ? Math.max(wait, 5000) : wait);
  };
  onUpdate(job, null);
  if (job.status !== "running" && job.ended !== false) finish(job);
  if (keepGoing(job)) timer = setTimeout(tick, 1000);
  else stopped = true;
  return {
    stop() {
      stopped = true;
      clearTimeout(timer);
    },
    // Botão Resumo depois que o job já parou: volta a consultar até o resumo chegar.
    poke(current) {
      if (current) job = current;
      if (!stopped) return;
      stopped = false;
      timer = setTimeout(tick, 1000);
    },
  };
}

/* ---------- resumo "Feito / Faltando / Arquivos" ---------- */

function waitResumo(job, onReady) {
  if (!job || job.resumo_estado !== "gerando") return;
  let tries = 0;
  const tick = async () => {
    tries += 1;
    try {
      const data = await api(`/api/jobs/${encodeURIComponent(job.id)}`);
      if (data.job.resumo_estado === "gerando" && tries < 90) {
        setTimeout(tick, 2000);
        return;
      }
      onReady(data.job);
    } catch (error) {
      /* job esquecido: o resumo fica no histórico */
    }
  };
  setTimeout(tick, 2000);
}

function resumoBox(source) {
  if (!source || (!source.resumo && source.resumo_estado !== "gerando")) return null;
  const box = el("section", "resumo-box");
  const gerando = source.resumo_estado === "gerando";
  let head = "Resumo do que foi feito";
  if (source.resumo_em) head += ` · resumo de ${localWhen(source.resumo_em)}`;
  if (gerando) head = source.resumo ? `${head} · atualizando…` : "Gerando resumo…";
  box.append(el("header", gerando ? "is-busy" : "", head));
  if (source.resumo) {
    const body = el("div", "md");
    body.innerHTML = renderMarkdown(source.resumo);
    box.append(body);
  }
  return box;
}

/* Troca a caixa de resumo dentro de `container` (antes de `before`, se houver). */
function paintResumo(container, source, before) {
  if (!container) return;
  const old = $(":scope > .resumo-box", container);
  const box = resumoBox(source);
  if (!box) {
    if (old) old.remove();
    return;
  }
  const sig = `${source.resumo_estado}|${source.resumo_em}|${(source.resumo || "").length}`;
  if (old && old.dataset.sig === sig) return; // igual ao que já está na tela
  box.dataset.sig = sig;
  if (old) old.replaceWith(box);
  else if (before && before.parentElement === container) container.insertBefore(box, before);
  else container.append(box);
}

function resumoButton(getJob, getWatcher) {
  const btn = button("Resumo", () => {
    const job = getJob();
    if (!job || btn.disabled) return;
    withSendLock(`resumo.${job.id}`, async () => {
      btn.disabled = true;
      btn.textContent = "Resumindo…";
      try {
        const data = await api(`/api/jobs/${encodeURIComponent(job.id)}/resumo`, { method: "POST", json: {} });
        const watcher = getWatcher && getWatcher();
        if (watcher && watcher.poke) watcher.poke(data.job);
      } catch (error) {
        btn.disabled = false;
        btn.textContent = "Resumo";
        toast(error.message);
      }
    });
  }, "resumo-btn");
  btn.title = "O que já foi feito e o que falta, sem parar a IA";
  return btn;
}

function syncResumoButton(btn, job) {
  if (!btn) return;
  const gerando = job && job.resumo_estado === "gerando";
  btn.disabled = Boolean(gerando);
  btn.textContent = gerando ? "Resumindo…" : "Resumo";
}

function ultimoResumo(runs) {
  for (const run of [...(runs || [])].reverse()) if (run.resumo) return run.resumo;
  return "";
}


async function cancelJob(id) {
  return api(`/api/jobs/${encodeURIComponent(id)}/cancel`, { method: "POST", json: {} });
}

/* ---------- job principal (painel de respostas) ---------- */

const form = $("#composer");
const promptBox = $("#prompt");
const wait = $("#wait");
const send = $("#send");
const cancelButton = $("#cancel");
const resumoMainButton = resumoButton(() => main.job, () => main.watcher);
resumoMainButton.id = "resumo-main";
resumoMainButton.classList.add("hidden");
cancelButton.after(resumoMainButton);

const main = {
  job: null,
  watcher: null,
  shown: 0,
  showing: false,
  baseMs: 0,
  baseAt: 0,
  ticker: null,
  pending: null,
};

function setBusy(on) {
  send.disabled = on;
  resumoMainButton.classList.toggle("hidden", !on);
  syncResumoButton(resumoMainButton, main.job);
  cancelButton.classList.toggle("hidden", !on);
  cancelButton.disabled = false;
  cancelButton.textContent = "Cancelar";
  wait.classList.toggle("hidden", !on);
  clearInterval(main.ticker);
  if (on) {
    updateClock();
    main.ticker = setInterval(updateClock, 1000);
  }
}

function updateClock(note) {
  if (document.hidden && !note) return;
  const elapsed = main.baseMs + (main.baseAt ? Date.now() - main.baseAt : 0);
  const away = !main.showing && main.job && main.job.status === "running";
  wait.classList.toggle("is-link", Boolean(away));
  wait.tabIndex = away ? 0 : -1;
  if (away) wait.setAttribute("role", "button");
  else wait.removeAttribute("role");
  wait.textContent = `${note || "Rodando…"} ${clock(elapsed)}${away ? " · clique para ver" : ""}`;
}

// Saiu da tela da tarefa? Clicar no cronômetro volta para ela, com o que já chegou.
wait.addEventListener("click", () => {
  if (main.job && main.job.status === "running" && !main.showing) followMainJob(main.job);
});
wait.addEventListener("keydown", (event) => {
  if ((event.key === "Enter" || event.key === " ") && wait.classList.contains("is-link")) {
    event.preventDefault();
    wait.click();
  }
});

function pendingCard() {
  const card = el("article", "card pending");
  card.append(el("p", "pending-line", "Trabalhando…"));
  return card;
}

function showJobView(job) {
  beginNav();
  main.showing = true;
  thread.raiz = null;
  setTimeout(syncAgentsContext, 0);
  main.shown = 0;
  resultsHeader(job.kind, job.prompt);
  main.pending = pendingCard();
  results.append(main.pending);
  markHouse(null);
}

function paintJob(job) {
  syncResumoButton(resumoMainButton, job);
  if (job.kind === "orquestrar" || job.kind === "refazer_etapa") paintPlano(job);
  if (!main.showing) return;
  const outputs = job.outputs || [];
  for (; main.shown < outputs.length; main.shown += 1) {
    results.insertBefore(outputCard(outputs[main.shown]), main.pending);
  }
  paintResumo(results, job, main.pending);
  if (job.status !== "running" && main.pending) {
    main.pending.remove();
    main.pending = null;
    if (job.status === "cancelled") results.append(el("p", "empty note", "Cancelado."));
    else if (job.error) results.append(el("p", "err note", job.error));
    else if (!outputs.length) results.append(el("p", "empty note", "Terminou sem resposta."));
  }
}

function followMainJob(job) {
  if (main.watcher) main.watcher.stop();
  stopThreadJob();
  main.job = job;
  showJobView(job);
  setBusy(job.status === "running");
  main.watcher = watchJob(
    job,
    (current, error) => {
      main.job = current;
      main.baseMs = current.elapsed_ms || 0;
      main.baseAt = Date.now();
      paintJob(current);
      updateClock(error ? "Sem resposta da Mesa, tentando…" : undefined);
    },
    async (current) => {
      main.job = current;
      paintJob(current);
      setBusy(false);
      main.watcher = null;
      if (current.run && current.run.id != null) activeRunId = current.run.id;
      await loadHistory();
      // A tarefa vira conversa: mostra o campo "Continuar esta conversa" embaixo.
      if (current.run && current.run.id != null && main.showing) await openFio(current.run.id);
    },
    (current) => {
      // O resumo automático (parou no meio) chegou: reabre o fio para ele aparecer.
      const runId = current.run && current.run.id;
      if (current.kind === "orquestrar" || current.kind === "refazer_etapa") paintPlano(current);
      if (runId != null && activeRunId === runId && !main.showing) openFio(runId);
    },
  );
}

cancelButton.addEventListener("click", async () => {
  if (!main.job) return;
  cancelButton.disabled = true;
  cancelButton.textContent = "Cancelando…";
  try {
    await cancelJob(main.job.id);
  } catch (error) {
    cancelButton.disabled = false;
    cancelButton.textContent = "Cancelar";
    wait.textContent = error.message;
  }
});

/* ---------- modos ---------- */

const modeHelp = {
  ask: "Uma IA responde o pedido.",
  conversa: "Eu abro a pauta. Claude e Codex discutem e entregam uma versão só.",
  council: "Claude e Codex respondem o mesmo pedido ao mesmo tempo. Você vê as duas respostas.",
  chain: "A primeira faz o trabalho. A segunda recebe esse resultado e continua.",
};
let mode = "ask";

function setMode(next) {
  if (!modeHelp[next]) next = "ask";
  mode = next;
  $$(".mode").forEach((item) => {
    const on = item.dataset.mode === next;
    item.classList.toggle("is-on", on);
    item.setAttribute("aria-selected", String(on));
    item.tabIndex = on ? 0 : -1;
  });
  $("#mode-help").setAttribute("aria-labelledby", `mode-${next}`);
  $("#ask-row").classList.toggle("hidden", next !== "ask");
  $("#chain-row").classList.toggle("hidden", next !== "chain");
  $("#mode-help").textContent = modeHelp[next];
  if (typeof scheduleRota === "function") scheduleRota();
}

$$(".mode").forEach((item) => {
  item.addEventListener("click", () => {
    setMode(item.dataset.mode);
    savePrefs();
  });
  item.addEventListener("keydown", (event) => {
    const all = $$(".mode");
    const at = all.indexOf(item);
    let to = -1;
    if (event.key === "ArrowRight" || event.key === "ArrowDown") to = (at + 1) % all.length;
    else if (event.key === "ArrowLeft" || event.key === "ArrowUp") to = (at - 1 + all.length) % all.length;
    else if (event.key === "Home") to = 0;
    else if (event.key === "End") to = all.length - 1;
    if (to < 0) return;
    event.preventDefault();
    setMode(all[to].dataset.mode);
    savePrefs();
    all[to].focus();
  });
});

/* ---------- anexos (imagem, áudio, documento, texto, código, vídeo) ---------- */

const ATT_EXT = {
  imagem: ["png", "jpg", "jpeg", "webp", "gif"],
  "áudio": ["mp3", "wav", "m4a", "ogg", "flac"],
  "vídeo": ["mp4", "mov", "mkv", "webm", "avi", "m4v"],
  documento: ["pdf", "docx", "xlsx", "pptx"],
  texto: ["txt", "md", "srt", "vtt", "csv", "json"],
  "código": ["py", "js", "ts", "html", "css", "lua"],
};
const ATT_BLOCKED = ["exe", "dll", "bat", "cmd", "ps1", "psm1", "vbs", "vbe", "msi", "lnk", "scr", "com", "pif", "jar", "hta", "wsf", "wsh", "reg", "cpl", "msc", "sys", "sh", "apk", "url"];
const ATT_ICON = { imagem: "🖼️", "áudio": "🎵", "vídeo": "🎬", documento: "📄", texto: "📝", "código": "💻" };
const ATT_DOC_ICON = { pdf: "📕", xlsx: "📊", pptx: "📽️", docx: "📘" };
const ATT_SNIPPET = ["txt", "md", "srt", "vtt"];
const ATT_VIDEO_LIMIT = 4 * 1024 ** 3;
const ATT_LIMIT = 200 * 1024 ** 2;

function attInfo(name) {
  const ext = (String(name).split(".").pop() || "").toLowerCase();
  for (const [kind, list] of Object.entries(ATT_EXT)) if (list.includes(ext)) return { kind, ext };
  return { kind: null, ext };
}

function attIcon(kind, ext) {
  return (kind === "documento" && ATT_DOC_ICON[ext]) || ATT_ICON[kind] || "📎";
}

function sizeText(bytes) {
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(2)} GB`;
  if (bytes >= 1e6) return `${(bytes / 1e6).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1e3))} KB`;
}

function durText(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return "";
  const total = Math.round(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

/* Prévia maior (diálogo nativo: Esc e clique fora fecham, e a reprodução para). */
function attPreview(kind, url, name) {
  let dlg = document.getElementById("att-dialog");
  if (!dlg) {
    dlg = document.createElement("dialog");
    dlg.id = "att-dialog";
    dlg.setAttribute("aria-label", "Prévia do anexo");
    const head = el("div", "att-dlg-head");
    head.append(el("strong", "att-dlg-name"));
    const close = button("✕", () => dlg.close(), "att-dlg-close");
    close.setAttribute("aria-label", "Fechar prévia");
    head.append(close);
    dlg.append(head, el("div", "att-stage"));
    dlg.addEventListener("close", () => {
      $(".att-stage", dlg).innerHTML = "";
    });
    dlg.addEventListener("click", (event) => {
      if (event.target === dlg) dlg.close();
    });
    dlg.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      dlg.close();
    });
    document.body.append(dlg);
  }
  $(".att-dlg-name", dlg).textContent = name;
  const stage = $(".att-stage", dlg);
  stage.innerHTML = "";
  let media;
  if (kind === "imagem") {
    media = document.createElement("img");
    media.alt = name;
  } else {
    media = document.createElement(kind === "vídeo" ? "video" : "audio");
    media.controls = true;
    if (kind === "vídeo") media.playsInline = true;
  }
  media.src = url;
  stage.append(media);
  if (typeof dlg.showModal === "function") dlg.showModal();
  else dlg.setAttribute("open", "");
  const close = $(".att-dlg-close", dlg);
  if (close) close.focus();
}

const ATT_PREVIEWABLE = new Set(["imagem", "vídeo", "áudio"]);

/* Miniatura de ~68 px. Fonte: um File (url = objectURL, no próprio navegador) ou um arquivo já enviado (url = /api/midia). */
function attThumb({ kind, ext, name, url, file }) {
  const canPreview = ATT_PREVIEWABLE.has(kind) && url;
  const box = el("button", `att-thumb att-k-${kind === "áudio" ? "audio" : kind === "vídeo" ? "video" : kind === "código" ? "codigo" : kind}`);
  box.type = "button";
  box.disabled = !canPreview;
  box.title = canPreview ? "Ver maior" : name;
  box.setAttribute("aria-label", canPreview ? `Ver maior: ${name}` : name);
  let settled = false;
  const icon = (note) => {
    if (settled) return;
    settled = true;
    box.classList.add("is-icon");
    box.querySelectorAll("img,canvas,video").forEach((node) => node.remove());
    const ico = el("span", "att-ico", attIcon(kind, ext));
    box.prepend(ico);
    if (!box.querySelector(".att-ext")) box.append(el("span", "att-ext", ext.toUpperCase()));
    if (note) box.append(note);
  };
  const badge = (text) => {
    if (!text) return;
    let node = box.querySelector(".att-dur");
    if (!node) {
      node = el("span", "att-dur");
      box.append(node);
    }
    node.textContent = text;
  };
  if (kind === "imagem" && url) {
    const img = document.createElement("img");
    img.alt = "";
    img.loading = "lazy";
    img.addEventListener("error", () => icon());
    img.src = url;
    box.append(img);
  } else if (kind === "vídeo" && url) {
    const video = document.createElement("video");
    video.muted = true;
    video.preload = "metadata";
    video.playsInline = true;
    video.className = "att-vid";
    let drawn = false;
    const draw = () => {
      if (drawn || !video.videoWidth) return;
      drawn = true;
      const canvas = document.createElement("canvas");
      canvas.width = 144;
      canvas.height = 144;
      const ctx = canvas.getContext("2d");
      const scale = Math.max(144 / video.videoWidth, 144 / video.videoHeight);
      const w = video.videoWidth * scale;
      const h = video.videoHeight * scale;
      try {
        ctx.drawImage(video, (144 - w) / 2, (144 - h) / 2, w, h);
        box.prepend(canvas);
        video.remove();
        settled = true;
      } catch (error) {
        icon();
      }
    };
    video.addEventListener("loadedmetadata", () => {
      badge(durText(video.duration));
      const at = Math.min(1, (video.duration || 0) * 0.1);
      if (at > 0) {
        try {
          video.currentTime = at;
        } catch (error) {
          /* fica no quadro 0 */
        }
      }
    });
    video.addEventListener("seeked", draw);
    video.addEventListener("loadeddata", () => setTimeout(draw, 700));
    video.addEventListener("error", () => icon());
    setTimeout(() => {
      if (!drawn) icon();
    }, 5000);
    video.src = url;
    box.append(video, el("span", "att-play", "▶"));
  } else if (kind === "áudio" && url) {
    icon();
    const audio = document.createElement("audio");
    audio.preload = "metadata";
    audio.addEventListener("loadedmetadata", () => badge(durText(audio.duration)));
    audio.src = url;
  } else if (kind === "texto" && file && ATT_SNIPPET.includes(ext)) {
    icon();
    file
      .slice(0, 600)
      .text()
      .then((text) => {
        const lines = text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean).slice(0, 3);
        if (!lines.length) return;
        const snip = el("span", "att-snip", lines.join("\n"));
        box.append(snip);
        box.classList.add("has-snip");
      })
      .catch(() => {});
  } else {
    icon();
  }
  if (canPreview) box.addEventListener("click", () => attPreview(kind, url, name));
  return box;
}

/* Um bloco de anexar: botão, arrastar e soltar, e cartões com miniatura/progresso/Tirar/Reenviar.
 * Usado no pedido principal, em "Continuar esta conversa" e em "Orquestrar". */
function attachBox({ hint = "", lockKey = "att" } = {}) {
  const root = el("div", "att-box");
  const drop = el("label", "clip-drop");
  const input = document.createElement("input");
  input.type = "file";
  input.multiple = true;
  input.setAttribute("aria-label", "Anexar arquivos");
  drop.append(input, el("span", "clip-btn", "Anexar"), el("span", "clip-or", "ou solte qualquer arquivo aqui, ou cole (Ctrl+V)"));
  const list = el("ul", "att-list");
  root.append(drop, list);
  if (hint) root.append(el("small", "att-hint", hint));
  const files = [];
  const keyOf = (file) => `${file.name}:${file.size}:${file.lastModified}`;

  const release = (file) => {
    if (file._url) {
      URL.revokeObjectURL(file._url);
      file._url = null;
    }
    file._thumb = null;
  };

  const retry = (file) => {
    file._erro = "";
    render();
    withSendLock(`${lockKey}.${keyOf(file)}`, async () => {
      try {
        file._saved = await uploadOne(file, (fraction) => {
          if (file._bar) file._bar.style.width = `${Math.round(fraction * 100)}%`;
        });
        file._erro = "";
      } catch (error) {
        file._erro = error.message;
      }
      render();
    });
  };

  function render() {
    list.innerHTML = "";
    for (const file of files) {
      const { kind, ext } = file._info;
      if (!file._thumb) {
        file._url = URL.createObjectURL(file);
        file._thumb = attThumb({ kind, ext, name: file.name, url: file._url, file });
      }
      const item = el("li", `att${file._erro ? " is-bad" : file._saved ? " is-ok" : ""}`);
      const info = el("div", "att-info");
      info.append(
        el("strong", "att-name", `${file._saved ? "✓ " : file._erro ? "✗ " : ""}${file.name}`),
        el("small", "att-meta", `${kind} · ${sizeText(file.size)}`),
      );
      const bar = el("span", "clip-bar");
      const fill = el("i");
      if (file._saved) fill.style.width = "100%";
      bar.append(fill);
      file._bar = fill;
      info.append(bar);
      if (file._erro) {
        info.append(el("small", "clip-err", file._erro));
      } else if (file._saved && file._saved.repetido) {
        info.append(el("small", "clip-note", "Já estava na Mesa: reaproveitado, sem cópia nova."));
      }
      const acts = el("div", "att-acts");
      if (file._erro) acts.append(button("Reenviar só este", () => retry(file), "clip-retry"));
      const remove = button("Tirar", () => {
        const index = files.indexOf(file);
        if (index >= 0) files.splice(index, 1);
        release(file);
        render();
      });
      remove.setAttribute("aria-label", `Tirar ${file.name}`);
      acts.append(remove);
      info.append(acts);
      item.append(file._thumb, info);
      list.append(item);
    }
  }

  function add(picked) {
    for (const file of picked) {
      const info = attInfo(file.name);
      if (ATT_BLOCKED.includes(info.ext)) {
        toast(`“${file.name}” é um programa ou script: a Mesa não aceita.`);
        continue;
      }
      if (!info.kind) {
        toast(`“${file.name}” não é de um tipo aceito (imagem, áudio, vídeo, pdf/docx/xlsx/pptx, texto ou código).`);
        continue;
      }
      if (file.size <= 0) {
        toast(`“${file.name}” está vazio.`);
        continue;
      }
      if (file.size > (info.kind === "vídeo" ? ATT_VIDEO_LIMIT : ATT_LIMIT)) {
        toast(`“${file.name}” passa do limite (${info.kind === "vídeo" ? "4 GB" : "200 MB"}).`);
        continue;
      }
      if (files.length >= 20) {
        toast("No máximo 20 anexos por pedido.");
        break;
      }
      if (files.some((item) => keyOf(item) === keyOf(file))) continue;
      file._info = info;
      files.push(file);
    }
    render();
  }

  input.addEventListener("change", () => {
    const picked = [...input.files];
    input.value = "";
    add(picked);
  });
  const hasFiles = (event) => event.dataTransfer && [...(event.dataTransfer.types || [])].includes("Files");
  for (const zone of [drop, list]) {
    zone.addEventListener("dragover", (event) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      drop.classList.add("is-over");
    });
    zone.addEventListener("dragleave", () => drop.classList.remove("is-over"));
    zone.addEventListener("drop", (event) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      event.stopPropagation();
      drop.classList.remove("is-over");
      add([...event.dataTransfer.files]);
    });
  }

  /* Sobe o que ainda não subiu. Se um falhar, os outros continuam; o que falhou mostra o motivo
   * e o botão "Reenviar só este" (o que já subiu não sobe de novo). Devolve os caminhos. */
  async function upload(status) {
    if (!files.length) return [];
    const falhas = [];
    for (const [index, file] of files.entries()) {
      if (file._saved) continue;
      const onProgress = (fraction) => {
        const percent = Math.round(fraction * 100);
        if (file._bar) file._bar.style.width = `${percent}%`;
        if (status) status(`Enviando anexo ${index + 1}/${files.length}… ${percent}%`);
      };
      onProgress(0);
      try {
        file._saved = await uploadOne(file, onProgress);
        file._erro = "";
      } catch (error) {
        file._erro = error.message;
        falhas.push(file.name);
      }
    }
    render();
    if (falhas.length) {
      throw new Error(
        falhas.length === 1
          ? `O anexo “${falhas[0]}” não subiu. Veja o motivo na lista e reenvie só ele.`
          : `${falhas.length} anexos não subiram (${falhas.join(", ")}). Reenvie só esses na lista.`,
      );
    }
    return files.map((file) => file._saved.path);
  }

  function clear() {
    for (const file of files) release(file);
    files.length = 0;
    render();
  }

  /* Colar (Ctrl+V): nomeia imagem sem nome, evita duplicar a mesma colagem e passa pela mesma validação. */
  let lastPaste = { sig: "", at: 0 };
  function addPasted(picked) {
    const now = Date.now();
    const fresh = [];
    for (const file of picked) {
      const sig = `${file.size}:${file.type}`;
      if (sig === lastPaste.sig && now - lastPaste.at < 1000) continue;
      lastPaste = { sig, at: now };
      let named = file;
      if (!file.name || /^image\.\w+$/i.test(file.name)) {
        const ext = ({ "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif" })[file.type] || "png";
        const d = new Date();
        const p2 = (n) => String(n).padStart(2, "0");
        const stamp = `${d.getFullYear()}${p2(d.getMonth() + 1)}${p2(d.getDate())}-${p2(d.getHours())}${p2(d.getMinutes())}${p2(d.getSeconds())}`;
        let name = `colado-${stamp}.${ext}`;
        for (let n = 2; files.some((item) => item.name === name) || fresh.some((item) => item.name === name); n++) {
          name = `colado-${stamp}-${n}.${ext}`;
        }
        named = new File([file], name, { type: file.type || "image/png", lastModified: now });
      }
      fresh.push(named);
    }
    if (!fresh.length) return;
    const before = files.length;
    add(fresh);
    if (files.length > before && fresh.every((file) => /^image\//.test(file.type))) {
      toast("Imagem colada", { bad: false, ms: 2500 });
    }
  }

  return { root, files, add, addPasted, upload, clear, render };
}

/* Soltar um arquivo fora da área não pode abrir o arquivo no lugar da Mesa. */
(() => {
  const hasFiles = (event) => event.dataTransfer && [...(event.dataTransfer.types || [])].includes("Files");
  window.addEventListener("dragover", (event) => {
    if (hasFiles(event)) event.preventDefault();
  });
  window.addEventListener("drop", (event) => {
    if (hasFiles(event)) event.preventDefault();
  });
})();

const mainAttach = attachBox({ hint: "Foto, vídeo, áudio, PDF, texto ou código." });
$("#clip-field").append(mainAttach.root);

/* Ctrl+V com arquivo/imagem na área de transferência: vai para o anexo da área onde a pessoa está. */
document.addEventListener("paste", (event) => {
  const data = event.clipboardData;
  if (!data) return;
  let picked = [...(data.items || [])].filter((item) => item.kind === "file").map((item) => item.getAsFile()).filter(Boolean);
  if (!picked.length) picked = [...(data.files || [])];
  if (!picked.length) return;
  const shown = (box) => box && box.root.isConnected && box.root.offsetParent !== null;
  const target = event.target instanceof Element ? event.target : document.body;
  let box = [fioAtt, agentsAtt, mainAttach].find((item) => {
    const form = item.root.closest("form");
    return form && form.contains(target);
  });
  if (!box) {
    if (target.closest("input, textarea, select, [contenteditable]")) return;
    box = shown(fioAtt) ? fioAtt : shown(mainAttach) ? mainAttach : null;
  }
  if (!box) return;
  if (!data.getData("text/plain")) event.preventDefault();
  box.addPasted(picked);
});

function uploadOne(file, onProgress) {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("PUT", `/api/upload?name=${encodeURIComponent(file.name)}`);
    request.setRequestHeader("Content-Type", "application/octet-stream");
    request.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(event.loaded / event.total);
    };
    request.onload = () => {
      let data = {};
      try {
        data = JSON.parse(request.responseText || "{}");
      } catch (error) {
        data = {};
      }
      if (request.status === 401) {
        sessaoExpirada();
        reject(new Error("Sessão expirada — recarregue a página."));
      } else if (request.status >= 200 && request.status < 300 && data.file) resolve(data.file);
      else reject(new Error(data.error || `Falha ao enviar ${file.name} (${request.status})`));
    };
    request.onerror = () => reject(new Error(`Sem conexão ao enviar ${file.name}.`));
    request.send(file);
  });
}

/* ---------- anexos já enviados: o pedido guarda "Anexos: tipo caminho; …" e a tela mostra miniaturas ---------- */

const ATT_LINE = /(?:^|\n\n)Anexos: ([^\n]+)/;
const ATT_ITEM = /^(imagem|áudio|vídeo|documento|texto|código) ([A-Za-z]:\\.+)$/;

function parseAnexos(prompt) {
  const text = String(prompt || "");
  const match = ATT_LINE.exec(text);
  if (!match) return { texto: text, anexos: [], dados: "" };
  const anexos = [];
  for (const part of match[1].split("; ")) {
    const item = ATT_ITEM.exec(part.trim());
    if (item) anexos.push({ kind: item[1], path: item[2] });
  }
  if (!anexos.length) return { texto: text, anexos: [], dados: "" };
  const rest = text.slice(match.index + match[0].length);
  const dados = rest.replace(/^\s*O conteúdo dos arquivos de texto abaixo[^\n]*\n?/, "").trim();
  return { texto: text.slice(0, match.index), anexos, dados };
}

/* Linha curta do histórico: o texto da pessoa e 📎N, sem o bloco de anexos. */
function promptShort(prompt) {
  const { texto, anexos } = parseAnexos(prompt);
  return `${texto.trim().slice(0, 160)}${anexos.length ? ` 📎${anexos.length}` : ""}`;
}

/* O pedido em nós de tela: o texto da pessoa, a fileira de miniaturas e (recolhido) o texto dos anexos. */
function promptNodes(prompt, className) {
  const { texto, anexos, dados } = parseAnexos(prompt);
  const nodes = [el("p", className, texto.trim())];
  if (anexos.length) {
    const row = el("div", "att-sent");
    for (const item of anexos) {
      const name = item.path.split("\\").pop().replace(/^[0-9a-f]{8}-/, "");
      const ext = (name.split(".").pop() || "").toLowerCase();
      const media = ATT_PREVIEWABLE.has(item.kind);
      const url = media ? `/api/midia?path=${encodeURIComponent(item.path)}` : "";
      const cell = el("div", "att-sent-item");
      cell.append(attThumb({ kind: item.kind, ext, name, url }), el("small", "att-sent-name", name));
      cell.title = item.path;
      row.append(cell);
    }
    nodes.push(row);
    if (dados) {
      const det = el("details", "att-sent-data");
      det.append(el("summary", "", "Texto dos anexos enviado junto"), el("pre", "", dados));
      nodes.push(det);
    }
    const wrap = el("div", "att-prompt");
    wrap.append(...nodes);
    return [wrap];
  }
  return nodes;
}

/* ---------- envio ---------- */

function buildBody(prompt) {
  if (mode === "conversa") return { kind: "conversa", prompt };
  if (mode === "council") return { kind: "council", prompt };
  if (mode === "chain") return { kind: "chain", prompt, steps: [$("#first").value, $("#second").value] };
  return {
    kind: "ask",
    prompt,
    provider: $("#provider").value,
    model: $("#model").value,
    effort: $("#effort").value,
  };
}

/* No celular o Estado e a Tarefa ocupam a primeira tela: depois de enviar, leva a pessoa às respostas. */
function revealResults() {
  if (!window.matchMedia("(max-width:760px)").matches) return;
  $(".pane.res").scrollIntoView({ behavior: "auto", block: "start" });
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  // A trava liga aqui, antes de qualquer await: Ctrl+Enter duas vezes = um envio só.
  withSendLock("main", async () => {
    if (main.job && main.job.status === "running") return;
    let prompt = promptBox.value.trim();
    if (!prompt) {
      promptBox.focus();
      return;
    }
    send.disabled = true;
    wait.classList.remove("hidden");
    wait.textContent = "Preparando…";
    try {
      const saved = await mainAttach.upload((text) => (wait.textContent = text));
      const body = buildBody(prompt);
      if (saved.length) body.anexos = saved;
      const data = await startJob(body, "main");
      mainAttach.clear();
      clearDraft("main");
      main.baseMs = 0;
      main.baseAt = Date.now();
      followMainJob(data.job);
      revealResults();
    } catch (error) {
      send.disabled = false;
      wait.classList.add("hidden");
      resultsHeader(mode === "ask" ? "ask" : mode, prompt);
      results.append(el("p", "err", error.message));
    }
  });
});

promptBox.addEventListener("keydown", (event) => {
  if (isCtrlEnter(event)) {
    event.preventDefault();
    if (sendLocks.has("main") || send.disabled) return;
    form.requestSubmit();
  }
});

$("#provider").addEventListener("change", () => {
  fillModels();
  savePrefs();
  scheduleRota();
});

/* ---------- "Vai para:" o que o Automático entendeu, ao lado do Enviar ---------- */

const rotaBox = $("#rota");
let rotaTimer = null;
let rotaSeq = 0;

function scheduleRota() {
  clearTimeout(rotaTimer);
  rotaTimer = setTimeout(paintRota, 350);
}

async function paintRota() {
  if (!rotaBox) return;
  const auto = mode === "ask" && $("#provider").value === "auto";
  const texto = promptBox.value.trim();
  if (!auto || !texto) {
    rotaBox.classList.add("hidden");
    return;
  }
  const seq = ++rotaSeq;
  let data;
  try {
    data = await api(`/api/rota?prompt=${encodeURIComponent(texto.slice(0, 1500))}`);
  } catch (error) {
    return;
  }
  if (seq !== rotaSeq || !data.rota) return; // chegou uma digitação mais nova
  const rota = data.rota;
  const nome = (modelOptions(rota.provider).find(([value]) => value === rota.model) || [])[1] || rota.model;
  rotaBox.innerHTML = "";
  rotaBox.append(el("span", "", "Vai para: "), el("strong", `who ${rota.provider}`, `${label(rota.provider)} · ${nome}`));
  rotaBox.append(el("span", "rota-porque", ` — ${rota.porque}`));
  rotaBox.append(
    button("Trocar", () => {
      $("#provider").value = rota.provider === "codex" ? "codex" : "claude";
      fillModels(rota.model);
      savePrefs();
      scheduleRota();
      $("#provider").focus();
    }, "rota-trocar"),
  );
  rotaBox.classList.remove("hidden");
}

promptBox.addEventListener("input", () => {
  saveDraft("main", promptBox.value);
  scheduleRota();
});
for (const id of ["#model", "#effort", "#first", "#second"]) $(id).addEventListener("change", savePrefs);

/* ---------- histórico ---------- */

const history = $("#history");
const historySearch = $("#history-search");
let activeRunId = null;
let searchTimer = null;
let historyTimer = null;

let historySeq = 0;
let historyStale = false;

async function loadHistory() {
  const query = historySearch.value.trim();
  const seq = ++historySeq;
  let data;
  try {
    data = await api(`/api/history?limit=30${query ? `&q=${encodeURIComponent(query)}` : ""}`);
  } catch (error) {
    if (seq !== historySeq) return;
    history.innerHTML = `<li class="info"><small>Histórico indisponível: ${escapeHtml(error.message)}</small></li>`;
    return;
  }
  if (seq !== historySeq) return; // uma busca mais nova já foi pedida
  let running = [];
  try {
    running = ((await api("/api/jobs")).jobs || []).filter((job) => job.status === "running" && job.kind !== "continuar");
  } catch (error) {
    running = [];
  }
  if (seq !== historySeq) return;
  const focusKey = document.activeElement && history.contains(document.activeElement) ? document.activeElement.dataset.key : null;
  const restoreFocus = () => {
    if (!focusKey) return;
    const back = history.querySelector(`[data-key="${CSS.escape(focusKey)}"]`);
    if (back) back.focus({ preventScroll: true });
  };
  history.innerHTML = "";
  const runs = data.runs || [];
  const busyRoots = new Set(running.filter((job) => job.raiz != null).map((job) => job.raiz));
  for (const job of running) {
    const item = el("li", "is-running");
    item.tabIndex = 0;
    item.setAttribute("role", "button");
    item.dataset.key = `job.${job.id}`;
    const head = el("div", "h-head");
    head.append(el("span", "h-state run", "rodando"), el("strong", "", `${title(job.kind)}${job.raiz != null ? ` · ↳ #${job.raiz}` : ""}`));
    head.append(el("small", "", `há ${clock(job.elapsed_ms || 0)} · clique para ver`));
    item.append(head, el("div", "h-text", promptShort(job.prompt)));
    item.addEventListener("click", () => showRunningJob(job));
    item.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        showRunningJob(job);
      }
    });
    history.appendChild(item);
  }
  clearTimeout(historyTimer);
  if (running.length) {
    historyTimer = setTimeout(() => {
      if (document.hidden) historyStale = true; // aba escondida: espera voltar
      else loadHistory();
    }, 15000);
  }
  if (!runs.length) {
    if (!running.length) history.innerHTML = `<li class="info"><small>${query ? "Nada encontrado." : "Nenhuma operação ainda."}</small></li>`;
    restoreFocus();
    return;
  }
  for (const run of runs) {
    const item = el("li");
    item.tabIndex = 0;
    item.setAttribute("role", "button");
    item.dataset.key = `run.${run.id}`;
    if (run.id === activeRunId) item.classList.add("is-on");
    const head = el("div", "h-head");
    const followUp = run.raiz != null && run.raiz !== run.id;
    if (followUp) item.classList.add("is-follow");
    head.append(
      el("span", `h-state ${run.ok ? "ok" : "bad"}`, run.ok ? "ok" : "erro"),
      el("strong", "", `#${run.id} ${title(run.op)}`),
    );
    if (followUp) head.append(el("span", "h-thread", `↳ #${run.raiz}`));
    if (busyRoots.has(run.id)) head.append(el("span", "h-state run", "IA trabalhando"));
    head.append(el("small", "", localWhen(run.created_at)));
    const remove = button(
      "×",
      async (event) => {
        event.stopPropagation();
        const escolha = await perguntarApagar(run, followUp);
        if (!escolha) return;
        try {
          await api("/api/history/apagar", { method: "POST", json: { id: run.id, tudo: escolha === "tudo" } });
          if (activeRunId === run.id || escolha === "tudo") activeRunId = null;
          await loadHistory();
        } catch (error) {
          toast(error.message);
        }
      },
      "h-del",
    );
    remove.title = "Apagar esta operação";
    remove.setAttribute("aria-label", `Apagar operação ${run.id}`);
    head.append(remove);
    item.append(head, el("div", "h-text", promptShort(run.prompt)));
    if (run.achado && query) item.append(achadoLine(run.achado, query));
    if (run.continuacoes) head.insertBefore(el("span", "h-thread", `${run.continuacoes} continuação${run.continuacoes > 1 ? "ões" : ""}`), head.querySelector("small"));
    const open = () => {
      activeRunId = run.id;
      main.showing = false;
      $$("#history li").forEach((node) => node.classList.toggle("is-on", node === item));
      markHouse(null);
      stopChatLive();
      renderRun(run);
      openFio(run.id, run);
    };
    item.addEventListener("click", open);
    item.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        open();
      }
    });
    history.appendChild(item);
  }
  restoreFocus();
}

/* Trecho onde a busca achou (resposta, resumo, arquivo), com a palavra destacada. */
function achadoLine(achado, query) {
  const line = el("div", "h-achado");
  line.append(el("small", "h-onde", `${achado.onde}: `));
  const text = String(achado.trecho || "");
  const lower = text.toLowerCase();
  const needle = query.toLowerCase();
  let pos = 0;
  while (pos < text.length) {
    const hit = lower.indexOf(needle, pos);
    if (hit < 0 || !needle) {
      line.append(document.createTextNode(text.slice(pos)));
      break;
    }
    line.append(document.createTextNode(text.slice(pos, hit)));
    line.append(el("mark", "", text.slice(hit, hit + needle.length)));
    pos = hit + needle.length;
  }
  return line;
}

/* Apagar: se a conversa tem continuações, pergunta se é só esta etapa ou a conversa inteira. */
function perguntarApagar(run, followUp) {
  if (!run.continuacoes && !followUp) {
    return confirmar({
      titulo: `Apagar #${run.id}?`,
      texto: "A operação sai do histórico. Isso não pode ser desfeito.",
      ok: "Apagar",
      perigo: true,
    }).then((sim) => (sim ? "etapa" : null));
  }
  return new Promise((resolve) => {
    const before = document.activeElement;
    const dialog = el("dialog", "apagar-dialog");
    const textoEtapa = run.continuacoes
      ? `Apagar só esta etapa (as ${run.continuacoes} continuações ficam, e a primeira vira o começo da conversa)`
      : "Apagar só esta etapa (o resto da conversa fica)";
    dialog.append(
      el("strong", "", `Apagar #${run.id}?`),
      el("p", "", run.continuacoes ? "Esta conversa tem continuações." : `Esta etapa faz parte da conversa #${run.raiz}.`),
    );
    let closed = false;
    const done = (value) => {
      if (closed) return;
      closed = true;
      dialog.close();
      dialog.remove();
      if (before && before.isConnected && before.focus) before.focus();
      resolve(value);
    };
    const actions = el("div", "apagar-acoes");
    const cancelar = button("Cancelar", () => done(null));
    actions.append(
      button(textoEtapa, () => done("etapa")),
      button("Apagar a conversa inteira", () => done("tudo"), "danger"),
      cancelar,
    );
    dialog.append(actions);
    dialog.addEventListener("cancel", (event) => {
      event.preventDefault();
      done(null);
    });
    document.body.append(dialog);
    dialog.showModal();
    cancelar.focus();
  });
}

historySearch.addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(loadHistory, 300);
});
$("#refresh").addEventListener("click", loadHistory);

/* Recolher o histórico libera a altura para as respostas (a escolha fica lembrada). */
const HISTORY_COLLAPSED_KEY = "mesa.historico.recolhido";

function setHistoryCollapsed(collapsed, persist = true) {
  const toggle = $("#history-toggle");
  $(".pane.log").classList.toggle("is-collapsed", collapsed);
  toggle.setAttribute("aria-expanded", String(!collapsed));
  toggle.textContent = collapsed ? "▴" : "▾";
  toggle.title = collapsed ? "Mostrar o histórico" : "Recolher o histórico";
  if (!persist) return;
  try {
    localStorage.setItem(HISTORY_COLLAPSED_KEY, collapsed ? "1" : "0");
  } catch (error) {
    /* armazenamento bloqueado */
  }
}

$("#history-toggle").addEventListener("click", () => {
  setHistoryCollapsed(!$(".pane.log").classList.contains("is-collapsed"));
});

/* ---------- alça do histórico: arrastar (mouse/toque), setas, duplo clique restaura, altura lembrada ---------- */
(() => {
  const handle = $("#log-resizer");
  const pane = $(".pane.log");
  const main = handle && handle.parentElement;
  if (!handle || !pane || !main) return;
  const KEY = "mesa.historico.altura";
  const MIN = 80;
  const STEP = 24;
  const limits = () => ({ min: MIN, max: Math.max(MIN + 40, Math.floor(main.clientHeight * 0.7)) });
  const phone = () => window.matchMedia("(max-width:760px)").matches;
  let current = null;

  const aria = (value) => {
    const { min, max } = limits();
    handle.setAttribute("aria-valuemin", String(min));
    handle.setAttribute("aria-valuemax", String(max));
    handle.setAttribute("aria-valuenow", String(Math.round(value == null ? pane.getBoundingClientRect().height : value)));
  };
  const apply = (px, persist) => {
    if (px == null) {
      current = null;
      pane.classList.remove("has-h");
      pane.style.removeProperty("--log-h");
      aria(null);
      if (persist) {
        try {
          localStorage.removeItem(KEY);
        } catch (error) {
          /* armazenamento bloqueado */
        }
      }
      return;
    }
    const { min, max } = limits();
    current = Math.min(max, Math.max(min, Math.round(px)));
    pane.style.setProperty("--log-h", `${current}px`);
    pane.classList.add("has-h");
    aria(current);
    if (persist) {
      try {
        localStorage.setItem(KEY, String(current));
      } catch (error) {
        /* armazenamento bloqueado */
      }
    }
  };

  let drag = null;
  handle.addEventListener("pointerdown", (event) => {
    if (phone() || pane.classList.contains("is-collapsed") || (event.pointerType === "mouse" && event.button !== 0)) return;
    drag = { y: event.clientY, h: pane.getBoundingClientRect().height };
    handle.setPointerCapture(event.pointerId);
    handle.classList.add("is-drag");
    document.body.classList.add("is-resizing");
    event.preventDefault();
  });
  handle.addEventListener("pointermove", (event) => {
    if (!drag) return;
    apply(drag.h + (drag.y - event.clientY), false);
  });
  const stop = (event) => {
    if (!drag) return;
    drag = null;
    handle.classList.remove("is-drag");
    document.body.classList.remove("is-resizing");
    try {
      handle.releasePointerCapture(event.pointerId);
    } catch (error) {
      /* já solto */
    }
    if (current != null) apply(current, true);
  };
  handle.addEventListener("pointerup", stop);
  handle.addEventListener("pointercancel", stop);
  handle.addEventListener("dblclick", () => apply(null, true));
  handle.addEventListener("keydown", (event) => {
    const base = current != null ? current : pane.getBoundingClientRect().height;
    const { min, max } = limits();
    let next = null;
    if (event.key === "ArrowUp") next = base + STEP * (event.shiftKey ? 4 : 1);
    else if (event.key === "ArrowDown") next = base - STEP * (event.shiftKey ? 4 : 1);
    else if (event.key === "Home") next = max;
    else if (event.key === "End") next = min;
    else if (event.key === "Enter" || event.key === "Escape") {
      if (event.key === "Escape") return;
      apply(null, true);
      event.preventDefault();
      return;
    }
    if (next == null) return;
    event.preventDefault();
    apply(next, true);
  });
  window.addEventListener("resize", () => {
    if (current != null) apply(current, false);
    else aria(null);
  });
  try {
    const saved = Number(localStorage.getItem(KEY));
    if (Number.isFinite(saved) && saved > 0) apply(saved, false);
    else aria(null);
  } catch (error) {
    aria(null);
  }
})();

/* ---------- seções (casa) ---------- */

/* Marca o botão da seção aberta (null = nenhuma) e mostra o "← Respostas" só quando há seção aberta. */
function markHouse(kind) {
  $$(".bar-actions button").forEach((item) => {
    const on = Boolean(kind) && item.dataset.house === kind;
    item.classList.toggle("is-on", on);
    item.setAttribute("aria-pressed", String(on));
  });
  $("#bar-voltar").classList.toggle("hidden", !kind);
}

async function showHouse(kind) {
  const token = beginNav();
  markHouse(kind);
  main.showing = false;
  stopChatLive();
  stopThreadJob();
  results.classList.remove("is-chat");
  results.innerHTML = "<p class='empty'>Carregando…</p>";
  try {
    if (kind === "chats") return await renderChatHome("claude", null, token);
    if (kind === "fila") return await renderFila(token);
    if (kind === "github") return await renderGithub(token);
    if (kind === "plugins") return await renderPlugins(token);
    return renderPc();
  } catch (error) {
    if (!stillNav(token)) return; // a pessoa já está em outra seção
    results.classList.remove("is-chat");
    results.innerHTML = "";
    results.append(el("p", "err", error.message));
  }
}

// Segundo clique no mesmo botão fecha a seção e volta para o que estava antes.
function closeHouse() {
  beginNav();
  markHouse(null);
  stopChatLive();
  results.classList.remove("is-chat");
  results.innerHTML = "";
  if (main.job && main.job.status === "running") return followMainJob(main.job);
  if (activeRunId != null) return openFio(activeRunId);
  results.append(emptyState());
}

$("#bar-voltar").addEventListener("click", closeHouse);

/* Esc: fecha, nesta ordem, diálogo (nativo), bloco aberto, painel Agentes, seção. */
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || event.defaultPrevented) return;
  if (document.querySelector("dialog[open]")) return;
  const target = event.target;
  const typing = target && (target.tagName === "TEXTAREA" || (target.tagName === "INPUT" && !["checkbox", "radio", "file", "button"].includes(target.type)));
  if (typing && target.type === "search") return; // o próprio campo trata o Esc
  if (typing && target.value) {
    target.blur(); // não perde o que está sendo escrito
    return;
  }
  const aberto = target && target.closest ? target.closest("details[open]") : null;
  if (aberto) {
    aberto.open = false;
    const summary = $("summary", aberto);
    if (summary) summary.focus();
    return;
  }
  if ($(".res-body").classList.contains("show-agents")) {
    setAgentsOpen(false);
    $("#agents-toggle").focus();
    return;
  }
  if ($(".bar-actions button.is-on")) closeHouse();
});

function emptyState() {
  const box = el("div", "vazio");
  box.append(el("h3", "", "Nenhuma resposta ainda"), el("p", "", "Escreva a tarefa na coluna ao lado e envie, ou comece por um exemplo:"));
  const list = el("div", "vazio-ex");
  for (const [name, text] of [
    ["Gancho para reel", "Escreva 5 ganchos curtos para um reel sobre: "],
    ["Revisar roteiro", "Revise este roteiro e diga o que cortar:\n\n"],
    ["Imagem de capa", "Crie uma imagem de capa para: "],
  ]) {
    list.append(
      button(name, () => {
        promptBox.value = text;
        promptBox.dispatchEvent(new Event("input"));
        promptBox.focus();
        promptBox.setSelectionRange(text.length, text.length);
      }),
    );
  }
  box.append(list);
  return box;
}

$$(".bar-actions button").forEach((item) => {
  item.addEventListener("click", () => {
    if (item.classList.contains("is-on")) closeHouse();
    else showHouse(item.dataset.house);
  });
});

function scrollResultsToEnd() {
  const go = () => {
    results.scrollTop = results.scrollHeight;
  };
  go();
  requestAnimationFrame(go);
  setTimeout(go, 250);
}

/* ---------- chats ---------- */

const chatNames = { claude: "Claude", codex: "Codex", cursor: "Cursor" };
const LIVE_MS = 5000; // conversa aberta: confere a cada 5 s (só com a aba visível)
const LIST_MS = 30000; // lista lateral: a cada 30 s
const LIVE_MAX_MS = 30000; // se falhar, vai espaçando até 30 s

/* Estado da conversa aberta. Só existe uma por vez. */
const live = {
  fonte: null,
  id: null,
  pane: null,
  side: null,
  versao: null,
  timer: null,
  listTimer: null,
  failures: 0,
  dirty: false,
};

function stopChatLive() {
  clearTimeout(live.timer);
  clearTimeout(live.listTimer);
  Object.assign(live, {
    fonte: null,
    id: null,
    pane: null,
    side: null,
    versao: null,
    timer: null,
    listTimer: null,
    failures: 0,
    dirty: false,
  });
}

function setLiveBadge(state) {
  const badge = live.pane && $(".live-badge", live.pane);
  if (!badge) return;
  badge.classList.toggle("is-off", state !== "on");
  badge.title = state === "on" ? "Ao vivo: mensagens novas aparecem sozinhas" : "Sem conexão com a conversa agora";
  $("span", badge).textContent = state === "on" ? "ao vivo" : "sem sinal";
}

function scheduleLive(ms) {
  clearTimeout(live.timer);
  live.timer = null;
  if (!live.id || document.visibilityState !== "visible") return; // oculta: para tudo
  live.timer = setTimeout(checkLive, ms);
}

async function checkLive() {
  if (!live.id) return;
  const fonte = live.fonte;
  const id = live.id;
  try {
    const data = await api(`/api/chat/versao?fonte=${encodeURIComponent(fonte)}&id=${encodeURIComponent(id)}`);
    if (live.id !== id || live.fonte !== fonte) return;
    live.failures = 0;
    setLiveBadge("on");
    if (live.versao !== null && data.versao !== live.versao) {
      const dock = $(".app-dock", live.pane);
      if (dock && dock._job && dock._job.status === "running") {
        live.dirty = true; // redesenha quando a resposta terminar, sem apagar o "Respondendo…"
      } else {
        await fillThread(fonte, id, live.pane, { keepScroll: true });
      }
    }
    live.versao = data.versao;
    scheduleLive(LIVE_MS);
  } catch (error) {
    if (live.id !== id) return;
    live.failures += 1;
    setLiveBadge("off");
    scheduleLive(Math.min(LIVE_MAX_MS, LIVE_MS * 2 ** live.failures));
  }
}

function scheduleList() {
  clearTimeout(live.listTimer);
  live.listTimer = null;
  if (!live.side || document.visibilityState !== "visible") return;
  live.listTimer = setTimeout(refreshThreadList, LIST_MS);
}

async function refreshThreadList() {
  const side = live.side;
  const fonte = side && side.dataset.fonte;
  if (!side || !fonte) return;
  try {
    const data = await api(`/api/chats?fonte=${encodeURIComponent(fonte)}`);
    if (live.side === side) paintThreads(side, fonte, data.chats || []);
  } catch (error) {
    /* a lista antiga continua na tela; tenta de novo no próximo ciclo */
  }
  scheduleList();
}

function pollOnce() {
  if (document.hidden) return; // aba escondida: não gasta chamada
  loadStatus();
  refreshFilaCount();
}

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") {
    pollOnce();
    if (historyStale) {
      historyStale = false;
      loadHistory();
    }
    if (live.id) checkLive(); // confere na hora ao voltar
    if (live.side) refreshThreadList();
  } else {
    clearTimeout(live.timer);
    clearTimeout(live.listTimer);
  }
});

function paintThreads(side, fonte, chats) {
  side._chats = chats;
  const list = $(".app-threads", side);
  const query = (side._q || "").trim().toLowerCase();
  const shown = query ? chats.filter((chat) => String(chat.title || "").toLowerCase().includes(query)) : chats;
  const sig = JSON.stringify([shown.map((chat) => [chat.id, chat.title, chat.updated]), live.id]);
  if (list.dataset.sig === sig) return; // lista igual: não redesenha (nem perde o foco)
  list.dataset.sig = sig;
  const focused = document.activeElement && list.contains(document.activeElement) ? document.activeElement.dataset.id : null;
  list.innerHTML = "";
  if (!shown.length) {
    list.append(el("p", "app-hint app-pad", query ? "Nenhuma conversa com esse nome." : "Nenhuma conversa recente."));
    return;
  }
  let day = null;
  for (const chat of shown) {
    const group = dayLabel(chat.updated);
    if (group !== day) {
      day = group;
      list.append(el("h3", "app-day", group));
    }
    const row = el("button", "app-thread");
    row.type = "button";
    row.dataset.id = chat.id;
    row.title = chat.title || "";
    if (chat.id === live.id) row.classList.add("is-on");
    row.append(el("span", "", chat.title || "(sem título)"), el("small", "", localWhen(chat.updated)));
    row.addEventListener("click", () => openThread(fonte, chat.id));
    list.appendChild(row);
    if (focused && chat.id === focused) row.focus({ preventScroll: true });
  }
}

async function renderChatHome(fonte, selectedId, token) {
  if (token == null) token = beginNav();
  stopChatLive();
  let data = null;
  let failure = null;
  try {
    data = await api(`/api/chats?fonte=${encodeURIComponent(fonte)}`);
  } catch (error) {
    failure = error;
  }
  if (!stillNav(token)) return; // trocou de seção (ou de fonte) enquanto carregava
  results.classList.add("is-chat");
  results.innerHTML = "";
  const shell = el("div", "app-chat");
  const side = el("aside", "app-side");
  side.dataset.fonte = fonte;
  side.innerHTML = "<header><strong>Conversas</strong></header>";
  const switcher = el("div", "app-switch");
  for (const [key, name] of Object.entries(chatNames)) {
    const item = button(name, () => renderChatHome(key));
    item.classList.toggle("is-on", key === fonte);
    item.setAttribute("aria-pressed", String(key === fonte));
    switcher.appendChild(item);
  }
  const search = el("input", "app-search");
  search.type = "search";
  search.placeholder = "Buscar conversa…";
  search.setAttribute("aria-label", "Buscar conversa");
  search.addEventListener("input", () => {
    side._q = search.value;
    paintThreads(side, fonte, side._chats || []);
  });
  side.append(switcher, search, el("div", "app-threads"));
  const pane = el("section", "app-main");
  pane.innerHTML =
    "<header><span class='chat-title'></span></header><div class='app-log'><p class='app-hint'>Escolha uma conversa.</p></div>";
  const log = $(".app-log", pane);
  live.side = side;
  live.pane = pane;
  if (failure) {
    log.innerHTML = "";
    log.append(el("p", "said said-err", failure.message));
  } else {
    paintThreads(side, fonte, data.chats || []);
    if (!(data.chats || []).length) log.innerHTML = "<p class='app-hint'>Nenhuma conversa recente.</p>";
  }
  shell.append(side, pane);
  results.appendChild(shell);
  scheduleList();
  if (selectedId) await openThread(fonte, selectedId);
}

async function openThread(fonte, id) {
  if (!live.pane) return;
  clearTimeout(live.timer);
  live.fonte = fonte;
  live.id = id;
  live.versao = null;
  live.failures = 0;
  live.dirty = false;
  $$(".app-thread", live.side).forEach((row) => row.classList.toggle("is-on", row.dataset.id === id));
  await fillThread(fonte, id, live.pane);
  if (live.id === id) checkLive(); // grava a versão atual e começa a acompanhar
}

function messageBlock(message, fallbackWho) {
  if (message.role === "user") return el("article", "bubble", message.text);
  const block = el("article", "said");
  block.append(el("small", "", message.model || fallbackWho));
  const body = el("div", "md md-dark");
  body.innerHTML = renderMarkdown(message.text);
  block.append(body);
  return block;
}

async function fillThread(fonte, id, pane, { keepScroll = false } = {}) {
  const log = $(".app-log", pane);
  const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 48;
  const previousTop = log.scrollTop;
  if (!keepScroll) log.innerHTML = "<p class='app-hint'>Abrindo…</p>";
  let data;
  try {
    data = await api(`/api/chat?fonte=${encodeURIComponent(fonte)}&id=${encodeURIComponent(id)}`);
  } catch (error) {
    if (keepScroll) return; // falha passageira: deixa o que já está na tela
    log.innerHTML = "";
    log.append(el("p", "said said-err", error.message));
    return;
  }
  if (live.id !== id || live.fonte !== fonte) return; // trocou de conversa enquanto carregava
  const header = $("header", pane);
  $(".chat-title", header).textContent = data.title || "";
  if (!$(".live-badge", header)) {
    const badge = el("span", "live-badge");
    badge.append(el("i"), el("span", "", "ao vivo"));
    header.append(badge);
  }
  const fragment = document.createDocumentFragment();
  const messages = data.messages || [];
  if (!messages.length) fragment.append(el("p", "app-hint", "Sem mensagens legíveis nesta conversa."));
  for (const message of messages) fragment.appendChild(messageBlock(message, chatNames[fonte]));
  log.innerHTML = "";
  log.append(fragment);
  log.scrollTop = !keepScroll || atBottom ? log.scrollHeight : previousTop;
  mountDock(pane, fonte, id);
}

/* Opções do dock: a IA dona da conversa manda na conversa real; as outras respondem só aqui. */
function dockChoices(fonte) {
  if (fonte === "claude") return [["claude", "Claude · nesta conversa"], ["codex", "Codex · só texto"]];
  if (fonte === "codex") return [["codex", "Codex · nesta conversa"], ["claude", "Claude · só texto"]];
  return [["claude", "Claude · só texto"], ["codex", "Codex · só texto"]];
}

function dockModo(dock) {
  const fonte = dock.dataset.fonte;
  const provider = $(".dock-ia", dock).value;
  return fonte !== "cursor" && provider === fonte ? "real" : "texto";
}

function paintDockNote(dock, aviso) {
  const note = $(".dock-note", dock);
  note.classList.remove("is-warn");
  if (aviso) {
    note.textContent = `⚠ ${aviso}`;
    note.classList.add("is-warn");
  } else if (dock.dataset.fonte === "cursor") {
    note.textContent = "O Cursor não recebe mensagens de fora; a resposta fica na Mesa. Ctrl+Enter envia.";
  } else if (dockModo(dock) === "real") {
    note.textContent = `Vai para a conversa real: aparece no ${chatNames[dock.dataset.fonte]} também. Ctrl+Enter envia.`;
  } else {
    note.textContent = "Só texto: a resposta fica aqui na Mesa. Ctrl+Enter envia.";
  }
}

function mountDock(pane, fonte, id) {
  let dock = $(".app-dock", pane);
  if (!dock) {
    dock = el("form", "app-dock");
    dock.innerHTML = `
      <select class="dock-ia" aria-label="IA"></select>
      <select class="dock-model" aria-label="Modelo"></select>
      <textarea class="dock-text" rows="3" placeholder="Escreva aqui para continuar esta conversa (Ctrl+Enter envia)"></textarea>
      <div class="dock-btns">
        <button type="submit" class="dock-send">Enviar</button>
        <button type="button" class="dock-cancel hidden">Cancelar</button>
      </div>
      <p class="dock-note"></p>
    `;
    const effort = effortSelect("", "dock-effort");
    $(".dock-model", dock).after(effort);
    const resumoBtn = resumoButton(() => dock._job, () => dock._watcher);
    resumoBtn.classList.add("dock-resumo", "hidden");
    $(".dock-cancel", dock).after(resumoBtn);
    const ia = $(".dock-ia", dock);
    const ctx = contextoBox(
      () => (dockModo(dock) === "texto" ? { fonte: dock.dataset.fonte, id: dock.dataset.id, prompt: $(".dock-text", dock).value.trim() } : null),
      "/api/contexto/chat",
    );
    ctx.classList.add("dock-ctx");
    $(".dock-note", dock).after(ctx);
    $(".dock-text", dock).addEventListener("input", () => ctx.refresh());
    ia.addEventListener("change", () => {
      applyChatPick(dock);
      paintDockNote(dock);
      ctx.classList.toggle("hidden", dockModo(dock) !== "texto");
      ctx.refresh();
    });
    $(".dock-model", dock).addEventListener("change", () => saveChatPick(dock));
    effort.addEventListener("change", () => saveChatPick(dock));
    dock.addEventListener("submit", (event) => continueChat(event, dock));
    $(".dock-text", dock).addEventListener("keydown", (event) => {
      if (isCtrlEnter(event)) {
        event.preventDefault();
        const key = `chat.${dock.dataset.fonte}.${dock.dataset.id}`;
        if (sendLocks.has(key) || $(".dock-send", dock).disabled) return;
        dock.requestSubmit();
      }
    });
    $(".dock-cancel", dock).addEventListener("click", async (event) => {
      const target = event.currentTarget;
      if (!dock._job) return;
      target.disabled = true;
      target.textContent = "Cancelando…";
      try {
        await cancelJob(dock._job.id);
      } catch (error) {
        target.disabled = false;
        target.textContent = "Cancelar";
        toast(`Não consegui cancelar: ${error.message}`);
      }
    });
    pane.appendChild(dock);
  }
  if (dock.dataset.id === id && dock.dataset.fonte === fonte) return; // redesenho ao vivo: mantém escolhas e texto
  if (dock._watcher) {
    dock._watcher.stop();
    dock._watcher = null;
    dock._job = null;
    setDockBusy(dock, false);
  }
  dock.dataset.fonte = fonte;
  dock.dataset.id = id;
  const ia = $(".dock-ia", dock);
  ia.innerHTML = "";
  for (const [key, name] of dockChoices(fonte)) {
    const option = el("option", "", name);
    option.value = key;
    ia.appendChild(option);
  }
  ia.value = fonte === "cursor" ? "claude" : fonte;
  applyChatPick(dock);
  paintDockNote(dock);
  const draftKey = `chat.${fonte}.${id}`;
  const text = $(".dock-text", dock);
  text.dataset.draftKey = draftKey;
  if (!dock._draftBound) {
    dock._draftBound = true;
    text.addEventListener("input", () => {
      if (text.dataset.draftKey) saveDraft(text.dataset.draftKey, text.value);
    });
  }
  text.value = readDraft(draftKey);
  const ctxBox = $(".dock-ctx", dock);
  if (ctxBox) {
    ctxBox.open = false;
    ctxBox.classList.toggle("hidden", dockModo(dock) !== "texto");
  }
}

const CHAT_PICK_KEY = "mesa.chat.modelos";

/* Última escolha de modelo/esforço por IA no dock dos chats (lembrada no navegador). */
function applyChatPick(dock) {
  const provider = $(".dock-ia", dock).value;
  const pick = readPart(CHAT_PICK_KEY)[provider] || {};
  fillModelSelect($(".dock-model", dock), provider, pick.model || undefined);
  setSelect($(".dock-effort", dock), pick.effort || "");
}

function saveChatPick(dock) {
  const saved = readPart(CHAT_PICK_KEY);
  saved[$(".dock-ia", dock).value] = { model: $(".dock-model", dock).value, effort: $(".dock-effort", dock).value };
  savePart(CHAT_PICK_KEY, saved);
}

function setDockBusy(dock, on) {
  $(".dock-send", dock).disabled = on;
  const resumoBtn = $(".dock-resumo", dock);
  resumoBtn.classList.toggle("hidden", !on);
  syncResumoButton(resumoBtn, dock._job);
  const cancel = $(".dock-cancel", dock);
  cancel.classList.toggle("hidden", !on);
  cancel.disabled = false;
  cancel.textContent = "Cancelar";
}

function continueChat(event, dock) {
  event.preventDefault();
  return withSendLock(`chat.${dock.dataset.fonte}.${dock.dataset.id}`, () => continueChatNow(dock));
}

async function continueChatNow(dock) {
  if (dock._job && dock._job.status === "running") return;
  const input = $(".dock-text", dock);
  const pane = dock.parentElement;
  const log = $(".app-log", pane);
  const pedido = input.value.trim();
  const modo = dockModo(dock);
  const fonte = dock.dataset.fonte;
  const id = dock.dataset.id;
  if (pedido) log.appendChild(el("article", "bubble", pedido)); // bolha provisória
  const hint = el("p", "app-hint", "Respondendo… 0:00");
  log.appendChild(hint);
  log.scrollTop = log.scrollHeight;
  setDockBusy(dock, true);
  const showOutputs = (job, from) => {
    const outputs = job.outputs || [];
    if (job.modo === "real") return outputs.length; // a resposta vem da própria conversa
    let shown = from;
    for (; shown < outputs.length; shown += 1) {
      const output = outputs[shown];
      log.insertBefore(
        output.ok
          ? messageBlock({ role: "assistant", text: output.text || "", model: output.model }, label(output.provider))
          : el("article", "said said-err", output.error || "Falha"),
        hint,
      );
    }
    return shown;
  };
  try {
    const data = await startJob(
      {
        kind: "continuar",
        fonte,
        id,
        provider: $(".dock-ia", dock).value,
        model: $(".dock-model", dock).value,
        effort: $(".dock-effort", dock).value,
        modo,
        prompt: pedido,
      },
      `chat.${fonte}.${id}`,
    );
    input.value = "";
    input.focus({ preventScroll: true });
    clearDraft(`chat.${fonte}.${id}`);
    paintDockNote(dock, data.job.aviso);
    let shown = 0;
    dock._job = data.job;
    dock._watcher = watchJob(
      data.job,
      (job, error) => {
        dock._job = job;
        shown = showOutputs(job, shown);
        paintResumo(log, job, hint);
        syncResumoButton($(".dock-resumo", dock), job);
        hint.textContent = `${error ? "Sem resposta da Mesa, tentando…" : "Respondendo…"} ${clock(job.elapsed_ms)}`;
        log.scrollTop = log.scrollHeight;
      },
      async (job) => {
        dock._job = job;
        dock._watcher = null;
        setDockBusy(dock, false);
        const failed = (job.outputs || []).find((output) => !output.ok);
        const stillHere = live.id === id && live.fonte === fonte && live.pane === pane;
        if (job.modo === "real" && stillHere) {
          // Redesenha a partir da conversa real: entra a resposta e some a bolha provisória.
          live.dirty = false;
          await fillThread(fonte, id, pane, { keepScroll: true });
          const fresh = $(".app-log", pane);
          if (job.status === "cancelled") fresh.append(el("p", "app-hint", "Cancelado."));
          else if (job.error || failed) fresh.append(el("article", "said said-err", job.error || failed.error || "Falha"));
          fresh.scrollTop = fresh.scrollHeight;
        } else {
          shown = showOutputs(job, shown);
          if (job.status === "cancelled") hint.textContent = "Cancelado.";
          else if (job.error) hint.replaceWith(el("article", "said said-err", job.error));
          else hint.remove();
          log.scrollTop = log.scrollHeight;
          if (live.dirty && stillHere) {
            live.dirty = false;
            await fillThread(fonte, id, pane, { keepScroll: true });
          }
        }
        if (stillHere) checkLive();
        await loadHistory();
        if (stillHere) paintResumo($(".app-log", pane), job);
      },
      (job) => {
        // Resumo automático (parou no meio) chegou depois.
        if (live.id === id && live.fonte === fonte && live.pane === pane) paintResumo($(".app-log", pane), job);
      },
    );
  } catch (error) {
    hint.replaceWith(el("article", "said said-err", error.message));
    setDockBusy(dock, false);
  }
}

/* ---------- fila do Cursor ---------- */

const filaCount = $("#fila-count");

function paintFilaCount(total) {
  filaCount.textContent = total ? String(total) : "";
  filaCount.classList.toggle("hidden", !total);
  const btn = $("#fila-btn");
  if (!btn) return;
  const text = total ? `Fila do Cursor: ${total} pedido${total > 1 ? "s" : ""} esperando` : "Fila do Cursor: vazia";
  btn.title = text;
  btn.setAttribute("aria-label", text);
}

async function refreshFilaCount() {
  try {
    const data = await api("/api/fila");
    paintFilaCount((data.items || []).length);
  } catch (error) {
    /* mantém o número que já estava; o próximo ciclo tenta de novo */
  }
}

async function renderFila(token) {
  if (token == null) token = beginNav();
  const data = await api("/api/fila");
  if (!stillNav(token)) return;
  const items = data.items || [];
  paintFilaCount(items.length);
  results.innerHTML = "";
  results.append(el("h2", "", "Fila do Cursor"));
  results.append(
    el(
      "p",
      "empty",
      "Pedidos que o Cursor ainda não leu. Clique em Usar para mandar a outra IA, ou limpe a fila.",
    ),
  );
  if (!items.length) {
    results.append(el("p", "empty fila-vazia", "Fila vazia. Nada esperando o Cursor."));
    return;
  }
  const tools = el("div", "house-tools");
  tools.append(
    button("Limpar fila", async () => {
      const sim = await confirmar({
        titulo: "Limpar a fila?",
        texto: `Os ${items.length} pedidos esperando o Cursor serão apagados. Isso não pode ser desfeito.`,
        ok: "Limpar fila",
        perigo: true,
      });
      if (!sim) return;
      try {
        await api("/api/fila/limpar", { method: "POST", json: {} });
        await renderFila();
      } catch (error) {
        toast(error.message);
      }
    }, "danger"),
  );
  results.append(tools);
  for (const item of [...items].reverse()) {
    const row = el("div", "repo fila-item");
    const info = el("span");
    info.append(
      el("strong", "", `#${item.n ?? "?"} · ${item.effort || "low"}${item.at ? ` · ${localWhen(item.at)}` : ""}`),
      el("span", "fila-text", item.prompt || ""),
    );
    row.append(
      info,
      button("Usar", () => {
        promptBox.value = item.prompt || "";
        promptBox.dispatchEvent(new Event("input"));
        promptBox.focus();
      }),
    );
    results.append(row);
  }
}

/* ---------- GitHub ---------- */

async function renderGithub(token) {
  if (token == null) token = beginNav();
  const data = await api("/api/github");
  if (!stillNav(token)) return;
  results.innerHTML = "";
  results.append(el("h2", "", "GitHub neste PC"));
  const tools = el("div", "house-tools");
  const input = el("input");
  input.placeholder = "https://github.com/usuario/repositorio";
  input.setAttribute("aria-label", "Endereço do repositório");
  const state = el("p", "empty hidden");
  const clone = button("Clonar", async () => {
    const url = input.value.trim();
    if (!url) {
      input.focus();
      return;
    }
    clone.disabled = true;
    state.className = "empty";
    state.textContent = "Clonando…";
    try {
      const reply = await api("/api/clonar", { method: "POST", json: { url } });
      state.textContent = `Clonado em ${reply.path}`;
      input.value = "";
      const again = navSeq;
      setTimeout(() => {
        if (stillNav(again)) renderGithub().catch(() => {});
      }, 1200);
    } catch (error) {
      state.className = "err";
      state.textContent = error.message;
    } finally {
      clone.disabled = false;
    }
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      clone.click();
    }
  });
  tools.append(input, clone);
  results.append(tools, state);
  if (data.gh) {
    results.append(el("p", "empty gh-state ok", "gh instalado neste PC."));
  } else {
    const aviso = el("details", "gh-aviso");
    aviso.append(el("summary", "", "O comando gh não está instalado (ver detalhe)"), el("p", "empty", data.nota || "O comando gh não está instalado."));
    results.append(aviso);
  }
  const repos = data.repos || [];
  if (!repos.length) results.append(el("p", "empty", "Nenhum repositório Git encontrado."));
  for (const repo of repos) {
    const row = el("div", "repo");
    const info = el("span", "repo-info");
    const name = el("strong", "", repo.name);
    name.append(el("span", "tag is-local", "no PC"));
    if (!repo.remote) name.append(el("span", "tag", "sem endereço"));
    info.append(name, el("small", "", repo.path));
    if (repo.remote) info.append(el("small", "", repo.remote));
    const actions = el("span", "row-actions");
    actions.append(button("Abrir", () => postJson("/api/abrir", { path: repo.path })));
    if (repo.remote) actions.append(button("Copiar endereço", (event) => copyText(repo.remote, event.currentTarget)));
    row.append(info, actions);
    results.appendChild(row);
  }
}

/* ---------- plugins ---------- */

async function renderPlugins(token) {
  if (token == null) token = beginNav();
  const data = await api("/api/plugins");
  if (!stillNav(token)) return;
  results.innerHTML = "";
  results.append(el("h2", "", "Plugins e conectores"));
  const installed = data.installed || [];
  if (!installed.length) results.append(el("p", "empty", "Nenhum plugin encontrado."));
  else {
    const tools = el("div", "house-tools");
    const search = el("input");
    search.type = "search";
    search.placeholder = "Buscar plugin ou skill…";
    search.setAttribute("aria-label", "Buscar plugin ou skill");
    const count = el("small", "fio-note");
    tools.append(search, count);
    const listBox = el("div", "plugin-list");
    const paint = () => {
      const query = search.value.trim().toLowerCase();
      const found = installed.filter((plugin) => `${plugin.name} ${plugin.origem} ${plugin.kind}`.toLowerCase().includes(query));
      count.textContent = query ? `${found.length} de ${installed.length}` : `${installed.length} no total`;
      listBox.innerHTML = "";
      if (!found.length) listBox.append(el("p", "empty", "Nada com esse nome."));
      const groups = new Map();
      for (const plugin of found) {
        if (!groups.has(plugin.origem)) groups.set(plugin.origem, []);
        groups.get(plugin.origem).push(plugin);
      }
      for (const [origem, items] of groups) {
        listBox.append(el("h2", "group-h", `${origem} · ${items.length}`));
        for (const plugin of items) {
          const row = el("div", "repo");
          const info = el("span", "repo-info");
          info.append(el("strong", "", plugin.name), el("small", "", plugin.kind));
          const actions = el("span", "row-actions");
          const folder = button("📁", () => postJson("/api/abrir", { path: plugin.path }), "icon-btn");
          folder.title = "Abrir a pasta";
          folder.setAttribute("aria-label", `Abrir a pasta de ${plugin.name}`);
          actions.append(
            button("Usar", () => {
              promptBox.value = `Use o ${plugin.kind} ${plugin.name} do ${plugin.origem} para: `;
              promptBox.dispatchEvent(new Event("input"));
              promptBox.focus();
            }),
            folder,
          );
          row.append(info, actions);
          listBox.appendChild(row);
        }
      }
    };
    search.addEventListener("input", paint);
    results.append(tools, listBox);
    paint();
  }
  if ((data.connectors || []).length) {
    results.append(el("h2", "", "Conectores"));
    for (const item of data.connectors) results.append(el("p", "empty", `${item.origem} · ${item.name}`));
  }
}

/* ---------- PC ---------- */

function renderPc() {
  beginNav();
  results.innerHTML = "";
  results.append(el("h2", "", "Este PC"), el("p", "empty", "Ações só neste computador, pela Mesa local."));
  const tools = el("div", "house-tools");
  tools.append(
    button("Área de trabalho", () => postJson("/api/abrir", { path: "~/Desktop" })),
    button("Pasta de trabalho", () => postJson("/api/abrir", { path: "mesa:pasta" })),
  );
  results.append(tools);
  const command = el("div", "house-tools");
  const input = el("input");
  input.placeholder = "Comando do PowerShell, por exemplo: Get-ChildItem Desktop";
  input.setAttribute("aria-label", "Comando do PowerShell");
  const output = el("div", "pc-out");
  const run = button("Executar", async () => {
    const text = input.value.trim();
    if (!text) {
      input.focus();
      return;
    }
    const sim = await confirmar({
      titulo: "Executar no PowerShell deste PC?",
      codigo: text,
      ok: "Executar",
      perigo: true,
    });
    if (!sim) return;
    run.disabled = true;
    const block = el("article", "card pc-run");
    const head = el("header");
    head.append(el("span", "who cursor", "PowerShell"), el("span", "card-meta", "Executando…"));
    const pre = el("pre", "md-code");
    pre.append(el("code", "", `> ${text}`));
    block.append(head, pre);
    output.prepend(block);
    try {
      const reply = await api("/api/comando", { method: "POST", json: { command: text } });
      head.lastChild.textContent = `Código de saída: ${reply.code ?? "?"}`;
      block.classList.add(reply.ok ? "is-ok" : "is-bad");
      $("code", pre).textContent = `> ${text}\n\n${reply.output || "(sem saída)"}`;
    } catch (error) {
      head.lastChild.textContent = "Falhou";
      block.classList.add("is-bad");
      $("code", pre).textContent = `> ${text}\n\n${error.message}`;
    } finally {
      run.disabled = false;
    }
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      run.click();
    }
  });
  command.append(input, run);
  results.append(command, output);
  input.focus();
}

async function postJson(url, body) {
  try {
    return await api(url, { method: "POST", json: body });
  } catch (error) {
    toast(error.message);
    return null;
  }
}

/* ---------- agentes e orquestração (painel da direita) ---------- */

const agentsPanel = $("#agents");
const AGENTS_PICK_KEY = "mesa.agentes.escolhidos";
const agentsState = {
  list: [],
  error: "",
  editing: null, // id do agente em edição, "novo" ou null
  chosen: null, // Set de ids marcados para orquestrar
  trocas: {}, // {id: {model, effort}} só para esta vez
  objetivo: "",
  juntar: true,
  contexto: true,
  aprovar: false,
  ajustes: {}, // texto do ajuste por etapa enquanto espera aprovação (sobrevive ao redesenho)
};

const ESTADO_PLANO = {
  fila: "na fila",
  trabalhando: "trabalhando",
  pronto: "pronto",
  erro: "erro",
  cancelado: "cancelado",
  pulado: "pulado",
  aguardando: "esperando você",
  desatualizada: "desatualizada",
};

async function loadAgents() {
  try {
    agentsState.list = (await api("/api/agents")).agents || [];
    agentsState.error = "";
  } catch (error) {
    agentsState.error = error.message;
  }
  const saved = readPart(AGENTS_PICK_KEY).ids;
  const ids = agentsState.list.map((agent) => agent.id);
  if (!agentsState.chosen) {
    agentsState.chosen = new Set(Array.isArray(saved) ? saved.filter((id) => ids.includes(id)) : ids);
    if (!agentsState.chosen.size) agentsState.chosen = new Set(ids);
  } else {
    agentsState.chosen = new Set([...agentsState.chosen].filter((id) => ids.includes(id)));
  }
  renderAgents();
}

function saveChosen() {
  savePart(AGENTS_PICK_KEY, { ids: [...(agentsState.chosen || [])] });
}

function agentMeta(agent) {
  const troca = agentsState.trocas[agent.id] || {};
  return [label(agent.provider), troca.model || agent.model || "padrão", troca.effort || agent.effort || "padrão"].join(" · ");
}

function renderAgents() {
  if (!agentsPanel) return;
  const objetivoAtual = $(".orq-text", agentsPanel);
  if (objetivoAtual) agentsState.objetivo = objetivoAtual.value;
  agentsPanel.innerHTML = "";
  const head = el("header", "agents-head");
  head.append(el("h2", "", "Agentes"));
  head.append(
    button("+ Novo agente", () => {
      agentsState.editing = "novo";
      renderAgents();
    }, "agents-new"),
  );
  agentsPanel.append(head);
  if (agentsState.error) agentsPanel.append(el("p", "err", agentsState.error));
  agentsPanel.append(orquestrarBox());
  if (agentsState.editing === "novo") agentsPanel.append(agentForm(null));
  const list = el("div", "agents-list");
  if (!agentsState.list.length) list.append(el("p", "empty", "Nenhum agente. Crie um em + Novo agente."));
  for (const agent of agentsState.list) {
    list.append(agentsState.editing === agent.id ? agentForm(agent) : agentCard(agent));
  }
  agentsPanel.append(list);
  syncAgentsContext();
  if (main.job && main.job.kind === "orquestrar") paintPlano(main.job);
}

const agentsAtt = attachBox({ lockKey: "orq-att" });

function orquestrarBox() {
  const box = el("form", "orq");
  box.autocomplete = "off";
  box.append(el("strong", "orq-title", "Orquestrar"));
  const text = el("textarea", "orq-text");
  text.rows = 4;
  text.placeholder = "Objetivo da equipe. Ex.: roteiro de 30 s sobre o sertão e 4 imagens dos personagens. Ctrl+Enter orquestra.";
  text.value = agentsState.objetivo || readDraft("orq");
  agentsState.objetivo = text.value;
  text.addEventListener("input", () => {
    agentsState.objetivo = text.value;
    saveDraft("orq", text.value);
  });
  text.addEventListener("keydown", (event) => {
    if (isCtrlEnter(event)) {
      event.preventDefault();
      if (sendLocks.has("orq")) return;
      box.requestSubmit();
    }
  });
  box.append(text, agentsAtt.root, el("small", "fio-note", "Ctrl+Enter orquestra."));

  const chips = el("div", "orq-chips");
  for (const agent of agentsState.list) {
    const chip = button(`${agent.emoji ? `${agent.emoji} ` : ""}${agent.nome}`, () => {
      if (agentsState.chosen.has(agent.id)) agentsState.chosen.delete(agent.id);
      else agentsState.chosen.add(agent.id);
      chip.classList.toggle("is-on", agentsState.chosen.has(agent.id));
      chip.setAttribute("aria-pressed", String(agentsState.chosen.has(agent.id)));
      saveChosen();
      paintTrocas(trocas);
    }, `chip ${agent.provider}`);
    chip.classList.toggle("is-on", agentsState.chosen.has(agent.id));
    chip.setAttribute("aria-pressed", String(agentsState.chosen.has(agent.id)));
    if (agent.papel) chip.title = String(agent.papel).slice(0, 240);
    chips.append(chip);
  }
  box.append(chips);

  const opts = el("div", "orq-opts");
  const juntar = el("label", "orq-check");
  const juntarBox = el("input");
  juntarBox.type = "checkbox";
  juntarBox.checked = agentsState.juntar;
  juntarBox.addEventListener("change", () => {
    agentsState.juntar = juntarBox.checked;
  });
  juntar.append(juntarBox, el("span", "", "Juntar no fim"));
  const ctx = el("label", "orq-check orq-ctx hidden");
  const ctxBox = el("input");
  ctxBox.type = "checkbox";
  ctxBox.checked = agentsState.contexto;
  ctxBox.addEventListener("change", () => {
    agentsState.contexto = ctxBox.checked;
  });
  ctx.append(ctxBox, el("span", "orq-ctx-text", "Usar esta conversa como contexto"));
  const aprovar = el("label", "orq-check");
  const aprovarBox = el("input");
  aprovarBox.type = "checkbox";
  aprovarBox.checked = agentsState.aprovar;
  aprovarBox.addEventListener("change", () => {
    agentsState.aprovar = aprovarBox.checked;
  });
  aprovar.append(aprovarBox, el("span", "", "Aprovar antes de continuar"));
  aprovar.title = "Depois de cada etapa que outras usam, a equipe espera você aprovar ou pedir para refazer.";
  opts.append(juntar, aprovar, ctx);
  box.append(opts);

  const trocas = el("details", "orq-trocas");
  trocas.append(el("summary", "", "Trocar modelo só desta vez"));
  trocas.append(el("div", "orq-trocas-body"));
  paintTrocas(trocas);
  box.append(trocas);

  const actions = el("div", "orq-actions");
  const go = el("button", "orq-go", "Orquestrar");
  go.type = "submit";
  const stop = button("Cancelar", async () => {
    if (!main.job) return;
    stop.disabled = true;
    stop.textContent = "Cancelando…";
    try {
      await cancelJob(main.job.id);
    } catch (error) {
      stop.disabled = false;
      stop.textContent = "Cancelar";
      toast(`Não consegui cancelar: ${error.message}`);
    }
  }, "orq-cancel hidden");
  const resumoBtn = resumoButton(() => main.job, () => main.watcher);
  resumoBtn.classList.add("orq-resumo", "hidden");
  actions.append(go, stop, resumoBtn, el("span", "orq-clock"));
  box.append(actions);
  box.append(el("div", "plano"));
  box.append(el("p", "orq-err err hidden"));

  box.addEventListener("submit", (event) => {
    event.preventDefault();
    startOrquestrar();
  });
  return box;
}

function paintTrocas(details) {
  const body = $(".orq-trocas-body", details);
  if (!body) return;
  body.innerHTML = "";
  const chosen = agentsState.list.filter((agent) => agentsState.chosen.has(agent.id));
  if (!chosen.length) body.append(el("small", "", "Marque pelo menos um agente."));
  for (const agent of chosen) {
    const troca = agentsState.trocas[agent.id] || {};
    const row = el("div", "troca-row");
    const model = modelSelect(agent.provider, troca.model || agent.model, "troca-model");
    const effort = effortSelect(troca.effort || agent.effort, "troca-effort");
    const update = () => {
      const changed = model.value !== (agent.model || "") || effort.value !== (agent.effort || "");
      if (changed) agentsState.trocas[agent.id] = { model: model.value, effort: effort.value };
      else delete agentsState.trocas[agent.id];
      $$(`.agent-card[data-id="${agent.id}"] .agent-meta`, agentsPanel).forEach((node) => {
        node.textContent = agentMeta(agent);
      });
    };
    model.addEventListener("change", update);
    effort.addEventListener("change", update);
    row.append(el("span", `who ${agent.provider}`, agent.nome), model, effort);
    body.append(row);
  }
}

/* A caixa "usar esta conversa" só aparece quando há um fio aberto. */
function syncAgentsContext() {
  const ctx = $(".orq-ctx", agentsPanel);
  if (!ctx) return;
  const aberto = thread.raiz != null && Boolean($(".fio-dock", results)) && !results.classList.contains("is-chat");
  ctx.classList.toggle("hidden", !aberto);
  if (aberto) $(".orq-ctx-text", ctx).textContent = `Usar esta conversa (#${thread.raiz}) como contexto`;
}

function orqError(message) {
  const box = $(".orq-err", agentsPanel);
  if (!box) return;
  box.textContent = message || "";
  box.classList.toggle("hidden", !message);
}

function startOrquestrar() {
  return withSendLock("orq", startOrquestrarNow);
}

async function startOrquestrarNow() {
  orqError("");
  if (main.job && main.job.status === "running") {
    orqError("Já tem uma tarefa rodando. Espere ou cancele.");
    return;
  }
  const objetivo = ($(".orq-text", agentsPanel).value || "").trim();
  if (!objetivo) {
    orqError("Escreva o objetivo da equipe.");
    return;
  }
  const agentes = [...agentsState.chosen];
  if (!agentes.length) {
    orqError("Marque pelo menos um agente.");
    return;
  }
  const usarFio = agentsState.contexto && !$(".orq-ctx", agentsPanel).classList.contains("hidden");
  let data;
  const go = $(".orq-go", agentsPanel);
  if (go) go.disabled = true;
  try {
    const anexos = await agentsAtt.upload();
    data = await startJob(
      {
        kind: "orquestrar",
        objetivo,
        agentes,
        juntar: agentsState.juntar,
        aprovar: agentsState.aprovar,
        run_id: usarFio ? thread.lastId : null,
        trocas: agentsState.trocas,
        ...(anexos.length ? { anexos } : {}),
      },
      "orq",
    );
    if (anexos.length) agentsAtt.clear();
  } catch (error) {
    if (go) go.disabled = false;
    orqError(error.message);
    return;
  }
  clearDraft("orq");
  agentsState.objetivo = "";
  $(".orq-text", agentsPanel).value = "";
  main.baseMs = 0;
  main.baseAt = Date.now();
  stopChatLive();
  followMainJob(data.job);
}

function mandarAgente(agent) {
  return withSendLock("orq", () => mandarAgenteNow(agent));
}

async function mandarAgenteNow(agent) {
  orqError("");
  const pedido = ($(".orq-text", agentsPanel).value || "").trim();
  if (!pedido) {
    orqError(`Escreva na caixa Orquestrar o pedido para ${agent.nome}.`);
    $(".orq-text", agentsPanel).focus();
    return;
  }
  if (main.job && main.job.status === "running") {
    orqError("Já tem uma tarefa rodando. Espere ou cancele.");
    return;
  }
  const troca = agentsState.trocas[agent.id] || {};
  let data;
  try {
    data = await startJob(
      {
        kind: "ask",
        provider: agent.provider,
        model: troca.model || agent.model || "",
        effort: troca.effort || agent.effort || "",
        system: agent.papel || "",
        prompt: pedido,
      },
      "orq",
    );
  } catch (error) {
    orqError(error.message);
    return;
  }
  clearDraft("orq");
  agentsState.objetivo = "";
  $(".orq-text", agentsPanel).value = "";
  main.baseMs = 0;
  main.baseAt = Date.now();
  stopChatLive();
  followMainJob(data.job);
}

function agentCard(agent) {
  const card = el("article", `agent-card ${agent.provider}`);
  card.dataset.id = agent.id;
  const top = el("header");
  top.append(el("strong", "", `${agent.emoji ? `${agent.emoji} ` : ""}${agent.nome}`));
  top.append(el("small", "agent-meta", agentMeta(agent)));
  card.append(top);
  if (agent.papel) card.append(el("p", "agent-papel", agent.papel));
  const actions = el("div", "agent-actions");
  actions.append(
    button("Mandar pedido", () => mandarAgente(agent), "agent-send"),
    button("Editar", () => {
      agentsState.editing = agent.id;
      renderAgents();
    }),
    button("Apagar", async () => {
      const sim = await confirmar({
        titulo: `Apagar o agente ${agent.nome}?`,
        texto: "Ele sai da lista de agentes. Isso não pode ser desfeito.",
        ok: "Apagar",
        perigo: true,
      });
      if (!sim) return;
      try {
        await api("/api/agents/apagar", { method: "POST", json: { id: agent.id } });
        agentsState.chosen.delete(agent.id);
        saveChosen();
        await loadAgents();
      } catch (error) {
        orqError(error.message);
      }
    }, "agent-del"),
  );
  card.append(actions);
  return card;
}

function agentForm(agent) {
  const form = el("form", "agent-form");
  form.autocomplete = "off";
  const field = (text, input) => {
    const wrap = el("label", "agent-field");
    wrap.append(el("span", "", text), input);
    return wrap;
  };
  const nome = el("input");
  nome.value = agent ? agent.nome : "";
  nome.placeholder = "Ex.: Pesquisador";
  nome.required = true;
  const emoji = el("input");
  emoji.value = agent ? agent.emoji || "" : "";
  emoji.placeholder = "🙂";
  emoji.maxLength = 8;
  const provider = el("select");
  for (const [value, text] of [["claude", "Claude"], ["codex", "Codex"]]) {
    const option = el("option", "", text);
    option.value = value;
    provider.append(option);
  }
  provider.value = agent ? agent.provider : "claude";
  const model = modelSelect(provider.value, agent ? agent.model : "", "agent-model");
  provider.addEventListener("change", () => fillModelSelect(model, provider.value));
  const effort = effortSelect(agent ? agent.effort : "medium");
  const papel = el("textarea");
  papel.rows = 5;
  papel.value = agent ? agent.papel || "" : "";
  papel.placeholder = "Instruções do agente: quem ele é, o que entrega, o que evitar.";
  const row = el("div", "agent-row");
  row.append(field("Nome", nome), field("Emoji", emoji));
  const row2 = el("div", "agent-row");
  row2.append(field("IA", provider), field("Modelo", model), field("Esforço", effort));
  const actions = el("div", "agent-actions");
  const save = el("button", "agent-save", agent ? "Salvar" : "Criar agente");
  save.type = "submit";
  actions.append(save, button("Cancelar", () => {
    agentsState.editing = null;
    renderAgents();
  }));
  const err = el("p", "err hidden");
  form.append(el("strong", "", agent ? `Editar ${agent.nome}` : "Novo agente"), row, row2, field("Papel", papel), actions, err);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    save.disabled = true;
    try {
      const data = await api("/api/agents/salvar", {
        method: "POST",
        json: {
          id: agent ? agent.id : null,
          nome: nome.value,
          emoji: emoji.value,
          provider: provider.value,
          model: model.value,
          effort: effort.value,
          papel: papel.value,
        },
      });
      agentsState.editing = null;
      if (!agent && data.agent) {
        agentsState.chosen.add(data.agent.id);
        saveChosen();
      }
      await loadAgents();
    } catch (error) {
      err.textContent = error.message;
      err.classList.remove("hidden");
      save.disabled = false;
    }
  });
  return form;
}

/* Plano ao vivo: cada tarefa com o agente, o estado e o tempo. */
function paintPlano(job) {
  const box = $(".plano", agentsPanel);
  if (!box) return;
  const running = job.status === "running";
  const actions = $(".orq-actions", agentsPanel);
  if (actions) {
    $(".orq-go", actions).disabled = running;
    const stop = $(".orq-cancel", actions);
    stop.classList.toggle("hidden", !running);
    if (!running) {
      stop.disabled = false;
      stop.textContent = "Cancelar";
    }
    const resumoBtn = $(".orq-resumo", actions);
    resumoBtn.classList.toggle("hidden", !running);
    syncResumoButton(resumoBtn, job);
    $(".orq-clock", actions).textContent = running ? `Rodando… ${clock(job.elapsed_ms)}` : "";
  }
  // A pessoa está digitando um ajuste? Não redesenha por baixo dela (só o cabeçalho acima já foi atualizado).
  if (box.contains(document.activeElement) && document.activeElement.tagName === "INPUT") return;
  // Só redesenha o plano quando algo mudou de verdade; entre uma consulta e outra só os tempos andam.
  const sig = JSON.stringify([
    job.status,
    job.resumo_estado,
    (job.resumo || "").length,
    (job.plano || []).map((t) => [t.estado, t.titulo, t.agente, t.refeita, t.depende_de, t.ms != null]),
  ]);
  if (box.dataset.sig === sig) {
    for (const tarefa of job.plano || []) {
      const ms = tarefa.ms != null ? $(`small[data-ms="${tarefa.indice ?? ""}"]`, box) : null;
      if (ms) ms.textContent = clock(tarefa.ms);
    }
    return;
  }
  box.dataset.sig = sig;
  box.innerHTML = "";
  const plano = job.plano || [];
  const status = { running: "trabalhando", done: "pronto", cancelled: "cancelado", error: "erro" }[job.status] || job.status;
  const head = el("header", "plano-head");
  head.append(el("strong", "", "Plano"), el("span", `plano-estado ${job.status}`, status));
  box.append(head);
  if (!plano.length) {
    box.append(el("p", "plano-vazio", running ? "O planejador está dividindo as tarefas…" : "Sem plano."));
  }
  const list = el("ol", "plano-lista");
  for (const tarefa of plano) {
    const item = el("li", `tarefa ${tarefa.estado}`);
    const top = el("div", "tarefa-top");
    top.append(
      el("span", `tarefa-estado ${tarefa.estado}`, ESTADO_PLANO[tarefa.estado] || tarefa.estado),
      el("strong", "", `${tarefa.emoji ? `${tarefa.emoji} ` : ""}${tarefa.agente}`),
    );
    if (tarefa.ms != null) {
      const ms = el("small", "", clock(tarefa.ms));
      ms.dataset.ms = String(tarefa.indice ?? "");
      top.append(ms);
    }
    item.append(top, el("span", "tarefa-titulo", tarefa.titulo));
    if ((tarefa.depende_de || []).length) {
      item.append(el("small", "tarefa-deps", `depois de ${tarefa.depende_de.map((dep) => dep + 1).join(", ")}`));
    }
    if (tarefa.estado === "aguardando" && running) item.append(aprovacaoRow(job, tarefa));
    list.append(item);
  }
  if (plano.length) box.append(list);
  if (job.resumo || job.resumo_estado === "gerando") {
    const resumo = resumoBox(job);
    if (resumo) box.append(resumo);
  }
}

/* Etapa pronta esperando a pessoa: Aprovar (as dependentes andam) ou Refazer (com ajuste opcional). */
function aprovacaoRow(job, tarefa) {
  const row = el("div", "tarefa-acoes aprovar");
  const ajuste = el("input", "tarefa-ajuste");
  ajuste.placeholder = "Ajuste para refazer (opcional)";
  ajuste.value = agentsState.ajustes[tarefa.indice] || "";
  ajuste.addEventListener("input", () => {
    agentsState.ajustes[tarefa.indice] = ajuste.value;
  });
  const decidir = (acao) =>
    withSendLock(`etapa.${job.id}.${tarefa.indice}`, async () => {
      row.querySelectorAll("button").forEach((item) => {
        item.disabled = true;
      });
      try {
        const data = await api(`/api/jobs/${encodeURIComponent(job.id)}/etapa`, {
          method: "POST",
          json: { indice: tarefa.indice, acao, pedido: acao === "refazer" ? ajuste.value.trim() : "" },
        });
        delete agentsState.ajustes[tarefa.indice];
        ajuste.blur();
        paintPlano(data.job);
      } catch (error) {
        orqError(error.message);
        row.querySelectorAll("button").forEach((item) => {
          item.disabled = false;
        });
      }
    });
  row.append(ajuste, button("Aprovar", () => decidir("aprovar"), "tarefa-ok"), button("Refazer", () => decidir("refazer"), "tarefa-redo"));
  return row;
}

/* O painel Agentes começa recolhido e a escolha fica lembrada. */
const AGENTS_OPEN_KEY = "mesa.agentes.aberto";

function readFlag(key) {
  try {
    return localStorage.getItem(key);
  } catch (error) {
    return null;
  }
}

function setAgentsOpen(open, persist = true) {
  $(".res-body").classList.toggle("show-agents", open);
  const toggle = $("#agents-toggle");
  toggle.setAttribute("aria-expanded", String(open));
  toggle.classList.toggle("is-on", open);
  if (!persist) return;
  try {
    localStorage.setItem(AGENTS_OPEN_KEY, open ? "1" : "0");
  } catch (error) {
    /* armazenamento bloqueado */
  }
}

$("#agents-toggle").addEventListener("click", () => {
  setAgentsOpen(!$(".res-body").classList.contains("show-agents"));
});

/* ---------- início ---------- */

async function resumeRunningJob() {
  try {
    const data = await api("/api/jobs");
    const jobsList = data.jobs || [];
    const seguindo = jobsList.find((job) => job.status === "running" && job.kind === "seguir");
    if (seguindo && seguindo.raiz != null) {
      await openFio(seguindo.raiz);
      if ($(".fio-live", results)) followThreadJob(seguindo);
      return;
    }
    const running = jobsList.find((job) => job.status === "running" && job.kind !== "continuar" && job.kind !== "seguir");
    if (running) {
      main.baseMs = running.elapsed_ms || 0;
      main.baseAt = Date.now();
      followMainJob(running);
    }
  } catch (error) {
    /* sem jobs para retomar */
  }
}

async function start() {
  setHistoryCollapsed(readFlag(HISTORY_COLLAPSED_KEY) === "1", false);
  setAgentsOpen(readFlag(AGENTS_OPEN_KEY) === "1", false);
  const prefs = readPrefs();
  setMode(prefs.mode || "ask");
  setSelect($("#provider"), prefs.provider);
  setSelect($("#effort"), prefs.effort);
  setSelect($("#first"), prefs.first);
  setSelect($("#second"), prefs.second);
  fillModels(prefs.model);
  if (!promptBox.value) promptBox.value = readDraft("main");
  loadStatus();
  loadHistory();
  refreshFilaCount();
  setInterval(pollOnce, 30000);
  await loadModels();
  fillModels(prefs.model);
  await loadAgents();
  await resumeRunningJob();
  if (!results.children.length) results.append(emptyState());
  scheduleRota();
}

start();
