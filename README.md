# Mesa

[![Testes](https://github.com/dantasraphael45-glitch/mesa-hub-ias/actions/workflows/tests.yml/badge.svg)](https://github.com/dantasraphael45-glitch/mesa-hub-ias/actions/workflows/tests.yml)
[![Licença: MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-blue.svg)](LICENSE)

[Read in English](README.en.md)

Um painel no seu próprio computador para usar o **Claude** e o **Codex** numa tela só: peça a um, aos dois ou a uma pequena equipe de agentes, e guarde tudo num histórico.

A Mesa é um projeto independente. Não é um produto da Anthropic nem da OpenAI, nem é endossado por elas.

![Tela inicial da Mesa, com o histórico à esquerda, o campo de pedido no centro e receitas prontas (dados de exemplo)](docs/img/mesa-inicio.png)

> As respostas que aparecem nas imagens desta página são de exemplo.

> [!WARNING]
> **Confira Mais → Permissão e reserva antes de enviar pedidos.** Instalações novas começam com o Claude em modo seguro e a reserva desligada. Quem atualiza uma versão com histórico pode continuar em modo livre, com execução de comandos sem confirmação.

## O que ela faz

- **Uma IA:** manda o pedido para o Claude ou o Codex, ou escolhe sozinha no modo Automático.
- **Juntas:** o mesmo pedido para as duas, com as respostas lado a lado e um botão para juntar o melhor das duas.
- **Depois:** uma continua o trabalho da outra.
- **Conversa:** as duas discutem e entregam uma versão final.
- **Agentes e Orquestrar:** uma equipe com papéis (roteirista, revisor, designer de imagens, programador ou os seus) divide o objetivo em etapas.
- **Continuar:** retoma a conversa de onde parou, inclusive conversas que você já tinha no Claude Code e no Codex.
- **Projetos** agrupam conversas, memória e pasta de trabalho. Use o menu **Salvar** da resposta para baixar TXT, Markdown ou Word ou gravar na pasta.
- **Fila** permite agendar, editar, ordenar e pausar pedidos do Claude e do Codex. A fila do Cursor fica em **Mais**.
- **Reserva opcional** permite que outra IA assuma quando a primeira atingir o limite.
- **Anexos, histórico com busca, galeria, uso, modelos de pedido e backup.**

![Duas respostas, do Claude e do Codex, para o mesmo pedido (respostas de exemplo)](docs/img/mesa-juntas.png)

![Trabalho de uma equipe de agentes, etapa por etapa (dados de exemplo)](docs/img/mesa-agentes.png)

![A mesma tela no tema escuro (respostas de exemplo)](docs/img/mesa-escuro.png)

## Antes de instalar

Você precisa de:

1. **Windows.**
2. **Python 3.10 ou mais novo** ([python.org](https://www.python.org/downloads/windows/)). A Mesa usa só o que já vem com o Python: não há pacotes para instalar.
3. Pelo menos uma destas, já instalada e com a sua conta conectada:
   - a linha de comando do **Claude** (`claude`, do Claude Code);
   - o **Codex** (aplicativo ou linha de comando).

O uso das IAs conta na sua assinatura ou nos seus créditos, como se você usasse cada uma direto.

## Instalação

1. **[Baixe o .zip](https://github.com/dantasraphael45-glitch/mesa-hub-ias/archive/refs/heads/main.zip)** e extraia (botão direito → **Extrair tudo**).
2. Na pasta extraída, clique duas vezes em **Instalar Mesa**.

Pronto: a Mesa abre e o atalho **Mesa** fica na área de trabalho. Se faltar o Python, o instalador abre a página oficial. O Windows pode mostrar um aviso por ser um arquivo baixado da internet; o conteúdo é este: [`Instalar Mesa.cmd`](Instalar%20Mesa.cmd).

<details>
<summary>Prefere o terminal?</summary>

```powershell
git clone https://github.com/dantasraphael45-glitch/mesa-hub-ias.git
cd mesa-hub-ias
py -3 abrir.py
```

Use `py -3 abrir.py --atalho` para criar também o atalho.

</details>

A janela abre no Edge ou no Chrome (ou no navegador padrão), no endereço `http://127.0.0.1:8787`.

## Primeiro uso

1. Confira as IAs disponíveis acima do pedido. Em **Mais**, escolha o tema e revise **Permissão e reserva**.
2. Escreva o pedido em **Pedido**. Comece por algo sem risco, como "Escreva 5 ganchos curtos para um vídeo sobre café".
3. Clique em **Automático** para escolher quem responde ou deixe a Mesa decidir.
4. Aperte **Enviar** (ou Ctrl+Enter).
5. Para continuar, escreva a próxima mensagem na mesma conversa.

As IAs trabalham por padrão na pasta `aplicativo` dentro do seu perfil do Windows. Para usar outra, copie o arquivo `.env.example` para `.env`, escreva nele a linha abaixo (com a sua pasta) e reinicie a Mesa:

```text
MESA_PASTA=D:\meus-projetos
```

Em modo livre, essa pasta **não** impede o Claude de acessar o resto do computador. Para reiniciar, fechar a janela não basta, porque o servidor continua rodando: encerre o processo `pythonw` no Gerenciador de Tarefas (ou reinicie o computador) e abra de novo.

Chaves opcionais (API da Anthropic, Grok) e outros ajustes estão na [referência](docs/referencia.md#configuração-env).

## Privacidade e segurança

**O que as IAs podem fazer no seu computador**

| IA | Em pedidos de trabalho |
|---|---|
| **Claude** (linha de comando) | **Segura** permite ler e editar na pasta de trabalho, sem comandos, plugins ou conectores. **Livre** permite agir com os direitos do seu usuário do Windows, inclusive apagar arquivos e rodar comandos sem confirmação |
| **Codex** | Roda na sandbox `workspace-write` do próprio Codex: a gravação fica na pasta de trabalho (e, em pedidos de imagem, na pasta de imagens geradas). A leitura **não** é restringida pela Mesa |

Cuidados recomendados:

- Não abra arquivos, páginas ou repositórios em que não confia: um texto malicioso pode tentar dar ordens à IA.
- Tenha cópia do que for importante.
- A aba **PC** roda comandos do PowerShell com as suas permissões.

**Para onde vão os seus dados**

- O histórico, os anexos e os backups ficam no seu computador, dentro da pasta do projeto, **sem criptografia**.
- Os pedidos, anexos e o que a IA ler para responder são enviados ao serviço da IA usada (Anthropic, OpenAI e, se você configurar o Grok, Cursor ou xAI).
- O **resumo** de um trabalho é feito pelo Claude, mesmo que o trabalho tenha sido do Codex.
- Se a **reserva** estiver ligada, outro serviço poderá receber o pedido e o trabalho parcial. Revise também a memória do projeto, enviada como contexto.

**Acesso à tela**

A Mesa escuta em `127.0.0.1`. Abra com `py -3 abrir.py`, inclusive após reiniciar o servidor. O lançador autoriza a janela com um bilhete de uso único. Apenas digitar o endereço em outro navegador não concede acesso. Programas da mesma conta do Windows também podem obter acesso. Mantenha a porta fora da rede.

Para relatar uma falha de segurança, veja [SECURITY.md](SECURITY.md).

## Limitações

- Só foi feita para Windows.
- A interface está em português.
- Depende dos programas da Anthropic e da OpenAI: uma atualização deles pode quebrar alguma função.
- O Cursor não é chamado automaticamente: o pedido vai para uma fila que o agente do Cursor precisa ler.
- Pela API da Anthropic (com `ANTHROPIC_API_KEY`), o Claude só responde texto, sem ferramentas.
- O custo mostrado em **Uso** é o que o Claude informa; o Codex não informa custo.

## Testar

```powershell
py -3 -I -m unittest discover -s tests -v
```

Os testes não chamam as IAs.

## Contribuir

Sugestões e correções são bem-vindas: veja [CONTRIBUTING.md](CONTRIBUTING.md). Para os detalhes técnicos (linha de comando, API, sessões, anexos), veja [docs/referencia.md](docs/referencia.md). As mudanças de cada versão estão no [CHANGELOG.md](CHANGELOG.md).

## Licença

[MIT](LICENSE)
