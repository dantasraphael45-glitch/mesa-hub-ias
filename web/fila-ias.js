"use strict";

(() => {
  const url = "/api/fila-ias";
  const NOMES = {claude: "Claude", codex: "Codex"};
  const pendente = i => ["esperando", "pausado"].includes(i.status);

  function contar(data) {
    const n = data.items.filter(pendente).length;
    const contador = $("#tarefas-count");
    if (contador) contador.hidden = !data.pausada && !n;
    if (contador) contador.textContent = data.pausada ? "Pausada" : n ? String(n) : "";
  }

  casas.tarefas = async token => {
    const inicial = await api(url);
    if (!stillNav(token)) return;
    let editando = null, versao = "", sequencia = 0;
    const pausa = button("", () => mudar(pausa.dataset.acao), "b-quieto");
    const casa = casaNode("Fila do Claude e do Codex",
      "Um pedido por vez, enquanto o servidor da Mesa estiver aberto. Pausar impede novas execuções.", [pausa]);
    const form = el("form", "form-casa");
    const ia = el("select");
    ia.append(new Option("Claude", "claude"), new Option("Codex", "codex"));
    const quando = el("input");
    quando.type = "datetime-local";
    const texto = el("textarea");
    texto.required = true;
    const campos = el("div", "linha-campos");
    campos.append(campoCasa("IA", ia), campoCasa("A partir de (opcional, hora local)", quando));
    const salvar = el("button", "b-cheio", "Adicionar à fila");
    salvar.type = "submit";
    const cancelar = button("Cancelar edição", limpar, "b-quieto");
    cancelar.hidden = true;
    const botoes = el("div", "linha-botoes");
    botoes.append(salvar, cancelar);
    form.append(campos, campoCasa("Pedido", texto), botoes);
    const avisos = el("div");
    const lista = el("ul", "lista");
    casa.append(form, avisos, lista);

    function limpar() {
      editando = null;
      salvar.textContent = "Adicionar à fila";
      cancelar.hidden = true;
      form.reset();
    }

    function editar(item) {
      editando = item.id;
      ia.value = item.provider;
      texto.value = item.prompt;
      const data = new Date(item.quando);
      quando.value = item.quando ? new Date(+data - data.getTimezoneOffset() * 60000).toISOString().slice(0, 16) : "";
      salvar.textContent = "Salvar alterações";
      cancelar.hidden = false;
      texto.focus();
    }

    async function mudar(acao, id, dados = {}) {
      try {
        const data = await api(url, {method: "POST", json: {acao, id, ...dados}});
        sequencia++;
        if (!stillNav(token)) return;
        if (["adicionar", "editar"].includes(acao) || (id === editando && acao === "remover")) limpar();
        pintar(data);
      } catch (e) { toast(e.message); }
    }

    form.onsubmit = async ev => {
      ev.preventDefault();
      if (salvar.disabled) return;
      salvar.disabled = true;
      try {
        await mudar(editando ? "editar" : "adicionar", editando, {
          provider: ia.value, prompt: texto.value, projeto_id: window.projetoAtivo?.(),
          quando: quando.value ? new Date(quando.value).toISOString() : null,
        });
      } finally { salvar.disabled = false; }
    };

    function pintar(data) {
      if (JSON.stringify(data) === versao) return;
      versao = JSON.stringify(data);
      contar(data);
      pausa.textContent = data.pausada ? "Retomar fila" : "Pausar fila";
      pausa.dataset.acao = data.pausada ? "retomar" : "pausar";
      avisos.replaceChildren();
      for (const [provider, volta] of Object.entries(data.limites)) {
        const linha = el("p", "linha-botoes", NOMES[provider] + (volta
          ? " · Limite até " + localWhen(volta) : " · Limite sem previsão de retorno"));
        if (!volta) linha.append(button("Liberar IA", () => mudar("liberar", null, {provider}), "b-linha"));
        avisos.append(linha);
      }
      lista.replaceChildren();
      if (!data.items.length) lista.append(el("li", "vazia-linha", "Nenhum pedido nesta fila."));
      data.items.forEach((item, pos) => {
        const {id, status, provider} = item;
        const acoes = [];
        const agir = (nome, acao) => button(nome, () => mudar(acao, id), "b-linha");
        if (pendente(item)) {
          acoes.push(button("Editar", () => editar(item), "b-linha"));
          if (pos) acoes.push(agir("Subir", "subir"));
          if (pos + 1 < data.items.length) acoes.push(agir("Descer", "descer"));
          acoes.push(status === "pausado" ? agir("Retomar", "retomar") : agir("Pausar", "pausar"));
        }
        if (["erro", "interrompido"].includes(status)) {
          acoes.push(button("Tentar novamente", async () => {
            if (await confirmar({titulo: "Executar novamente?", texto: "O pedido pode gerar nova cobrança.", ok: "Executar"}))
              mudar("retomar", id);
          }, "b-linha"));
        }
        if (status !== "rodando") acoes.push(button("Remover", async () => {
          if (await confirmar({titulo: "Remover da fila?", texto: item.prompt.slice(0, 150), ok: "Remover", perigo: true}))
            mudar("remover", id);
        }, "b-linha"));
        lista.append(linhaCasa(fig(provider), el("strong", "texto", item.prompt),
          [[NOMES[provider], status, item.quando && localWhen(item.quando),
            provider === "claude" && "permissão " + item.permissao,
            item.projeto_id && "projeto " + (window.nomeProjeto?.(item.projeto_id) || item.projeto_id)].filter(Boolean).join(" · "), item.erro], acoes));
      });
    }

    pintar(inicial);
    async function atualizar() {
      if (!stillNav(token) || !casa.isConnected) return;
      const seq = sequencia;
      try {
        const data = await api(url);
        if (seq === sequencia && stillNav(token)) pintar(data);
      } catch { versao = ""; avisos.textContent = "Sem conexão com a fila. Tentando novamente…"; }
      setTimeout(atualizar, 4000);
    }
    setTimeout(atualizar, 4000);
  };
  api(url).then(contar).catch(() => {});
})();
