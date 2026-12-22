"use strict";

/* Seções extras da Mesa: Uso e teto (R1), Receitas (R2), Galeria (R7) e Limpeza e backup (R11);
   mais o player nos cartões (R3) e o aviso ao terminar (R4). Usa as peças que app.js deixa em window.Mesa. */
(() => {
  const M = window.Mesa;
  const { $, $$, el, button, bTexto, bIcone, svg, fig, toast, confirmar, casas, abrirCasa, casaNode, linhaCasa, campoCasa } = M;
  const api = (url, json) => M.api(url, json === undefined ? {} : { method: "POST", json });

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
  const pedidos = (n) => `${n} ${n === 1 ? "pedido" : "pedidos"}`;
  const arquivos = (n) => `${n} ${n === 1 ? "arquivo" : "arquivos"}`;
  function bytesH(n) {
    const v = Number(n || 0);
    const br = (x) => x.toLocaleString("pt-BR", { maximumFractionDigits: 1 });
    if (v < 1024) return `${v} B`;
    if (v < 1024 ** 2) return `${br(v / 1024)} KB`;
    if (v < 1024 ** 3) return `${br(v / 1024 ** 2)} MB`;
    return `${br(v / 1024 ** 3)} GB`;
  }
  function tempoH(ms) {
    const s = Math.round(Number(ms || 0) / 1000);
    if (s < 60) return `${s} s`;
    const m = Math.floor(s / 60);
    return m < 60 ? `${m} min ${s % 60} s` : `${Math.floor(m / 60)} h ${m % 60} min`;
  }
  const diaCurto = (iso) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}`;
  const opcoes = (select, pares, valor = "") => {
    for (const [v, t] of pares) {
      const option = el("option", "", t);
      option.value = v;
      select.append(option);
    }
    select.value = valor;
    return select;
  };
  const vazia = (texto) => el("li", "vazia-linha", texto);
  const grupo = (texto) => el("h3", "grupo", texto);

  /* O ponto no botão Mais avisa que há algo a ver dentro do menu. */
  const avisos = { teto: "", limpeza: "" };
  function pintarPonto() {
    const texto = avisos.teto || avisos.limpeza;
    $("#mais-ponto").hidden = !texto;
    $("#limpar-ponto").hidden = !avisos.limpeza;
    $("#mais-btn").title = texto;
  }

  /* ---------- R1 · uso e teto ---------- */

  async function atualizarUso() {
    try {
      const d = await api("/api/uso?dias=7");
      const teto = d.teto || {};
      const alerta = teto.nivel === "perto" || teto.nivel === "estourou";
      const valor = $("#uso-valor");
      valor.textContent = `${usd(d.hoje.custo)} hoje`;
      valor.classList.toggle("is-alerta", alerta);
      avisos.teto = alerta ? teto.aviso || "O gasto de hoje está perto do teto." : "";
      pintarPonto();
    } catch (error) {
      $("#uso-valor").textContent = "";
    }
  }

  function tabela(titulos, linhas) {
    const caixa = el("div", "lista tabela-casa");
    const t = el("table");
    const cab = el("tr");
    for (const texto of titulos) {
      const th = el("th", "", texto);
      th.scope = "col";
      cab.append(th);
    }
    const topo = el("thead");
    topo.append(cab);
    const corpo = el("tbody");
    for (const linha of linhas) {
      const tr = el("tr");
      for (const celula of linha) {
        const td = el("td");
        td.append(celula);
        tr.append(td);
      }
      corpo.append(tr);
    }
    t.append(topo, corpo);
    caixa.append(t);
    return caixa;
  }

  casas.uso = async (token) => {
    const d = await api("/api/uso?dias=14");
    if (!M.stillNav(token)) return;
    const casa = casaNode("Uso e teto", "Custo estimado do que passou pela Mesa. A assinatura do Claude e do Codex é cobrada à parte.");
    if (d.teto.aviso) casa.append(aviso(d.teto.aviso, d.teto.nivel === "estourou" ? "err" : ""));
    const numeros = el("div", "numeros");
    const numero = (forte, texto) => {
      const n = el("div");
      n.append(el("strong", "", forte), el("span", "", texto));
      numeros.append(n);
    };
    numero(usd(d.hoje.custo), `hoje, em ${pedidos(d.hoje.pedidos)}`);
    numero(usd(d.sete_dias.custo), `nos últimos 7 dias, em ${pedidos(d.sete_dias.pedidos)}`);
    if (d.teto.usd) numero(usd(d.teto.usd), "teto por dia");
    casa.append(numeros);

    const max = Math.max(0.0001, ...d.dias.map((dia) => dia.custo));
    const barras = el("div", "lista barras barras-dias");
    barras.setAttribute("role", "img");
    barras.setAttribute("aria-label", `Custo por dia nos últimos ${d.dias.length} dias. Hoje: ${usd(d.hoje.custo)}`);
    for (const dia of d.dias) {
      const hoje = dia.dia === d.hoje.dia;
      const coluna = el("div", hoje ? "hoje" : "");
      const barra = el("i");
      barra.style.setProperty("--v", String(Math.round((dia.custo / max) * 100)));
      coluna.title = [`${diaCurto(dia.dia)}: ${usd(dia.custo)} em ${pedidos(dia.pedidos)}`, ...Object.entries(dia.por_ia).map(([ia, dados]) => `${M.label(ia)}: ${usd(dados.custo)}`)].join("\n");
      coluna.append(barra, el("b", "", Number(dia.custo).toFixed(2).replace(".", ",")), hoje ? "hoje" : diaCurto(dia.dia));
      barras.append(coluna);
    }
    casa.append(barras);

    casa.append(grupo("Por IA"));
    const nomes = [...new Set([d.hoje, d.sete_dias, d.periodo].flatMap((parte) => Object.keys(parte.por_ia)))];
    // O Codex não informa custo: mostra quantos pedidos e quanto tempo.
    const celula = (dados) => (!dados ? "nada" : dados.custo ? `${usd(dados.custo)}, ${pedidos(dados.pedidos)}` : `${pedidos(dados.pedidos)}, ${tempoH(dados.ms)}`);
    const comFig = (ia) => {
      const nome = el("span", "com-fig");
      nome.append(fig(ia), M.label(ia));
      return nome;
    };
    if (nomes.length) casa.append(tabela(["IA", "Hoje", "7 dias", "14 dias"], nomes.map((ia) => [comFig(ia), celula(d.hoje.por_ia[ia]), celula(d.sete_dias.por_ia[ia]), celula(d.periodo.por_ia[ia])])));
    else casa.append(el("p", "nota-casa", "Nenhum pedido registrado ainda."));
    const projetos = Object.entries(d.periodo.por_projeto || {});
    if (projetos.some(([id]) => id !== "0")) {
      casa.append(grupo("Por projeto"), tabela(["Projeto", "Últimos " + d.periodo.dias + " dias"],
        projetos.map(([id, dados]) => [id === "0" ? "Sem projeto" : window.nomeProjeto?.(id) || "Projeto " + id, celula(dados)])));
    }
    if (d.nota) casa.append(el("p", "nota-casa", d.nota));

    const ias = M.estadoIAs() || {};
    const limites = el("ul", "lista");
    for (const ia of ["claude", "codex"].filter((id) => ias[id])) {
      const limite = M.noLimite(ia);
      const texto = !ias[ia].available ? "Não encontrado neste computador" : limite ? `No limite de uso.${limite.libera_em ? ` Volta ${M.quandoVolta(limite.libera_em)}` : ""}` : "Livre agora";
      limites.append(linhaCasa(fig(ia, limite || !ias[ia].available ? "vazia" : ""), M.label(ia), texto));
    }
    if (limites.children.length) casa.append(grupo("Limite de cada IA"), limites);

    if (d.maiores.length) {
      casa.append(grupo("Pedidos que mais custaram"));
      const lista = el("ul", "lista");
      for (const m of d.maiores.slice(0, 5)) {
        const custo = el("strong", "valor", M.dolar(m.custo));
        lista.append(linhaCasa(fig(m.provider), String(m.prompt || "Sem texto").slice(0, 140), [`${diaCurto(m.dia)}, ${m.model ? M.modeloEsforco(m.model, "") : M.label(m.provider)}`], [custo]));
      }
      casa.append(lista);
    }

    casa.append(grupo("Meu teto por dia"));
    const linha = el("form", "casa-busca teto");
    const campo = el("input", "campo");
    campo.type = "number";
    campo.min = "0";
    campo.step = "0.5";
    campo.value = d.teto.usd || "";
    campo.placeholder = "Sem teto";
    campo.setAttribute("aria-label", "Teto por dia, em dólares");
    const salvar = el("button", "b-cheio", "Salvar teto");
    salvar.type = "submit";
    linha.append(el("span", "", "US$"), campo, salvar, el("small", "", "Avisa ao chegar a 80% e ao passar. Não bloqueia nada. Zero desliga."));
    linha.addEventListener("submit", async (event) => {
      event.preventDefault();
      try {
        const r = await api("/api/uso/teto", { usd: campo.value || 0 });
        toast(r.teto.usd ? `Teto salvo: ${usd(r.teto.usd)} por dia.` : "Teto desligado.", { bad: false });
        atualizarUso();
      } catch (error) {
        toast(error.message);
      }
    });
    casa.append(linha);
  };

  function aviso(texto, classe = "") {
    const node = el("div", `recado solto ${classe}`.trim());
    const corpo = el("div");
    corpo.append(el("span", "", texto));
    node.append(svg(classe === "neutro" ? "ok" : "alerta"), corpo);
    return node;
  }

  /* ---------- R2 · receitas ---------- */

  async function aplicar(receita, texto) {
    if (!(await M.novoPedido({ foco: false }))) return;
    if (receita.provider || receita.model || receita.effort) M.escolher(receita);
    M.porTexto(texto);
    const campo = $("#prompt");
    const abre = campo.value.lastIndexOf(texto) + texto.indexOf("{");
    const fim = campo.value.indexOf("}", abre);
    if (texto.includes("{") && fim > abre) campo.setSelectionRange(abre, fim + 1);
  }

  /* Com {campos}, a pessoa preenche antes; sem campos, o texto vai direto para o pedido. */
  M.usarReceita = (receita) => (receita.campos && receita.campos.length ? abrirCasa("modelos", { preencher: receita }) : aplicar(receita, receita.texto));

  casas.modelos = async (token, { preencher = null, editar = null } = {}) => {
    const lista = (await api("/api/modelos-pedido")).modelos || [];
    if (!M.stillNav(token)) return;
    const casa = casaNode("Receitas", "Pedidos prontos. Escolha um, complete o que falta e envie.", [
      bTexto("salvar", "Salvar o pedido atual", () => {
        const atual = M.pedidoAtual();
        if (!atual.texto.trim()) return toast("O campo do pedido está vazio. Escreva o pedido e volte aqui para salvar.");
        return abrirCasa("modelos", { editar: atual });
      }, "b-linha"),
      bTexto("mais", "Nova receita", () => abrirCasa("modelos", { editar: {} }), "b-cheio"),
    ]);
    if (preencher) casa.append(formCampos(preencher));
    if (editar) casa.append(formReceita(editar));
    casa.append(grupo("Suas receitas"));
    const minhas = el("ul", "lista");
    if (!lista.length) minhas.append(vazia("Nenhuma receita sua ainda. Use {campos} no texto para completar na hora, como {tema}."));
    for (const r of lista) {
      const nome = el("strong", "", r.nome);
      if (r.fixado) nome.append(el("span", "etiqueta", "No início"));
      const ajuste = [r.provider === "auto" ? "Automático" : r.provider ? M.label(r.provider) : "", M.modeloEsforco(r.model, r.effort)].filter(Boolean).join(", ");
      const detalhe = [ajuste, r.campos.length ? `Campos: ${r.campos.join(", ")}` : ""].filter(Boolean).join(". ");
      minhas.append(linhaCasa(null, nome, [detalhe, el("small", "texto", r.texto)], [
        button("Usar", () => M.usarReceita(r), "b-linha usar"),
        bIcone("editar", `Editar ${r.nome}`, () => abrirCasa("modelos", { editar: r })),
        bIcone("lixo", `Apagar ${r.nome}`, async () => {
          if (!(await confirmar({ titulo: `Apagar a receita ${r.nome}?`, texto: "Não dá para desfazer.", ok: "Apagar", perigo: true }))) return;
          if (!(await M.postJson("/api/modelos-pedido/apagar", { id: r.id }))) return;
          M.carregarReceitas();
          abrirCasa("modelos");
        }),
      ]));
    }
    casa.append(minhas, grupo("Prontas da Mesa"));
    const prontas = el("ul", "lista");
    for (const r of M.prontas) prontas.append(linhaCasa(null, r.nome, r.desc, [button("Usar", () => M.usarReceita(r), "b-linha usar")]));
    casa.append(prontas);
    const primeiro = $(".form-casa input, .form-casa textarea", casa);
    if (primeiro) primeiro.focus();
  };

  function formCampos(receita) {
    const box = el("form", "form-casa");
    const grade = el("div", "form-linha");
    const entradas = receita.campos.map((nome) => {
      const input = el("input");
      grade.append(campoCasa(nome, input));
      return [nome, input];
    });
    const acoes = el("div", "linha-botoes");
    const ir = el("button", "b-cheio", "Pôr no pedido");
    ir.type = "submit";
    acoes.append(ir, button("Cancelar", () => abrirCasa("modelos"), "b-quieto"));
    box.append(el("h3", "", receita.nome), el("p", "nota-casa", "O que ficar em branco continua entre chaves no pedido."), grade, acoes);
    box.addEventListener("submit", (event) => {
      event.preventDefault();
      let texto = receita.texto;
      for (const [nome, input] of entradas) if (input.value.trim()) texto = texto.split(`{${nome}}`).join(input.value.trim());
      aplicar(receita, texto);
    });
    return box;
  }

  function formReceita(r) {
    const box = el("form", "form-casa");
    box.autocomplete = "off";
    const nome = el("input");
    nome.maxLength = 80;
    nome.required = true;
    nome.value = r.nome || "";
    nome.placeholder = "Ex.: Roteiro no estilo do canal";
    const texto = el("textarea");
    texto.value = r.texto || "";
    texto.required = true;
    texto.placeholder = "Ex.: Escreva 10 ganchos sobre {tema} para {público}.";
    const MANTER = ["", "Não mudar"];
    const ia = opcoes(el("select"), [MANTER, ["auto", "Automático"], ["claude", "Claude"], ["codex", "Codex"], ["cursor", "Cursor"]], r.provider || "");
    const modelo = el("select");
    const pintarModelos = (valor = "") => {
      modelo.replaceChildren();
      const lista = ["claude", "codex"].includes(ia.value) ? [...M.modelSelect(ia.value, valor).options].map((o) => [o.value, o.textContent]) : valor ? [[valor, M.modeloEsforco(valor, "")]] : [];
      opcoes(modelo, [MANTER, ...lista], valor);
    };
    pintarModelos(r.model || "");
    ia.addEventListener("change", () => pintarModelos());
    const esforco = opcoes(el("select"), [MANTER, ...[...M.effortSelect("").options].filter((o) => o.value).map((o) => [o.value, o.textContent])], r.effort || "");
    const linha = el("div", "form-linha");
    linha.append(campoCasa("IA", ia), campoCasa("Modelo", modelo), campoCasa("Esforço", esforco));
    const fixar = el("label", "orq-check");
    const fix = el("input");
    fix.type = "checkbox";
    fix.checked = Boolean(r.fixado);
    fixar.append(fix, el("span", "", "Mostrar no início"));
    const salvar = el("button", "b-cheio", "Salvar receita");
    salvar.type = "submit";
    const acoes = el("div", "linha-botoes");
    acoes.append(salvar, button("Cancelar", () => abrirCasa("modelos"), "b-quieto"));
    const erro = el("p", "err-texto");
    erro.hidden = true;
    erro.setAttribute("role", "alert");
    const valores = () => ({ id: r.id || null, nome: nome.value, texto: texto.value, provider: ia.value, model: modelo.value, effort: esforco.value, fixado: fix.checked });
    const inicial = JSON.stringify(valores());
    M.proteger({ titulo: r.id ? "Descartar as mudanças nesta receita?" : "Descartar esta receita?", mudou: () => box.isConnected && JSON.stringify(valores()) !== inicial });
    box.append(el("h3", "", r.id ? "Editar receita" : "Nova receita"), campoCasa("Nome", nome), campoCasa("Texto do pedido", texto), linha, fixar, erro, acoes);
    box.addEventListener("submit", async (event) => {
      event.preventDefault();
      salvar.disabled = true;
      try {
        await api("/api/modelos-pedido/salvar", valores());
        M.proteger(null);
        toast("Receita salva.", { bad: false });
        M.carregarReceitas();
        abrirCasa("modelos");
      } catch (error) {
        erro.textContent = error.message;
        erro.hidden = false;
        salvar.disabled = false;
      }
    });
    return box;
  }

  /* ---------- R7 · galeria ---------- */

  casas.galeria = (token) => {
    const casa = casaNode("Galeria", "Tudo o que as IAs criaram, do mais novo para o mais antigo.");
    const linha = el("form", "casa-busca filtros");
    const tipo = opcoes(el("select"), [["", "Tudo"], ["imagem", "Imagens"], ["video", "Vídeos"], ["audio", "Áudios"]]);
    const data = () => {
      const input = el("input");
      input.type = "date";
      return input;
    };
    const de = data();
    const ate = data();
    const q = el("input");
    q.type = "search";
    q.placeholder = "Palavra do pedido";
    linha.append(campoCasa("Tipo", tipo), campoCasa("De", de), campoCasa("Até", ate), campoCasa("Buscar", q));
    const resumo = el("p", "nota-casa");
    const grade = el("div", "galeria");
    let seq = 0;
    let timer = null;
    async function carregar() {
      const minha = (seq += 1);
      const params = new URLSearchParams();
      for (const [chave, valor] of [["tipo", tipo.value], ["de", de.value], ["ate", ate.value], ["q", q.value.trim()]]) if (valor) params.set(chave, valor);
      let d;
      try {
        d = await api(`/api/galeria?${params}`);
      } catch (error) {
        if (minha === seq) resumo.textContent = error.message;
        return;
      }
      if (minha !== seq || !M.stillNav(token)) return;
      const filtrou = [...params].length > 0;
      resumo.textContent = d.total ? `${arquivos(d.total)}${d.total > d.itens.length ? `, mostrando ${d.itens.length}` : ""}.` : filtrou ? "Nada com esses filtros." : "Nada por aqui ainda. As imagens, os vídeos e os áudios que as IAs criarem aparecem aqui.";
      grade.replaceChildren(...d.itens.map(foto));
    }
    linha.addEventListener("submit", (event) => {
      event.preventDefault();
      carregar();
    });
    for (const campo of [tipo, de, ate]) campo.addEventListener("change", carregar);
    q.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(carregar, 300);
    });
    casa.append(linha, resumo, grade);
    return carregar();
  };

  function midiaEl(item, grande) {
    if (item.tipo === "imagem") {
      const img = el("img");
      img.src = item.url;
      img.alt = grande ? item.nome : "";
      img.loading = "lazy";
      return img;
    }
    const media = el(item.tipo === "video" ? "video" : "audio");
    media.preload = "metadata";
    media.src = item.url + (item.tipo === "video" && !grande ? "#t=0.1" : "");
    media.controls = grande;
    if (item.tipo === "video") {
      media.playsInline = true;
      media.muted = !grande;
    }
    return media;
  }

  function foto(item) {
    const b = button("", () => ampliar(item), `foto${item.existe ? "" : " perdida"}`);
    b.title = item.prompt || item.nome;
    b.disabled = !item.existe;
    const quadro = el("span", "foto-quadro");
    if (!item.existe) quadro.append(svg("arquivo"), el("span", "", "Arquivo não encontrado"));
    else if (item.tipo === "audio") quadro.append(svg("audio"));
    else quadro.append(midiaEl(item, false));
    b.append(quadro, el("strong", "", item.nome), el("small", "", diaCurto(item.dia)));
    return b;
  }

  const copiarCaminho = async (caminho) => {
    await M.copyText(caminho);
    toast("Caminho copiado.", { bad: false });
  };

  function ampliar(item) {
    M.janela(item.nome, () => {
      const palco = el("div", "att-stage");
      palco.append(midiaEl(item, true));
      const acoes = el("div", "dlg-acoes");
      acoes.append(bTexto("copiar", "Copiar caminho", () => copiarCaminho(item.path), "b-quieto"), bTexto("pasta", "Abrir pasta", () => M.postJson("/api/galeria/abrir", { path: item.path }), "b-cheio"));
      const detalhes = [item.provider ? M.label(item.provider) : "", diaCurto(item.dia), bytesH(item.bytes)].filter(Boolean).join(", ");
      return [palco, el("p", "", item.prompt ? `Pedido: ${item.prompt}` : "Este arquivo não está ligado a um pedido do histórico."), el("p", "suave", detalhes), el("p", "suave", item.path), acoes];
    }, { classe: "larga" });
  }

  /* ---------- R11 · limpeza e backup ---------- */

  async function checarManutencao() {
    try {
      avisos.limpeza = (await api("/api/manutencao")).aviso || "";
      pintarPonto();
    } catch (error) {
      /* sem aviso */
    }
  }

  const PASTAS = { geradas: ["galeria", "Imagens geradas"], clips: ["video", "Anexos enviados"] };

  casas.limpar = async (token) => {
    const s = await api("/api/manutencao");
    if (!M.stillNav(token)) return;
    const casa = casaNode("Limpeza e backup", "Libere espaço sem perder conversas. Nada é apagado sem você confirmar.");
    if (s.aviso) casa.append(aviso(s.aviso));
    const ultimo = s.ultimo_backup;
    const fazer = button("Fazer backup agora", async () => {
      fazer.disabled = true;
      try {
        const r = await api("/api/manutencao/backup", {});
        toast(r.feito ? "Backup feito." : r.motivo, { bad: false });
        abrirCasa("limpar");
      } catch (error) {
        toast(error.message);
        fazer.disabled = false;
      }
    }, "b-linha");
    const backup = el("ul", "lista");
    backup.append(linhaCasa(svg(ultimo ? "ok" : "alerta"), ultimo ? `Último backup: ${M.localWhen(ultimo.em)}` : "Ainda não há backup", [ultimo ? `${bytesH(ultimo.bytes)}, ${ultimo.nome}` : "", `A Mesa guarda os ${s.manter} mais novos, um por dia.`], [fazer]));
    casa.append(grupo("Backup das conversas"), backup);

    const total = s.limpeza;
    casa.append(grupo("Arquivos antigos"));
    const linha = el("form", "casa-busca teto");
    const dias = el("input", "campo");
    dias.type = "number";
    dias.min = "1";
    dias.max = "3650";
    dias.value = s.dias;
    dias.setAttribute("aria-label", "Dias");
    const conferir = el("button", "b-linha", "Conferir");
    conferir.type = "submit";
    linha.append(el("span", "", "Com mais de"), dias, el("span", "", "dias"), conferir);
    linha.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (await M.postJson("/api/manutencao/dias", { dias: dias.value })) abrirCasa("limpar");
    });
    const lista = el("ul", "lista");
    for (const [chave, p] of Object.entries(total.pastas)) {
      const [icone, nome] = PASTAS[chave] || ["pasta", chave];
      lista.append(linhaCasa(svg(icone), nome, [p.velhos ? `${arquivos(p.velhos)} com mais de ${s.dias} dias, ${bytesH(p.velhos_bytes)}` : `Nada com mais de ${s.dias} dias`, `${arquivos(p.arquivos)} no total, ${bytesH(p.bytes)}`]));
    }
    const limpar = bTexto("lixo", total.total_arquivos ? `Conferir e limpar ${bytesH(total.total_bytes)}` : "Nada para limpar", () => confirmarLimpeza(s), "b-linha b-perigo");
    limpar.disabled = !total.total_arquivos;
    const acoes = el("div", "linha-botoes limpar-acoes");
    acoes.append(limpar);
    casa.append(linha, lista, acoes, el("p", "nota-casa", "Imagens apagadas deixam de aparecer nas conversas antigas."));
  };

  async function confirmarLimpeza(s) {
    const total = s.limpeza;
    const amostra = Object.entries(total.pastas)
      .filter(([, p]) => p.velhos)
      .map(([chave, p]) => {
        const nomes = p.amostra.slice(0, 8).map((a) => `${a.em}  ${a.nome}  (${bytesH(a.bytes)})`);
        if (p.velhos > nomes.length) nomes.push(`e mais ${p.velhos - nomes.length}`);
        return `${(PASTAS[chave] || ["", chave])[1]}: ${arquivos(p.velhos)}, ${bytesH(p.velhos_bytes)}\n${nomes.join("\n")}`;
      })
      .join("\n\n");
    const sim = await confirmar({ titulo: `Apagar ${arquivos(total.total_arquivos)}?`, texto: `São arquivos com mais de ${s.dias} dias. Isso libera ${bytesH(total.total_bytes)} e não dá para desfazer.`, codigo: amostra, ok: `Apagar ${bytesH(total.total_bytes)}`, perigo: true });
    if (!sim) return;
    try {
      const r = await api("/api/manutencao/limpar", { dias: s.dias, confirmar: true, esperado_bytes: total.total_bytes, esperado_arquivos: total.total_arquivos });
      toast(`${arquivos(r.apagados)} ${r.apagados === 1 ? "apagado" : "apagados"}, ${r.liberados_humano} livres.${r.erros.length ? ` Alguns não puderam ser apagados: ${r.erros.join("; ")}` : ""}`, { bad: r.erros.length > 0 });
    } catch (error) {
      toast(error.message);
    }
    checarManutencao();
    abrirCasa("limpar");
  }

  /* ---------- R3 · vídeo e áudio citados nas respostas ---------- */

  const EXT_MIDIA = "mp4|m4v|mov|webm|mp3|wav|m4a|ogg|flac";
  // O primeiro aceita espaço no caminho; o segundo para no espaço. O servidor confirma qual existe.
  const PATH_ESPACO = new RegExp(`[A-Za-z]:[\\\\/][^:"<>|*?\`\\n\\r]*?\\.(?:${EXT_MIDIA})(?![\\w.])`, "gi");
  const PATH_SOLTO = new RegExp(`[A-Za-z]:[\\\\/][^\\s:"<>|*?\`]+\\.(?:${EXT_MIDIA})(?![\\w])`, "gi");
  const GRANDE = 200 * 1024 * 1024;
  const vistosPorCard = new WeakMap();

  function caminhosDe(md) {
    const achados = [];
    for (const code of $$("code", md)) if (!code.closest("pre")) achados.push(...(code.textContent.trim().match(PATH_ESPACO) || []));
    const walker = document.createTreeWalker(md, NodeFilter.SHOW_TEXT, {
      acceptNode: (n) => (n.parentElement && n.parentElement.closest("pre, code") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
    });
    for (let n = walker.nextNode(); n; n = walker.nextNode()) achados.push(...(n.nodeValue.match(PATH_ESPACO) || []), ...(n.nodeValue.match(PATH_SOLTO) || []));
    return [...new Set(achados)].slice(0, 20);
  }

  const ehVideo = (caminho) => /\.(mp4|m4v|mov|webm)$/i.test(caminho);

  function blocoMidia(caminho, bytes) {
    const caixa = el("div", "rec-midia");
    const nome = el("p", "nome", caminho.split(/[\\/]/).pop());
    nome.title = caminho;
    const acoes = el("div", "acts");
    caixa.append(nome, acoes);
    let alvo = null;
    const montar = () => {
      alvo = el(ehVideo(caminho) ? "video" : "audio");
      alvo.controls = true;
      alvo.preload = "metadata";
      alvo.setAttribute("aria-label", nome.textContent);
      if (ehVideo(caminho)) alvo.playsInline = true;
      alvo.src = `/api/midia?path=${encodeURIComponent(caminho)}`;
      caixa.insertBefore(alvo, acoes);
      if (!ehVideo(caminho)) return;
      acoes.append(button("Tela cheia", () => alvo.requestFullscreen && alvo.requestFullscreen().catch(() => {}), "b-quieto"));
    };
    if (bytes > GRANDE) {
      const carregar = button(`Carregar prévia (${bytesH(bytes)})`, () => {
        carregar.remove();
        montar();
      }, "b-linha");
      acoes.append(carregar);
    }
    acoes.append(bTexto("pasta", "Abrir pasta", () => M.postJson("/api/galeria/abrir", { path: caminho })), bTexto("copiar", "Copiar caminho", () => copiarCaminho(caminho)));
    if (bytes <= GRANDE) montar();
    return caixa;
  }

  async function varrerCards() {
    for (const md of $$("#results .card:not(.pending) .md")) {
      const papel = md.closest(".papel");
      const vistos = vistosPorCard.get(papel) || new Set();
      vistosPorCard.set(papel, vistos);
      for (const caminho of caminhosDe(md)) {
        const chave = caminho.toLowerCase();
        if (vistos.has(chave)) continue;
        vistos.add(chave);
        try {
          const info = await api(`/api/midia?info=1&path=${encodeURIComponent(caminho)}`);
          if (info.existe && papel.isConnected) papel.insertBefore(blocoMidia(caminho, info.bytes), $(":scope > .card-acoes, :scope > .card-botoes", papel));
        } catch (error) {
          /* sem prévia */
        }
      }
    }
  }

  let varrerTimer = null;
  new MutationObserver((mudancas) => {
    if (mudancas.every((m) => m.target.closest && m.target.closest(".rec-midia"))) return;
    clearTimeout(varrerTimer);
    varrerTimer = setTimeout(varrerCards, 350);
  }).observe($("#results"), { childList: true, subtree: true });

  /* ---------- R4 · aviso ao terminar ---------- */

  const MIN_MS = 30000;
  const tituloOriginal = document.title;
  const botaoSom = $("#som-btn");
  const conhecidos = new Map();
  let som = store.get("rec_som", true);
  let piscaTimer = null;
  let primeira = true;
  let audioCtx = null;

  botaoSom.title = "Toca um som e avisa no Windows quando um trabalho de mais de 30 segundos terminar";
  const pintarSom = () => botaoSom.setAttribute("aria-checked", String(Boolean(som)));
  pintarSom();
  botaoSom.addEventListener("click", () => {
    som = !som;
    store.set("rec_som", som);
    pintarSom();
    if (!som) return;
    pedirNotificacao();
    beep();
  });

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
  $("#send").addEventListener("click", pedirNotificacao);

  function pararPisca() {
    clearInterval(piscaTimer);
    piscaTimer = null;
    document.title = tituloOriginal;
  }
  function piscar(texto) {
    pararPisca();
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      document.title = texto;
      return;
    }
    let ligado = false;
    piscaTimer = setInterval(() => {
      ligado = !ligado;
      document.title = ligado ? texto : tituloOriginal;
    }, 900);
  }
  window.addEventListener("focus", pararPisca);
  document.addEventListener("visibilitychange", () => !document.hidden && pararPisca());

  function avisarFim(job) {
    atualizarUso();
    checarManutencao();
    if (job.status === "cancelled") return;
    const saidas = job.outputs || [];
    const feitos = saidas.reduce((n, o) => n + ((o.inventario || {}).arquivos || []).length + ((o.inventario || {}).imagens || []).length, 0);
    let titulo = "Pronto: Mesa";
    let corpo = `A resposta chegou em ${tempoH(job.elapsed_ms)}${feitos ? `, com ${arquivos(feitos)}` : ""}.`;
    if (saidas.some((o) => o && o.limite)) {
      titulo = "Limite: Mesa";
      corpo = "Uma IA chegou ao limite de uso.";
    } else if (job.status === "error" || job.error) {
      titulo = "Erro: Mesa";
      corpo = "O trabalho parou com erro.";
    }
    beep();
    if (!document.hidden && document.hasFocus()) return;
    piscar(titulo);
    if (!som || !("Notification" in window) || Notification.permission !== "granted") return;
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

  async function vigiarJobs() {
    try {
      for (const job of (await api("/api/jobs")).jobs || []) {
        const antes = conhecidos.get(job.id);
        conhecidos.set(job.id, job.ended);
        if (!primeira && job.ended && !antes && job.elapsed_ms >= MIN_MS) avisarFim(job);
      }
    } catch (error) {
      if (error.status === 401) return; // a Mesa reiniciou: esta janela não acompanha mais nada
    }
    primeira = false;
    setTimeout(vigiarJobs, 4000);
  }

  vigiarJobs();
  atualizarUso();
  setInterval(() => !document.hidden && !$(".sessao-banner") && atualizarUso(), 60000);
  checarManutencao();
})();
