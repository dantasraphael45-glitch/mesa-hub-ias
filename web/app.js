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
    if (response.status === 401) sessaoExpirada();
    const failure = new Error(response.status === 401 ? "A Mesa foi reiniciada." : data.error || `Falha (${response.status})`);
    failure.status = response.status;
    throw failure;
  }
  return data;
}

/* A Mesa reiniciou e esta janela perdeu o acesso: para os relógios e as consultas e explica o que fazer. */
let sessaoAviso = null;

function sessaoExpirada() {
  if (sessaoAviso) return;
  sessaoAviso = el("div", "sessao-banner");
  sessaoAviso.setAttribute("role", "alert");
  sessaoAviso.append(
    el("span", "", "A Mesa foi reiniciada. Abra de novo pelo atalho para continuar. O que já estava pronto ficou no histórico."),
    button("Recarregar", () => location.reload()),
  );
  document.body.append(sessaoAviso);
  for (const quem of [main, thread]) {
    if (quem.watcher) quem.watcher.stop();
    quem.watcher = null;
    quem.busy = false;
  }
  $$(".card.pending", results).forEach((card) => {
    card.classList.remove("pending");
    $(".papel", card).replaceChildren(recado("alerta", "Não dá para acompanhar daqui.", "A Mesa foi reiniciada enquanto este pedido rodava.", "neutro"));
  });
  pintarPedido();
}

/* O leitor de tela só ouve esta linha. O texto ao vivo e os cartões não são anunciados. */
let anuncioTimer = null;

function anunciar(texto) {
  const linha = $("#avisos");
  linha.textContent = "";
  clearTimeout(anuncioTimer);
  anuncioTimer = setTimeout(() => (linha.textContent = texto), 60);
}

/* Aviso curto embaixo (no lugar de alert, que trava a página e o acompanhamento dos trabalhos). */
function toast(message, { bad = true, ms = bad ? 8000 : 3500, acao = null } = {}) {
  const box = $("#toasts");
  const texto = String(message || "Algo deu errado.");
  const item = el("div", `toast${bad ? " is-bad" : ""}`);
  if (bad) item.append(svg("alerta"));
  item.append(el("span", "", texto));
  if (acao) {
    item.append(
      button(acao[0], () => {
        item.remove();
        acao[1]();
      }, "toast-acao"),
    );
  }
  item.append(bIcone("fechar", "Fechar aviso", () => item.remove()));
  box.append(item);
  while (box.children.length > 3) box.firstChild.remove();
  setTimeout(() => item.remove(), ms);
  anunciar(texto);
}

window.addEventListener("unhandledrejection", (event) => {
  const reason = event.reason;
  if (reason && reason.status === 401) return;
  toast(`Algo deu errado: ${(reason && reason.message) || "erro sem detalhe"}`);
});

/* Janela nativa (<dialog>): prende o foco, Esc fecha só a de cima e o foco volta para onde estava.
 * `montar(fechar)` devolve o conteúdo. A promessa resolve com o valor passado a fechar (Esc = null). */
function janela(titulo, montar, { classe = "", focar } = {}) {
  return new Promise((resolve) => {
    const antes = document.activeElement;
    const dialog = el("dialog", classe);
    dialog.setAttribute("aria-label", titulo);
    let fechada = false;
    const fechar = (valor = null) => {
      if (fechada) return;
      fechada = true;
      dialog.close();
      dialog.remove();
      if (antes && antes.isConnected && antes.focus) antes.focus();
      resolve(valor);
    };
    const topo = el("div", "dlg-topo");
    topo.append(el("h2", "", titulo), bIcone("fechar", "Fechar", () => fechar()));
    dialog.append(topo, ...montar(fechar));
    dialog.addEventListener("cancel", (event) => {
      event.preventDefault();
      fechar();
    });
    dialog.addEventListener("mousedown", (event) => {
      const r = dialog.getBoundingClientRect();
      const fora = event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom;
      if (event.target === dialog && fora) fechar();
    });
    document.body.append(dialog);
    dialog.showModal();
    const alvo = focar && $(focar, dialog);
    if (alvo) alvo.focus();
  });
}

/* Resolve true/false. O foco começa em Cancelar. */
function confirmar({ titulo, texto, codigo, ok = "Confirmar", perigo = false, cancelar = "Cancelar" }) {
  return janela(
    titulo,
    (fechar) => {
      const partes = [];
      if (texto) partes.push(el("p", "", texto));
      if (codigo) partes.push(el("pre", "", codigo));
      const acoes = el("div", "dlg-acoes");
      acoes.append(button(cancelar, () => fechar(false), "b-linha dlg-cancelar"), button(ok, () => fechar(true), `b-cheio dlg-ok${perigo ? " b-apagar" : ""}`));
      return [...partes, acoes];
    },
    { focar: ".dlg-cancelar" },
  ).then(Boolean);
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

/* Ícone do conjunto da página (index.html). `nome` é sempre fixo no código, nunca vem de dados. */
function svg(nome, extra = "") {
  const caixa = document.createElement("template");
  caixa.innerHTML = MesaUI.ico(nome, extra);
  return caixa.content.firstChild;
}

function fig(ia, extra = "") {
  const node = el("i", `fig ${["claude", "codex"].includes(ia) ? ia : "cursor"} ${extra}`.trim());
  node.setAttribute("aria-hidden", "true");
  return node;
}

function figs(ias) {
  const caixa = el("span", "quem-marcas");
  caixa.setAttribute("aria-hidden", "true");
  caixa.append(...ias.map((ia) => fig(ia)));
  return caixa;
}

/* Botão só com ícone: o rótulo vira o nome para o leitor de tela e a dica do mouse. */
function bIcone(icone, rotulo, onClick, classe = "") {
  const node = button("", onClick, `b-icone ${classe}`.trim());
  node.append(svg(icone));
  node.title = rotulo;
  node.setAttribute("aria-label", rotulo);
  return node;
}

/* Botão com ícone e texto. O texto fica em .rotulo para poder mudar sem apagar o ícone. */
function bTexto(icone, rotulo, onClick, classe = "b-quieto") {
  const node = button("", onClick, classe);
  if (icone) node.append(svg(icone));
  node.append(el("span", "rotulo", rotulo));
  return node;
}

function recado(icone, titulo, texto, classe = "") {
  const node = el("div", `recado ${classe}`.trim());
  const corpo = el("div");
  corpo.append(el("strong", "", titulo));
  if (texto) corpo.append(el("span", "", texto));
  node.append(svg(icone), corpo);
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
  return api(body.origem ? "/api/juntar" : "/api/jobs", { method: "POST", json: { projeto_id: window.projetoAtivo?.(), ...body, client_id } });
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
  draftTimers[key] = setTimeout(() => gravarRascunho(key, value), 400);
}

function gravarRascunho(key, value) {
  clearTimeout(draftTimers[key]);
  try {
    if (value) localStorage.setItem(DRAFT_PREFIX + key, value);
    else localStorage.removeItem(DRAFT_PREFIX + key);
  } catch (error) {
    /* armazenamento bloqueado */
  }
}

const clearDraft = (key) => gravarRascunho(key, "");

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
  anunciar("Copiado.");
  if (!trigger || trigger.dataset.copiado) return;
  const alvo = $(".rotulo", trigger) || trigger;
  const before = alvo.textContent;
  trigger.dataset.copiado = "1";
  alvo.textContent = "Copiado";
  setTimeout(() => {
    alvo.textContent = before;
    delete trigger.dataset.copiado;
  }, 1400);
}

/* ---------- partes fixas da tela ---------- */

const results = $("#results");
const palco = $("#palco");
const tampo = $("#tampo");
const form = $("#composer");
const promptBox = $("#prompt");
const wait = $("#wait");
const send = $("#send");
const cancelButton = $("#cancel");
const resumoMainButton = $("#resumo-main");
const ajustarAltura = MesaUI.crescer(promptBox);

/* Pedido que começa conversa (main) e continuação da conversa aberta (thread): cada um com o seu trabalho. */
const main = { job: null, watcher: null, busy: false, showing: false, cancelando: false, baseMs: 0, baseAt: 0, vista: null, nota: "" };
const thread = { raiz: null, lastId: null, runs: [], alvo: "claude", ctx: null, corpo: null, margem: null, job: null, watcher: null, busy: false, cancelando: false, baseMs: 0, baseAt: 0, vista: null, nota: "" };
const decorrido = (quem) => quem.baseMs + (quem.baseAt ? Date.now() - quem.baseAt : 0);
const marcarTempo = (quem, ms) => Object.assign(quem, { baseMs: ms || 0, baseAt: Date.now() });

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
  auto: [["", "a Mesa escolhe"]],
  cursor: [["grok-4.7", "Grok 4.7"]],
  claude: [
    ["claude-haiku-5-5", "Haiku 5.5"],
    ["claude-sonnet-5-6", "Sonnet 5.6"],
    ["claude-opus-5-6", "Opus 5.6"],
    ["claude-fable-5-2", "Fable 5.2"],
  ],
  codex: [
    ["gpt-6-astra", "GPT-6-Astra"],
    ["gpt-6.1-sol", "GPT-6.1-Sol"],
    ["gpt-6-sol", "GPT-6-Sol"],
    ["gpt-6-luna", "GPT-6-Luna"],
  ],
};
const preferredModel = {
  claude: "claude-sonnet-5-6",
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

const nomeModelo = (id) => MesaUI.nomeModelo(id, catalogs || {});
const modeloEsforco = (model, effort) => [nomeModelo(model), effort ? `esforço ${MesaUI.nomeEsforco(effort)}` : ""].filter(Boolean).join(", ");

/* ---------- estado das IAs ---------- */

const lamps = $("#lamps");
let ias = null; // {claude: {available, limite, …}, …}; null enquanto não se sabe

const disponivel = (ia) => !ias || Boolean(ias[ia] && ias[ia].available);
const semIA = () => Boolean(ias) && !disponivel("claude") && !disponivel("codex");
const noLimite = (ia) => (ias && ias[ia] && ias[ia].limite && ias[ia].limite.ativo ? ias[ia].limite : null);

/* Só diz "trabalhando" quando a tela sabe qual IA está com o pedido. */
function iasTrabalhando() {
  const nomes = new Set();
  for (const quem of [main, thread]) {
    if (quem.busy && quem.vista) quem.vista.pendentes.forEach((p) => nomes.add(p.ia));
    if (quem.busy && quem.job) (quem.job.plano || []).forEach((t) => t.estado === "trabalhando" && nomes.add(t.provider));
  }
  return nomes;
}

function renderLamps() {
  if (!ias) return;
  const ocupadas = iasTrabalhando();
  const lista = ["claude", "codex", ...(ias.grok && ias.grok.available ? ["grok"] : [])].filter((id) => ias[id]);
  const estado = (id) => {
    if (!ias[id].available) return ["não encontrado", "is-bad"];
    const limite = noLimite(id);
    if (limite) return [limite.libera_em ? `volta ${quandoVolta(limite.libera_em)}` : "no limite", "is-limite"];
    return [ocupadas.has(id) ? "trabalhando" : "livre", ""];
  };
  const sig = JSON.stringify(lista.map((id) => [id, ias[id].detail, ...estado(id)]));
  if (lamps.dataset.sig === sig) return; // nada mudou: não redesenha
  lamps.dataset.sig = sig;
  lamps.replaceChildren(
    ...lista.map((id) => {
      const [texto, classe] = estado(id);
      const node = el("div", `lamp ${classe}`.trim());
      node.title = ias[id].detail || "";
      node.append(fig(id, classe ? "vazia" : ""), el("strong", "", label(id)), el("span", "", texto));
      return node;
    }),
  );
}

async function loadStatus() {
  const antes = semIA();
  try {
    const data = await api("/api/status");
    ias = Object.fromEntries((data.providers || []).map((item) => [item.id, item]));
    renderLamps();
  } catch (error) {
    if (error.status === 401) return;
    delete lamps.dataset.sig;
    lamps.replaceChildren(el("span", "lamp err-texto", error.message));
  }
  if (antes !== semIA() && tela === "inicio") pintarInicio();
  pintarPedido();
}

/* ---------- markdown seguro: escapa o HTML antes de tudo ---------- */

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
  // \u0000 e \u0001 são marcadores internos: não podem vir do texto da IA.
  const raw = String(source ?? "").replace(/\r\n?/g, "\n").replace(/[\u0000\u0001]/g, "");
  const withBlocks = raw.replace(/^([ \t]*)```[^\n`]*\n([\s\S]*?)(?:^[ \t]*```[ \t]*$|$(?![\s\S]))/gm, (match, recuo, code) => {
    const limpo = recuo ? code.replace(new RegExp(`^[ \\t]{0,${recuo.length}}`, "gm"), "") : code;
    blocks.push(
      `<div class="codigo"><pre class="md-code" tabindex="0"><code>${escapeHtml(limpo.replace(/\n$/, ""))}</code></pre>` +
        `<button type="button" class="copiar-codigo"><span class="rotulo">Copiar código</span></button></div>`,
    );
    return `\u0000${blocks.length - 1}\u0000`;
  });
  return blocosMd(escapeHtml(withBlocks).split("\n"), blocks);
}

const celulasMd = (line) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split(/(?<!\\)\|/).map((cell) => cell.trim().replaceAll("\\|", "|"));
const ehTabela = (lines, i) => lines[i].includes("|") && /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/.test(lines[i + 1] || "") && (lines[i + 1] || "").includes("-") && celulasMd(lines[i]).length === celulasMd(lines[i + 1]).length;

/* Recebe linhas já escapadas. `>` vira `&gt;` no começo da citação. */
function blocosMd(lines, blocks) {
  const out = [];
  let paragraph = [];
  let list = null; // {tag, start, items: [{texto, sub}]}

  const flushParagraph = () => {
    if (paragraph.length) out.push(`<p>${paragraph.map(renderInline).join("<br>")}</p>`);
    paragraph = [];
  };
  const listaHtml = (l) =>
    `<${l.tag}${l.tag === "ol" && l.start !== 1 ? ` start="${l.start}"` : ""}>${l.items
      .map((item) => `<li>${renderInline(item.texto)}${item.extra || ""}${item.sub ? listaHtml(item.sub) : ""}</li>`)
      .join("")}</${l.tag}>`;
  const flushList = () => {
    if (list) out.push(listaHtml(list));
    list = null;
  };
  const flush = () => {
    flushParagraph();
    flushList();
  };

  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    const block = line.match(/^\u0000(\d+)\u0000\s*$/);
    if (block) {
      if (list && !paragraph.length && /^\s+/.test(lines[i + 1] || "")) list.items.at(-1).extra = (list.items.at(-1).extra || "") + blocks[Number(block[1])];
      else {
        flush();
        out.push(blocks[Number(block[1])]);
      }
      continue;
    }
    if (!line.trim()) {
      flushParagraph();
      // Linha em branco entre itens não quebra a lista (senão "1." recomeça a cada item).
      const proxima = lines.slice(i + 1).find((item) => item.trim()) || "";
      if (!/^\s*([-*•]|\d+[.)])\s+/.test(proxima)) flushList();
      continue;
    }
    const heading = line.match(/^(#{1,6})\s+(.*)$/);
    if (heading) {
      flush();
      const level = Math.min(6, heading[1].length + 2);
      out.push(`<h${level} class="md-h">${renderInline(heading[2])}</h${level}>`);
      continue;
    }
    if (/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(line)) {
      flush();
      out.push("<hr>");
      continue;
    }
    if (/^\s*&gt;/.test(line)) {
      flush();
      const dentro = [];
      while (i < lines.length && /^\s*&gt;/.test(lines[i])) dentro.push(lines[i++].replace(/^\s*&gt; ?/, ""));
      i -= 1;
      out.push(`<blockquote>${blocosMd(dentro, blocks)}</blockquote>`);
      continue;
    }
    if (ehTabela(lines, i)) {
      flush();
      const cabeca = celulasMd(line);
      const linhas = [];
      i += 2;
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) linhas.push(celulasMd(lines[i++]));
      i -= 1;
      const fila = (cells, tag) => `<tr>${cabeca.map((_, n) => `<${tag}>${renderInline(cells[n] || "")}</${tag}>`).join("")}</tr>`;
      out.push(`<div class="tabela" tabindex="0" role="region" aria-label="Tabela"><table><thead>${fila(cabeca, "th")}</thead><tbody>${linhas.map((l) => fila(l, "td")).join("")}</tbody></table></div>`);
      continue;
    }
    const itemLista = line.match(/^(\s*)([-*•]|(\d+)[.)])\s+(.*)$/);
    if (itemLista) {
      flushParagraph();
      const tag = itemLista[3] ? "ol" : "ul";
      const nova = { tag, start: Number(itemLista[3] || 1), items: [] };
      const item = { texto: itemLista[4].replace(/^\[([ xX])\]\s/, (m, x) => (x === " " ? "☐ " : "☑ ")) };
      const recuada = itemLista[1].replaceAll("\t", "    ").length >= 2;
      if (list && recuada) {
        const pai = list.items.at(-1);
        if (!pai.sub || pai.sub.tag !== tag) pai.sub = pai.sub ? { ...pai.sub } : nova;
        pai.sub.items.push(item);
        continue;
      }
      if (!list || list.tag !== tag) {
        flushList();
        list = nova;
      }
      list.items.push(item);
      continue;
    }
    if (list && /^\s{2,}\S/.test(line)) {
      const pai = list.items.at(-1);
      const alvo = pai.sub ? pai.sub.items.at(-1) : pai;
      alvo.texto += ` ${line.trim()}`; // continuação do mesmo item
      continue;
    }
    flushList();
    paragraph.push(line);
  }
  flush();
  return out.join("");
}

/* Resposta em texto simples, para o .txt: tira só as marcas, não o conteúdo. */
function semMarcas(texto) {
  return String(texto || "")
    .replace(/^\s*```[^\n]*$\n?/gm, "")
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/\*\*([^*\n]+)\*\*/g, "$1")
    .replace(/`([^`\n]+)`/g, "$1")
    .replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, "$1 ($2)")
    .replace(/^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$\n?/gm, "");
}

function mdNode(texto, classe = "") {
  const node = el("div", `md ${classe}`.trim());
  node.innerHTML = renderMarkdown(texto);
  return node;
}

document.addEventListener("click", (event) => {
  const botao = event.target.closest && event.target.closest(".copiar-codigo");
  if (botao) copyText($("code", botao.parentElement).textContent, botao);
});

/* ---------- escolhas de modelo e esforço ---------- */

const EFFORT_OPTIONS = [
  ["", "padrão"],
  ["low", "baixo"],
  ["medium", "médio"],
  ["high", "alto"],
  ["xhigh", "muito alto"],
  ["max", "máximo"],
];

function effortSelect(value, className = "campo", nome = "") {
  const select = el("select", className);
  select.setAttribute("aria-label", nome ? `Esforço de ${nome}` : "Esforço");
  for (const [key, name] of EFFORT_OPTIONS) {
    const option = el("option", "", name);
    option.value = key;
    select.append(option);
  }
  setSelect(select, value || "");
  return select;
}

function modelSelect(provider, value, className = "campo", nome = "") {
  const select = el("select", className);
  select.setAttribute("aria-label", `Modelo de ${nome || label(provider)}`);
  fillModelSelect(select, provider, value || undefined);
  if (value && ![...select.options].some((option) => option.value === value)) {
    const option = el("option", "", nomeModelo(value));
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

/* "às 18:40", "amanhã às 09:00" ou "em 24/12 às 09:00". */
function quandoVolta(iso) {
  const hora = horaLibera(iso);
  if (!hora) return "";
  const data = new Date(iso);
  const dia = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const falta = Math.round((dia(data) - dia(new Date())) / 86400000);
  if (falta <= 0) return `às ${hora}`;
  return falta === 1 ? `amanhã às ${hora}` : `em ${data.toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" })} às ${hora}`;
}

