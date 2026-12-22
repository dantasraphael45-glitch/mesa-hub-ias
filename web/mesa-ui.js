"use strict";

/* Peças da tela que não dependem dos dados: tema, menus, gaveta, régua, nomes de modelo e esforço, salvar arquivo.
   Tudo fica em window.MesaUI. Carrega antes do app.js. */
window.MesaUI = (() => {
  const $ = (s, root = document) => root.querySelector(s);
  const $$ = (s, root = document) => [...root.querySelectorAll(s)];

  const ico = (nome, extra = "") => `<svg class="ico ${extra}" aria-hidden="true"><use href="#i-${nome}"/></svg>`;
  const fig = (ia, extra = "") => `<i class="fig ${ia} ${extra}" aria-hidden="true"></i>`;

  /* ---------- nomes iguais em toda a tela ---------- */
  const ESFORCO = { "": "padrão", low: "baixo", medium: "médio", high: "alto", xhigh: "muito alto", max: "máximo", ultra: "ultra" };
  const nomeEsforco = (valor) => ESFORCO[valor || ""] || valor;
  /* `catalogos` é o mesmo objeto de /api/models: {claude:[{id,name}], codex:[...]} */
  function nomeModelo(id, catalogos = {}) {
    if (!id) return "";
    for (const lista of Object.values(catalogos || {})) {
      const achado = (lista || []).find((item) => item.id === id);
      if (achado) return achado.name;
    }
    const curto = String(id).replace(/^claude-/, "");
    const gpt = curto.match(/^gpt-([\d.]+)(?:-(.+))?$/i);
    const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);
    if (gpt) return `GPT-${gpt[1]}${gpt[2] ? ` ${cap(gpt[2])}` : ""}`;
    const claude = curto.match(/^(haiku|sonnet|opus|fable)(?:-(\d+)(?:-(\d{1,2}))?)?/i);
    if (claude) return cap(claude[1]) + (claude[2] ? ` ${claude[2]}${claude[3] ? `.${claude[3]}` : ""}` : "");
    return curto;
  }
  function relogio(segundos) {
    const s = Math.max(0, Math.floor(segundos));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    return `${h ? `${h}:${String(m).padStart(2, "0")}` : m}:${String(s % 60).padStart(2, "0")}`;
  }

  /* ---------- tema: auto segue o Windows ---------- */
  const TEMA_KEY = "mesa.tema";
  const escuro = window.matchMedia("(prefers-color-scheme: dark)");
  let tema = "auto";
  function aplicarTema(novo, guardar = true) {
    tema = ["auto", "light", "dark"].includes(novo) ? novo : "auto";
    document.documentElement.dataset.theme = tema === "auto" ? (escuro.matches ? "dark" : "light") : tema;
    $$("#tema [data-tema]").forEach((b) => {
      const on = b.dataset.tema === tema;
      b.setAttribute("aria-checked", String(on));
      b.tabIndex = on ? 0 : -1;
    });
    if (!guardar) return;
    try { localStorage.setItem(TEMA_KEY, tema); } catch (e) { /* armazenamento bloqueado */ }
  }
  escuro.addEventListener("change", () => tema === "auto" && aplicarTema("auto", false));
  try { aplicarTema(localStorage.getItem(TEMA_KEY) || "auto", false); } catch (e) { aplicarTema("auto", false); }

  $$("#tema [data-tema]").forEach((b) => {
    b.addEventListener("click", () => aplicarTema(b.dataset.tema));
    b.addEventListener("escolher", () => aplicarTema(b.dataset.tema));
  });

  /* ---------- menus que abrem e fecham (data-abre="id do painel") ---------- */
  let aberto = null;
  function fecharMenu(devolverFoco = false) {
    if (!aberto) return false;
    const { painel, botao } = aberto;
    aberto = null;
    if (painel.hidePopover && painel.matches(":popover-open")) painel.hidePopover();
    painel.hidden = true;
    botao.setAttribute("aria-expanded", "false");
    if (devolverFoco) botao.focus();
    return true;
  }
  function abrirMenu(botao, painel) {
    fecharMenu();
    painel.hidden = false;
    botao.setAttribute("aria-expanded", "true");
    aberto = { painel, botao };
    if (painel.showPopover && painel.closest(".card-acoes")) {
      painel.popover = "manual";
      painel.showPopover();
      const r = botao.getBoundingClientRect();
      const acima = r.top - 12;
      const abaixo = innerHeight - r.bottom - 12;
      painel.style.maxHeight = Math.max(acima, abaixo) + "px";
      painel.style.left = Math.max(8, Math.min(r.left, innerWidth - painel.offsetWidth - 8)) + "px";
      painel.style.top = (acima >= abaixo ? r.top - painel.offsetHeight - 4 : r.bottom + 4) + "px";
    }
    const alvo = $('[aria-checked="true"]:not([role="switch"])', painel) || $("button, select, input", painel);
    if (alvo) alvo.focus({ preventScroll: true });
  }
  document.addEventListener("click", (event) => {
    const botao = event.target.closest("[data-abre]");
    if (botao) {
      const painel = document.getElementById(botao.dataset.abre);
      if (aberto && aberto.painel === painel) fecharMenu(true);
      else if (painel) abrirMenu(botao, painel);
      return;
    }
    if (aberto && !aberto.painel.contains(event.target)) fecharMenu();
  });
  /* Sair do menu com Tab também fecha. */
  document.addEventListener("focusin", (event) => {
    if (aberto && !aberto.painel.contains(event.target) && !aberto.botao.contains(event.target)) fecharMenu();
  });

  /* Setas dentro de um grupo de opções (radiogroup). */
  document.addEventListener("keydown", (event) => {
    const grupo = event.target.closest && event.target.closest('[role="radiogroup"]');
    if (!grupo) return;
    const passo = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[event.key];
    if (!passo && event.key !== "Home" && event.key !== "End") return;
    const itens = $$('[role="radio"]', grupo).filter((b) => !b.hidden && !b.disabled);
    const em = itens.indexOf(event.target);
    if (em < 0) return;
    event.preventDefault();
    const para = event.key === "Home" ? 0 : event.key === "End" ? itens.length - 1 : (em + passo + itens.length) % itens.length;
    itens[para].focus();
    itens[para].dispatchEvent(new CustomEvent("escolher", { bubbles: true }));
  });

  /* ---------- estante como gaveta (até 760 px) ---------- */
  const estante = $("#estante");
  const estreita = window.matchMedia("(max-width:760px)");
  function gaveta(abrir, foco = true) {
    if (!estreita.matches) abrir = false;
    estante.classList.toggle("is-open", abrir);
    $("#cortina").hidden = !abrir;
    $("#tampo").inert = abrir;
    $("#abrir-estante").setAttribute("aria-expanded", String(abrir));
    if (abrir) $("#fechar-estante").focus();
    else if (foco && estreita.matches) $("#abrir-estante").focus();
  }
  $("#abrir-estante").addEventListener("click", () => gaveta(true));
  $("#fechar-estante").addEventListener("click", () => gaveta(false));
  $("#cortina").addEventListener("click", () => gaveta(false));
  estreita.addEventListener("change", () => gaveta(false, false));

  /* Esc: menu, depois gaveta. O app continua com a ordem dele (diálogo, bloco, seção) se nada aqui tratar. */
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    if (fecharMenu(true)) event.preventDefault();
    else if (estante.classList.contains("is-open")) {
      gaveta(false);
      event.preventDefault();
    }
  });

  /* ---------- campo do pedido cresce com o texto ---------- */
  function crescer(campo) {
    const ajustar = () => {
      campo.style.height = "auto";
      campo.style.height = `${campo.scrollHeight}px`;
      campo.style.overflowY = campo.scrollHeight > campo.clientHeight + 2 ? "auto" : "hidden";
    };
    campo.addEventListener("input", ajustar);
    window.addEventListener("resize", ajustar);
    ajustar();
    return ajustar;
  }

  /* ---------- régua do tempo ---------- */
  function regua(ia, segundos = 0) {
    const node = document.createElement("div");
    node.className = "regua";
    node.innerHTML = `<div class="regua-trilho" aria-hidden="true">${fig(ia)}</div><time></time>`;
    node.marcar = (s) => {
      $(".regua-trilho", node).style.setProperty("--s", Math.floor(s) % 60);
      $("time", node).textContent = relogio(s);
    };
    node.marcar(segundos);
    return node;
  }

  /* ---------- salvar resposta em arquivo, sem servidor ---------- */
  function baixar(nome, texto, tipo = "text/plain") {
    const url = URL.createObjectURL(new Blob(["\ufeff", texto], { type: `${tipo};charset=utf-8` }));
    const link = document.createElement("a");
    link.href = url;
    link.download = nome.replace(/[\\/:*?"<>|]+/g, " ").trim().slice(0, 80);
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return { $, $$, ico, fig, nomeEsforco, nomeModelo, relogio, aplicarTema, fecharMenu, gaveta, crescer, regua, baixar };
})();
