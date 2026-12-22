# Mudanças

## [1.2.0] - 2026-12-22

- Instalações novas usam Claude em modo seguro e reserva desligada. Confira **Mais → Permissão e reserva** ao atualizar uma instalação com histórico.
- Entrada por bilhete temporário de uso único gerado por `abrir.py`, com suporte a `--port`.
- Histórico lateral, seletor de IA no campo de pedido e temas automático, claro e escuro.
- Projetos com memória e pasta de trabalho. Exportação de respostas em TXT, Markdown e Word.
- **Juntar o melhor das duas** solicita uma síntese das respostas recebidas em **Juntas**.
- Fila persistente do Claude e do Codex com agendamento, edição, ordenação e pausa. Pedidos interrompidos exigem nova ação do usuário.
- Instalação com 2 cliques por `Instalar Mesa.cmd`, que cria o atalho na área de trabalho.
- Receitas prontas, texto parcial durante a resposta e horário de volta quando uma IA chega ao limite.
- Modelos padrão atualizados para Claude Sonnet 5.6 e Opus 5.6.
- Corrigidos: anexo ignorado ao mandar pedido a um agente, bloco de código ilegível, tabelas sem formatação e esforço ignorado no Automático.

## [1.1.0] - 2026-12-22

Primeira publicação do projeto, sob a licença MIT.

- Tela local em `http://127.0.0.1:8787` e linha de comando (`central.py`).
- Claude (CLI ou API) e Codex, nos modos Uma IA, Juntas, Depois e Conversa, com escolha automática de IA, modelo e esforço.
- Agentes com papéis e orquestração em etapas, com aprovação opcional.
- Continuação de conversas, inclusive as já existentes no Claude Code e no Codex.
- Reserva automática quando uma IA atinge o limite de uso.
- Anexos, histórico com busca, resumo de trabalhos interrompidos.
- Uso e teto diário, modelos de pedido, galeria, backup e limpeza.
- Fila para o Cursor e suporte opcional ao Grok.
- Pasta de trabalho das IAs configurável pela variável `MESA_PASTA`.