const NOME_OP = { conversa: "Conversa", council: "Juntas", chain: "Uma depois da outra", dispatch: "Divisão", continuar: "Continuação", seguir: "Continuação", orquestrar: "Equipe", refazer_etapa: "Equipe" };
const title = (op) => NOME_OP[op] || "Resposta";

/* ---------- telas: início, trabalho em andamento, conversa ou seção ---------- */

let tela = ""; // "inicio" | "trabalho" | "conversa" | "casa"
let rolou = false; // a pessoa rolou por conta própria desde que esta tela abriu

function mudarTela(nome, { titulo = "", detalhe = "", juntas = false, margem = false } = {}) {
  tela = nome;
  rolou = false;
  tampo.classList.toggle("is-inicio", nome === "inicio");
  tampo.classList.toggle("is-casa", nome === "casa");
  tampo.classList.toggle("tem-juntas", juntas);
  tampo.classList.toggle("com-margem-doca", margem);
  $("#doca").hidden = nome === "casa";
  $("#comecos").hidden = nome !== "inicio";
  $("#pilula").hidden = true;
  const h1 = $("#cabeca-titulo");
  h1.textContent = titulo;
  if (detalhe) h1.append(el("small", "", detalhe));
  if (nome !== "casa") {
    markHouse(null);
    stopChatLive();
  }
  main.showing = nome === "trabalho";
}

for (const tipo of ["wheel", "touchmove"]) palco.addEventListener(tipo, () => (rolou = true), { passive: true });
palco.addEventListener("pointerdown", (event) => {
  if (event.target === palco) rolou = true; // arrastou a barra de rolagem
});
document.addEventListener("keydown", (event) => {
  if (["PageUp", "PageDown", "Home", "End", "ArrowUp", "ArrowDown", " "].includes(event.key) && (event.target === document.body || palco.contains(event.target)) && !event.target.closest("textarea, input, select, button, [role=radiogroup]")) rolou = true;
});

/* Leva o começo do nó ao topo da área de leitura. */
function mostrarInicio(node) {
  if (!node || !node.isConnected) return;
  if (!node.previousElementSibling && node.parentElement.classList.contains("corpo")) palco.scrollTop = 0;
  else palco.scrollTop += node.getBoundingClientRect().top - palco.getBoundingClientRect().top - 10;
}

$("#pilula").addEventListener("click", () => {
  $("#pilula").hidden = true;
  rolou = false;
  mostrarInicio($(".turno:last-of-type", results));
  promptBox.focus({ preventScroll: true });
});
palco.addEventListener("scroll", () => {
  const ultimo = $(".turno:last-of-type", results);
  if (!$("#pilula").hidden && ultimo && ultimo.getBoundingClientRect().top < palco.getBoundingClientRect().bottom - 260) $("#pilula").hidden = true;
}, { passive: true });

/* Texto não salvo em uma seção (receita, agente): pergunta antes de sair. */
let guarda = null; // {mudou(): bool, titulo}

async function podeSair() {
  if (!guarda || !guarda.mudou()) {
    guarda = null;
    return true;
  }
  const sim = await confirmar({ titulo: guarda.titulo, texto: "O que você escreveu aqui ainda não foi salvo.", ok: "Descartar", cancelar: "Continuar escrevendo", perigo: true });
  if (sim) guarda = null;
  return sim;
}
window.addEventListener("beforeunload", (event) => {
  if (guarda && guarda.mudou()) event.preventDefault();
});

/* ---------- início ---------- */

const PRONTAS = [
  { nome: "Planejar a semana", desc: "Sete ideias de conteúdo com objetivo e formato", campos: ["negócio", "público"], texto: "Monte um calendário de 7 dias para {negócio}, voltado a {público}. Para cada dia indique canal, tema, abertura e ação esperada." },
  { nome: "Diagnóstico de vendas", desc: "Encontre gargalos e escolha o próximo teste", campos: ["oferta", "resultados"], texto: "Analise a oferta {oferta} com estes dados: {resultados}. Separe fatos de hipóteses, identifique os gargalos e sugira um teste mensurável." },
  { nome: "Comparar propostas", desc: "Custos, prazos, riscos e dúvidas", campos: ["propostas", "prioridades"], texto: "Compare em tabela estas propostas: {propostas}. Considere {prioridades}. Destaque lacunas e perguntas que ainda preciso fazer." },
  { nome: "5 ganchos para reel", desc: "Aberturas curtas, de até 3 segundos", texto: "Escreva 5 ganchos curtos para um reel sobre: " },
  { nome: "Revisar roteiro", desc: "Aponta o que cortar e o que está confuso", texto: "Revise este roteiro e diga o que cortar:\n\n" },
  { nome: "Imagem de capa", desc: "O Codex gera a imagem", texto: "Crie uma imagem de capa para: " },
  { nome: "Página de vendas", desc: "Título, promessa, provas, oferta e dúvidas", texto: "Escreva a página de vendas deste produto: " },
  { nome: "Legenda e hashtags", desc: "Texto do post a partir do roteiro", texto: "Escreva a legenda e as hashtags deste vídeo:\n\n" },
  { nome: "Vídeo longo em cortes", desc: "Escolhe os melhores trechos da transcrição", texto: "Escolha os 5 melhores trechos desta transcrição para virar vídeo curto:\n\n" },
];

function link(texto, url, classe = "b-linha") {
  const a = el("a", classe, texto);
  a.href = url;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  return a;
}

function pintarInicio() {
  mudarTela("inicio");
  thread.raiz = null;
  stopThreadJob();
  trocarContexto("main");
  const caixa = el("div", "abertura");
  const comecos = $("#comecos");
  comecos.replaceChildren();
  if (semIA()) {
    caixa.append(el("h2", "", "Falta conectar uma IA"), el("p", "", "A Mesa usa o Claude e o Codex instalados neste computador, com a sua conta. Basta um deles para começar."));
    const passos = el("ol", "passos");
    const passo = (texto, ...botoes) => {
      const li = el("li");
      const div = el("div", "", texto);
      if (botoes.length) {
        const linha = el("div", "linha-botoes");
        linha.append(...botoes);
        div.append(linha);
      }
      li.append(div);
      passos.append(li);
    };
    passo("Instale o Claude Code ou o Codex.", link("Como instalar o Claude Code", "https://code.claude.com/docs/en/setup"), link("Como instalar o Codex", "https://developers.openai.com/codex/cli"));
    passo("Abra o que você instalou e entre com a sua conta.");
    const verificar = bTexto("refazer", "Já instalei, verificar de novo", async () => {
      verificar.disabled = true;
      await loadStatus();
      verificar.disabled = false;
      if (semIA()) toast("Ainda não encontrei nenhuma IA. Se acabou de instalar, feche a Mesa e abra de novo.");
      else anunciar("IA encontrada. Pode enviar.");
    }, "b-cheio");
    passo("Volte aqui e confira.", verificar);
    caixa.append(passos);
    results.replaceChildren(caixa);
    return;
  }
  caixa.append(el("h2", "", "O que vamos fazer agora?"));
  results.replaceChildren(caixa);
  const topo = el("div", "comecos-topo");
  topo.append(el("h3", "", "Comece por uma receita"), button("Ver todas", () => abrirCasa("modelos"), "b-quieto"));
  const lista = el("div", "receitas-lista");
  const minhas = receitasFixadas.map((r) => ({ nome: r.nome, desc: r.campos.length ? `Preencha: ${r.campos.join(", ")}` : r.texto, usar: () => usarReceita(r) }));
  for (const r of [...minhas, ...PRONTAS.map((p) => ({ ...p, usar: () => p.campos ? window.Mesa.usarReceita(p) : porTexto(p.texto) }))].slice(0, 6)) {
    const b = button("", r.usar, "receita");
    b.append(el("strong", "", r.nome), el("small", "", r.desc.slice(0, 90)));
    lista.append(b);
  }
  comecos.append(topo, lista);
  palco.scrollTop = 0;
}

let receitasFixadas = [];

async function carregarReceitas() {
  try {
    receitasFixadas = ((await api("/api/modelos-pedido")).modelos || []).filter((r) => r.fixado).slice(0, 4);
  } catch (error) {
    receitasFixadas = [];
  }
  if (tela === "inicio" && receitasFixadas.length) pintarInicio();
}

function usarReceita(receita) {
  if (window.Mesa.usarReceita) window.Mesa.usarReceita(receita);
}

async function novoPedido({ foco = true } = {}) {
  if (!(await podeSair())) return false;
  beginNav();
  activeRunId = null;
  marcarHistorico();
  MesaUI.gaveta(false, false);
  pintarInicio();
  if (foco) promptBox.focus();
  return true;
}

$("#novo-pedido").addEventListener("click", () => novoPedido());

/* Põe um texto no pedido sem apagar o que já estava escrito. */
let ultimoPosto = "";

function porTexto(texto, { fim = true } = {}) {
  const atual = promptBox.value;
  promptBox.value = atual.trim() && atual !== ultimoPosto ? `${atual.replace(/\s+$/, "")}\n\n${texto}` : texto;
  if (promptBox.value === texto) ultimoPosto = texto;
  promptBox.dispatchEvent(new Event("input", { bubbles: true }));
  promptBox.focus();
  if (fim) promptBox.setSelectionRange(promptBox.value.length, promptBox.value.length);
}

async function usarEmPedidoNovo(texto) {
  if (await novoPedido({ foco: false })) porTexto(texto);
}

/* ---------- respostas ---------- */

const JUNTAR = "Junte o melhor das duas respostas em uma versão só.";
const ehJuntada = (run) => run.juntada || String(run.prompt || "").startsWith(JUNTAR);
const ehJuntas = (outputs) => outputs.length === 2 && ["claude", "codex"].every((ia) => outputs.some((item) => item.provider === ia));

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

/* Uma imagem aparece inteira; mais de uma vira grade. Clique abre em outra aba. */
function appendImages(papel, item) {
  const sources = previewImages(item);
  if (sources.length) papel.append(grade(sources, "Imagem criada nesta resposta"));
}

function grade(sources, alt) {
  const links = sources.map((src) => {
    const a = link("", src, "");
    const image = el("img");
    image.src = src;
    image.alt = alt;
    image.loading = "lazy";
    a.append(image);
    return a;
  });
  if (links.length === 1) {
    links[0].className = "unica";
    return links[0];
  }
  const caixa = el("div", "gallery");
  caixa.append(...links);
  return caixa;
}

function assumiuNota(item) {
  const de = item && item.assumiu_de;
  if (!de || !de.provider) return null;
  const volta = quandoVolta(de.libera_em);
  const node = recado("relogio", `O ${label(de.provider)} chegou ao limite de uso.${volta ? ` Volta ${volta}.` : ""}`, `O ${label(item.provider)} assumiu daqui e recebeu o que já estava pronto.`);
  if (Array.isArray(de.avisos) && de.avisos.length) node.lastChild.append(el("small", "", de.avisos.join(" ")));
  return node;
}

