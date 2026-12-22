"use strict";

(async () => {
  let dados;
  try {
    dados = await api("/api/projetos");
  } catch {
    return;
  }
  if (!Array.isArray(dados?.projetos)) return;
  const faixa = el("div", "projeto");
  const lista = el("select", "campo");
  lista.id = "projeto";
  lista.setAttribute("aria-label", "Projeto ativo e filtro do histórico");
  const editar = button("Editar", () => editor(dados.projetos.find(p => p.id === dados.ativo)), "b-quieto");
  faixa.append(svg("pasta"), lista, editar);
  $("#novo-pedido").after(faixa);
  window.nomeProjeto = id => dados.projetos.find(p => p.id === Number(id))?.nome;
  window.projetoAtivo = () => dados.ativo;
  window.projetoFiltro = () => dados.ativo || "";

  function exibir() {
    lista.replaceChildren(new Option("Sem projeto · todos", "0"));
    for (const p of dados.projetos) {
      if (!p.arquivado) lista.add(new Option(p.nome, String(p.id)));
    }
    lista.add(new Option("+ Novo projeto", "novo"));
    for (const p of dados.projetos) {
      if (p.arquivado) lista.add(new Option("Restaurar · " + p.nome, "restaurar-" + p.id));
    }
    lista.value = String(dados.ativo);
    editar.hidden = !dados.ativo;
  }

  async function salvar(json) {
    lista.disabled = editar.disabled = true;
    try {
      dados = await api("/api/projetos", {method: "POST", json});
      exibir();
      await loadHistory();
    } finally {
      lista.disabled = editar.disabled = false;
    }
  }

  lista.onchange = async () => {
    const valor = lista.value;
    lista.value = String(dados.ativo);
    if (valor === "novo") return editor();
    if (valor.startsWith("restaurar-")) return editor(dados.projetos.find(p => p.id === Number(valor.slice(10))));
    try {
      if (await novoPedido()) await salvar({id: Number(valor), ativar: true});
    } catch (erro) {
      toast(erro.message);
    }
  };

  function editor(p = {}) {
    const dialog = el("dialog");
    dialog.setAttribute("aria-label", "Configurar projeto");
    const form = el("form");
    const topo = el("div", "dlg-topo");
    topo.append(el("h2", "", p.id ? "Editar projeto" : "Novo projeto"));
    form.append(topo);
    function campo(titulo, chave, max) {
      const label = el("label", "field");
      const input = el(chave === "memoria" ? "textarea" : "input", "campo");
      input.maxLength = max;
      input.value = p[chave] || "";
      label.append(el("span", "", titulo), input);
      form.append(label);
      return input;
    }
    const nome = campo("Nome", "nome", 80);
    nome.required = true;
    const pasta = campo("Subpasta de trabalho (opcional)", "pasta", 240);
    pasta.placeholder = "Ex. Clientes/Loja";
    const memoria = campo("Memória enviada às IAs em cada pedido", "memoria", 12000);
    memoria.rows = 6;
    memoria.placeholder = "Contexto, preferências e referências. Não inclua senhas ou chaves.";
    const erro = el("p");
    erro.setAttribute("role", "alert");
    const acoes = el("div", "dlg-acoes");
    async function enviar(json) {
      if (submit.disabled) return;
      submit.disabled = true;
      try {
        if (p.id !== dados.ativo && !(await novoPedido({foco: false}))) return;
        await salvar(json);
        dialog.close();
      } catch (e) {
        erro.textContent = e.message;
      } finally {
        submit.disabled = false;
      }
    }
    if (p.id && !p.arquivado) {
      const arquivar = button("Arquivar", () => enviar({id: p.id, arquivado: true}), "b-quieto");
      arquivar.title = "As conversas ficam no histórico geral";
      acoes.append(arquivar);
    }
    const submit = el("button", "b-cheio", p.arquivado ? "Restaurar e usar" : "Salvar");
    submit.type = "submit";
    acoes.append(button("Cancelar", () => dialog.close(), "b-quieto"), submit);
    form.onsubmit = event => {
      event.preventDefault();
      enviar({id: p.id, nome: nome.value, pasta: pasta.value, memoria: memoria.value, arquivado: false, ativar: true});
    };
    form.append(erro, acoes);
    dialog.append(form);
    document.body.append(dialog);
    dialog.onclose = () => dialog.remove();
    dialog.showModal();
    nome.focus();
  }
  exibir();
  if (dados.ativo) await loadHistory();
})();
