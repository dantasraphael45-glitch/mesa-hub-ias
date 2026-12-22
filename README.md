# Mesa

[![Testes](https://github.com/dantasraphael45-glitch/mesa-hub-ias/actions/workflows/tests.yml/badge.svg)](https://github.com/dantasraphael45-glitch/mesa-hub-ias/actions/workflows/tests.yml)
[![Licença: MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-blue.svg)](LICENSE)

[Read in English](README.en.md)

Um painel no seu próprio computador para usar o **Claude** e o **Codex** numa tela só: peça a um, aos dois ou a uma pequena equipe de agentes, e guarde tudo num histórico.

A Mesa é um projeto independente. Não é um produto da Anthropic nem da OpenAI, nem é endossado por elas.

![Tela inicial da Mesa, com a coluna da tarefa, a área de respostas e o histórico (dados de exemplo)](docs/img/mesa-inicio.png)

> As respostas que aparecem nas imagens desta página são de exemplo.

> [!WARNING]
> **A Mesa deixa as IAs agirem no seu computador.** Nos pedidos de trabalho, o Claude roda **sem pedir permissão** para ler, alterar ou apagar arquivos e executar comandos. Leia [Privacidade e segurança](#privacidade-e-segurança) antes de usar.

## O que ela faz

- **Uma IA:** manda o pedido para o Claude ou o Codex, ou escolhe sozinha no modo Automático.
- **Juntas:** o mesmo pedido para as duas, com as duas respostas juntas na tela.
- **Depois:** uma continua o trabalho da outra.
- **Conversa:** as duas discutem e entregam uma versão final.
- **Agentes e Orquestrar:** uma equipe com papéis (roteirista, revisor, designer de imagens, programador ou os seus) divide o objetivo em etapas.
- **Continuar:** retoma a conversa de onde parou, inclusive conversas que você já tinha no Claude Code e no Codex.
- **Reserva:** se uma IA bater no limite de uso, outra assume o trabalho.
- **Anexos, histórico com busca, galeria, uso, modelos de pedido e backup.**

![Duas respostas, do Claude e do Codex, para o mesmo pedido (respostas de exemplo)](docs/img/mesa-juntas.png)

![Painel de agentes e orquestração da Mesa (dados de exemplo)](docs/img/mesa-agentes.png)

## Antes de instalar

Você precisa de:

1. **Windows.**
2. **Python 3.10 ou mais novo** ([python.org](https://www.python.org/downloads/windows/)). A Mesa usa só o que já vem com o Python: não há pacotes para instalar.
3. Pelo menos uma destas, já instalada e com a sua conta conectada:
   - a linha de comando do **Claude** (`claude`, do Claude Code);
   - o **Codex** (aplicativo ou linha de comando).

O uso das IAs conta na sua assinatura ou nos seus créditos, como se você usasse cada uma direto.

## Instalação

**1. Baixe o projeto**, de um destes jeitos:

- Com Git:

  ```powershell
  git clone https://github.com/dantasraphael45-glitch/mesa-hub-ias.git
  cd mesa-hub-ias
  ```

- Sem Git: no [GitHub](https://github.com/dantasraphael45-glitch/mesa-hub-ias), clique em **Code** → **Download ZIP**, extraia o arquivo e abra a pasta extraída.

**2. Abra o PowerShell na pasta** (no Explorador de Arquivos, clique na barra de endereço, digite `powershell` e aperte Enter).

**3. Rode:**

```powershell
py -3 abrir.py
```

A janela abre no Edge ou no Chrome (ou no navegador padrão), no endereço `http://127.0.0.1:8787`.

## Primeiro uso

1. Em **Estado**, veja se o Claude e o Codex aparecem como disponíveis.
2. Escreva o pedido em **Pedido**. Comece por algo sem risco, como "Escreva 5 ganchos curtos para um vídeo sobre café".
3. Deixe em **Uma IA** e **Automático**, ou escolha outro modo.
4. Aperte **Enviar** (ou Ctrl+Enter).
5. Para seguir na mesma conversa, use **Continuar esta conversa**, embaixo da resposta.

As IAs trabalham por padrão na pasta `aplicativo` dentro do seu perfil do Windows. Para usar outra, copie o arquivo `.env.example` para `.env`, escreva nele a linha abaixo (com a sua pasta) e reinicie a Mesa:

```text
MESA_PASTA=D:\meus-projetos
```

Essa pasta **não** impede o Claude de acessar o resto do computador. Para reiniciar, fechar a janela não basta, porque o servidor continua rodando: encerre o processo `pythonw` no Gerenciador de Tarefas (ou reinicie o computador) e abra de novo.

Chaves opcionais (API da Anthropic, Grok) e outros ajustes estão na [referência](docs/referencia.md#configuração-env).

## Privacidade e segurança

**O que as IAs podem fazer no seu computador**

| IA | Em pedidos de trabalho |
|---|---|
| **Claude** (linha de comando) | Roda com `--dangerously-skip-permissions`: **não pede confirmação**. Pode ler, alterar e apagar o que o seu usuário do Windows puder, rodar comandos e usar os plugins e conectores que você tiver configurado |
| **Codex** | Roda na sandbox `workspace-write` do próprio Codex: a gravação fica na pasta de trabalho (e, em pedidos de imagem, na pasta de imagens geradas). A leitura **não** é restringida pela Mesa |

Cuidados recomendados:

- Não abra arquivos, páginas ou repositórios em que não confia: um texto malicioso pode tentar dar ordens à IA.
- Tenha cópia do que for importante.
- A aba **PC** roda comandos do PowerShell com as suas permissões.

**Para onde vão os seus dados**

- O histórico, os anexos e os backups ficam no seu computador, dentro da pasta do projeto, **sem criptografia**.
- Os pedidos, anexos e o que a IA ler para responder são enviados ao serviço da IA usada (Anthropic, OpenAI e, se você configurar o Grok, Cursor ou xAI).
- O **resumo** de um trabalho é feito pelo Claude, mesmo que o trabalho tenha sido do Codex.
- A **reserva vem ligada**: no limite de uso, o trabalho passa para outro serviço. Para desligar, veja a [referência](docs/referencia.md#reserva-por-limite-de-uso).

**Acesso à tela**

A Mesa só escuta em `127.0.0.1` e exige um token para proteger contra sites abertos no navegador. Isso **não** protege contra outros programas ou outros usuários do mesmo computador, que podem abrir o endereço local. Não use em computador compartilhado e não exponha a porta na rede.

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