const DESCONECTADO = /\b401\b|invalid (?:authentication|api key|bearer)|authentication[_ ]error|please run \/login|not logged in|run `?codex login|unauthorized/i;

/* O que aconteceu, em linguagem de gente. O texto original fica em "Ver detalhe". */
function erroRecado(item) {
  const nome = label(item.provider);
  const erro = item.error || "Erro sem detalhe.";
  if (erro === "Cancelado.") return recado("parar", "Você cancelou este pedido.", item.text ? "O texto abaixo é o que já tinha chegado." : "Nada tinha chegado ainda.", "neutro");
  if (item.limite) {
    const volta = quandoVolta(item.limite.libera_em);
    return comDetalhe(recado("relogio", `O ${nome} chegou ao limite de uso.${volta ? ` Volta ${volta}.` : ""}`, "Seu pedido está guardado."), erro);
  }
  if (DESCONECTADO.test(erro)) return comDetalhe(recado("alerta", `O ${nome} está desconectado.`, "Entre na sua conta e tente de novo.", "err"), erro);
  return recado("alerta", item.text ? `O ${nome} parou antes de terminar.` : `O ${nome} parou antes de responder.`, erro, "err");
}

function comDetalhe(node, erro) {
  const det = el("details");
  det.append(el("summary", "", "Ver detalhe"), el("code", "", erro));
  node.lastChild.append(det);
  return node;
}

let menuSeq = 0;

function nomeArquivo(texto) {
  const base = String(texto || "").split("\n")[0].normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").slice(0, 50).replace(/^-+|-+$/g, "");
  return base || "resposta";
}

/* Copiar e salvar respostas. */
async function exportarResposta(item, pedido, formato, destino) {
  MesaUI.fecharMenu(true);
  const nome = nomeArquivo(pedido);
  const texto = formato === "txt" ? semMarcas(item.text) : item.text;
  try {
    if (destino === "baixar" && formato !== "docx") {
      MesaUI.baixar(`${nome}.${formato}`, texto, formato === "txt" ? "text/plain" : "text/markdown");
    } else {
      const dados = await api("/api/exportar", {
        method: "POST", json: { nome, texto, formato, destino, conversa: thread.lastId, projeto_id: window.projetoAtivo?.() },
      });
      if (destino === "pasta") {
        toast(`Arquivo salvo em ${dados.caminho}`, { bad: false, ms: 6500 });
        return;
      }
      const bytes = Uint8Array.from(atob(dados.base64), (c) => c.charCodeAt(0));
      const link = document.createElement("a");
      link.href = URL.createObjectURL(new Blob([bytes], { type: dados.mime }));
      link.download = dados.nome;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    }
    toast("Download iniciado.", { bad: false });
  } catch (erro) {
    toast(erro.message);
  }
}

function acoesCard(item, { pedido = "", so = false } = {}) {
  const acoes = el("footer", "card-acoes");
  acoes.append(bTexto("copiar", "Copiar", (event) => copyText(item.text, event.currentTarget)));
  const id = `salvar-${(menuSeq += 1)}`;
  const com = el("span", "com-menu");
  const abre = bTexto("salvar", "Salvar", () => {});
  abre.dataset.abre = id;
  abre.setAttribute("aria-expanded", "false");
  abre.setAttribute("aria-controls", id);
  const menu = el("div", "menu menu-itens");
  menu.id = id;
  menu.hidden = true;
  for (const [destino, titulo] of [["baixar", "Baixar"], ["pasta", "Salvar na pasta"]]) {
    menu.append(el("small", "suave", titulo));
    for (const [formato, nome] of [
      ["txt", "Texto simples (.txt)"],
      ["md", "Texto com títulos (.md)"],
      ["docx", "Word (.docx)"],
    ]) {
      const b = button(nome, () => exportarResposta(item, pedido, formato, destino));
      b.setAttribute("aria-label", `${titulo} — ${nome}`);
      menu.append(b);
    }
  }
  com.append(abre, menu);
  acoes.append(com);
  if (so) {
    acoes.append(
      bTexto("", `Seguir só com o ${label(item.provider)}`, () => {
        escolherAlvo(item.provider);
        promptBox.focus();
        anunciar(`Agora só o ${label(item.provider)} responde.`);
      }),
    );
  }
  return acoes;
}

/* Nome de etapa que só interessa por dentro não aparece. */
const etapaVisivel = (task) => (task && !["nesta conversa", "conversa real"].includes(task) ? task : "");

function cartao(ias_, nome, meta) {
  const card = el("article", "card");
  const header = el("header");
  const who = el("span", `who ${ias_.length > 1 ? "dupla" : ias_[0] || ""}`.trim());
  who.append(...ias_.map((ia) => fig(ia)), document.createTextNode(nome));
  header.append(who, el("span", "card-meta", meta));
  header.lastChild.title = meta;
  const papel = el("div", "papel");
  card.append(header, papel);
  return { card, papel };
}

function outputCard(item, opts = {}) {
  const meta = [
    opts.juntada ? `Feita pelo ${label(item.provider)} a partir das duas` : etapaVisivel(item.task_id),
    item.provider === "cursor" ? "" : modeloEsforco(item.model, item.effort),
    item.ms != null ? duracao(item.ms) : "",
    typeof item.cost_usd === "number" && item.cost_usd > 0 ? dolar(item.cost_usd) : "",
  ].filter(Boolean).join(", ");
  const { card, papel } = cartao(opts.juntada ? ["claude", "codex"] : [item.provider], opts.juntada ? "Versão juntada" : label(item.provider), meta);
  if (item.porque) papel.append(el("small", "suave", item.porque));
  if (item.task_id) card.dataset.etapa = item.task_id;
  const troca = assumiuNota(item);
  if (troca) papel.append(troca);
  if (item.ok) {
    papel.append(item.text ? mdNode(item.text) : el("p", "partial-label", "Terminou sem texto."));
    appendImages(papel, item);
    if (item.text) papel.append(acoesCard(item, opts));
    return card;
  }
  papel.append(erroRecado(item));
  // Parou no meio: mostra o que ela chegou a escrever e as imagens que já tinha gerado.
  if (item.text) papel.append(el("p", "partial-label", "Até onde chegou:"), mdNode(item.text, "partial"));
  appendImages(papel, item);
  const botoes = el("div", "card-botoes");
  if (opts.onResume && (item.provider === "claude" || item.provider === "codex")) {
    const parou = item.error === "Cancelado." || item.interrupted;
    botoes.append(bTexto(parou ? "" : "refazer", parou ? "Continuar de onde parou" : "Tentar de novo", () => opts.onResume(item.provider), "b-cheio resume-btn"));
    const outra = item.provider === "claude" ? "codex" : "claude";
    if (opts.trocarIa && item.error !== "Cancelado." && ias && disponivel(outra)) botoes.append(bTexto("", `Mandar para o ${label(outra)}`, () => opts.onResume(outra), "b-linha resume-btn"));
  }
  if (item.text) botoes.append(bTexto("copiar", "Copiar o que chegou", (event) => copyText(item.text, event.currentTarget), "b-linha"));
  if (botoes.children.length) papel.append(botoes);
  else papel.append(el("div", "card-botoes"));
  return card;
}

function duracao(ms) {
  const s = Math.max(1, Math.round(ms / 1000));
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  if (m >= 60) return `${Math.floor(m / 60)} h ${m % 60} min`;
  return s % 60 ? `${m} min ${s % 60} s` : `${m} min`;
}

const dolar = (n) => (n > 0 && n < 0.01 ? "menos de US$ 0,01" : `US$ ${Number(n || 0).toFixed(2).replace(".", ",")}`);

/* Folha de quem ainda está trabalhando: a régua anda com o tempo, não com o progresso. */
function pendingCard(ia, meta = "") {
  const conhecida = ia === "claude" || ia === "codex" || ia === "cursor";
  const { card, papel } = cartao(conhecida ? [ia] : ["claude", "codex"], conhecida ? label(ia) : "Trabalhando", meta);
  card.classList.add("pending");
  const regua = MesaUI.regua(conhecida ? ia : "claude", 0);
  papel.append(regua, el("p", "partial-label", "Trabalhando…"), el("div", "md partial"));
  papel.lastChild.setAttribute("aria-busy", "true");
  return { ia, card, regua };
}

/* Encaixe: quando o trabalho trouxer `parcial: {claude: "texto", codex: "texto"}`, o texto aparece ao vivo aqui. */
function pintarParcial(pendente, job) {
  const texto = job.parcial && job.parcial[pendente.ia];
  if (typeof texto !== "string" || pendente.texto === texto) return;
  pendente.texto = texto;
  const md = $(".md", pendente.card);
  md.innerHTML = renderMarkdown(texto);
  const cursor = el("span", "cursor-vivo");
  (md.lastElementChild && md.lastElementChild.matches("p,h3,h4") ? md.lastElementChild : md).append(cursor);
}

/* Imagens de uma tentativa que nenhuma resposta guardou (achadas pelo horário): a Mesa lembra delas. */
function extraGallery(extra) {
  const imagens = extra.imagens || [];
  const { card, papel } = cartao(["codex"], "Codex", `Tentativa anterior, ${imagens.length} ${imagens.length === 1 ? "imagem já feita" : "imagens já feitas"}`);
  card.classList.add("extra-gallery");
  papel.append(el("p", "partial-label", "A continuação reaproveita estas imagens em vez de gerar de novo."), grade(imagens.map((path) => `/api/previa?path=${encodeURIComponent(path)}`), "Imagem já criada"), el("div", "card-botoes"));
  return card;
}

/* ---------- um pedido e as respostas dele ---------- */

function askNode(prompt, { fixarBotao = false } = {}) {
  const box = el("div", "fio-ask");
  const juntada = String(prompt || "").startsWith(JUNTAR);
  const { texto, anexos, dados } = parseAnexos(juntada ? JUNTAR : prompt);
  const corpo = el("div", "fio-ask-texto");
  const limpo = texto.trim();
  const p = el("p", "", limpo);
  corpo.append(p);
  const linhas = limpo.split("\n").length;
  if (limpo.length > 220 || linhas > 4) p.classList.add("p-longo");
  if (limpo.length > 700 || linhas > 8) {
    p.classList.add("fechado");
    const mais = button("Mostrar o pedido inteiro", () => {
      const fechado = p.classList.toggle("fechado");
      mais.textContent = fechado ? "Mostrar o pedido inteiro" : "Mostrar menos";
      mais.setAttribute("aria-expanded", String(!fechado));
    }, "b-quieto");
    mais.setAttribute("aria-expanded", "false");
    corpo.append(mais);
  }
  if (anexos.length) corpo.append(...anexosEnviados(anexos, dados));
  box.append(corpo);
  const acoes = el("div", "fio-ask-acoes");
  if (limpo && !juntada) acoes.append(bIcone("refazer", "Usar este pedido de novo", () => porTexto(limpo), "usar-btn"));
  if (limpo && !juntada && fixarBotao) acoes.append(bIcone("fixar", "Fixar como regra desta conversa", () => fixar(prompt), "fix-btn"));
  if (acoes.children.length) box.append(acoes);
  return box;
}

function dobra(texto, conteudo) {
  const det = el("details", "dobra");
  const sum = el("summary", "", texto);
  sum.append(svg("abre"));
  const folhas = el("div", "folhas");
  folhas.append(...conteudo);
  det.append(sum, folhas);
  return det;
}

function turnoNode(run, { onResume = null, seguinte = null, naConversa = false } = {}) {
  const turno = el("section", "turno");
  const outputs = run.outputs || [];
  if (run.prompt) turno.append(askNode(run.prompt, { fixarBotao: naConversa }));
  const juntas = ["council", "seguir"].includes(run.op) && ehJuntas(outputs);
  turno.classList.toggle("juntas", juntas);
  const folhas = el("div", "folhas");
  const opts = { onResume, pedido: parseAnexos(run.prompt).texto, so: juntas && naConversa, trocarIa: ["ask", "seguir"].includes(run.op) && outputs.length === 1, juntada: ehJuntada(run) && outputs.length === 1 };
  const card = (item) => outputCard(item, opts);
  const plano = run.op === "orquestrar" && (run.plano || []).length ? planoFeito(run) : null;
  if (plano) folhas.append(plano);
  const final = outputs.at(-1);
  // Conversa e Equipe com versão final: ela vem primeiro e o caminho até ela fica guardado.
  if (outputs.length > 1 && final.task_id === "entrega" && final.ok) {
    const antes = outputs.slice(0, -1);
    folhas.append(card(final), dobra(run.op === "conversa" ? "Ver a discussão" : "Ver o que cada um entregou", antes.map(card)));
  } else {
    const planos = outputs.filter((item) => item.task_id === "plano" && item.ok);
    folhas.append(...outputs.filter((item) => !planos.includes(item)).map(card));
    if (planos.length) folhas.append(dobra("Ver o plano em texto", planos.map(card)));
  }
  if (!outputs.length) folhas.append(el("p", "sem-resposta", "Sem respostas guardadas."));
  turno.append(folhas);
  if (juntas && naConversa && outputs.every((item) => item.ok && item.text) && !(seguinte && ehJuntada(seguinte))) {
    const caixa = el("div", "juncao");
    const chave = el("span", "juncao-chave");
    chave.setAttribute("aria-hidden", "true");
    caixa.append(chave, bTexto("juntar", "Juntar o melhor das duas", () => juntar(run), "b-cheio juntar-btn"));
    turno.append(caixa);
  }
  for (const extra of run.inventario_extra || []) folhas.append(extraGallery(extra));
  return turno;
}

function juntar(run) {
  const quem = disponivel("claude") && !(noLimite("claude") && !noLimite("codex")) ? "claude" : "codex";
  startSeguir({ prompt: JUNTAR, alvo: quem, origem: run.id });
}

function montarConversa(turnos, margem) {
  const caixa = el("div", "conversa com-margem");
  const corpo = el("div", "corpo");
  corpo.append(...turnos);
  caixa.append(corpo, margem);
  results.replaceChildren(caixa);
  return corpo;
}

/* ---------- a conversa aberta ---------- */

const threadProviders = (runs) => ["claude", "codex"].filter((ia) => runs.some((run) => (run.outputs || []).some((item) => item.provider === ia)));

function stopThreadJob() {
  if (thread.watcher) thread.watcher.stop();
  Object.assign(thread, { watcher: null, busy: false, cancelando: false, vista: null });
}

/* rolagem: "inicio" = começo do pedido mais recente; "manter" = não mexe; "fim" = acabou um trabalho (só mexe se a pessoa não rolou). */
async function openFio(runId, fallbackRun = null, { keepJob = false, herdar = false, rolagem = "inicio" } = {}) {
  const token = beginNav();
  let runs = [];
  try {
    runs = (await api(`/api/history/${encodeURIComponent(runId)}/fio`)).runs || [];
  } catch (error) {
    if (error.status !== 401 && !fallbackRun && stillNav(token)) toast(error.message);
  }
  if (!stillNav(token)) return; // a pessoa já foi para outra tela enquanto carregava
  if (runs.length) {
    const job = keepJob && thread.busy && thread.raiz === runs[0].id ? thread.job : null;
    renderFio(runs, { herdar, rolagem });
    if (job) followThreadJob(job, { mover: false });
    else reattachThread(runs[0].id);
  } else if (fallbackRun) {
    mudarTela("trabalho", { titulo: title(fallbackRun.op), juntas: ehJuntas(fallbackRun.outputs || []) });
    main.showing = false;
    montarConversa([turnoNode(fallbackRun)], el("aside", "margem"));
    palco.scrollTop = 0;
  }
}

function renderFio(runs, { herdar = false, rolagem = "inicio" } = {}) {
  const raiz = runs[0];
  const mesma = tela === "conversa" && thread.raiz === raiz.id;
  const topo = palco.scrollTop;
  const tinhaRolado = rolou;
  const abertas = mesma && thread.margem ? Object.fromEntries($$("details", thread.margem).map((d) => [d.dataset.nota, d.open])) : {};
  const focoNota = thread.margem && thread.margem.contains(document.activeElement);
  stopThreadJob();
  const presentes = threadProviders(runs);
  if (!mesma) {
    const unica = presentes[0] || "claude";
    thread.alvo = presentes.length > 1 ? "todos" : ias && !disponivel(unica) ? (unica === "claude" ? "codex" : "claude") : unica;
  }
  Object.assign(thread, { runs, raiz: raiz.id, lastId: runs.at(-1).id });
  const juntas = runs.some((run) => ["council", "seguir"].includes(run.op) && ehJuntas(run.outputs || []));
  const n = runs.length - 1;
  mudarTela("conversa", { titulo: title(raiz.op), detalhe: n ? `${n} ${n === 1 ? "continuação" : "continuações"}` : localWhen(raiz.created_at), juntas, margem: true });
  const onResume = (provider) => startSeguir({ prompt: "", alvo: provider });
  thread.margem = margemNode(runs, abertas);
  thread.corpo = montarConversa(runs.map((run, i) => turnoNode(run, { onResume, seguinte: runs[i + 1], naConversa: true })), thread.margem);
  if (focoNota) $(".fix-add input", thread.margem)?.focus({ preventScroll: true });
  trocarContexto(`fio.${raiz.id}`, { herdar });
  if (rolagem === "manter") palco.scrollTop = topo;
  else if (rolagem === "fim" && tinhaRolado) {
    palco.scrollTop = topo;
    rolou = true;
    $("#pilula").hidden = false;
  } else mostrarInicio(thread.corpo.lastElementChild);
}

// Reabrir uma conversa não pode esconder a IA que ainda está trabalhando nela.
async function reattachThread(raiz) {
  let job = null;
  try {
    job = ((await api("/api/jobs")).jobs || []).find((item) => item.status === "running" && item.kind === "seguir" && item.raiz === raiz) || null;
  } catch (error) {
    job = null;
  }
  if (job && !thread.busy && tela === "conversa" && thread.raiz === raiz) followThreadJob(job);
}

async function showRunningJob(job) {
  if (!(await podeSair())) return;
  MesaUI.gaveta(false, false);
  activeRunId = job.kind === "seguir" && job.raiz != null ? job.raiz : null;
  marcarHistorico();
  if (activeRunId != null) return openFio(activeRunId);
  if (main.job && main.job.id === job.id) job = main.job;
  followMainJob(job);
}

/* ---------- notas da conversa (margem) ---------- */

function nota(chave, titulo, n, aberta) {
  const det = el("details");
  det.dataset.nota = chave;
  det.open = aberta;
  const sum = el("summary", "", titulo);
  if (n) sum.append(" ", el("span", "n", String(n)));
  sum.append(svg("abre", "seta"));
  const corpo = el("div", "nota-corpo");
  det.append(sum, corpo);
  return { det, corpo };
}

const margemLarga = () => tampo.clientWidth >= (tampo.classList.contains("tem-juntas") ? 1480 : 1100); // mesmas medidas do CSS

function margemNode(runs, abertas = {}) {
  const margem = el("aside", "margem");
  margem.setAttribute("aria-label", "Notas da conversa");
  const larga = margemLarga();
  const aberta = (chave, padrao = larga) => abertas[chave] ?? padrao;

  const regras = runs[0].fixadas || [];
  const fix = nota("regras", "Regras fixadas", regras.length || "nenhuma", aberta("regras"));
  fix.det.classList.add("fixadas");
  regras.forEach((texto, index) => {
    const linha = el("div", "regra");
    linha.append(el("span", "", texto), bIcone("fechar", `Tirar a regra: ${texto.slice(0, 60)}`, () => salvarFixadas(regras.filter((_, i) => i !== index)), "fix-del"));
    fix.corpo.append(linha);
  });
  fix.corpo.append(el("p", "suave", "Valem em toda continuação desta conversa."));
  const add = el("form", "fix-add");
  const input = el("input", "campo");
  input.placeholder = "Nova regra";
  input.setAttribute("aria-label", "Nova regra");
  const ok = el("button", "b-linha", "Fixar");
  ok.type = "submit";
  add.append(input, ok);
  add.addEventListener("submit", (event) => {
    event.preventDefault();
    const texto = input.value.trim();
    if (texto) salvarFixadas([...regras, texto]);
  });
  fix.corpo.append(add);
  margem.append(fix.det);

  const arquivos = [...new Set(runs.flatMap((run) => (run.outputs || []).flatMap((item) => [...((item.inventario || {}).arquivos || []), ...((item.inventario || {}).imagens || [])])))];
  const arq = nota("arquivos", "Arquivos", arquivos.length || "nenhum", aberta("arquivos"));
  if (!arquivos.length) arq.corpo.append(el("p", "suave", "O que as IAs criarem nesta conversa aparece aqui."));
  for (const caminho of arquivos.slice(0, 40)) {
    const nome = String(caminho).split(/[\\/]/).pop();
    const abrir = () => postJson("/api/galeria/abrir", { path: caminho });
    const linha = el("div", "arq");
    const b = button(nome, abrir, "arq-nome");
    b.title = `Mostrar na pasta: ${caminho}`;
    linha.append(svg("arquivo"), b, bIcone("copiar", `Copiar o caminho de ${nome}`, () => {
      copyText(caminho);
      toast("Caminho copiado.", { bad: false });
    }), bIcone("pasta", `Abrir a pasta de ${nome}`, abrir));
    arq.corpo.append(linha);
  }
  margem.append(arq.det);

  const comResumo = [...runs].reverse().find((run) => run.resumo || run.resumo_estado === "gerando");
  paintResumo(margem, comResumo, aberta("resumo", true));

  thread.ctx = contextoBox(
    () => (thread.alvo === "equipe" ? null : { run_id: thread.lastId, prompt: promptBox.value.trim(), alvo: thread.alvo }),
    "/api/contexto",
  );
  thread.ctx.open = aberta("contexto", false);
  margem.append(thread.ctx);
  return margem;
}

async function salvarFixadas(items) {
  const raiz = thread.raiz;
  if (raiz == null) return;
  await withSendLock("fixar", async () => {
    try {
      await api("/api/history/fixar", { method: "POST", json: { id: raiz, fixadas: items } });
      anunciar("Regras atualizadas.");
      if (thread.raiz === raiz && tela === "conversa") await openFio(raiz, null, { keepJob: true, rolagem: "manter" });
    } catch (error) {
      toast(error.message);
    }
  });
}

function fixar(text) {
  const atuais = (thread.runs[0] && thread.runs[0].fixadas) || [];
  const limpo = String(text || "").trim().slice(0, 2000);
  if (!limpo) return;
  if (atuais.includes(limpo)) return toast("Este pedido já está fixado.", { bad: false });
  salvarFixadas([...atuais, limpo]);
}

/* O que cada IA vai receber se a pessoa continuar agora. */
function contextoBox(getBody, url) {
  const { det: box, corpo: body } = nota("contexto", "O que vai junto", "", false);
  box.classList.add("ctx-box");
  body.append(el("p", "suave", "Abra para ver exatamente o que vai junto."));
  let timer = null;
  const refresh = async () => {
    if (!box.open) return;
    const payload = getBody();
    if (!payload) return;
    try {
      const data = await api(url, { method: "POST", json: payload });
      const lista = data.ias || [{ ia: "", modo: "texto", texto: data.texto || "" }];
      body.replaceChildren(
        ...lista.map((item) => {
          const part = el("div", "ctx-part");
          const real = item.modo === "real";
          part.append(
            el("strong", "", item.ia ? (real ? `O ${label(item.ia)} já lembra desta conversa` : `O ${label(item.ia)} recebe a conversa em texto`) : "A conversa vai em texto"),
            el("small", "", real ? "Só isto vai junto com o seu pedido:" : `São ${(item.texto || "").length.toLocaleString("pt-BR")} caracteres:`),
            el("pre", "ctx-pre", (real ? item.acrescentado : item.texto) || "(nada além do seu pedido)"),
          );
          part.lastChild.tabIndex = 0;
          return part;
        }),
      );
    } catch (error) {
      body.replaceChildren(el("p", "err-texto", error.message));
    }
  };
  box.addEventListener("toggle", refresh);
  box.refresh = () => {
    clearTimeout(timer);
    timer = setTimeout(refresh, 500);
  };
  return box;
}

const FIO_MODELS_KEY = "mesa.fio.modelos";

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

/* Modelo e esforço para uma IA nesta conversa: o que está no seletor, senão o último usado, senão o preferido. */
function modeloDoFio(provider) {
  const row = $(`#fio-models .fio-model-row[data-provider="${provider}"]`);
  if (row) return { model: $(".fio-model", row).value, effort: $(".fio-effort", row).value };
  const last = lastUsed(thread.runs, provider);
  return { model: "", effort: "", ...(readPart(FIO_MODELS_KEY)[provider] || {}), ...(last.model ? last : {}) };
}

function startSeguir({ prompt, alvo, origem, doPedido = false }) {
  const raiz = thread.raiz;
  const ctx = `fio.${raiz}`;
  return withSendLock("fio", async () => {
    if (thread.busy || !thread.lastId) return;
    const quem = alvo === "todos" ? threadProviders(thread.runs) : [alvo];
    const modelos = Object.fromEntries(quem.map((ia) => [ia, modeloDoFio(ia)]));
    savePart(FIO_MODELS_KEY, { ...readPart(FIO_MODELS_KEY), ...modelos });
    const run_id = thread.lastId;
    const box = anexosDe(ctx);
    erroPedido("");
    enviando(thread, "Preparando…");
    let data;
    try {
      const anexos = doPedido ? await box.upload((texto) => enviando(thread, texto)) : [];
      const body = { kind: "seguir", run_id, prompt, alvo, modelos, origem };
      if (anexos.length) body.anexos = anexos;
      data = await startJob(body, "fio");
    } catch (error) {
      enviando(thread, "");
      if (error.status !== 401) erroPedido(error.message);
      return;
    }
    enviando(thread, "");
    esperados.set(data.job.id, quem.map((ia) => ({ ia, meta: modeloEsforco(modelos[ia].model, modelos[ia].effort) })));
    if (doPedido) limparPedido(ctx, prompt);
    anunciar("Trabalho iniciado.");
    if (tela === "conversa" && thread.raiz === raiz) {
      followThreadJob(data.job);
      focarCancelar();
    }
    loadHistory();
  });
}

function followThreadJob(job, { mover = true } = {}) {
  stopThreadJob();
  Object.assign(thread, { job, busy: true });
  marcarTempo(thread, job.elapsed_ms);
  const vista = montarTrabalho(job);
  thread.vista = vista;
  vista.turno.classList.add("fio-live");
  thread.corpo.append(vista.turno);
  if (vista.turno.classList.contains("juntas")) tampo.classList.add("tem-juntas");
  if (mover) {
    rolou = false;
    mostrarInicio(vista.turno);
  }
  pintarPedido();
  thread.watcher = watchJob(
    job,
    (current, error) => {
      thread.job = current;
      thread.nota = error ? "Sem resposta da Mesa, tentando…" : "";
      if (!error) marcarTempo(thread, current.elapsed_ms);
      pintarTrabalho(vista, current);
      paintResumo(thread.margem, current);
      pintarPedido();
    },
    async (current) => {
      const anchor = current.raiz || (current.run && current.run.id) || thread.raiz;
      const foco = devolverFoco();
      Object.assign(thread, { job: current, watcher: null, busy: false, cancelando: false, nota: "" });
      fimDoTrabalho(current);
      vista.pendentes.forEach((p) => p.card.remove());
      vista.pendentes = [];
      if (current.error && !(current.outputs || []).length) vista.folhas.append(recado("alerta", "O trabalho parou com erro.", current.error, "err"));
      pintarPedido();
      foco();
      if (current.run && current.run.id != null) activeRunId = anchor;
      await loadHistory();
      if (current.run && tela === "conversa" && thread.raiz === anchor) await openFio(anchor, null, { rolagem: "fim" });
      // Parou no meio: o resumo automático chega depois; reabre a conversa quando ele estiver pronto.
      waitResumo(current, () => {
        if (thread.raiz === anchor && tela === "conversa" && !thread.busy) openFio(anchor, null, { rolagem: "manter" });
      });
    },
  );
}

/* ---------- a folha de um trabalho em andamento ---------- */

