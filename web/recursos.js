"use strict";

/* Recursos extras da Mesa: Uso (R1), Modelos (R2), Player (R3), Aviso ao terminar (R4),
   Galeria (R7) e Limpar/backup (R11). Independente do app.js: só toca o DOM e a API. */
(function () {
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

  function h(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function btn(label, onClick, cls = "") {
    const node = h("button", `rec-b ${cls}`.trim(), label);
    node.type = "button";
    node.addEventListener("click", onClick);
    return node;
  }

  async function api(url, json) {
    const options = json === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(json) };
    let response;
    try {
      response = await fetch(url, options);
    } catch (error) {
      throw new Error("Sem conexão com a Mesa. Ela está aberta?");
    }
    let data = {};
    try {
      data = await response.json();
    } catch (error) {
      data = {};
    }
    if (!response.ok) throw new Error(data.error || `Falha (${response.status})`);
    return data;
  }

  const store = {
    get(key, fallback) {
      try {
        const raw = localStorage.getItem(key);
        return raw === null ? fallback : JSON.parse(raw);
      } catch (error) {
        return fallback;
      }
    },
    set(key, value) {
      try {
        localStorage.setItem(key, JSON.stringify(value));
      } catch (error) {
        /* sem armazenamento: segue sem lembrar */
      }
    },
  };

  const usd = (n) => `US$ ${Number(n || 0).toFixed(2).replace(".", ",")}`;
  const usd4 = (n) => `US$ ${Number(n || 0).toFixed(4).replace(".", ",")}`;
  const iaNome = (ia) => ({ claude: "Claude", codex: "Codex", grok: "Grok", cursor: "Cursor" })[ia] || ia;
  function bytesH(n) {
    const v = Number(n || 0);
    if (v < 1024) return `${v} B`;
    if (v < 1024 ** 2) return `${(v / 1024).toFixed(1)} KB`;
    if (v < 1024 ** 3) return `${(v / 1024 ** 2).toFixed(1)} MB`;
    return `${(v / 1024 ** 3).toFixed(2)} GB`;
  }
  function tempoH(ms) {
    const s = Math.round(Number(ms || 0) / 1000);
    if (s < 60) return `${s}s`;
    const m = Math.floor(s / 60);
    return m < 60 ? `${m}min ${s % 60}s` : `${Math.floor(m / 60)}h ${m % 60}min`;
  }

  /* ---------- janela (modal) ---------- */

  let overlay = null;
  let onClose = null;

  function fechar() {
    if (overlay) overlay.remove();
    overlay = null;
    if (onClose) onClose();
    onClose = null;
  }

  function abrir(titulo, classe = "") {
    fechar();
    overlay = h("div", "rec-overlay");
    overlay.setAttribute("role", "dialog");
    overlay.setAttribute("aria-modal", "true");
    overlay.setAttribute("aria-label", titulo);
    const panel = h("div", `rec-panel ${classe}`.trim());
    const head = h("div", "rec-head");
    head.append(h("h2", "", titulo));
    const x = h("button", "rec-x", "×");
    x.type = "button";
    x.setAttribute("aria-label", "Fechar");
    x.addEventListener("click", fechar);
    head.append(x);
    const body = h("div", "rec-body");
    panel.append(head, body);
    overlay.append(panel);
    overlay.addEventListener("mousedown", (event) => {
      if (event.target === overlay) fechar();
    });
    document.body.append(overlay);
    return body;
  }

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && overlay) fechar();
  });

  /* ---------- botões na barra ---------- */

  const bar = $(".bar-actions");
  const botoes = {};

  function criarBotao(id, rotulo, onClick) {
    const b = h("button", "rec-btn", rotulo);
    b.type = "button";
    b.dataset.rec = id;
    b.addEventListener("click", () => {
      pedirNotificacao();
      onClick();
    });
    if (bar) bar.append(b);
    botoes[id] = b;
    return b;
  }

  if (bar) bar.append(h("span", "rec-sep"));
  criarBotao("uso", "Uso", abrirUso);
  criarBotao("modelos", "Modelos", abrirModelos);
  criarBotao("galeria", "Galeria", () => abrirGaleria());
  criarBotao("limpar", "Limpar", abrirLimpar);
  const botaoSom = criarBotao("som", "", alternarSom);

  /* ---------- R1 · Uso e custo ---------- */

  const chip = h("span", "rec-chip", "");
  botoes.uso.append(chip);

  async function atualizarChip() {
    try {
      const d = await api("/api/uso?dias=7");
      const t = d.teto || {};
      chip.textContent = usd(d.hoje.custo);
      chip.className = `rec-chip ${t.nivel === "perto" || t.nivel === "estourou" ? t.nivel : ""}`.trim();
      chip.title = t.aviso || `Gasto de hoje: ${usd(d.hoje.custo)} em ${d.hoje.pedidos} pedidos`;
    } catch (error) {
      chip.textContent = "";
    }
  }

  async function abrirUso() {
    const body = abrir("Uso e custo");
    body.append(h("p", "rec-muted", "Carregando…"));
    let d;
    try {
      d = await api("/api/uso?dias=14");
    } catch (error) {
      body.replaceChildren(h("p", "rec-err", error.message));
      return;
    }
    body.replaceChildren();
    chip.textContent = usd(d.hoje.custo);
    if (d.teto.aviso) body.append(h("div", `rec-alert ${d.teto.nivel}`, d.teto.aviso));

    const cards = h("div", "rec-cards");
    for (const [titulo, dados] of [
      ["Hoje", d.hoje],
      ["Últimos 7 dias", d.sete_dias],
    ]) {
      const c = h("div", "rec-card");
      c.append(h("b", "", usd(dados.custo)), h("span", "", `${titulo} · ${dados.pedidos} pedidos · ${tempoH(dados.ms)}`));
      cards.append(c);
    }
    body.append(cards);

    body.append(h("h3", "", "Por IA"));
    const tabela = h("table", "rec-t num");
    const cab = h("tr");
    for (const t of ["IA", "Hoje", "7 dias", "14 dias"]) cab.append(h("th", "", t));
    tabela.append(cab);
    const ias = [...new Set([...Object.keys(d.hoje.por_ia), ...Object.keys(d.sete_dias.por_ia), ...Object.keys(d.periodo.por_ia)])];
    const celula = (dados, ia) => {
      if (!dados) return "—";
      if (ia === "codex" && !dados.custo) return `${dados.pedidos} pedidos · ${tempoH(dados.ms)}`;
      return `${usd(dados.custo)} · ${dados.pedidos} pedidos`;
    };
    for (const ia of ias) {
      const linha = h("tr");
      linha.append(h("td", "", iaNome(ia)));
      for (const dados of [d.hoje.por_ia[ia], d.sete_dias.por_ia[ia], d.periodo.por_ia[ia]]) linha.append(h("td", "n", celula(dados, ia)));
      tabela.append(linha);
    }
    if (!ias.length) {
      const linha = h("tr");
      const td = h("td", "rec-muted", "Nenhum pedido registrado ainda.");
      td.colSpan = 4;
      linha.append(td);
      tabela.append(linha);
    }
    body.append(tabela, h("p", "rec-muted", d.nota));

    body.append(h("h3", "", "Últimos 14 dias"));
    const max = Math.max(0.0001, ...d.dias.map((x) => x.custo));
    const barras = h("div", "rec-bars");
    const rotulos = h("div", "rec-bar-lbl");
    for (const dia of d.dias) {
      const b = h("div", `rec-bar${dia.dia === d.hoje.dia ? " hoje" : ""}`);
      b.title = `${dia.dia}: ${usd(dia.custo)} · ${dia.pedidos} pedidos`;
      for (const [ia, dados] of Object.entries(dia.por_ia)) {
        const seg = h("i", ia === "claude" || ia === "codex" ? ia : "outra");
        seg.style.height = `${Math.round((dados.custo / max) * 100)}%`;
        b.append(seg);
      }
      barras.append(b);
      rotulos.append(h("span", "", dia.dia.slice(8)));
    }
    body.append(barras, rotulos);

    body.append(h("h3", "", "Maiores gastos"));
    if (!d.maiores.length) body.append(h("p", "rec-muted", "Nenhum gasto com custo informado no período."));
    else {
      const t2 = h("table", "rec-t");
      const c2 = h("tr");
      for (const t of ["Dia", "IA / modelo", "Custo", "Pedido"]) c2.append(h("th", "", t));
      t2.append(c2);
      for (const m of d.maiores.slice(0, 5)) {
        const l = h("tr");
        l.append(h("td", "", m.dia.slice(5)), h("td", "", m.model || iaNome(m.provider)), h("td", "n", usd4(m.custo)), h("td", "", m.prompt));
        t2.append(l);
      }
      body.append(t2);
    }

    body.append(h("h3", "", "Meu teto diário"));
    const linha = h("div", "rec-row");
    const campo = h("input");
    campo.type = "number";
    campo.min = "0";
    campo.step = "0.5";
    campo.value = d.teto.usd || "";
    campo.placeholder = "0 = sem teto";
    campo.setAttribute("aria-label", "Teto diário em dólares");
    const msg = h("span", "rec-muted", "Avisa a 80% e ao passar. Não bloqueia nada.");
    linha.append(h("span", "", "US$"), campo, btn("Salvar teto", async () => {
      try {
        const r = await api("/api/uso/teto", { usd: campo.value || 0 });
        msg.textContent = r.teto.usd ? `Teto salvo: ${usd(r.teto.usd)} por dia.` : "Teto desligado.";
        atualizarChip();
      } catch (error) {
        msg.textContent = error.message;
        msg.className = "rec-err";
      }
    }, "main"), msg);
    body.append(linha);
  }

  /* ---------- R2 · Modelos de pedido ---------- */

  function setSel(sel, valor, aliasContem) {
    if (!sel || valor === undefined || valor === null) return false;
    const opts = [...sel.options];
    let alvo = opts.find((o) => o.value === valor);
    if (!alvo && aliasContem && valor) alvo = opts.find((o) => o.value.toLowerCase().includes(String(valor).toLowerCase()));
    if (!alvo) return false;
    sel.value = alvo.value;
    sel.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }

  function aplicarModelo(modelo, texto) {
    const prompt = $("#prompt");
    const modo = $('.mode[data-mode="ask"]');
    if (modo && !modo.classList.contains("is-on")) modo.click();
    if (modelo.provider) setSel($("#provider"), modelo.provider);
    if (modelo.model) {
      // O app troca a lista de modelos ao mudar a IA: tenta de novo depois.
      for (const espera of [0, 150, 600]) setTimeout(() => setSel($("#model"), modelo.model, true), espera);
    }
    if (modelo.effort) setSel($("#effort"), modelo.effort);
    prompt.value = texto;
    prompt.dispatchEvent(new Event("input", { bubbles: true }));
    fechar();
    prompt.focus();
    const abre = texto.indexOf("{");
    if (abre >= 0) {
      const fim = texto.indexOf("}", abre);
      if (fim > abre) prompt.setSelectionRange(abre, fim + 1);
    }
  }

  async function abrirModelos() {
    const body = abrir("Modelos de pedido");
    await pintarModelos(body);
  }

  async function pintarModelos(body) {
    body.replaceChildren(h("p", "rec-muted", "Carregando…"));
    let lista;
    try {
      lista = (await api("/api/modelos-pedido")).modelos;
    } catch (error) {
      body.replaceChildren(h("p", "rec-err", error.message));
      return;
    }
    body.replaceChildren();
    const topo = h("div", "rec-row");
    topo.append(
      btn("+ Novo modelo", () => formModelo(body, {}), "main"),
      btn("Salvar o pedido atual como modelo", () => formModelo(body, {
        texto: $("#prompt").value,
        provider: $("#provider").value,
        model: $("#model").value,
        effort: $("#effort").value,
      })),
    );
    body.append(topo, h("p", "rec-muted", "Use {campos} no texto: ao usar o modelo você preenche cada um antes de ir para a caixa do pedido."));
    for (const m of lista) {
      const caixa = h("div", "rec-model");
      const esq = h("div");
      const titulo = h("h4", "", `${m.fixado ? "★ " : ""}${m.nome}`);
      esq.append(titulo);
      const tags = h("div");
      if (m.provider) tags.append(h("span", "rec-tag", iaNome(m.provider)));
      if (m.model) tags.append(h("span", "rec-tag", m.model));
      if (m.effort) tags.append(h("span", "rec-tag", `esforço ${m.effort}`));
      for (const c of m.campos) tags.append(h("span", "rec-tag", `{${c}}`));
      esq.append(tags, h("pre", "", m.texto));
      const acoes = h("div", "acts");
      acoes.append(
        btn("Usar", () => usarModelo(body, m), "main"),
        btn("Editar", () => formModelo(body, m)),
        btn("Apagar", async () => {
          if (!confirm(`Apagar o modelo "${m.nome}"?`)) return;
          try {
            await api("/api/modelos-pedido/apagar", { id: m.id });
            pintarModelos(body);
          } catch (error) {
            alert(error.message);
          }
        }),
      );
      caixa.append(esq, acoes);
      body.append(caixa);
    }
  }

  function usarModelo(body, m) {
    if (!m.campos.length) return aplicarModelo(m, m.texto);
    body.replaceChildren(h("h3", "", m.nome), h("p", "rec-muted", "Preencha os campos. O que ficar em branco continua {assim} no pedido."));
    const grade = h("div", "rec-fields");
    const entradas = {};
    for (const nome of m.campos) {
      const rotulo = h("label", "rec-f", nome);
      const input = h("input");
      input.type = "text";
      entradas[nome] = input;
      rotulo.append(input);
      grade.append(rotulo);
    }
    body.append(grade);
    const ir = () => {
      let texto = m.texto;
      for (const nome of m.campos) {
        const v = entradas[nome].value.trim();
        if (v) texto = texto.split(`{${nome}}`).join(v);
      }
      aplicarModelo(m, texto);
    };
    body.append(h("div", "rec-row"));
    body.lastChild.append(btn("Preencher o pedido", ir, "main"), btn("Voltar", () => pintarModelos(body)));
    const primeiro = Object.values(entradas)[0];
    if (primeiro) primeiro.focus();
    body.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && event.target.tagName === "INPUT") {
        event.preventDefault();
        ir();
      }
    });
  }

  function formModelo(body, m) {
    body.replaceChildren(h("h3", "", m.id ? "Editar modelo" : "Novo modelo"));
    const nome = h("input");
    nome.type = "text";
    nome.maxLength = 80;
    nome.value = m.nome || "";
    const texto = h("textarea");
    texto.value = m.texto || "";
    texto.placeholder = "Ex.: Escreva 10 ganchos sobre {tema} para {público}.";
    const prov = h("select");
    for (const [v, t] of [["", "(não mudar)"], ["auto", "Automático"], ["claude", "Claude"], ["codex", "Codex"], ["cursor", "Cursor"]]) {
      const o = h("option", "", t);
      o.value = v;
      prov.append(o);
    }
    prov.value = m.provider || "";
    const lista = h("datalist");
    lista.id = "rec-model-list";
    for (const o of $$("#model option")) {
      const op = h("option");
      op.value = o.value;
      lista.append(op);
    }
    const modelo = h("input");
    modelo.type = "text";
    modelo.setAttribute("list", "rec-model-list");
    modelo.value = m.model || "";
    const esf = h("select");
    for (const [v, t] of [["", "(não mudar)"], ["low", "baixo"], ["medium", "médio"], ["high", "alto"], ["xhigh", "muito alto"], ["max", "máximo"], ["ultra", "ultra"]]) {
      const o = h("option", "", t);
      o.value = v;
      esf.append(o);
    }
    esf.value = m.effort || "";
    const fix = h("input");
    fix.type = "checkbox";
    fix.checked = !!m.fixado;
    const campo = (rotulo, el) => {
      const l = h("label", "rec-f", rotulo);
      l.append(el);
      return l;
    };
    const grade = h("div", "rec-fields");
    grade.append(campo("Nome", nome), campo("IA", prov), campo("Modelo", modelo), campo("Esforço", esf));
    const fixLabel = h("label", "rec-row");
    fixLabel.append(fix, h("span", "", "Fixar no topo"));
    const erro = h("p", "rec-err", "");
    body.append(grade, campo("Texto do pedido", texto), lista, fixLabel, erro);
    const linha = h("div", "rec-row");
    linha.append(
      btn("Salvar", async () => {
        try {
          await api("/api/modelos-pedido/salvar", {
            id: m.id || null,
            nome: nome.value,
            texto: texto.value,
            provider: prov.value,
            model: modelo.value,
            effort: esf.value,
            fixado: fix.checked,
          });
          pintarModelos(body);
        } catch (error) {
          erro.textContent = error.message;
        }
      }, "main"),
      btn("Cancelar", () => pintarModelos(body)),
    );
    body.append(linha);
    nome.focus();
  }

  /* ---------- R7 · Galeria ---------- */

  async function abrirGaleria(filtro = {}) {
    const body = abrir("Galeria");
    const barra = h("div", "rec-row");
    const tipo = h("select");
    for (const [v, t] of [["", "Tudo"], ["imagem", "Imagens"], ["video", "Vídeos"], ["audio", "Áudios"]]) {
      const o = h("option", "", t);
      o.value = v;
      tipo.append(o);
    }
    const de = h("input");
    de.type = "date";
    de.setAttribute("aria-label", "De");
    const ate = h("input");
    ate.type = "date";
    ate.setAttribute("aria-label", "Até");
    const q = h("input");
    q.type = "search";
    q.placeholder = "Buscar no pedido…";
    const grade = h("div", "rec-grid");
    const resumo = h("p", "rec-muted", "");
    async function carregar() {
      grade.replaceChildren();
      resumo.textContent = "Carregando…";
      const params = new URLSearchParams();
      if (tipo.value) params.set("tipo", tipo.value);
      if (de.value) params.set("de", de.value);
      if (ate.value) params.set("ate", ate.value);
      if (q.value.trim()) params.set("q", q.value.trim());
      let d;
      try {
        d = await api(`/api/galeria?${params}`);
      } catch (error) {
        resumo.textContent = error.message;
        return;
      }
      resumo.textContent = d.total ? `${d.total} arquivos${d.total > d.itens.length ? ` (mostrando ${d.itens.length})` : ""}.` : "Nada por aqui ainda.";
      for (const item of d.itens) grade.append(tile(item));
    }
    barra.append(h("span", "rec-muted", "Tipo"), tipo, h("span", "rec-muted", "de"), de, h("span", "rec-muted", "até"), ate, q, btn("Filtrar", carregar, "main"));
    q.addEventListener("keydown", (event) => {
      if (event.key === "Enter") carregar();
    });
    tipo.addEventListener("change", carregar);
    body.append(barra, resumo, grade);
    if (filtro.tipo) tipo.value = filtro.tipo;
    carregar();
  }

  function midiaEl(item, grande) {
    if (item.tipo === "imagem") {
      const img = h("img");
      img.src = item.url;
      img.alt = item.nome;
      img.loading = "lazy";
      return img;
    }
    if (item.tipo === "video") {
      const v = h("video");
      v.src = item.url + (grande ? "" : "#t=0.1");
      v.preload = "metadata";
      v.muted = !grande;
      v.playsInline = true;
      if (grande) v.controls = true;
      return v;
    }
    const a = h("audio");
    a.src = item.url;
    a.controls = true;
    a.preload = "metadata";
    return a;
  }

  function tile(item) {
    const t = h("button", `rec-tile${item.existe ? "" : " lost"}`);
    t.type = "button";
    t.title = item.prompt || item.nome;
    if (!item.existe) {
      t.append(h("div", "ico", "arquivo perdido"));
    } else if (item.tipo === "audio") {
      t.append(h("div", "ico", "♪"));
    } else {
      t.append(midiaEl(item, false));
    }
    t.append(h("small", "", `${item.dia} · ${item.nome}`));
    if (item.existe) t.addEventListener("click", () => lightbox(item));
    return t;
  }

  function lightbox(item) {
    const antes = overlay;
    const fundo = h("div", "rec-overlay");
    fundo.style.zIndex = "60";
    const panel = h("div", "rec-panel");
    const head = h("div", "rec-head");
    head.append(h("h2", "", item.nome));
    const x = h("button", "rec-x", "×");
    x.type = "button";
    x.setAttribute("aria-label", "Fechar");
    const sair = () => fundo.remove();
    x.addEventListener("click", sair);
    head.append(x);
    const corpo = h("div", "rec-body rec-light");
    corpo.append(midiaEl(item, true));
    corpo.append(h("p", "", item.prompt ? `Pedido: ${item.prompt}` : "Sem pedido ligado (arquivo da pasta geradas)."));
    corpo.append(h("p", "rec-muted", `${item.provider ? iaNome(item.provider) + " · " : ""}${item.dia} · ${bytesH(item.bytes)}${item.run_id ? ` · operação #${item.run_id} no histórico` : ""}`));
    corpo.append(h("p", "rec-muted", item.path));
    const acoes = h("div", "rec-row");
    acoes.append(
      btn("Abrir pasta", () => api("/api/galeria/abrir", { path: item.path }).catch((e) => alert(e.message)), "main"),
      btn("Copiar caminho", () => copiar(item.path)),
    );
    corpo.append(acoes);
    panel.append(head, corpo);
    fundo.append(panel);
    fundo.addEventListener("mousedown", (event) => {
      if (event.target === fundo) sair();
    });
    fundo.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        event.stopPropagation();
        sair();
      }
    });
    document.body.append(fundo);
    void antes;
  }

  async function copiar(texto) {
    try {
      await navigator.clipboard.writeText(texto);
    } catch (error) {
      const area = h("textarea");
      area.value = texto;
      document.body.append(area);
      area.select();
      try {
        document.execCommand("copy");
      } catch (e) {
        /* sem cópia */
      }
      area.remove();
    }
  }

  /* ---------- R11 · Limpar e backup ---------- */

  const pontoLimpar = h("span", "rec-dot hidden");
  botoes.limpar.append(pontoLimpar);

  async function checarManutencao() {
    try {
      const s = await api("/api/manutencao");
      pontoLimpar.classList.toggle("hidden", !s.aviso);
      botoes.limpar.title = s.aviso || "Backup e limpeza de arquivos antigos";
    } catch (error) {
      /* sem aviso */
    }
  }

  async function abrirLimpar() {
    const body = abrir("Backup e limpeza");
    await pintarLimpar(body);
  }

  async function pintarLimpar(body, aviso) {
    body.replaceChildren(h("p", "rec-muted", "Carregando…"));
    let s;
    try {
      s = await api("/api/manutencao");
    } catch (error) {
      body.replaceChildren(h("p", "rec-err", error.message));
      return;
    }
    body.replaceChildren();
    if (aviso) body.append(h("div", "rec-alert ok", aviso));
    if (s.aviso) body.append(h("div", "rec-alert", s.aviso));

    body.append(h("h3", "", "Backup do histórico"));
    const ultimo = s.ultimo_backup;
    body.append(h("p", "", ultimo ? `Último: ${ultimo.nome} (${bytesH(ultimo.bytes)}, ${ultimo.em.replace("T", " ")}). Guardo os ${s.manter} mais novos, um por dia.` : "Ainda não há backup."));
    const b1 = h("div", "rec-row");
    b1.append(btn("Fazer backup agora", async () => {
      try {
        const r = await api("/api/manutencao/backup", {});
        pintarLimpar(body, r.feito ? `Backup feito: ${r.arquivo}` : r.motivo);
      } catch (error) {
        pintarLimpar(body, error.message);
      }
    }));
    body.append(b1);

    body.append(h("h3", "", "Arquivos antigos"));
    const dias = h("input");
    dias.type = "number";
    dias.min = "1";
    dias.max = "3650";
    dias.value = s.dias;
    dias.setAttribute("aria-label", "Dias");
    const linhaDias = h("div", "rec-row");
    linhaDias.append(h("span", "", "Mais velhos que"), dias, h("span", "", "dias"), btn("Conferir", async () => {
      try {
        await api("/api/manutencao/dias", { dias: dias.value });
        pintarLimpar(body);
      } catch (error) {
        pintarLimpar(body, error.message);
      }
    }));
    body.append(linhaDias);

    const t = h("table", "rec-t num");
    const cab = h("tr");
    for (const c of ["Pasta", "Arquivos", "Total", "Velhos", "Tamanho dos velhos"]) cab.append(h("th", "", c));
    t.append(cab);
    const nomes = { geradas: "Imagens geradas", clips: "Clipes enviados" };
    for (const [k, p] of Object.entries(s.limpeza.pastas)) {
      const l = h("tr");
      l.append(h("td", "", nomes[k] || k), h("td", "n", String(p.arquivos)), h("td", "n", bytesH(p.bytes)), h("td", "n", String(p.velhos)), h("td", "n", bytesH(p.velhos_bytes)));
      t.append(l);
    }
    body.append(t);
    body.append(h("p", "rec-muted", "Nada é apagado sozinho. Imagens apagadas deixam de aparecer nos fios antigos do histórico."));

    const total = s.limpeza;
    const acao = h("div", "rec-row");
    const limpar = btn(total.total_arquivos ? `Limpar ${bytesH(total.total_bytes)} (${total.total_arquivos} arquivos)` : "Nada para limpar", () => confirmarLimpeza(body, s), "danger");
    limpar.disabled = !total.total_arquivos;
    acao.append(limpar);
    body.append(acao);
  }

  function confirmarLimpeza(body, s) {
    const total = s.limpeza;
    body.replaceChildren(h("h3", "", "Confirmar limpeza"));
    body.append(h("div", "rec-alert estourou", `Vou apagar ${total.total_arquivos} arquivos com mais de ${s.dias} dias, liberando ${bytesH(total.total_bytes)}. Isso não pode ser desfeito.`));
    for (const [k, p] of Object.entries(total.pastas)) {
      if (!p.velhos) continue;
      body.append(h("h3", "", `${k} · ${p.velhos} arquivos · ${bytesH(p.velhos_bytes)}`));
      body.append(h("p", "rec-muted", p.amostra.slice(0, 8).map((a) => `${a.em} ${a.nome} (${bytesH(a.bytes)})`).join("\n")));
      body.lastChild.style.whiteSpace = "pre-wrap";
      if (p.velhos > 8) body.append(h("p", "rec-muted", `…e mais ${p.velhos - 8}.`));
    }
    const l = h("div", "rec-row");
    l.append(
      btn(`Sim, apagar ${bytesH(total.total_bytes)}`, async () => {
        try {
          const r = await api("/api/manutencao/limpar", {
            dias: s.dias,
            confirmar: true,
            esperado_bytes: total.total_bytes,
            esperado_arquivos: total.total_arquivos,
          });
          await pintarLimpar(body, `Pronto: ${r.apagados} arquivos apagados, ${r.liberados_humano} liberados.${r.erros.length ? " Alguns falharam: " + r.erros.join("; ") : ""}`);
          checarManutencao();
        } catch (error) {
          await pintarLimpar(body, error.message);
        }
      }, "danger"),
      btn("Cancelar", () => pintarLimpar(body)),
    );
    body.append(l);
  }

  /* ---------- R3 · Player de vídeo e áudio nos cards ---------- */

  const EXT_MIDIA = "mp4|m4v|mov|webm|mp3|wav|m4a|ogg|flac";
  const PATH_SOLTO = new RegExp(`[A-Za-z]:[\\\\/][^\\s"'<>|*?\`]+\\.(?:${EXT_MIDIA})`, "gi");
  const PATH_CODE = new RegExp(`^[A-Za-z]:[\\\\/].+\\.(?:${EXT_MIDIA})$`, "i");
  const GRANDE = 200 * 1024 * 1024;
  const vistosPorCard = new WeakMap();

  function caminhosDoCard(md) {
    const achados = [];
    for (const code of $$("code", md)) {
      if (code.closest("pre")) continue;
      const t = code.textContent.trim();
      if (PATH_CODE.test(t)) achados.push(t);
    }
    const walker = document.createTreeWalker(md, NodeFilter.SHOW_TEXT, {
      acceptNode: (n) => (n.parentElement && n.parentElement.closest("pre, code") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
    });
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      for (const m of n.nodeValue.matchAll(PATH_SOLTO)) achados.push(m[0].replace(/[.,;:)]+$/, ""));
    }
    return [...new Set(achados)];
  }

  function ehVideo(caminho) {
    return /\.(mp4|m4v|mov|webm)$/i.test(caminho);
  }

  function blocoMidia(caminho, bytes) {
    const caixa = h("div", "rec-midia");
    caixa.dataset.recPath = caminho;
    caixa.append(h("div", "nome", `${ehVideo(caminho) ? "Vídeo" : "Áudio"}: ${caminho}`));
    const url = `/api/midia?path=${encodeURIComponent(caminho)}`;
    const acoes = h("div", "acts");
    caixa.append(acoes);
    let alvo = null;
    const montar = () => {
      alvo = h(ehVideo(caminho) ? "video" : "audio");
      alvo.controls = true;
      alvo.preload = "metadata";
      if (ehVideo(caminho)) {
        alvo.playsInline = true;
        alvo.addEventListener("loadedmetadata", () => {
          if (alvo.videoHeight > alvo.videoWidth) caixa.classList.add("vertical");
        });
      }
      alvo.src = url;
      caixa.insertBefore(alvo, acoes);
    };
    if (bytes > GRANDE) {
      const carregar = btn(`Carregar prévia (${bytesH(bytes)})`, () => {
        carregar.remove();
        montar();
      });
      acoes.append(carregar);
    } else {
      montar();
    }
    acoes.append(
      btn("Abrir pasta", () => api("/api/galeria/abrir", { path: caminho }).catch((e) => alert(e.message))),
      btn("Copiar caminho", () => copiar(caminho)),
    );
    if (ehVideo(caminho)) {
      acoes.append(btn("Tela cheia", () => {
        if (alvo && alvo.requestFullscreen) alvo.requestFullscreen().catch(() => {});
      }));
    }
    return caixa;
  }

  async function varrerCards() {
    for (const md of $$("#results .card .md")) {
      const card = md.closest(".card");
      let vistos = vistosPorCard.get(card);
      if (!vistos) {
        vistos = new Set();
        vistosPorCard.set(card, vistos);
      }
      for (const caminho of caminhosDoCard(md)) {
        const chave = caminho.toLowerCase();
        if (vistos.has(chave)) continue;
        vistos.add(chave);
        try {
          const info = await api(`/api/midia?info=1&path=${encodeURIComponent(caminho)}`);
          if (info.existe && card.isConnected) card.append(blocoMidia(caminho, info.bytes));
        } catch (error) {
          /* sem prévia */
        }
      }
    }
  }

  let varrerTimer = null;
  function agendarVarredura() {
    clearTimeout(varrerTimer);
    varrerTimer = setTimeout(varrerCards, 350);
  }

  const resultados = $("#results");
  if (resultados) {
    new MutationObserver((mutations) => {
      if (mutations.every((m) => [...m.addedNodes].every((n) => n.nodeType === 1 && n.closest && n.closest(".rec-midia")))) return;
      agendarVarredura();
    }).observe(resultados, { childList: true, subtree: true });
    agendarVarredura();
  }

  /* ---------- R4 · Aviso ao terminar ---------- */

  const MIN_MS = 30000;
  const tituloOriginal = document.title;
  let som = store.get("rec_som", true);
  let piscaTimer = null;
  const conhecidos = new Map();
  let primeira = true;
  let audioCtx = null;

  function pintarSom() {
    botaoSom.textContent = som ? "Aviso: som" : "Aviso: mudo";
    botaoSom.title = "Som e notificação quando um trabalho longo (mais de 30 s) terminar";
  }
  function alternarSom() {
    som = !som;
    store.set("rec_som", som);
    pintarSom();
    if (som) beep();
  }
  pintarSom();

  function beep() {
    if (!som) return;
    try {
      audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
      if (audioCtx.state === "suspended") audioCtx.resume();
      const t0 = audioCtx.currentTime;
      [880, 1175].forEach((freq, i) => {
        const osc = audioCtx.createOscillator();
        const gain = audioCtx.createGain();
        osc.type = "sine";
        osc.frequency.value = freq;
        gain.gain.setValueAtTime(0.0001, t0 + i * 0.16);
        gain.gain.exponentialRampToValueAtTime(0.18, t0 + i * 0.16 + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.0001, t0 + i * 0.16 + 0.15);
        osc.connect(gain).connect(audioCtx.destination);
        osc.start(t0 + i * 0.16);
        osc.stop(t0 + i * 0.16 + 0.16);
      });
    } catch (error) {
      /* navegador bloqueou o som: segue sem */
    }
  }

  function pedirNotificacao() {
    if (!("Notification" in window) || Notification.permission !== "default" || store.get("rec_notif_pedida", false)) return;
    store.set("rec_notif_pedida", true);
    try {
      Notification.requestPermission();
    } catch (error) {
      /* sem notificação */
    }
  }
  document.addEventListener("click", (event) => {
    if (event.target.closest && event.target.closest("#send")) pedirNotificacao();
  }, true);

  function pararPisca() {
    if (piscaTimer) clearInterval(piscaTimer);
    piscaTimer = null;
    document.title = tituloOriginal;
  }
  function piscar(texto) {
    pararPisca();
    let ligado = false;
    piscaTimer = setInterval(() => {
      ligado = !ligado;
      document.title = ligado ? texto : tituloOriginal;
    }, 900);
  }
  window.addEventListener("focus", pararPisca);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) pararPisca();
  });

  const NOME_TRABALHO = { ask: "Pedido", council: "Juntas", conversa: "Conversa", chain: "Depois", equipe: "Equipe", orquestrar: "Equipe", continuar: "Continuação", seguir: "Continuação" };

  function avisarFim(job) {
    if (job.status === "cancelled") return;
    const limite = (job.outputs || []).some((o) => o && o.limite);
    const erro = job.status === "error" || job.status === "failed" || !!job.error;
    const nome = NOME_TRABALHO[job.kind] || "Trabalho";
    const arquivos = (job.outputs || []).reduce((n, o) => n + (((o.inventario || {}).arquivos || []).length + ((o.inventario || {}).imagens || []).length), 0);
    let titulo = "✅ Pronto — Mesa";
    let corpo = `${nome} terminou em ${tempoH(job.elapsed_ms)}${arquivos ? ` · ${arquivos} arquivos` : ""}.`;
    if (limite) {
      titulo = "⚠ Limite — Mesa";
      corpo = `${nome} bateu no limite de uso.`;
    } else if (erro) {
      titulo = "⚠ Erro — Mesa";
      corpo = `${nome} terminou com erro.`;
    }
    beep();
    if (document.hidden || !document.hasFocus()) {
      piscar(titulo);
      if ("Notification" in window && Notification.permission === "granted") {
        try {
          const n = new Notification(titulo, { body: corpo, tag: `mesa-${job.id}` });
          n.onclick = () => {
            window.focus();
            n.close();
          };
        } catch (error) {
          /* notificação indisponível */
        }
      }
    }
    atualizarChip();
    checarManutencao();
  }

  async function vigiarJobs() {
    try {
      const jobs = (await api("/api/jobs")).jobs || [];
      for (const job of jobs) {
        const antes = conhecidos.get(job.id);
        conhecidos.set(job.id, job.ended);
        if (primeira) continue;
        const terminouAgora = job.ended && (antes === false || antes === undefined);
        if (terminouAgora && job.elapsed_ms >= MIN_MS) avisarFim(job);
      }
    } catch (error) {
      /* Mesa fora do ar: tenta no próximo ciclo */
    }
    primeira = false;
  }

  vigiarJobs();
  setInterval(vigiarJobs, 4000);
  atualizarChip();
  setInterval(atualizarChip, 60000);
  checarManutencao();
})();