const esperados = new Map(); // id do trabalho -> [{ia, meta}], quando foi esta tela que enviou

function montarTrabalho(job) {
  const turno = el("section", "turno");
  if (job.prompt) turno.append(askNode(job.prompt));
  const folhas = el("div", "folhas");
  turno.append(folhas);
  const vista = { turno, folhas, pendentes: [], shown: 0, plano: null };
  if (ehEquipe(job)) {
    vista.plano = el("section", "plano");
    folhas.append(vista.plano);
  } else {
    const quem = esperados.get(job.id) || (job.kind === "council" ? [{ ia: "claude" }, { ia: "codex" }] : [{ ia: "" }]);
    vista.pendentes = quem.map(({ ia, meta }) => pendingCard(ia, meta));
    folhas.append(...vista.pendentes.map((p) => p.card));
    turno.classList.toggle("juntas", quem.length === 2);
  }
  return vista;
}

const ehEquipe = (job) => job.kind === "orquestrar" || job.kind === "refazer_etapa";

function pintarTrabalho(vista, job) {
  const outputs = job.outputs || [];
  for (; vista.shown < outputs.length; vista.shown += 1) {
    const item = outputs[vista.shown];
    const card = outputCard(item, { pedido: parseAnexos(job.prompt).texto });
    const par = vista.pendentes.length > 1 || job.kind === "council" ? vista.pendentes.findIndex((p) => p.ia === item.provider) : -1;
    if (par >= 0) {
      vista.pendentes[par].card.replaceWith(card);
      vista.pendentes.splice(par, 1);
    } else {
      const primeiro = vista.pendentes[0];
      if (item.task_id === "plano" && item.ok) continue; // o plano já aparece em etapas
      vista.folhas.insertBefore(card, primeiro ? primeiro.card : null);
      if (primeiro && ["chain", "conversa"].includes(job.kind) && item.ok) {
        // Uma de cada vez: a próxima folha é de outra IA, que a tela não adivinha.
        const nova = pendingCard("");
        primeiro.card.replaceWith(nova.card);
        vista.pendentes[0] = nova;
      }
    }
  }
  vista.pendentes.forEach((p) => pintarParcial(p, job));
  if (vista.plano) paintPlano(vista, job);
}

function fimDoTrabalho(job) {
  const erro = job.status === "error" || job.error || (job.outputs || []).some((item) => !item.ok && item.error !== "Cancelado.");
  anunciar(job.status === "cancelled" ? "Trabalho cancelado." : erro ? "O trabalho parou com erro." : "Resposta pronta.");
  renderLamps();
}

/* O foco estava em Cancelar e o botão vai sumir: volta para o pedido. */
function devolverFoco() {
  const estava = [cancelButton, resumoMainButton].includes(document.activeElement);
  return () => {
    if (estava && !$("#doca").hidden) promptBox.focus({ preventScroll: true });
  };
}

/* ---------- acompanhar um trabalho ---------- */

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
      if (stopped) return;
      if (error.status === 401) {
        stopped = true; // a janela perdeu o acesso: sessaoExpirada() já avisou e parou o relógio
        return;
      }
      failures += 1;
      if (error.status === 404 || failures >= 30) {
        stopped = true;
        finish({ ...job, status: "error", error: error.status === 404 ? "A Mesa perdeu este trabalho (foi reiniciada?)." : error.message });
        return;
      }
      if (!finished) onUpdate(job, error);
    }
    const wait = failures ? Math.min(5000, 1000 * failures) : finished ? 2000 : job.elapsed_ms < 5000 ? 350 : 1000;
    timer = setTimeout(tick, document.hidden ? Math.max(wait, 5000) : wait);
  };
  onUpdate(job, null);
  if (job.status !== "running" && job.ended !== false) finish(job);
  if (keepGoing(job)) timer = setTimeout(tick, 280);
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

function resumoTitulo(source) {
  if (source.resumo_estado === "gerando") return source.resumo ? "atualizando…" : "preparando…";
  return source.resumo_em ? localWhen(source.resumo_em) : "";
}

/* Cria, atualiza ou tira a nota de resumo dentro de `margem`. */
function paintResumo(margem, source, aberta = true) {
  if (!margem) return;
  const old = $(":scope > .resumo-box", margem);
  if (!source || (!source.resumo && source.resumo_estado !== "gerando")) return; // sem novidade: o que está na tela continua valendo
  const sig = `${source.resumo_estado}|${source.resumo_em}|${(source.resumo || "").length}`;
  if (old && old.dataset.sig === sig) return;
  const { det, corpo } = nota("resumo", "Resumo", resumoTitulo(source), old ? old.open : aberta);
  det.classList.add("resumo-box");
  det.dataset.sig = sig;
  corpo.append(source.resumo ? mdNode(source.resumo) : el("p", "suave", "Lendo o que já foi feito. A IA não para por causa disso."));
  if (old) old.replaceWith(det);
  else margem.insertBefore(det, $(":scope > .ctx-box", margem));
}

/* Pede o resumo de um trabalho sem parar a IA. */
function pedirResumo(quem, btn) {
  const job = quem.job;
  if (!job || btn.disabled) return;
  return withSendLock(`resumo.${job.id}`, async () => {
    syncResumoButton(btn, { resumo_estado: "gerando" });
    try {
      const data = await api(`/api/jobs/${encodeURIComponent(job.id)}/resumo`, { method: "POST", json: {} });
      if (quem.watcher && quem.watcher.poke) quem.watcher.poke(data.job);
      anunciar("Preparando o resumo.");
    } catch (error) {
      syncResumoButton(btn, null);
      toast(error.message);
    }
  });
}

function syncResumoButton(btn, job) {
  const gerando = Boolean(job && job.resumo_estado === "gerando");
  btn.disabled = gerando;
  btn.textContent = gerando ? "Resumindo…" : "Resumo até aqui";
}

async function cancelJob(id) {
  return api(`/api/jobs/${encodeURIComponent(id)}/cancel`, { method: "POST", json: {} });
}

/* ---------- trabalho principal (o que começa uma conversa) ---------- */

function showJobView(job) {
  beginNav();
  const vista = montarTrabalho(job);
  mudarTela("trabalho", { titulo: title(job.kind), juntas: vista.turno.classList.contains("juntas"), margem: true });
  thread.raiz = null;
  stopThreadJob();
  main.vista = vista;
  main.margem = el("aside", "margem");
  main.margem.setAttribute("aria-label", "Notas da conversa");
  montarConversa([vista.turno], main.margem);
  palco.scrollTop = 0;
  trocarContexto("main");
}

function paintJob(job) {
  paintEspera(job);
  if (!main.vista || !main.showing) return;
  pintarTrabalho(main.vista, job);
  paintResumo(main.margem, job);
  if (job.status === "running" || !main.vista.pendentes.length) return;
  main.vista.pendentes.forEach((p) => p.card.remove());
  main.vista.pendentes = [];
}

function followMainJob(job, { mostrar = true } = {}) {
  if (main.watcher) main.watcher.stop();
  Object.assign(main, { job, busy: true, cancelando: false, nota: "", vista: null });
  marcarTempo(main, job.elapsed_ms);
  if (mostrar) showJobView(job);
  else pintarPedido();
  main.watcher = watchJob(
    job,
    (current, error) => {
      main.job = current;
      main.nota = error ? "Sem resposta da Mesa, tentando…" : "";
      if (!error) marcarTempo(main, current.elapsed_ms);
      paintJob(current);
      pintarPedido();
    },
    async (current) => {
      const foco = devolverFoco();
      const rolouAntes = rolou;
      const topo = palco.scrollTop;
      Object.assign(main, { job: current, busy: false, cancelando: false, nota: "" });
      paintJob(current);
      fimDoTrabalho(current);
      pintarPedido();
      foco();
      const runId = current.run && current.run.id;
      if (!main.showing && runId != null) {
        if (voltarPara.tela === "trabalho") voltarPara = { tela: "conversa", raiz: runId };
        toast("O pedido que estava rodando terminou.", { bad: false, ms: 8000, acao: ["Ver", async () => (await podeSair()) && openFio(runId)] });
      }
      if (main.showing) {
        if (runId != null) activeRunId = current.run.raiz || runId;
        else {
          const texto = current.status === "cancelled" ? recado("parar", "Você cancelou este pedido.", "", "neutro") : recado("alerta", "O trabalho parou com erro.", current.error || "Terminou sem resposta.", "err");
          main.vista.folhas.append(texto);
        }
      }
      await loadHistory();
      // A tarefa vira conversa: o que a pessoa já escreveu embaixo vai junto.
      if (runId != null && main.showing) {
        await openFio(runId, null, { herdar: true });
        if (rolouAntes) {
          palco.scrollTop = topo;
          rolou = true;
        }
      }
    },
    (current) => {
      // O resumo automático (parou no meio) chegou: reabre a conversa para ele aparecer.
      const runId = current.run && current.run.id;
      if (runId != null && tela === "conversa" && thread.runs.some((run) => run.id === runId) && !thread.busy) openFio(runId, null, { rolagem: "manter" });
    },
  );
}

/* Etapa esperando a pessoa: a faixa aparece em qualquer tela. */
function paintEspera(job) {
  const box = $("#espera");
  const tarefa = job && job.status === "running" ? (job.plano || []).find((t) => t.estado === "aguardando") : null;
  const sig = tarefa ? `${job.id}.${tarefa.indice}.${tarefa.refeita || 0}` : "";
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig;
  box.hidden = !tarefa;
  if (!tarefa) return box.replaceChildren();
  box.replaceChildren(
    el("span", "", `Esperando você aprovar: ${tarefa.titulo}`),
    button("Ver e aprovar", async () => {
      if (!main.showing) {
        if (!(await podeSair())) return;
        followMainJob(main.job);
      }
      const ok = $(".tarefa-ok", results);
      if (ok) {
        ok.scrollIntoView({ block: "center" });
        ok.focus();
      }
    }),
  );
  anunciar(`Esperando você aprovar: ${tarefa.titulo}`);
}

/* ---------- histórico ---------- */

const history = $("#history");
const historySearch = $("#history-search");
const maisAntigas = $("#mais-antigas");
const HISTORICO_MAX = 100; // o servidor devolve no máximo 100 de uma vez
let historicoLimite = 30;
let activeRunId = null;
let searchTimer = null;
let historyTimer = null;
let historySeq = 0;
let historyStale = false;

function marcarHistorico() {
  $$("li[data-id]", history).forEach((item) => {
    const on = activeRunId != null && item.dataset.id === String(activeRunId);
    item.classList.toggle("is-on", on);
    const abrir = $(".h-abrir", item);
    if (on) abrir.setAttribute("aria-current", "true");
    else abrir.removeAttribute("aria-current");
  });
}

/* Texto do pedido, com as palavras da busca destacadas. */
function comDestaque(node, text, query) {
  const lower = text.toLowerCase();
  const needle = query.toLowerCase();
  let pos = 0;
  while (needle && lower.length === text.length) {
    const hit = lower.indexOf(needle, pos);
    if (hit < 0) break;
    node.append(document.createTextNode(text.slice(pos, hit)), el("mark", "", text.slice(hit, hit + needle.length)));
    pos = hit + needle.length;
  }
  node.append(document.createTextNode(text.slice(pos)));
  return node;
}

function itemHistorico({ chave, texto, query, estado, meta, achado, aoAbrir }) {
  const item = el("li");
  const abrir = button("", aoAbrir, "h-abrir");
  abrir.dataset.key = chave;
  abrir.title = texto;
  const linha = el("span", "h-meta");
  if (estado) linha.append(el("span", `h-state ${estado[0]}`, estado[1]));
  linha.append(el("span", "", meta));
  abrir.append(comDestaque(el("span", "h-text"), texto, query || ""), linha);
  if (achado) {
    const trecho = el("span", "h-achado");
    trecho.append(`${achado.onde}: `);
    abrir.append(comDestaque(trecho, String(achado.trecho || ""), query));
  }
  item.append(abrir);
  return item;
}

function estadoRun(run) {
  if (run.ok) return null;
  const outputs = run.outputs || [];
  if (outputs.some((item) => item.error === "Cancelado.")) return ["", "Cancelado"];
  if (outputs.some((item) => item.limite)) return ["bad", "Limite"];
  return ["bad", "Erro"];
}

async function loadHistory() {
  if (sessaoAviso) return;
  const query = historySearch.value.trim();
  const seq = ++historySeq;
  const filtro = window.projetoFiltro?.() || "";
  const ativos = api("/api/jobs").then(d => d.jobs || []).catch(() => []);
  const runs = [];
  try {
    while (runs.length < historicoLimite) {
      const limit = Math.min(HISTORICO_MAX, historicoLimite - runs.length);
      const params = new URLSearchParams({limit});
      if (query) params.set("q", query);
      if (filtro) params.set("projeto_id", filtro);
      if (runs.length) params.set("antes_de", runs.at(-1).id);
      const pagina = (await api("/api/history?" + params)).runs || [];
      if (seq !== historySeq) return;
      runs.push(...pagina);
      if (pagina.length < limit) break;
    }
  } catch (error) {
    if (seq === historySeq) history.replaceChildren(el("li", "h-vazio", "Histórico indisponível: " + error.message));
    return;
  }
  const running = (await ativos).filter(job => job.status === "running" && job.kind !== "continuar" &&
    (!filtro || Number(job.projeto_id) === Number(filtro)));
  if (seq !== historySeq) return;
  const focusKey = history.contains(document.activeElement) ? document.activeElement.dataset.key : null;
  const daRaiz = new Map(running.filter((job) => job.raiz != null).map((job) => [job.raiz, job]));
  const linhas = [];
  const soltos = running.filter((job) => job.raiz == null || !runs.some((run) => run.id === job.raiz));
  if (soltos.length && !query) {
    linhas.push(cabecaDia("Agora"));
    for (const job of soltos) {
      linhas.push(itemHistorico({
        chave: `job.${job.id}`,
        texto: promptShort(job.prompt) || title(job.kind),
        estado: ["run", "Trabalhando"],
        meta: `${title(job.kind)}, ${clock(job.elapsed_ms || 0)}`,
        aoAbrir: () => showRunningJob(job),
      }));
    }
  }
  let dia = "";
  for (const run of runs) {
    const grupo = diaHistorico(run.created_at);
    if (grupo !== dia) {
      dia = grupo;
      linhas.push(cabecaDia(grupo));
    }
    const followUp = run.raiz != null && run.raiz !== run.id;
    const texto = promptShort(run.prompt) || "Continuar de onde parou";
    const job = daRaiz.get(run.id);
    const n = run.continuacoes || 0;
    const item = itemHistorico({
      chave: `run.${run.id}`,
      texto,
      query,
      estado: job ? ["run", "Trabalhando"] : estadoRun(run),
      meta: job ? `${title(run.op)}, ${clock(job.elapsed_ms || 0)}` : [title(run.op), n ? `${n} ${n === 1 ? "continuação" : "continuações"}` : "", horaDe(run.created_at)].filter(Boolean).join(", "),
      achado: query ? run.achado : null,
      aoAbrir: () => abrirDoHistorico(run),
    });
    item.dataset.id = run.id;
    if (followUp) item.classList.add("h-follow");
    const apagar = button("", () => apagarDoHistorico(run, followUp, texto), "h-del");
    apagar.append(svg("lixo"));
    apagar.dataset.key = `del.${run.id}`;
    apagar.title = "Apagar";
    apagar.setAttribute("aria-label", `Apagar: ${texto.slice(0, 80)}`);
    item.append(apagar);
    linhas.push(item);
  }
  if (!linhas.length) linhas.push(el("li", "h-vazio", query ? `Nada com “${query}”.` : "Suas conversas aparecem aqui."));
  history.replaceChildren(...linhas);
  maisAntigas.hidden = runs.length < historicoLimite;
  marcarHistorico();
  if (focusKey) $(`[data-key="${CSS.escape(focusKey)}"]`, history)?.focus({ preventScroll: true });
  clearTimeout(historyTimer);
  if (running.length) {
    historyTimer = setTimeout(() => {
      if (document.hidden) historyStale = true; // aba escondida: espera voltar
      else loadHistory();
    }, 15000);
  }
}

const cabecaDia = (texto) => {
  const li = el("li", "dia h-dia");
  li.append(el("h3", "", texto));
  return li;
};
const horaDe = (iso) => localWhen(iso).split(", ").pop();

function diaHistorico(iso) {
  const nome = dayLabel(iso);
  if (nome !== "Antes") return nome;
  const data = new Date(iso);
  if (Number.isNaN(data.getTime())) return "Antes";
  const ano = data.getFullYear() === new Date().getFullYear() ? {} : { year: "numeric" };
  return data.toLocaleDateString("pt-BR", { day: "numeric", month: "long", ...ano });
}

async function abrirDoHistorico(run) {
  if (!(await podeSair())) return;
  MesaUI.gaveta(false, false);
  activeRunId = run.id;
  marcarHistorico();
  openFio(run.id, run);
}

async function apagarDoHistorico(run, followUp, texto) {
  const chaves = $$(".h-abrir", history).map((node) => node.dataset.key);
  const em = chaves.indexOf(`run.${run.id}`);
  const vizinho = chaves[em + 1] || chaves[em - 1];
  const escolha = await perguntarApagar(run, followUp, texto);
  if (!escolha) return;
  try {
    await api("/api/history/apagar", { method: "POST", json: { id: run.id, tudo: escolha === "tudo" } });
  } catch (error) {
    toast(error.message);
    return;
  }
  toast("Conversa apagada.", { bad: false });
  const aberta = tela === "conversa" && thread.runs.some((item) => item.id === run.id);
  if (activeRunId === run.id || escolha === "tudo") activeRunId = null;
  if (aberta) {
    const resta = escolha === "tudo" ? null : thread.runs.find((item) => item.id !== run.id);
    if (resta) await openFio(resta.id);
    else {
      beginNav();
      pintarInicio();
    }
  }
  await loadHistory();
  const alvo = vizinho && $(`[data-key="${CSS.escape(vizinho)}"]`, history);
  (alvo || historySearch).focus();
}

/* Se a conversa tem continuações, pergunta se apaga só esta etapa ou tudo. Resolve "etapa", "tudo" ou null. */
function perguntarApagar(run, followUp, texto) {
  const curto = texto.length > 90 ? `${texto.slice(0, 90)}…` : texto;
  if (!run.continuacoes && !followUp) {
    return confirmar({ titulo: "Apagar esta conversa?", texto: `“${curto}” sai do histórico. Não dá para desfazer.`, ok: "Apagar", perigo: true }).then((sim) => (sim ? "etapa" : null));
  }
  return janela(
    "O que você quer apagar?",
    (fechar) => {
      const acoes = el("div", "dlg-acoes em-pe apagar-acoes");
      acoes.append(
        button(run.continuacoes ? "Só esta etapa. As continuações ficam" : "Só esta etapa. O resto da conversa fica", () => fechar("etapa"), "b-linha"),
        button("A conversa inteira", () => fechar("tudo"), "b-cheio b-apagar"),
        button("Cancelar", () => fechar(null), "b-quieto dlg-cancelar"),
      );
      return [el("p", "", `“${curto}”`), el("p", "", "Não dá para desfazer."), acoes];
    },
    { focar: ".dlg-cancelar" },
  );
}

historySearch.addEventListener("input", () => {
  historicoLimite = 30;
  clearTimeout(searchTimer);
  searchTimer = setTimeout(loadHistory, 250);
});
maisAntigas.addEventListener("click", async () => {
  const antes = $$(".h-abrir", history).length;
  historicoLimite += 35;
  await loadHistory();
  const novo = $$(".h-abrir", history)[antes];
  if (novo) novo.focus({ preventScroll: true });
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
const ATT_VIDEO_LIMIT = 4 * 1024 ** 3;
const ATT_LIMIT = 200 * 1024 ** 2;
const ATT_NOME = { imagem: "Imagem", "áudio": "Áudio", "vídeo": "Vídeo", documento: "Documento", texto: "Texto", "código": "Código" };
const ATT_ICONE = { imagem: "galeria", "áudio": "audio", "vídeo": "video", "código": "codigo" };

function attInfo(name) {
  const ext = (String(name).split(".").pop() || "").toLowerCase();
  for (const [kind, list] of Object.entries(ATT_EXT)) if (list.includes(ext)) return { kind, ext };
  return { kind: null, ext };
}

function sizeText(bytes) {
  const n = (valor, casas) => valor.toLocaleString("pt-BR", { maximumFractionDigits: casas });
  if (bytes >= 1e9) return `${n(bytes / 1e9, 2)} GB`;
  if (bytes >= 1e6) return `${n(bytes / 1e6, 1)} MB`;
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

/* Prévia maior: Esc e clique fora fecham, e a reprodução para. */
function attPreview(kind, url, name) {
  janela(
    name,
    () => {
      const palcoMidia = el("div", "att-stage");
      const media = document.createElement(kind === "imagem" ? "img" : kind === "vídeo" ? "video" : "audio");
      if (kind === "imagem") media.alt = name;
      else media.controls = true;
      if (kind === "vídeo") media.playsInline = true;
      media.src = url;
      palcoMidia.append(media);
      return [palcoMidia];
    },
    { classe: "larga att-dialog", focar: ".b-icone" },
  );
}

const ATT_PREVIEWABLE = new Set(["imagem", "vídeo", "áudio"]);

/* Miniatura. Fonte: um File (url = objectURL, no próprio navegador) ou um arquivo já enviado (url = /api/midia). */
function attThumb({ kind, ext, name, url }) {
  const canPreview = ATT_PREVIEWABLE.has(kind) && url;
  const box = el("button", "att-thumb");
  box.type = "button";
  box.disabled = !canPreview;
  box.title = canPreview ? "Ver maior" : name;
  box.setAttribute("aria-label", canPreview ? `Ver maior: ${name}` : name);
  let settled = false;
  const icon = () => {
    if (settled) return;
    settled = true;
    box.classList.add("is-icon");
    box.querySelectorAll("img,canvas,video").forEach((node) => node.remove());
    box.prepend(svg(ATT_ICONE[kind] || "arquivo"));
    if (!box.querySelector(".att-ext")) box.append(el("span", "att-ext", ext.toUpperCase()));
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
    box.append(video);
  } else if (kind === "áudio" && url) {
    icon();
    const audio = document.createElement("audio");
    audio.preload = "metadata";
    audio.addEventListener("loadedmetadata", () => badge(durText(audio.duration)));
    audio.src = url;
  } else {
    icon();
  }
  if (canPreview) box.addEventListener("click", () => attPreview(kind, url, name));
  return box;
}

/* Os anexos de um pedido (o que começa a conversa ou o de cada conversa): cartões com miniatura, progresso, Tirar e Reenviar. */
function attachBox({ lockKey = "att" } = {}) {
  const list = el("ul", "att-list");
  list.setAttribute("aria-label", "Anexos");
  list.hidden = true;
  const files = [];
  const keyOf = (file) => `${file.name}:${file.size}:${file.lastModified}`;

  const release = (file) => {
    if (file._url) URL.revokeObjectURL(file._url);
    file._url = null;
    file._thumb = null;
  };

  const progresso = (file, fraction) => {
    file._pct = Math.round(fraction * 100);
    if (file._bar) file._bar.style.width = `${file._pct}%`;
    if (file._meta) file._meta.textContent = `${sizeText(file.size)}, subindo ${file._pct}%`;
  };

  const retry = (file) => {
    file._erro = "";
    file._pct = 0;
    render();
    withSendLock(`${lockKey}.${keyOf(file)}`, async () => {
      try {
        file._saved = await uploadOne(file, (fraction) => progresso(file, fraction));
        file._erro = "";
      } catch (error) {
        file._erro = error.message;
      }
      file._pct = null;
      render();
    });
  };

  function render() {
    list.replaceChildren();
    list.hidden = !files.length;
    for (const file of files) {
      const { kind, ext } = file._info;
      if (!file._thumb) {
        file._url = URL.createObjectURL(file);
        file._thumb = attThumb({ kind, ext, name: file.name, url: file._url });
      }
      const item = el("li", `att${file._erro ? " is-bad" : file._saved ? " is-ok" : ""}`);
      const info = el("div");
      const nome = el("strong", "att-name", file.name);
      nome.title = file.name;
      const pronto = file._saved ? (file._saved.repetido ? ", já estava na Mesa" : ", pronto") : "";
      const meta = el("small", "att-meta", file._erro ? "Não subiu. " : `${ATT_NOME[kind]}, ${sizeText(file.size)}${pronto}`);
      if (file._erro) meta.append(button("Reenviar", () => retry(file), "att-acao clip-retry"), el("span", "clip-err", ` ${file._erro}`));
      info.append(nome, meta);
      file._meta = meta;
      file._bar = null;
      if (file._pct != null && !file._saved && !file._erro) {
        const bar = el("span", "clip-bar");
        file._bar = el("i");
        bar.append(file._bar);
        info.append(bar);
        progresso(file, file._pct / 100);
      }
      const tirar = bIcone("fechar", `Tirar ${file.name}`, () => {
        const index = files.indexOf(file);
        if (index >= 0) files.splice(index, 1);
        release(file);
        render();
        ($$(".b-icone", list)[index] || promptBox).focus();
      });
      item.append(file._thumb, info, tirar);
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

  /* Sobe o que ainda não subiu. Se um falhar, os outros continuam; o que falhou mostra o motivo
   * e "Reenviar" (o que já subiu não sobe de novo). Devolve os caminhos. */
  async function upload(status) {
    if (!files.length) return [];
    const falhas = [];
    const total = files.length;
    for (const [index, file] of [...files].entries()) {
      if (file._saved) continue;
      file._erro = "";
      file._pct = 0;
      render();
      const onProgress = (fraction) => {
        progresso(file, fraction);
        if (status) status(total > 1 ? `Enviando anexo ${index + 1} de ${total}…` : "Enviando anexo…");
      };
      onProgress(0);
      try {
        file._saved = await uploadOne(file, onProgress);
      } catch (error) {
        file._erro = error.message;
        falhas.push(file.name);
      }
      file._pct = null;
      render();
    }
    if (falhas.length) {
      throw new Error(falhas.length === 1 ? `O anexo “${falhas[0]}” não subiu. Seu pedido continua aqui: reenvie o anexo ou tire da lista.` : `${falhas.length} anexos não subiram. Seu pedido continua aqui: reenvie os anexos ou tire da lista.`);
    }
    return files.filter((file) => file._saved).map((file) => file._saved.path);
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

  return { root: list, files, add, addPasted, upload, clear, render };
}

const temArquivos = (event) => event.dataTransfer && [...(event.dataTransfer.types || [])].includes("Files");

/* Soltar um arquivo fora do pedido não pode abrir o arquivo no lugar da Mesa: ele vai para o pedido que está na tela. */
window.addEventListener("dragover", (event) => {
  if (!temArquivos(event)) return;
  event.preventDefault();
  if (!$("#doca").hidden && !$("dialog[open]")) form.classList.add("is-over");
});
window.addEventListener("dragleave", (event) => {
  if (!event.relatedTarget) form.classList.remove("is-over");
});
window.addEventListener("drop", (event) => {
  if (!temArquivos(event)) return;
  event.preventDefault();
  form.classList.remove("is-over");
  if (!$("#doca").hidden && !$("dialog[open]")) anexosDe(contexto).add([...event.dataTransfer.files]);
});

$("#anexar-input").addEventListener("change", (event) => {
  const picked = [...event.target.files];
  event.target.value = "";
  anexosDe(contexto).add(picked);
  promptBox.focus({ preventScroll: true });
});

/* Ctrl+V com arquivo ou imagem: vai para o pedido que está na tela. */
document.addEventListener("paste", (event) => {
  const data = event.clipboardData;
  if (!data || $("#doca").hidden || $("dialog[open]")) return;
  let picked = [...(data.items || [])].filter((item) => item.kind === "file").map((item) => item.getAsFile()).filter(Boolean);
  if (!picked.length) picked = [...(data.files || [])];
  if (!picked.length) return;
  const target = event.target instanceof Element ? event.target : document.body;
  if (!form.contains(target) && target.closest("input, textarea, select, [contenteditable]")) return;
  if (!data.getData("text/plain")) event.preventDefault();
  anexosDe(contexto).addPasted(picked);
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
        reject(new Error("A Mesa foi reiniciada."));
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

/* Linha curta do histórico: o texto da pessoa e quantos anexos, sem o bloco de anexos. */
function promptShort(prompt) {
  if (String(prompt || "").startsWith(JUNTAR)) return JUNTAR;
  const { texto, anexos } = parseAnexos(prompt);
  const n = anexos.length;
  return `${texto.trim().replace(/\s+/g, " ").slice(0, 160)}${n ? ` (${n} ${n === 1 ? "anexo" : "anexos"})` : ""}`.trim();
}

/* Miniaturas do que foi junto e, recolhido, o texto dos anexos. */
function anexosEnviados(anexos, dados) {
  const row = el("div", "att-sent");
  for (const item of anexos) {
    const name = item.path.split("\\").pop().replace(/^[0-9a-f]{8}-/, "");
    const ext = (name.split(".").pop() || "").toLowerCase();
    const url = ATT_PREVIEWABLE.has(item.kind) ? `/api/midia?path=${encodeURIComponent(item.path)}` : "";
    const cell = el("div", "att-sent-item");
    cell.append(attThumb({ kind: item.kind, ext, name, url }), el("small", "att-sent-name", name));
    cell.title = item.path;
    row.append(cell);
  }
  if (!dados) return [row];
  const det = el("details", "att-sent-data");
  const pre = el("pre", "", dados);
  pre.tabIndex = 0;
  det.append(el("summary", "", "Texto dos anexos, enviado junto"), pre);
  return [row, det];
}

/* ---------- pedido: um campo só, com um texto e anexos para cada conversa ---------- */

let contexto = "main"; // "main" (começa conversa) ou "fio.<primeira etapa>"
const caixas = new Map();
let pedidoAgente = null; // agente escolhido em "Mandar pedido"

function anexosDe(chave) {
  if (!caixas.has(chave)) caixas.set(chave, attachBox({ lockKey: `att.${chave}` }));
  return caixas.get(chave);
}

/* Troca o texto e os anexos do pedido pelos da outra conversa. `herdar`: o trabalho virou conversa e o que estava escrito vai junto. */
function trocarContexto(chave, { herdar = false } = {}) {
  if (chave !== contexto) {
    const texto = promptBox.value;
    gravarRascunho(contexto, herdar ? "" : texto);
    let novo = readDraft(chave);
    if (herdar) {
      novo = [novo, texto].filter((parte) => parte.trim()).join("\n\n");
      gravarRascunho(chave, novo);
      if (caixas.has(contexto)) caixas.set(chave, caixas.get(contexto));
      caixas.delete(contexto);
    }
    contexto = chave;
    if (promptBox.value !== novo) promptBox.value = novo;
    ultimoPosto = "";
    if (chave !== "main") pedidoAgente = null;
    erroPedido("");
    montarFioModels();
  }
  $("#clip-field").replaceChildren(anexosDe(contexto).root);
  ajustarAltura();
  pintarQuem();
  pintarPedido();
}

const noFio = () => contexto !== "main";
const donoDoPedido = () => (noFio() ? thread : main);

function erroPedido(texto) {
  const box = $("#pedido-erro");
  box.hidden = !texto;
  box.replaceChildren();
  if (!texto) return;
  const corpo = el("div");
  corpo.append(el("strong", "", "O pedido não foi enviado."), el("span", "", texto));
  box.append(svg("alerta"), corpo, bIcone("fechar", "Fechar aviso", () => erroPedido("")));
  anunciar(`O pedido não foi enviado. ${texto}`);
}

/* Limpa o campo depois do envio, sem apagar o que a pessoa digitou enquanto o anexo subia. */
function limparPedido(chave, enviado) {
  anexosDe(chave).clear();
  if (contexto !== chave) return clearDraft(chave);
  if (promptBox.value.trim() !== enviado) return undefined;
  promptBox.value = "";
  ultimoPosto = "";
  clearDraft(chave);
  ajustarAltura();
  pintarQuem();
  return undefined;
}

function enviando(quem, texto) {
  quem.preparando = texto;
  pintarPedido();
}

function pintarPedido() {
  const quem = donoDoPedido();
  const rodando = quem.busy;
  const outro = noFio() && main.busy;
  tampo.classList.toggle("is-rodando", rodando);
  cancelButton.hidden = !rodando;
  cancelButton.disabled = quem.cancelando;
  $("span", cancelButton).textContent = quem.cancelando ? "Cancelando…" : "Cancelar";
  resumoMainButton.hidden = !rodando;
  syncResumoButton(resumoMainButton, quem.job);
  send.disabled = rodando || Boolean(quem.preparando) || semIA();
  send.title = semIA() ? "Falta conectar uma IA" : rodando ? "Espere terminar ou cancele" : "Enviar (Ctrl+Enter)";
  const ultima = thread.alvo === "todos" ? "as duas" : thread.alvo === "equipe" ? "a equipe" : `o ${label(thread.alvo)}`;
  promptBox.placeholder = semIA()
    ? "Pode ir escrevendo: o texto fica guardado até conectar uma IA"
    : pedidoAgente
      ? `Escreva o pedido para ${pedidoAgente.nome}`
      : noFio()
        ? thread.alvo === "equipe" ? "Escreva o que a equipe deve fazer" : `Continue com ${ultima}. Vazio, segue de onde parou`
        : tela === "inicio" ? "Escreva o pedido, cole um texto ou solte um arquivo aqui" : "Escreva o próximo pedido";
  const longe = main.busy && !main.showing;
  wait.disabled = !(longe && (outro || !noFio()));
  pintarRelogio();
  renderLamps();
}

function pintarRelogio() {
  const quem = donoDoPedido();
  const tempo = (dono) => clock(decorrido(dono));
  let texto = "";
  if (quem.preparando) texto = quem.preparando;
  else if (quem.busy) texto = quem.nota || (quem === main && !main.showing ? `Trabalhando, ${tempo(main)}. Ver` : tempo(quem));
  else if (noFio() && main.busy) texto = `Outro pedido, ${tempo(main)}. Ver`;
  wait.hidden = !texto;
  if (wait.textContent !== texto) wait.textContent = texto;
}

/* Um relógio só para a tela inteira. */
setInterval(() => {
  if (sessaoAviso || document.hidden || !(main.busy || thread.busy || main.preparando || thread.preparando)) return;
  pintarRelogio();
  for (const quem of [main, thread]) {
    if (!quem.busy || !quem.vista) continue;
    quem.vista.pendentes.forEach((p) => p.regua.marcar(decorrido(quem) / 1000));
  }
}, 1000);

wait.addEventListener("click", () => main.job && main.busy && showRunningJob(main.job));

let focoCancelar = 0;

/* Depois de enviar, o foco vai para Cancelar. Um Enter ainda apertado não cancela o que acabou de sair. */
function focarCancelar() {
  if (cancelButton.hidden || ![document.body, promptBox, send].includes(document.activeElement)) return;
  focoCancelar = Date.now();
  cancelButton.focus({ preventScroll: true });
}

cancelButton.addEventListener("click", async (event) => {
  if (event.detail === 0 && Date.now() - focoCancelar < 700) return;
  const quem = donoDoPedido();
  if (!quem.job || !quem.busy || quem.cancelando) return;
  quem.cancelando = true;
  pintarPedido();
  anunciar("Cancelando.");
  try {
    await cancelJob(quem.job.id);
  } catch (error) {
    quem.cancelando = false;
    pintarPedido();
    if (error.status !== 401) toast(`Não consegui cancelar: ${error.message}`);
  }
});
resumoMainButton.addEventListener("click", () => pedirResumo(donoDoPedido(), resumoMainButton));

/* ---------- quem responde ---------- */

const QUEM = [
  { mode: "ask", provider: "auto", nome: "Automático", ajuda: "A Mesa escolhe a IA pelo tipo de pedido", figs: ["claude", "codex"] },
  { mode: "ask", provider: "claude", nome: "Só o Claude", curto: "Claude", ajuda: "Texto, roteiro, revisão", figs: ["claude"], precisa: ["claude"] },
  { mode: "ask", provider: "codex", nome: "Só o Codex", curto: "Codex", ajuda: "Imagens, código, planilhas", figs: ["codex"], precisa: ["codex"] },
  { mode: "council", nome: "Juntas", ajuda: "As duas respondem, lado a lado", figs: ["claude", "codex"], precisa: ["claude", "codex"] },
  { mode: "conversa", nome: "Conversa", ajuda: "Elas discutem e entregam uma versão só", figs: ["claude", "codex"], precisa: ["claude", "codex"] },
  { mode: "chain", nome: "Uma depois da outra", ajuda: "A segunda continua o trabalho da primeira", figs: ["claude", "codex"] },
  { mode: "equipe", nome: "Equipe", ajuda: "Vários agentes dividem o trabalho em etapas", figs: ["claude", "codex"] },
  { mode: "ask", provider: "cursor", nome: "Cursor", ajuda: "O pedido vai para a fila do Cursor", figs: ["cursor"] },
];
const AJUDA_MODO = {
  council: "Cada IA usa o modelo padrão dela.",
  conversa: "Você recebe a versão final e pode abrir a discussão.",
  chain: "O resultado da primeira vai inteiro para a segunda.",
  equipe: "Marque os agentes logo abaixo do pedido.",
};
let mode = "ask";
const listaQuem = $(".quem-lista");

listaQuem.append(
  ...QUEM.map((q) => {
    const b = button("", null, "mode");
    b.setAttribute("role", "radio");
    b.dataset.mode = q.mode;
    b.dataset.provider = q.provider || "";
    b.append(figs(q.figs), el("strong", "", q.nome), el("small", "", q.ajuda), svg("ok"));
    q.botao = b;
    b.addEventListener("click", () => {
      escolherQuem(q);
      MesaUI.fecharMenu(true);
    });
    b.addEventListener("escolher", () => escolherQuem(q)); // setas do teclado
    return b;
  }),
);

const alvoDe = (q) => (q.mode === "council" ? "todos" : q.mode === "equipe" ? "equipe" : q.mode === "ask" && ["claude", "codex"].includes(q.provider) ? q.provider : null);

function quemAtual() {
  if (noFio()) return QUEM.find((q) => alvoDe(q) === thread.alvo) || QUEM[1];
  return QUEM.find((q) => q.mode === mode && (mode !== "ask" || q.provider === $("#provider").value)) || QUEM[0];
}

function escolherQuem(q) {
  if (noFio()) return escolherAlvo(alvoDe(q));
  mode = q.mode;
  if (mode === "ask" && $("#provider").value !== q.provider) {
    $("#provider").value = q.provider;
    fillModels();
  }
  savePrefs();
  pintarQuem();
  pintarPedido();
  return undefined;
}

/* Quem responde só nesta conversa: não muda a escolha guardada para os próximos pedidos. */
function escolherAlvo(alvo) {
  if (!alvo) return;
  thread.alvo = alvo;
  pintarQuem();
  pintarPedido();
  if (thread.ctx) thread.ctx.refresh();
}

/* As duas linhas de modelo desta conversa. Ficam montadas enquanto a conversa for a mesma, para guardar a escolha. */
function montarFioModels() {
  const caixa = $("#fio-models");
  caixa.replaceChildren();
  if (!noFio()) return;
  for (const ia of ["claude", "codex"]) {
    const { model, effort } = modeloDoFio(ia);
    const row = el("div", "fio-model-row");
    row.dataset.provider = ia;
    const nome = el("b");
    nome.append(fig(ia), label(ia));
    const selModel = modelSelect(ia, model, "campo fio-model");
    const selEffort = effortSelect(effort, "campo fio-effort", label(ia));
    for (const sel of [selModel, selEffort]) sel.addEventListener("change", pintarQuem);
    row.append(nome, selModel, selEffort);
    caixa.append(row);
  }
}

function pintarQuem() {
  const fio = noFio();
  const q = quemAtual();
  for (const item of QUEM) {
    const on = item === q;
    const falta = (item.precisa || []).find((ia) => !disponivel(ia));
    const b = item.botao;
    b.hidden = fio && !alvoDe(item);
    b.disabled = Boolean(falta) && !on;
    b.title = falta ? `O ${label(falta)} não foi encontrado neste computador` : "";
    b.classList.toggle("is-on", on);
    b.setAttribute("aria-checked", String(on));
    b.tabIndex = on ? 0 : -1;
  }
  const chainFigs = [$("#first").value, $("#second").value];
  $("#quem-marcas").replaceChildren(...(q.mode === "chain" ? chainFigs : q.figs).map((ia) => fig(ia)));
  $("#quem-nome").textContent = q.curto || q.nome;
  $("#quem-btn").setAttribute("aria-label", `Quem responde: ${q.nome}`);
  $("#quem-btn").hidden = Boolean(pedidoAgente);
  $("#ask-row").hidden = fio || q.mode !== "ask" || q.provider === "auto";
  $("#chain-row").hidden = q.mode !== "chain";
  $("#fio-models").hidden = !fio || q.mode === "equipe";
  $$(".fio-model-row").forEach((row) => (row.hidden = thread.alvo !== "todos" && row.dataset.provider !== thread.alvo));
  $("#mode-help").textContent = fio
    ? q.mode === "equipe" ? AJUDA_MODO.equipe : ""
    : q.mode === "ask" ? { auto: "No automático, a Mesa também escolhe o modelo e o esforço.", cursor: "A resposta aparece no Cursor, não aqui." }[q.provider] || "" : AJUDA_MODO[q.mode];
  const equipe = $("#equipe-row");
  const abrirEquipe = q.mode === "equipe" && !pedidoAgente;
  if (abrirEquipe && equipe.hidden) pintarEquipe();
  equipe.hidden = !abrirEquipe;
  pintarAgenteAlvo();
  pintarRotaFixa(q);
}

/* À direita da escolha: para onde o pedido vai. */
const rotaBox = $("#rota");
let rotaTimer = null;
let rotaSeq = 0;
let rotaAtual = null; // {texto, provider, model}

function pintarRotaFixa(q) {
  const auto = !noFio() && !pedidoAgente && q.mode === "ask" && q.provider === "auto";
  const texto = promptBox.value.trim();
  if (auto && texto) {
    if (!rotaAtual || rotaAtual.texto !== texto.slice(0, 1500)) scheduleRota();
    return;
  }
  clearTimeout(rotaTimer);
  rotaSeq += 1;
  rotaAtual = null;
  let linha = "";
  if (pedidoAgente) linha = agentMeta(pedidoAgente);
  else if (noFio()) {
    if (thread.alvo === "equipe") linha = nAgentes();
    else if (thread.alvo !== "todos") {
      const m = modeloDoFio(thread.alvo);
      linha = modeloEsforco(m.model, m.effort);
    }
  } else if (auto) linha = tela === "inicio" ? "Ctrl+Enter envia" : "";
  else if (q.mode === "ask" && q.provider !== "cursor") linha = modeloEsforco($("#model").value, $("#effort").value);
  else if (q.mode === "equipe") linha = nAgentes();
  rotaBox.replaceChildren(linha);
  rotaBox.title = linha;
}

function scheduleRota() {
  clearTimeout(rotaTimer);
  rotaTimer = setTimeout(paintRota, 350);
}

/* Automático: mostra a IA que a Mesa vai escolher e deixa trocar. */
async function paintRota() {
  const texto = promptBox.value.trim().slice(0, 1500);
  const seq = ++rotaSeq;
  let rota;
  try {
    rota = (await api(`/api/rota?prompt=${encodeURIComponent(texto)}`)).rota;
  } catch (error) {
    return;
  }
  if (seq !== rotaSeq || !rota) return; // chegou uma digitação mais nova
  rotaAtual = { texto, provider: rota.provider, model: rota.model };
  const linha = `Vai para o ${label(rota.provider)}, ${nomeModelo(rota.model)}`;
  rotaBox.replaceChildren(linha);
  rotaBox.title = rota.porque ? `${linha}. Motivo: ${rota.porque}` : linha;
}

promptBox.addEventListener("input", () => {
  saveDraft(contexto, promptBox.value);
  if (!$("#pedido-erro").hidden) erroPedido("");
  pintarRotaFixa(quemAtual());
  if (thread.ctx && noFio()) thread.ctx.refresh();
});
promptBox.addEventListener("keydown", (event) => {
  if (!isCtrlEnter(event)) return;
  event.preventDefault();
  if (!event.repeat && !send.disabled) form.requestSubmit();
});
$("#provider").addEventListener("change", () => {
  mode = "ask";
  fillModels();
  savePrefs();
  pintarQuem();
  pintarPedido();
});
for (const id of ["#model", "#effort", "#first", "#second"]) {
  $(id).addEventListener("change", () => {
    savePrefs();
    pintarQuem();
  });
}

/* ---------- envio ---------- */

form.addEventListener("submit", (event) => {
  event.preventDefault();
  if (send.disabled) return;
  const prompt = promptBox.value.trim();
  if (noFio() && thread.alvo !== "equipe") {
    startSeguir({ prompt, alvo: thread.alvo, doPedido: true });
    return;
  }
  if (!prompt) {
    promptBox.focus();
    if (anexosDe(contexto).files.length) erroPedido("Escreva o que fazer com o anexo.");
    return;
  }
  enviarPrincipal(prompt);
});

/* Monta o corpo do envio. Devolve [corpo, quem deve responder] ou lança um aviso para a pessoa. */
function corpoDoPedido(prompt) {
  if (pedidoAgente) {
    const { provider, model, effort } = modeloDoAgente(pedidoAgente);
    return [{ kind: "ask", prompt, provider, model, effort, system: pedidoAgente.papel || "" }, [{ ia: provider, meta: modeloEsforco(model, effort) }]];
  }
  if (quemAtual().mode === "equipe") {
    const agentes = agentsState.list.map((agent) => agent.id).filter((id) => agentsState.chosen.has(id));
    if (!agentes.length) throw new Error("Marque pelo menos um agente da equipe.");
    const trocas = Object.fromEntries(Object.entries(agentsState.trocas).filter(([id]) => agentes.some(agente => String(agente) === id)));
    return [{ kind: "orquestrar", objetivo: prompt, agentes, juntar: agentsState.juntar, aprovar: agentsState.aprovar, run_id: noFio() && agentsState.contexto ? thread.lastId : null, trocas }, null];
  }
  if (mode === "conversa") return [{ kind: "conversa", prompt }, [{ ia: "" }]];
  if (mode === "council") return [{ kind: "council", prompt }, [{ ia: "claude" }, { ia: "codex" }]];
  if (mode === "chain") return [{ kind: "chain", prompt, steps: [$("#first").value, $("#second").value] }, [{ ia: $("#first").value }]];
  const provider = $("#provider").value;
  const body = { kind: "ask", prompt, provider, model: $("#model").value, effort: $("#effort").value };
  if (provider !== "auto") return [body, [{ ia: provider, meta: provider === "cursor" ? "" : modeloEsforco(body.model, body.effort) }]];
  const rota = rotaAtual && rotaAtual.texto === prompt.slice(0, 1500) ? rotaAtual : null;
  return [body, [rota ? { ia: rota.provider, meta: nomeModelo(rota.model) } : { ia: "" }]];
}

function enviarPrincipal(prompt) {
  // A trava liga aqui, antes de qualquer await: Ctrl+Enter duas vezes = um envio só.
  return withSendLock("main", async () => {
    if (main.busy) return erroPedido("Já tem um pedido rodando. Espere terminar ou cancele.");
    const chave = contexto;
    const dono = donoDoPedido();
    const box = anexosDe(chave);
    erroPedido("");
    let data;
    let quem;
    try {
      let body;
      [body, quem] = corpoDoPedido(prompt);
      enviando(dono, "Preparando…");
      const anexos = await box.upload((texto) => enviando(dono, texto));
      if (anexos.length) body.anexos = anexos;
      data = await startJob(body, "main");
    } catch (error) {
      enviando(dono, "");
      if (error.status !== 401) erroPedido(error.message);
      return undefined;
    }
    dono.preparando = "";
    if (quem) esperados.set(data.job.id, quem);
    limparPedido(chave, prompt);
    pedidoAgente = null;
    activeRunId = null;
    marcarHistorico();
    anunciar("Trabalho iniciado.");
    const mostrar = tela !== "casa";
    followMainJob(data.job, { mostrar });
    if (mostrar) focarCancelar();
    loadHistory();
    return undefined;
  });
}

/* ---------- equipe: agentes que participam do pedido ---------- */

const AGENTS_PICK_KEY = "mesa.agentes.escolhidos";
const agentsState = {
  list: [],
  error: "",
  chosen: null, // Set de ids marcados
  trocas: {}, // {id: {model, effort}} só para esta vez
  juntar: true,
  contexto: true,
  aprovar: false,
  ajustes: {}, // o que mudar em cada etapa (sobrevive ao redesenho)
};

const nAgentes = () => {
  const n = agentsState.chosen ? agentsState.chosen.size : 0;
  return `${n} ${n === 1 ? "agente" : "agentes"}`;
};
const modeloDoAgente = (agent) => {
  const troca = agentsState.trocas[agent.id] || {};
  return { provider: agent.provider, model: troca.model || agent.model || "", effort: troca.effort || agent.effort || "" };
};
const agentMeta = (agent) => {
  const m = modeloDoAgente(agent);
  return [label(agent.provider), modeloEsforco(m.model, m.effort)].filter(Boolean).join(", ");
};

async function loadAgents() {
  try {
    agentsState.list = (await api("/api/agents")).agents || [];
    agentsState.error = "";
  } catch (error) {
    agentsState.error = error.message;
  }
  const ids = agentsState.list.map((agent) => agent.id);
  const saved = agentsState.chosen ? [...agentsState.chosen] : readPart(AGENTS_PICK_KEY).ids;
  agentsState.chosen = new Set(Array.isArray(saved) ? saved.filter((id) => ids.includes(id)) : ids);
  if (!agentsState.chosen.size && !Array.isArray(saved)) agentsState.chosen = new Set(ids);
  pintarEquipe();
  pintarQuem();
}

const saveChosen = () => savePart(AGENTS_PICK_KEY, { ids: [...(agentsState.chosen || [])] });

function marcacao(texto, chave) {
  const rotulo = el("label", "orq-check");
  const box = el("input");
  box.type = "checkbox";
  box.checked = agentsState[chave];
  box.addEventListener("change", () => (agentsState[chave] = box.checked));
  rotulo.append(box, el("span", "", texto));
  return rotulo;
}

function pintarEquipe() {
  const row = $("#equipe-row");
  const aberto = $(".orq-trocas", row)?.open || false;
  row.replaceChildren();
  if (agentsState.error) row.append(el("p", "err-texto", agentsState.error));
  const chips = el("div", "orq-chips");
  chips.setAttribute("role", "group");
  chips.setAttribute("aria-label", "Agentes que participam");
  for (const agent of agentsState.list) {
    const chip = button("", () => {
      const on = !agentsState.chosen.delete(agent.id);
      if (on) agentsState.chosen.add(agent.id);
      chip.classList.toggle("is-on", on);
      chip.setAttribute("aria-pressed", String(on));
      saveChosen();
      paintTrocas(trocas);
      pintarRotaFixa(quemAtual());
    }, `chip ${agent.provider}`);
    const on = agentsState.chosen.has(agent.id);
    chip.classList.toggle("is-on", on);
    chip.setAttribute("aria-pressed", String(on));
    if (agent.papel) chip.title = String(agent.papel).slice(0, 240);
    chip.append(fig(agent.provider), agent.nome);
    chips.append(chip);
  }
  if (!agentsState.list.length) chips.append(el("span", "suave", "Nenhum agente ainda."), button("Criar agente", () => abrirCasa("agentes", { novo: true }), "b-linha"));
  const opts = el("div", "orq-opts");
  opts.append(marcacao("Juntar tudo no fim", "juntar"), marcacao("Esperar minha aprovação entre etapas", "aprovar"));
  if (noFio()) opts.append(marcacao("Usar esta conversa como contexto", "contexto"));
  const trocas = el("details", "orq-trocas");
  trocas.open = aberto;
  const sum = el("summary", "", "Trocar modelo só desta vez");
  sum.append(svg("abre"));
  trocas.append(sum, el("div", "orq-trocas-body"));
  paintTrocas(trocas);
  row.append(chips, opts, trocas);
}

function paintTrocas(details) {
  const body = $(".orq-trocas-body", details);
  body.replaceChildren();
  const chosen = agentsState.list.filter((agent) => agentsState.chosen.has(agent.id));
  if (!chosen.length) body.append(el("small", "", "Marque pelo menos um agente."));
  for (const agent of chosen) {
    const atual = modeloDoAgente(agent);
    const row = el("div", "troca-row");
    const nome = el("span", "troca-nome");
    nome.append(fig(agent.provider), agent.nome);
    const model = modelSelect(agent.provider, atual.model, "campo troca-model", agent.nome);
    const effort = effortSelect(atual.effort, "campo troca-effort", agent.nome);
    const update = () => {
      const changed = model.value !== (agent.model || "") || effort.value !== (agent.effort || "");
      if (changed) agentsState.trocas[agent.id] = { model: model.value, effort: effort.value };
      else delete agentsState.trocas[agent.id];
    };
    model.addEventListener("change", update);
    effort.addEventListener("change", update);
    row.append(nome, model, effort);
    body.append(row);
  }
}

/* "Para: Roteirista" em cima do campo, quando o pedido vai para um agente só. */
function pintarAgenteAlvo() {
  let linha = $(".agente-alvo", form);
  if (!pedidoAgente) return linha && linha.remove();
  if (!linha) {
    linha = el("div", "agente-alvo");
    $("#clip-field").before(linha);
  }
  linha.replaceChildren(fig(pedidoAgente.provider), el("span", "", `Para: ${pedidoAgente.nome}`), bIcone("fechar", "Não mandar para este agente", () => {
    pedidoAgente = null;
    pintarQuem();
    pintarPedido();
    promptBox.focus();
  }));
  return linha;
}

async function mandarAgente(agent) {
  if (!(await novoPedido({ foco: false }))) return;
  pedidoAgente = agent;
  pintarQuem();
  pintarPedido();
  promptBox.focus();
}

/* ---------- etapas da equipe ---------- */

const ESTADO_PLANO = {
  fila: "Na fila",
  trabalhando: "Trabalhando",
  pronto: "Pronto",
  erro: "Erro",
  cancelado: "Cancelado",
  pulado: "Pulado",
  aguardando: "Espera você",
  desatualizada: "Desatualizada",
};

function etapaNode(tarefa) {
  const item = el("li", `tarefa ${tarefa.provider || ""} ${tarefa.estado}`);
  const quem = el("div", "tarefa-quem");
  quem.append(fig(tarefa.provider, tarefa.estado === "fila" ? "vazia" : ""), el("strong", "", tarefa.agente), el("span", "tarefa-titulo", tarefa.titulo));
  item.append(quem);
  return item;
}

function etapaInfo(tarefa) {
  const info = el("div", "tarefa-info");
  const deps = (tarefa.depende_de || []).map((dep) => dep + 1);
  if (deps.length && tarefa.estado === "fila") info.append(el("span", "", `Depois ${deps.length > 1 ? "das etapas" : "da etapa"} ${deps.join(" e ")}`));
  if (tarefa.refeita) info.append(el("span", "", tarefa.refeita === 1 ? "Refeita 1 vez" : `Refeita ${tarefa.refeita} vezes`));
  if (tarefa.ms != null) info.append(el("span", "tarefa-ms", clock(tarefa.ms)));
  info.append(el("span", "tarefa-estado", ESTADO_PLANO[tarefa.estado] || tarefa.estado));
  return info;
}

/* Linha do tempo: só quando o servidor disser quando cada etapa começou (`inicio_ms`, contado do começo do trabalho). */
function linhaDoTempo(plano, totalMs) {
  const comecou = plano.filter((t) => typeof t.inicio_ms === "number");
  if (!comecou.length || plano.some((t) => !["fila", "pulado", "cancelado"].includes(t.estado) && typeof t.inicio_ms !== "number")) return null;
  const fim = (t) => t.inicio_ms + (t.ms != null ? t.ms : Math.max(0, totalMs - t.inicio_ms));
  const escala = Math.max(30000, totalMs, ...comecou.map(fim)) * 1.12;
  const passo = [10, 30, 60, 120, 300, 600, 1800, 3600].find((s) => escala / 1000 / s <= 6) || 7200;
  const list = el("ol", "trilhas");
  const regua = el("li", "trilha-regua");
  regua.setAttribute("aria-hidden", "true");
  for (let s = 0; s * 1000 < escala * 0.95; s += passo) {
    const marca = el("span");
    marca.style.left = `${((s * 1000) / escala) * 100}%`;
    marca.append(el("b", "", clock(s * 1000)));
    regua.append(marca);
  }
  list.append(regua);
  for (const tarefa of plano) {
    const item = etapaNode(tarefa);
    const faixa = el("div", "faixa");
    const barra = el("i", "", [ESTADO_PLANO[tarefa.estado] || tarefa.estado, tarefa.ms != null ? clock(tarefa.ms) : ""].filter(Boolean).join(", "));
    const de = typeof tarefa.inicio_ms === "number" ? (tarefa.inicio_ms / escala) * 100 : 82;
    const ate = typeof tarefa.inicio_ms === "number" ? (fim(tarefa) / escala) * 100 : 100;
    barra.style.setProperty("--de", Math.min(de, 84));
    barra.style.setProperty("--ate", Math.min(100, Math.max(ate, de + 16)));
    faixa.append(barra);
    item.append(faixa);
    list.append(item);
  }
  return list;
}

function planoTopo(texto) {
  const head = el("div", "plano-head");
  head.append(el("h3", "", "Etapas da equipe"), el("span", "plano-estado", texto));
  return head;
}

/* Plano ao vivo: cada etapa com o agente, o estado e o tempo. */
function paintPlano(vista, job) {
  const box = vista.plano;
  const plano = job.plano || [];
  const running = job.status === "running";
  const prontas = plano.filter((t) => t.estado === "pronto").length;
  const texto = plano.length ? `${prontas} de ${plano.length} ${prontas === 1 ? "pronta" : "prontas"}` : running ? "Dividindo o trabalho em etapas…" : "Sem etapas.";
  const tempo = linhaDoTempo(plano, job.elapsed_ms || 0);
  const list = tempo || el("ol", "trilhas em-lista");
  if (!tempo) {
    for (const tarefa of plano) {
      const item = etapaNode(tarefa);
      item.append(etapaInfo(tarefa));
      list.append(item);
    }
  }
  box.replaceChildren(planoTopo(texto), ...(plano.length ? [list] : []));
  const tarefa = running ? plano.find((t) => t.estado === "aguardando") : null;
  pintarAprovacao(vista, job, tarefa);
}

/* Etapa pronta esperando a pessoa. O bloco fica em cima do resultado da etapa e não é redesenhado enquanto ela digita. */
function pintarAprovacao(vista, job, tarefa) {
  const sig = tarefa ? `${tarefa.indice}.${tarefa.refeita || 0}` : "";
  if (vista.aprovarSig === sig) return;
  vista.aprovarSig = sig;
  if (vista.aprovar) vista.aprovar.forEach((node) => node.remove());
  vista.aprovar = null;
  if (!tarefa) return;
  const row = el("div", "aprovar");
  const ajuste = el("input", "campo tarefa-ajuste");
  const chave = `${job.id}.${tarefa.indice}`;
  ajuste.placeholder = "O que mudar, se for refazer";
  ajuste.setAttribute("aria-label", "O que mudar, se for refazer");
  ajuste.value = agentsState.ajustes[chave] || "";
  ajuste.addEventListener("input", () => (agentsState.ajustes[chave] = ajuste.value));
  const decidir = (acao) =>
    withSendLock(`etapa.${chave}`, async () => {
      $$("button", row).forEach((item) => (item.disabled = true));
      try {
        const data = await api(`/api/jobs/${encodeURIComponent(job.id)}/etapa`, { method: "POST", json: { indice: tarefa.indice, acao, pedido: acao === "refazer" ? ajuste.value.trim() : "" } });
        delete agentsState.ajustes[chave];
        anunciar(acao === "aprovar" ? "Etapa aprovada. A equipe continua." : "A etapa vai ser refeita.");
        main.job = data.job;
        paintJob(data.job);
        cancelButton.focus({ preventScroll: true });
      } catch (error) {
        if (error.status !== 401) toast(error.message);
        $$("button", row).forEach((item) => (item.disabled = false));
      }
    });
  ajuste.addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    if (ajuste.value.trim()) decidir("refazer");
  });
  row.append(ajuste, bTexto("refazer", "Refazer", () => decidir("refazer"), "b-linha tarefa-redo"), button("Aprovar etapa", () => decidir("aprovar"), "b-enviar tarefa-ok"));
  const nota_ = recado("relogio", `${tarefa.agente} terminou e espera você.`, "Aprove para a equipe continuar, ou peça para refazer.");
  const cartoes = $$(".card", vista.folhas).filter((card) => (card.dataset.etapa || "").startsWith(`${tarefa.agente} · ${tarefa.titulo}`));
  const papel = cartoes.length ? $(".papel", cartoes.at(-1)) : null;
  if (papel) papel.prepend(nota_, row);
  else vista.plano.after(nota_, row);
  vista.aprovar = [nota_, row];
}

/* Equipe já terminada: dá para refazer só uma etapa. */
function planoFeito(run) {
  const box = el("section", "plano plano-feito");
  const plano = run.plano || [];
  const prontas = plano.filter((t) => t.estado === "pronto").length;
  const list = el("ol", "trilhas em-lista");
  for (const tarefa of plano) {
    const item = etapaNode(tarefa);
    const det = el("details", "dobra tarefa-refazer");
    const sum = el("summary", "", tarefa.estado === "desatualizada" ? "Refazer (uma etapa anterior mudou)" : "Refazer só esta etapa");
    sum.append(svg("abre"));
    const linha = el("form");
    const ajuste = el("input", "campo tarefa-ajuste");
    ajuste.placeholder = "O que mudar (opcional). Ex.: mais curto";
    ajuste.setAttribute("aria-label", `O que mudar em ${tarefa.titulo}`);
    const redo = el("button", "b-linha tarefa-redo", "Refazer");
    redo.type = "submit";
    linha.append(ajuste, redo);
    linha.addEventListener("submit", (event) => {
      event.preventDefault();
      refazerEtapa(run, tarefa.indice, ajuste.value.trim(), redo);
    });
    det.append(sum, linha);
    item.append(etapaInfo(tarefa), det);
    list.append(item);
  }
  box.append(planoTopo(`${prontas} de ${plano.length} ${prontas === 1 ? "pronta" : "prontas"}`), list, el("p", "plano-nota", "Refazer uma etapa não mexe nas outras. As que dependem dela ficam marcadas como desatualizadas."));
  return box;
}

function refazerEtapa(run, indice, ajuste, trigger) {
  if (main.busy) return toast("Já tem um pedido rodando. Espere terminar ou cancele.");
  return withSendLock("main", async () => {
    trigger.disabled = true;
    try {
      const data = await startJob({ kind: "refazer_etapa", run_id: run.id, indice, ajuste }, "main");
      anunciar("Trabalho iniciado.");
      followMainJob(data.job);
      loadHistory();
    } catch (error) {
      trigger.disabled = false;
      if (error.status !== 401) toast(error.message);
    }
  });
}

/* ---------- seções ---------- */

/* Cada seção: nome -> função que desenha em #results. recursos.js acrescenta as dele. */
const casas = {};
let casaAberta = null;
let voltarPara = { tela: "inicio", raiz: null };

const botaoDaCasa = (nome) => $(`#estante [data-house="${nome}"], #estante [data-rec="${nome}"]`);

function markHouse(nome) {
  casaAberta = nome;
  $$("#estante .is-on:not(li)").forEach((item) => {
    item.classList.remove("is-on");
    item.removeAttribute("aria-current");
  });
  $("#bar-voltar").hidden = !nome;
  const botao = nome && botaoDaCasa(nome);
  if (!botao) return;
  botao.classList.add("is-on");
  botao.setAttribute("aria-current", "page");
  if (botao.closest(".menu-mais")) $("#mais-btn").classList.add("is-on");
}

async function abrirCasa(nome, opcoes = {}) {
  if (!(await podeSair())) return;
  const token = beginNav();
  if (tela !== "casa") voltarPara = { tela, raiz: tela === "conversa" ? thread.raiz : null };
  MesaUI.fecharMenu();
  MesaUI.gaveta(false, false);
  stopChatLive();
  stopThreadJob();
  mudarTela("casa");
  markHouse(nome);
  pintarPedido();
  results.replaceChildren(el("p", "casa suave", "Carregando…"));
  palco.scrollTop = 0;
  try {
    await casas[nome](token, opcoes);
  } catch (error) {
    if (!stillNav(token)) return; // a pessoa já está em outra seção
    results.replaceChildren(recado("alerta", "Não consegui abrir esta seção.", error.message, "err"));
  }
  if (stillNav(token) && [document.body, null].includes(document.activeElement)) $("#bar-voltar").focus({ preventScroll: true });
}

/* Fecha a seção e volta para o que estava antes. */
async function closeHouse() {
  if (!(await podeSair())) return;
  beginNav();
  const { tela: antes, raiz } = voltarPara;
  if (antes === "trabalho" && main.busy) return followMainJob(main.job);
  if (raiz != null) return openFio(raiz);
  pintarInicio();
}

$("#bar-voltar").addEventListener("click", closeHouse);
$("#estante").addEventListener("click", (event) => {
  const botao = event.target.closest("[data-house], [data-rec]");
  if (!botao) return;
  const nome = botao.dataset.house || botao.dataset.rec;
  if (!casas[nome]) return;
  if (casaAberta === nome) closeHouse(); // segundo clique fecha
  else abrirCasa(nome);
});

/* Esc: menu e gaveta (mesa-ui.js), janela (nativa), bloco aberto, seção. */
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || event.defaultPrevented || $("dialog[open]")) return;
  const target = event.target;
  const typing = target.matches && target.matches("textarea, input:not([type=checkbox], [type=radio], [type=file])");
  if (typing && target.type === "search" && target.value) return; // o próprio campo trata o Esc
  if (typing && target.value) {
    target.blur(); // não perde o que está sendo escrito
    return;
  }
  const aberto = target.closest ? target.closest("details[open]") : null;
  if (aberto) {
    aberto.open = false;
    $("summary", aberto)?.focus();
    return;
  }
  if (tela === "casa") closeHouse();
});

/* Título, explicação e botões da seção. Devolve a caixa, já na tela. */
function casaNode(titulo, texto, botoes = []) {
  const casa = el("div", "casa");
  const topo = el("div", "casa-topo");
  const nome = el("div");
  nome.append(el("h2", "", titulo), el("p", "", texto));
  topo.append(nome);
  if (botoes.length) {
    const linha = el("div", "linha-botoes");
    linha.append(...botoes);
    topo.append(linha);
  }
  casa.append(topo);
  results.replaceChildren(casa);
  return casa;
}

/* Uma linha das listas: figura, nome, detalhes e botões. */
function linhaCasa(antes, nome, detalhes, acoes = []) {
  const row = el("li", `repo${antes ? "" : " larga"}`);
  const info = el("div", "repo-info");
  info.append(typeof nome === "string" ? el("strong", "", nome) : nome);
  for (const texto of [].concat(detalhes)) if (texto) info.append(typeof texto === "string" ? el("small", "", texto) : texto);
  if (antes) row.append(antes);
  row.append(info);
  const caixa = el("div", "row-actions");
  caixa.append(...acoes);
  row.append(caixa);
  return row;
}

function campoCasa(rotulo, controle) {
  const wrap = el("label", "field");
  controle.classList.add("campo");
  wrap.append(el("span", "", rotulo), controle);
  return wrap;
}

function pollOnce() {
  if (document.hidden || sessaoAviso) return; // aba escondida: não gasta chamada
  loadStatus();
  refreshFilaCount();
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
  $("span", badge).textContent = state === "on" ? "ao vivo" : "sem conexão";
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
casas.chats = async (token, { fonte = readPart("mesa.chat.fonte").fonte || "claude", focar = false } = {}) => {
  let data = null;
  let failure = null;
  try {
    data = await api(`/api/chats?fonte=${encodeURIComponent(fonte)}`);
  } catch (error) {
    failure = error;
  }
  if (!stillNav(token)) return; // trocou de seção enquanto carregava
  stopChatLive();
  const casa = casaNode("Chats", "Conversas que já existem nos aplicativos do Claude, do Codex e do Cursor.");
  const shell = el("div", "lista app-chat");
  const side = el("div", "app-side");
  side.dataset.fonte = fonte;
  const switcher = el("div", "segmentos app-switch");
  switcher.setAttribute("role", "group");
  switcher.setAttribute("aria-label", "Aplicativo");
  for (const [key, name] of Object.entries(chatNames)) {
    const item = button(name, () => {
      savePart("mesa.chat.fonte", { fonte: key });
      casas.chats(beginNav(), { fonte: key, focar: true });
    });
    item.setAttribute("aria-pressed", String(key === fonte));
    switcher.append(item);
  }
  const busca = el("div", "busca");
  const search = el("input", "app-search");
  search.type = "search";
  search.placeholder = "Buscar conversa";
  search.setAttribute("aria-label", "Buscar conversa");
  search.addEventListener("input", () => {
    side._q = search.value;
    paintThreads(side, fonte, side._chats || []);
  });
  busca.append(svg("busca"), search);
  side.append(switcher, busca, el("div", "app-threads"));
  const pane = el("section", "app-main");
  const topo = el("header");
  topo.append(el("h3", "chat-title"));
  const log = el("div", "app-log");
  log.tabIndex = 0;
  log.setAttribute("role", "region");
  log.setAttribute("aria-label", "Mensagens");
  pane.append(topo, log);
  live.side = side;
  live.pane = pane;
  if (failure) log.append(el("p", "said said-err", failure.message));
  else {
    paintThreads(side, fonte, data.chats || []);
    log.append(el("p", "app-hint", (data.chats || []).length ? "Escolha uma conversa." : "Nenhuma conversa recente."));
  }
  shell.append(side, pane);
  casa.append(shell);
  if (focar) $('[aria-pressed="true"]', switcher).focus();
  scheduleList();
};

async function openThread(fonte, id) {
  if (!live.pane) return;
  clearTimeout(live.timer);
  Object.assign(live, { fonte, id, versao: null, failures: 0, dirty: false });
  $$(".app-thread", live.side).forEach((row) => row.classList.toggle("is-on", row.dataset.id === id));
  await fillThread(fonte, id, live.pane);
  if (live.id === id) checkLive(); // grava a versão atual e começa a acompanhar
}

function messageBlock(message, fallbackWho) {
  if (message.role === "user") return el("article", "bubble", message.text);
  const block = el("article", "said");
  block.append(el("b", "", message.model ? nomeModelo(message.model) : fallbackWho), mdNode(message.text));
  return block;
}

async function fillThread(fonte, id, pane, { keepScroll = false } = {}) {
  const log = $(".app-log", pane);
  const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 48;
  const previousTop = log.scrollTop;
  if (!keepScroll) log.replaceChildren(el("p", "app-hint", "Abrindo…"));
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
  log.replaceChildren(fragment);
  log.scrollTop = !keepScroll || atBottom ? log.scrollHeight : previousTop;
  mountDock(pane, fonte, id);
}

/* Opções do dock: a IA dona da conversa manda na conversa real; as outras respondem só aqui. */
function dockChoices(fonte) {
  if (fonte === "claude") return [["claude", "Claude, nesta conversa"], ["codex", "Codex, só na Mesa"]];
  if (fonte === "codex") return [["codex", "Codex, nesta conversa"], ["claude", "Claude, só na Mesa"]];
  return [["claude", "Claude, só na Mesa"], ["codex", "Codex, só na Mesa"]];
}

function dockModo(dock) {
  const fonte = dock.dataset.fonte;
  const provider = $(".dock-ia", dock).value;
  return fonte !== "cursor" && provider === fonte ? "real" : "texto";
}

function paintDockNote(dock, aviso) {
  const note = $(".dock-note", dock);
  note.classList.toggle("is-warn", Boolean(aviso));
  const fonte = dock.dataset.fonte;
  if (aviso) note.textContent = aviso;
  else if (fonte === "cursor") note.textContent = "O Cursor não recebe mensagens de fora: a resposta fica só aqui.";
  else if (dockModo(dock) === "real") note.textContent = `Vai para a conversa de verdade e aparece no ${chatNames[fonte]} também.`;
  else note.textContent = "A IA recebe a conversa em texto e a resposta fica só aqui.";
}

function criarDock() {
  const dock = el("form", "app-dock");
  const text = el("textarea", "campo dock-text");
  text.rows = 1;
  text.setAttribute("aria-label", "Continuar esta conversa");
  text.placeholder = "Continue esta conversa";
  const ia = el("select", "campo dock-ia");
  ia.setAttribute("aria-label", "Quem responde");
  const model = el("select", "campo dock-model");
  model.setAttribute("aria-label", "Modelo");
  const effort = effortSelect("", "campo dock-effort");
  const resumoBtn = button("Resumo até aqui", () => pedirResumo({ job: dock._job, watcher: dock._watcher }, resumoBtn), "b-quieto dock-resumo");
  const cancel = button("Cancelar", async () => {
    if (!dock._job) return;
    cancel.disabled = true;
    cancel.textContent = "Cancelando…";
    try {
      await cancelJob(dock._job.id);
    } catch (error) {
      cancel.disabled = false;
      cancel.textContent = "Cancelar";
      toast(`Não consegui cancelar: ${error.message}`);
    }
  }, "b-quieto dock-cancel");
  const enviar = el("button", "b-enviar dock-send", "Enviar");
  enviar.type = "submit";
  enviar.title = "Enviar (Ctrl+Enter)";
  const linha = el("div", "dock-linha");
  linha.append(ia, model, effort, resumoBtn, cancel, enviar);
  const ctx = contextoBox(
    () => (dockModo(dock) === "texto" ? { fonte: dock.dataset.fonte, id: dock.dataset.id, prompt: text.value.trim() } : null),
    "/api/contexto/chat",
  );
  ctx.classList.add("dock-ctx");
  dock.append(text, linha, el("p", "dock-note"), ctx);
  MesaUI.crescer(text);
  text.addEventListener("input", () => {
    if (text.dataset.draftKey) saveDraft(text.dataset.draftKey, text.value);
    ctx.refresh();
  });
  text.addEventListener("keydown", (event) => {
    if (!isCtrlEnter(event)) return;
    event.preventDefault();
    if (!event.repeat && !enviar.disabled) dock.requestSubmit();
  });
  ia.addEventListener("change", () => {
    applyChatPick(dock);
    paintDockNote(dock);
    ctx.hidden = dockModo(dock) !== "texto";
    ctx.refresh();
  });
  model.addEventListener("change", () => saveChatPick(dock));
  effort.addEventListener("change", () => saveChatPick(dock));
  dock.addEventListener("submit", (event) => {
    event.preventDefault();
    withSendLock(`chat.${dock.dataset.fonte}.${dock.dataset.id}`, () => continueChatNow(dock));
  });
  return dock;
}

function mountDock(pane, fonte, id) {
  let dock = $(".app-dock", pane);
  if (!dock) {
    dock = criarDock();
    pane.append(dock);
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
  ia.replaceChildren(
    ...dockChoices(fonte).map(([key, name]) => {
      const option = el("option", "", name);
      option.value = key;
      return option;
    }),
  );
  ia.value = fonte === "cursor" ? "claude" : fonte;
  applyChatPick(dock);
  paintDockNote(dock);
  setDockBusy(dock, false);
  const text = $(".dock-text", dock);
  text.dataset.draftKey = `chat.${fonte}.${id}`;
  text.value = readDraft(text.dataset.draftKey);
  text.dispatchEvent(new Event("input"));
  const ctx = $(".dock-ctx", dock);
  ctx.open = false;
  ctx.hidden = dockModo(dock) !== "texto";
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
  resumoBtn.hidden = !on;
  syncResumoButton(resumoBtn, dock._job);
  const cancel = $(".dock-cancel", dock);
  cancel.hidden = !on;
  cancel.disabled = false;
  cancel.textContent = "Cancelar";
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
    input.dispatchEvent(new Event("input"));
    input.focus({ preventScroll: true });
    clearDraft(`chat.${fonte}.${id}`);
    paintDockNote(dock, data.job.aviso);
    let shown = 0;
    dock._job = data.job;
    dock._watcher = watchJob(
      data.job,
      (job, error) => {
        dock._job = job;
        paintResumo(log, job);
        log.append(hint);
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

function paintFilaCount(total) {
  $("#fila-count").textContent = total ? `${total} esperando` : "";
}

async function refreshFilaCount() {
  try {
    const data = await api("/api/fila");
    paintFilaCount((data.items || []).length);
  } catch (error) {
    /* mantém o número que já estava; o próximo ciclo tenta de novo */
  }
}

casas.fila = async (token) => {
  const items = (await api("/api/fila")).items || [];
  if (!stillNav(token)) return;
  paintFilaCount(items.length);
  const limpar = bTexto("lixo", "Limpar a fila", async () => {
    const sim = await confirmar({
      titulo: "Limpar a fila do Cursor?",
      texto: `${items.length === 1 ? "O pedido que espera o Cursor será apagado" : `Os ${items.length} pedidos que esperam o Cursor serão apagados`}. Não dá para desfazer.`,
      ok: "Limpar a fila",
      perigo: true,
    });
    if (!sim) return;
    try {
      await api("/api/fila/limpar", { method: "POST", json: {} });
      await abrirCasa("fila");
    } catch (error) {
      toast(error.message);
    }
  }, "b-quieto b-perigo");
  const casa = casaNode("Fila do Cursor", "Pedidos que o Cursor ainda não leu. Você pode mandar um deles para outra IA.", items.length ? [limpar] : []);
  const lista = el("ul", "lista");
  if (!items.length) lista.append(el("li", "vazia-linha", "Nenhum pedido esperando o Cursor."));
  for (const item of [...items].reverse()) {
    const texto = el("strong", "texto", item.prompt || "(sem texto)");
    lista.append(linhaCasa(fig("cursor"), texto, [[item.at ? localWhen(item.at) : "", item.effort ? `esforço ${MesaUI.nomeEsforco(item.effort)}` : ""].filter(Boolean).join(", ")], [button("Usar em outra IA", () => usarEmPedidoNovo(item.prompt || ""), "b-linha")]));
  }
  casa.append(lista);
};

/* ---------- GitHub ---------- */

const abrirPasta = (nome, path) => bIcone("pasta", `Abrir a pasta de ${nome}`, () => postJson("/api/abrir", { path }));

casas.github = async (token) => {
  const data = await api("/api/github");
  if (!stillNav(token)) return;
  const casa = casaNode("GitHub", "Repositórios que já estão neste computador. Clone outro para as IAs trabalharem nele.");
  const linha = el("form", "casa-busca");
  const input = el("input", "campo");
  input.placeholder = "https://github.com/usuario/repositorio";
  input.setAttribute("aria-label", "Endereço do repositório para clonar");
  const clone = el("button", "b-cheio", "Clonar");
  clone.type = "submit";
  linha.append(input, clone);
  const state = el("p", "nota-casa");
  state.hidden = true;
  linha.addEventListener("submit", async (event) => {
    event.preventDefault();
    const url = input.value.trim();
    if (!url) return input.focus();
    clone.disabled = true;
    state.hidden = false;
    state.className = "nota-casa";
    state.textContent = "Clonando…";
    try {
      const reply = await api("/api/clonar", { method: "POST", json: { url } });
      input.value = "";
      if (stillNav(token)) await abrirCasa("github");
      toast(`Clonado em ${reply.path}`, { bad: false, ms: 8000 });
    } catch (error) {
      state.className = "nota-casa err";
      state.textContent = error.message;
    }
    clone.disabled = false;
    return undefined;
  });
  casa.append(linha, state);
  const lista = el("ul", "lista");
  const repos = data.repos || [];
  if (!repos.length) lista.append(el("li", "vazia-linha", "Nenhum repositório encontrado neste computador."));
  for (const repo of repos) {
    const acoes = [button("Abrir a pasta", () => postJson("/api/abrir", { path: repo.path }), "b-linha")];
    if (repo.remote) acoes.push(bIcone("copiar", `Copiar o endereço de ${repo.name}`, () => {
      copyText(repo.remote);
      toast("Endereço copiado.", { bad: false });
    }));
    lista.append(linhaCasa(svg("github"), repo.name, [repo.path, repo.remote || "Sem endereço no GitHub"], acoes));
  }
  casa.append(lista);
  casa.append(el("p", "nota-casa gh-state", data.gh ? "A ferramenta do GitHub (gh) está instalada." : data.nota || "A ferramenta do GitHub (gh) não está instalada. Clonar repositório público funciona sem ela."));
};

/* ---------- plugins ---------- */

casas.plugins = async (token) => {
  const data = await api("/api/plugins");
  if (!stillNav(token)) return;
  const installed = data.installed || [];
  const casa = casaNode("Plugins e conectores", "O que o Claude e o Codex já têm instalado neste computador.");
  const busca = el("div", "casa-busca");
  const search = el("input", "campo");
  search.type = "search";
  search.placeholder = "Buscar plugin ou habilidade";
  search.setAttribute("aria-label", "Buscar plugin ou habilidade");
  const count = el("small");
  busca.append(search, count);
  const box = el("div", "plugin-list");
  const paint = () => {
    const query = search.value.trim().toLowerCase();
    const found = installed.filter((plugin) => `${plugin.name} ${plugin.origem} ${plugin.kind}`.toLowerCase().includes(query));
    count.textContent = query ? `${found.length} de ${installed.length}` : `${installed.length} no total`;
    box.replaceChildren();
    if (!found.length) box.append(el("p", "nota-casa", installed.length ? "Nada com esse nome." : "Nenhum plugin encontrado."));
    for (const origem of new Set(found.map((plugin) => plugin.origem))) {
      const items = found.filter((plugin) => plugin.origem === origem);
      const lista = el("ul", "lista");
      const ia = String(origem).toLowerCase();
      for (const plugin of items) {
        lista.append(linhaCasa(fig(ia.includes("claude") ? "claude" : ia.includes("codex") ? "codex" : "cursor"), plugin.name, plugin.kind, [
          button("Usar", () => usarEmPedidoNovo(`Use o ${plugin.kind} ${plugin.name} do ${plugin.origem} para: `), "b-linha"),
          abrirPasta(plugin.name, plugin.path),
        ]));
      }
      box.append(el("h3", "grupo", `${origem} (${items.length})`), lista);
    }
  };
  search.addEventListener("input", paint);
  casa.append(busca, box);
  paint();
  const conectores = data.connectors || [];
  if (conectores.length) {
    const lista = el("ul", "lista");
    for (const item of conectores) lista.append(linhaCasa(svg("plugins"), item.name, item.origem));
    casa.append(el("h3", "grupo", "Conectores"), lista);
  }
};

/* ---------- este computador ---------- */

/* A Área de Trabalho pode estar no OneDrive e ter o nome em português. */
async function abrirAreaDeTrabalho() {
  let falha = null;
  for (const path of ["~/Desktop", "~/OneDrive/Desktop", "~/OneDrive/Área de Trabalho", "~/Área de Trabalho"]) {
    try {
      return await api("/api/abrir", { method: "POST", json: { path } });
    } catch (error) {
      if (error.status === 401) return null;
      falha = falha || error;
    }
  }
  toast(`Não encontrei a Área de Trabalho. ${falha ? falha.message : ""}`.trim());
  return null;
}

casas.pc = () => {
  const casa = casaNode("Este computador", "Atalhos para pastas e comandos. Só funcionam aqui, no seu computador.");
  const pastas = el("div", "linha-botoes");
  pastas.append(bTexto("pasta", "Área de Trabalho", abrirAreaDeTrabalho, "b-linha"), bTexto("pasta", "Pasta de trabalho da Mesa", () => postJson("/api/abrir", { path: "mesa:pasta" }), "b-linha"));
  const linha = el("form", "casa-busca");
  const input = el("input", "campo");
  input.placeholder = "Ex.: Get-ChildItem Desktop";
  input.setAttribute("aria-label", "Comando do PowerShell");
  const run = el("button", "b-cheio", "Executar");
  run.type = "submit";
  linha.append(input, run);
  const output = el("div", "pc-out");
  linha.addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = input.value.trim();
    if (!text) return input.focus();
    if (!(await confirmar({ titulo: "Rodar este comando no seu computador?", codigo: text, ok: "Executar", perigo: true }))) return undefined;
    run.disabled = true;
    const block = el("article", "pc-run");
    const head = el("header");
    head.append(el("span", "", "PowerShell"), el("span", "", "Executando…"));
    const pre = el("pre", "", `> ${text}`);
    pre.tabIndex = 0;
    block.append(head, pre);
    output.prepend(block);
    try {
      const reply = await api("/api/comando", { method: "POST", json: { command: text } });
      head.lastChild.textContent = reply.ok ? "Pronto" : `Terminou com erro (código ${reply.code ?? "?"})`;
      block.classList.add(reply.ok ? "is-ok" : "is-bad");
      pre.textContent = `> ${text}\n\n${reply.output || "(o comando não mostrou nada)"}`;
    } catch (error) {
      head.lastChild.textContent = "Não rodou";
      block.classList.add("is-bad");
      pre.textContent = `> ${text}\n\n${error.message}`;
    }
    anunciar(head.lastChild.textContent);
    run.disabled = false;
    return undefined;
  });
  casa.append(pastas, el("h3", "grupo", "Rodar um comando do PowerShell"), linha, output);
};

async function postJson(url, body) {
  try {
    return await api(url, { method: "POST", json: body });
  } catch (error) {
    if (error.status !== 401) toast(error.message);
    return null;
  }
}

/* ---------- equipe (agentes) ---------- */

casas.agentes = async (token, { novo = false, editar = null } = {}) => {
  await loadAgents();
  if (!stillNav(token)) return;
  const casa = casaNode("Equipe", "Cada agente tem um papel e uma IA. Para pôr todos para trabalhar, escolha Equipe no pedido.", [
    button("Pedir para a equipe", async () => {
      if (!(await novoPedido({ foco: false }))) return;
      escolherQuem(QUEM.find((q) => q.mode === "equipe"));
      promptBox.focus();
    }, "b-linha"),
    bTexto("mais", "Novo agente", () => abrirCasa("agentes", { novo: true }), "b-cheio agents-new"),
  ]);
  if (agentsState.error) casa.append(recado("alerta", "Não consegui ler os agentes.", agentsState.error, "err"));
  if (novo || editar) casa.append(agentForm(editar));
  const lista = el("ul", "lista agents-list");
  if (!agentsState.list.length) lista.append(el("li", "vazia-linha", "Nenhum agente ainda. Crie o primeiro em Novo agente."));
  for (const agent of agentsState.list) {
    const papel = el("small", "texto", agent.papel || "");
    const row = linhaCasa(fig(agent.provider), agent.nome, [agentMeta(agent), papel], [
      button("Mandar pedido", () => mandarAgente(agent), "b-linha agent-send"),
      bIcone("editar", `Editar ${agent.nome}`, () => abrirCasa("agentes", { editar: agent })),
      bIcone("lixo", `Apagar ${agent.nome}`, async () => {
        const sim = await confirmar({ titulo: `Apagar o agente ${agent.nome}?`, texto: "Ele sai da equipe. Não dá para desfazer.", ok: "Apagar", perigo: true });
        if (!sim) return;
        if (!(await postJson("/api/agents/apagar", { id: agent.id }))) return;
        agentsState.chosen.delete(agent.id);
        saveChosen();
        abrirCasa("agentes");
      }, "agent-del"),
    ]);
    row.dataset.id = agent.id;
    lista.append(row);
  }
  casa.append(lista);
  const primeiro = $(".agent-form input", casa);
  if (primeiro) primeiro.focus();
};

function agentForm(agent) {
  const box = el("form", "form-casa agent-form");
  box.autocomplete = "off";
  const nome = el("input");
  nome.value = agent ? agent.nome : "";
  nome.placeholder = "Ex.: Pesquisador";
  nome.required = true;
  const emoji = el("input");
  emoji.value = agent ? agent.emoji || "" : "";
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
  papel.placeholder = "Quem ele é, o que entrega e o que deve evitar.";
  const linha1 = el("div", "form-linha");
  linha1.append(campoCasa("Nome", nome), campoCasa("Emoji (opcional)", emoji));
  const linha2 = el("div", "form-linha");
  linha2.append(campoCasa("IA", provider), campoCasa("Modelo", model), campoCasa("Esforço", effort));
  const save = el("button", "b-cheio agent-save", agent ? "Salvar" : "Criar agente");
  save.type = "submit";
  const acoes = el("div", "linha-botoes");
  acoes.append(save, button("Cancelar", () => abrirCasa("agentes"), "b-quieto"));
  const err = el("p", "err-texto");
  err.hidden = true;
  err.setAttribute("role", "alert");
  const valores = () => ({ id: agent ? agent.id : null, nome: nome.value, emoji: emoji.value, provider: provider.value, model: model.value, effort: effort.value, papel: papel.value });
  const inicial = JSON.stringify(valores());
  guarda = { titulo: agent ? "Descartar as mudanças neste agente?" : "Descartar este agente?", mudou: () => box.isConnected && JSON.stringify(valores()) !== inicial };
  box.append(el("h3", "", agent ? `Editar ${agent.nome}` : "Novo agente"), linha1, linha2, campoCasa("Papel", papel), err, acoes);
  box.addEventListener("submit", async (event) => {
    event.preventDefault();
    save.disabled = true;
    try {
      const data = await api("/api/agents/salvar", { method: "POST", json: valores() });
      guarda = null;
      if (!agent && data.agent) {
        agentsState.chosen.add(data.agent.id);
        saveChosen();
      }
      toast(agent ? "Agente salvo." : "Agente criado.", { bad: false });
      abrirCasa("agentes");
    } catch (error) {
      err.textContent = error.message;
      err.hidden = false;
      save.disabled = false;
    }
  });
  return box;
}

/* ---------- ajustes: permissão do Claude e reserva ---------- */

let ajustes = null; // o que GET /api/config devolve

async function lerAjustes() {
  try {
    const data = await api("/api/config");
    ajustes = Array.isArray(data.permissao_opcoes) ? data : null;
  } catch (error) {
    ajustes = null;
  }
  if (tela === "inicio") pintarAvisoPermissao();
}

/* Enquanto a pessoa não escolheu, o começo explica como o Claude está trabalhando. */
function pintarAvisoPermissao() {
  const comecos = $("#comecos");
  $(".aviso-permissao", comecos)?.remove();
  if (!ajustes || ajustes.permissao_escolhida || !disponivel("claude") || !ias) return;
  const atual = ajustes.permissao_opcoes.find((item) => item.id === ajustes.permissao_efetiva);
  if (!atual) return;
  const linha = el("p", "nota-casa aviso-permissao", `Permissão do Claude: ${atual.nome.toLowerCase()}. ${atual.descricao} `);
  linha.append(button("Mudar", () => abrirCasa("ajustes"), "b-texto"));
  comecos.append(linha);
}

casas.ajustes = async (token) => {
  ajustes = await api("/api/config");
  if (!stillNav(token)) return;
  const casa = casaNode("Permissão e reserva", "O que o Claude pode fazer neste computador e o que acontece quando uma IA chega ao limite.");
  const salvar = async (json, aviso) => {
    const data = await postJson("/api/config", json);
    if (data) {
      ajustes = data;
      toast(aviso, { bad: false });
    }
    return Boolean(data);
  };
  const grupo = el("div", "lista opcoes");
  grupo.setAttribute("role", "group");
  grupo.setAttribute("aria-label", "Permissão do Claude");
  const opcoes = ajustes.permissao_opcoes || [];
  const marcar = () => $$("input", grupo).forEach((input) => (input.checked = input.value === ajustes.permissao_efetiva));
  for (const opcao of opcoes) {
    const linha = el("label", "opcao");
    const radio = el("input");
    radio.type = "radio";
    radio.name = "permissao";
    radio.value = opcao.id;
    radio.addEventListener("change", async () => {
      if (opcao.id === "livre") {
        const sim = await confirmar({ titulo: "Deixar o Claude agir livremente?", texto: `${opcao.descricao} Ele poderá mudar e apagar arquivos e rodar programas sem perguntar.`, ok: "Deixar livre", perigo: true });
        if (!sim) return marcar();
      }
      await salvar({ permissao: opcao.id }, `Permissão do Claude: ${opcao.nome.toLowerCase()}.`);
      marcar();
      return undefined;
    });
    linha.append(radio, el("strong", "", opcao.nome), el("small", "", opcao.descricao));
    grupo.append(linha);
  }
  marcar();
  if (opcoes.length) casa.append(el("h3", "grupo", "Permissão do Claude"), grupo);
  const reserva = el("div", "lista opcoes");
  const linha = el("label", "opcao");
  const caixa = el("input");
  caixa.type = "checkbox";
  caixa.id = "auto-reserva";
  caixa.checked = Boolean(ajustes.auto_reserva);
  caixa.addEventListener("change", async () => {
    const quer = caixa.checked;
    if (!(await salvar({ auto_reserva: quer }, quer ? "Reserva ligada." : "Reserva desligada."))) caixa.checked = !quer;
  });
  linha.append(caixa, el("strong", "", "Passar para a outra IA quando uma chegar ao limite"), el("small", "", "A outra IA recebe o que já estava pronto e termina o pedido."));
  reserva.append(linha);
  casa.append(el("h3", "grupo", "Reserva"), reserva);
  if (ajustes.pasta_trabalho) {
    const lista = el("ul", "lista");
    lista.append(linhaCasa(svg("pasta"), "Pasta de trabalho", ajustes.pasta_trabalho, [button("Abrir", () => postJson("/api/abrir", { path: "mesa:pasta" }), "b-linha")]));
    casa.append(el("h3", "grupo", "Onde as IAs trabalham"), lista);
  }
};

/* ---------- o que recursos.js usa ---------- */

window.Mesa = {
  $, $$, el, button, bTexto, bIcone, svg, fig, api, toast, anunciar, copyText, confirmar, janela, label, dolar, clock, localWhen, modeloEsforco, effortSelect, modelSelect, fillModelSelect,
  casas, abrirCasa, casaNode, linhaCasa, campoCasa, stillNav, porTexto, postJson, novoPedido,
  proteger: (nova) => (guarda = nova),
  carregarReceitas,
  prontas: PRONTAS,
  usarEmPedidoNovo,
  /* Aplica a IA, o modelo e o esforço de uma receita. */
  escolher({ provider, model, effort }) {
    if (provider) escolherQuem(QUEM.find((q) => q.mode === "ask" && q.provider === provider) || QUEM[0]);
    if (model) {
      const opcao = [...$("#model").options].find((o) => o.value === model) || [...$("#model").options].find((o) => o.value.toLowerCase().includes(String(model).toLowerCase()));
      if (opcao) $("#model").value = opcao.value;
    }
    if (effort) setSelect($("#effort"), effort);
    savePrefs();
    pintarQuem();
  },
  quandoVolta,
  noLimite,
  estadoIAs: () => ias,
  pedidoAtual: () => ({ texto: promptBox.value, provider: $("#provider").value, model: $("#model").value, effort: $("#effort").value }),
};

/* ---------- abertura ---------- */

async function resumeRunningJob() {
  let jobs = [];
  try {
    jobs = ((await api("/api/jobs")).jobs || []).filter((job) => job.status === "running");
  } catch (error) {
    return;
  }
  const seguindo = jobs.find((job) => job.kind === "seguir" && job.raiz != null);
  const outro = jobs.find((job) => job.kind !== "continuar" && job.kind !== "seguir");
  const livre = tela === "inicio";
  if (outro && !main.busy) followMainJob(outro, { mostrar: livre && !seguindo });
  if (seguindo && livre) {
    activeRunId = seguindo.raiz;
    await openFio(seguindo.raiz);
    marcarHistorico();
  }
}

/* O rascunho do antigo painel Orquestrar passa para o campo único. */
function juntarRascunhoAntigo() {
  const antigo = readDraft("orq");
  if (!antigo) return;
  const atual = readDraft("main");
  gravarRascunho("main", atual.trim() && atual !== antigo ? `${atual}\n\n${antigo}` : antigo);
  clearDraft("orq");
}

async function start() {
  juntarRascunhoAntigo();
  const prefs = readPrefs();
  mode = QUEM.some((q) => q.mode === prefs.mode) ? prefs.mode : "ask";
  setSelect($("#provider"), prefs.provider);
  setSelect($("#effort"), prefs.effort);
  setSelect($("#first"), prefs.first);
  setSelect($("#second"), prefs.second);
  fillModels(prefs.model);
  promptBox.value = readDraft("main");
  pintarInicio();
  const estado = loadStatus();
  loadHistory();
  refreshFilaCount();
  estado.then(lerAjustes);
  carregarReceitas();
  setInterval(pollOnce, 30000);
  const agentes = loadAgents();
  const retomar = resumeRunningJob();
  await loadModels();
  if (!$("#quem").contains(document.activeElement)) fillModels(readPrefs().model ?? prefs.model);
  await agentes;
  await retomar;
  if (noFio()) montarFioModels();
  pintarEquipe();
  pintarQuem();
}

// recursos.js registra as seções dele antes de a tela começar.
document.addEventListener("DOMContentLoaded", start);
