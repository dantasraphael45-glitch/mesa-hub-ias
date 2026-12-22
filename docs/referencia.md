# Referência técnica da Mesa

Detalhes para quem vai usar a linha de comando, a API local ou mexer no código. A apresentação e a instalação estão no [README](../README.md).

## Como abrir

`py -3 abrir.py` distingue três casos:

- a Mesa já está rodando na porta 8787: só abre a janela;
- outro programa ocupa a porta: mostra um aviso e não abre nada;
- a Mesa não consegue subir: mostra um aviso com o fim do log (`data/servidor.log`).

A janela abre no Edge, Chrome ou navegador padrão. Para outra porta, use `py -3 abrir.py --port 9000` na mesma conta do Windows que executa o servidor. Se o acesso expirar, abra pelo lançador novamente.

O projeto não cria atalho sozinho. Se quiser um, crie um atalho do Windows apontando para `pyw -3 "C:\caminho\da\pasta\abrir.py"`, ajustando o caminho. O ícone `mesa.ico` está na raiz do projeto.

## Claude, Codex, Grok e Cursor

| IA | Como a Mesa chama |
|---|---|
| Claude | CLI `claude` (precisa estar no `PATH` e autenticada). Se existir `ANTHROPIC_API_KEY`, os pedidos novos vão pela API da Anthropic, **sem ferramentas** |
| Codex | `codex exec`, com o executável do `PATH`, da instalação via npm ou do aplicativo Codex |
| Grok (opcional) | Cursor Agent CLI (`cursor-agent`) ou, se ele não existir, a API da xAI com `XAI_API_KEY` |
| Cursor | Não é chamado: o pedido vai para a fila `data/fila-cursor.jsonl`, lida com `py -3 central.py fila`. Na janela, o modo Automático nunca escolhe o Cursor |

No modo API, respostas do Claude têm no máximo 8192 tokens e não abrem sessão que possa ser retomada. Retomar uma conversa que já existe usa sempre a CLI.

### Permissões

| Situação | Claude (CLI) | Codex |
|---|---|---|
| Trabalho e retomada, permissão segura | `--restricted --strict-mcp-config --permission-mode acceptEdits --permission-prompts none`, com ferramentas de arquivo e regras adicionais | `--sandbox workspace-write` (na retomada, via `-c`) |
| Trabalho e retomada, permissão livre | `--dangerously-skip-permissions --permission-mode bypassPermissions` | Mesmo sandbox do Codex |
| Só texto (planejador, resumo, modo `texto`) | `--permission-mode plan --tools "" --strict-mcp-config`, sem sessão salva | `--sandbox read-only --ephemeral` |

Em pedidos de imagem novos, o Codex recebe `--add-dir` para `~/.codex/generated_images`. O que essas permissões significam na prática está em [SECURITY.md](../SECURITY.md).

### Pasta de trabalho

`MESA_PASTA` define a raiz de trabalho. O padrão é `%USERPROFILE%\aplicativo`. Reinicie o servidor após mudar. Projetos podem usar subpastas. No modo livre, o Claude pode acessar arquivos fora da pasta. No seguro, a CLI recebe restrições e pode ler também pastas de anexos citadas. A retomada real do Claude nesse modo exige que a pasta da sessão esteja dentro da raiz de trabalho ou seja a própria raiz.

`MESA_PASTA` precisa ser um caminho completo (ex.: `D:\projetos`). São recusados: caminho de rede, raiz de disco, o perfil inteiro ou uma pasta acima dele, `AppData`, pastas do perfil começadas por ponto e pastas do Windows ou de programas. Quando recusa, a Mesa avisa no log e usa a pasta `workdir` do projeto. Se a pasta escolhida ficar fora do seu perfil, a tela não mostra prévia das mídias dela.

Na aba **PC**, o botão **Pasta de trabalho** abre essa pasta. Pedidos só de texto usam a pasta `workdir` do projeto.

### Automático

Na tela, o que o modo Automático entendeu aparece em **Vai para:**, com o botão **Trocar**. As regras, em `mesa/router.py`:

1. pedido para gerar imagem → Codex;
2. "o máximo", "opus" e semelhantes → Claude Opus no esforço máximo;
3. ação de texto (resuma, traduza, revise…) → Claude Haiku ou Sonnet; listar arquivos → Codex;
4. trabalho de código → Codex;
5. texto curto → Haiku; texto que pede cuidado → Sonnet;
6. o resto → Sonnet (na linha de comando, `ask auto` manda o resto para a fila do Cursor).

Pedidos de **gerar** imagem ("crie uma imagem…", "faça um logo", "desenhe…") vão para o Codex, que tem a ferramenta de imagens, mesmo que você tenha escolhido o Claude; a resposta avisa. A exceção é quando você escolhe Cursor ou Grok.

### Esforço e modelos

O esforço aceita `low`, `medium`, `high`, `xhigh`, `max` e `ultra`. No Claude, `ultra` vira `max`; no Codex, `max` e `ultra` viram `xhigh`. Na CLI do Claude valem os apelidos dela (`haiku`, `sonnet`, `opus`).

A lista de modelos da tela vem dos catálogos locais do Claude (`~/.claude/cache/model-catalog`) e do Codex (`~/.codex/models_cache.json`), com uma lista fixa de reserva.

## Reserva por limite de uso

Se a reserva estiver ligada e uma IA atingir a cota, outra pode assumir recebendo o pedido e o trabalho parcial. A ordem padrão é a seguinte.

| Quem parou | Quem tenta assumir |
|---|---|
| Claude | Codex, depois Grok |
| Codex | Claude, depois Grok |
| Grok | Claude, depois Codex |

Revise **Mais → Permissão e reserva**. Instalações novas começam com permissão efetiva `segura` e reserva desligada. A migração de bases antigas com histórico mantém o Claude livre e ativa a reserva quando ela ainda não tinha valor configurado. Um pedido pode restringir a permissão, sem ampliar a configuração. `GET /api/config` mostra `permissao_efetiva` e `permissao_escolhida`. `POST /api/config` atualiza `data/config.json`. Para desligar a reserva envie o corpo abaixo.

```json
{"auto_reserva": false}
```

## Configuração (`.env`)

Tudo é opcional. A Mesa lê primeiro `%LOCALAPPDATA%\Mesa\.env` (recomendado, por ficar fora da pasta do projeto) e depois o `.env` da pasta do projeto (copie de [`.env.example`](../.env.example)). Variáveis já definidas no Windows têm prioridade.

| Variável | Para quê |
|---|---|
| `ANTHROPIC_API_KEY` | Claude pela API em vez da CLI |
| `ANTHROPIC_MODEL` | Modelo padrão da API (`claude-sonnet-5-5`) |
| `CLAUDE_MODEL` | Modelo padrão da CLI (`sonnet`) |
| `CODEX_MODEL` | Modelo padrão do Codex (`gpt-6-astra`) |
| `XAI_API_KEY` | Grok pela API da xAI |
| `XAI_MODEL` | Modelo do Grok pela API (`grok-4`) |
| `GROK_MODEL` | Modelo do Grok pelo Cursor Agent (`grok-4`) |
| `MESA_PASTA` | Pasta de trabalho das IAs ([regras](#pasta-de-trabalho)) |

As chaves lidas do `.env` e as variáveis com cara de segredo não são repassadas aos processos filhos, exceto as que cada programa precisa para se autenticar.

## Linha de comando

Na pasta do projeto:

```powershell
py -3 central.py status
py -3 central.py ask claude --model sonnet --effort high "revise este roteiro em 5 linhas"
py -3 central.py ask codex --model gpt-6-astra --effort medium "mesmo pedido"
py -3 central.py council --claude-effort high --codex-effort medium "me dê duas opiniões sobre o gancho"
py -3 central.py chain claude:sonnet:high,codex:gpt-6-astra:low "escreva e depois critique"
py -3 central.py conversa "melhore este gancho"
py -3 central.py dispatch plano.json
py -3 central.py history --limit 20 --q roteiro
py -3 central.py fila            # pedidos deixados para o Cursor
py -3 central.py fila --limpar
py -3 central.py serve --port 8787
```

- `ask` aceita `auto`, `cursor`, `claude` (ou `anthropic`) e `codex` (ou `gpt`, `chatgpt`, `openai`), além de `--model`, `--effort` e `--system`.
- `council` aceita `--claude-model`, `--codex-model`, `--claude-effort`, `--codex-effort` e `--system`.
- `--json` devolve só JSON (em todos os comandos, menos `serve`).

`dispatch` lê um JSON e roda as partes em paralelo (até 4 de cada vez):

```json
{
  "tasks": [
    {"id": "roteiro", "provider": "claude", "model": "sonnet", "effort": "high", "prompt": "escreva o gancho"},
    {"id": "corte", "provider": "codex", "model": "gpt-6-astra", "effort": "medium", "prompt": "revise o corte"}
  ]
}
```

### Para o agente no Cursor

A pessoa diz o objetivo; o agente divide o trabalho, escolhe modelo e esforço e traz a resposta de volta.

```powershell
py -3 central.py ask claude --model sonnet --effort high --json -- "pedido"
py -3 central.py ask codex --model gpt-6-astra --effort medium --json -- "pedido"
py -3 central.py dispatch --json plano.json
py -3 central.py fila --json
```

## API local (usada pela janela)

O servidor só escuta em `127.0.0.1`. Proteções:

- o `Host` precisa ser `127.0.0.1` ou `localhost` na porta da Mesa, e um `Origin` de outro site é recusado (403);
- `abrir.py` abre `/entrar` com um bilhete no fragmento da URL. `POST /api/entrar` troca o bilhete de uso único, válido por três minutos, pelo cookie `mesa_token_<porta>` (`HttpOnly`, `SameSite=Strict`). O cookie pode durar 30 dias, mas o token muda no reinício do servidor.
- As demais rotas `/api/*`, exceto `/api/ping`, exigem esse token por cookie ou `X-Mesa-Token`. Acessar `/` sem autorização mostra instruções de entrada.
- `POST` exige `Content-Type: application/json` (415);
- até 64 conexões ao mesmo tempo; corpo JSON de até 2 MB.

### Tarefas

| Método e caminho | O que faz |
|---|---|
| `POST /api/jobs` | Abre uma tarefa em segundo plano → `{"job": …}`. Até 6 ao mesmo tempo |
| `GET /api/jobs` | Jobs rodando e os terminados nos últimos 10 minutos |
| `GET /api/jobs/<id>` | Estado do job; `outputs` cresce ao vivo conforme cada IA termina |
| `POST /api/jobs/<id>/cancel` | Cancela e encerra os processos daquele job |
| `POST /api/jobs/<id>/resumo` | Gera o resumo "Feito / Faltando" sem parar a IA |
| `POST /api/jobs/<id>/etapa` | Aprovar ou refazer uma etapa da orquestração (`indice`, `acao`, `pedido`) |

Tipos (`kind`) de `POST /api/jobs` e seus campos:

- `ask`: `prompt`, `provider` (`auto`, `claude`, `codex`, `cursor`, `grok`), `model`, `effort`, `system`
- `conversa`: `prompt`
- `council`: `prompt`, `system`
- `chain`: `prompt`, `steps` (ex.: `["claude:sonnet:high", "codex"]`), `system`
- `continuar`: `fonte`, `id`, `provider`, `model`, `effort`, `prompt` (pode ficar vazio), `modo` (`real` ou `texto`)
- `seguir`: `run_id`, `prompt`, `alvo` (`todos`, `claude`, `codex`), `model`, `effort`, `modelos`
- `orquestrar`: `objetivo`, `agentes` (ids), `planejador`, `juntar`, `aprovar`, `run_id`, `trocas`
- `refazer_etapa`: `run_id`, `indice`, `ajuste`, `trocas`
- todos aceitam `anexos` (caminhos devolvidos pelo upload) e `client_id` (evita envio duplicado)

Os endpoints síncronos `/api/ask`, `/api/conversa`, `/api/council`, `/api/chain` e `/api/continuar` também existem.

### Histórico, chats e computador

| Método e caminho | O que faz |
|---|---|
| `GET /api/ping` | Identifica a Mesa (sem token) |
| `GET /api/status`, `GET /api/models` | Estado das IAs e modelos |
| `GET`/`POST /api/rota` | O que o Automático faria com um pedido |
| `GET`/`POST /api/config` | Configuração de permissão e reserva |
| `GET`/`POST /api/projetos` | Lista, cria, edita, ativa ou arquiva projetos |
| `GET`/`POST /api/fila-ias` | Consulta ou altera a fila do Claude e Codex |
| `POST /api/juntar` | Inicia uma continuação com `origem` e `run_id` da mesma conversa para combinar respostas |
| `POST /api/exportar` | Exporta `texto` com `nome`, `formato` (`txt`, `md`, `docx`) e `destino` (`baixar` ou `pasta`). Para salvar na pasta, informe `conversa` com o ID da operação |
| `GET /api/history?q=&limit=` | Histórico, com busca |
| `GET /api/history/<id>/fio` | Uma tarefa e todos os seguimentos, em ordem |
| `POST /api/history/apagar` | Apaga uma operação (`id`; `tudo` apaga a conversa inteira) |
| `POST /api/history/fixar` | Instruções fixadas de uma conversa (`id`, `fixadas`) |
| `POST /api/contexto`, `POST /api/contexto/chat` | Prévia do "Contexto enviado" |
| `GET /api/fila`, `POST /api/fila/limpar` | Fila do Cursor |
| `GET /api/agents`, `POST /api/agents/salvar`, `POST /api/agents/apagar` | Agentes |
| `GET /api/chats`, `GET /api/chat`, `GET /api/chat/versao` | Conversas do Claude, Codex e Cursor |
| `GET /api/github`, `GET /api/plugins` | Repositórios Git e plugins |
| `POST /api/abrir` | Abre pasta ou arquivo de mídia/texto |
| `POST /api/comando` | Roda um comando no PowerShell (90 s, até 2000 caracteres; registrado em `data/auditoria.log`) |
| `POST /api/clonar` | Clona um endereço `https://github.com/usuario/repositorio` (`--depth 1`, 3 minutos) na pasta de trabalho |

### Arquivos, uso e manutenção

| Método e caminho | O que faz |
|---|---|
| `PUT /api/upload?name=arquivo.ext` | Envia um anexo cru, gravado em blocos |
| `GET /api/previa`, `GET /api/midia` | Prévia de imagem, vídeo e áudio de dentro do seu perfil |
| `GET /api/galeria`, `POST /api/galeria/abrir` | Galeria do que foi gerado |
| `GET /api/uso`, `POST /api/uso/teto` | Uso, custo informado e teto diário |
| `GET /api/modelos-pedido`, `POST …/salvar`, `POST …/apagar` | Modelos de pedido |
| `GET /api/manutencao`, `POST …/backup`, `…/dias`, `…/limpar` | Backup e limpeza |

## Conversas sincronizadas

- **Mesa → app:** no modo `real` (padrão quando a IA escolhida é a dona do chat), a mensagem vai para a conversa de verdade: `claude -p --resume <sessão>` rodando na pasta do projeto daquele chat, ou `codex exec resume <thread>`. Ela aparece no Claude Code / Codex.
- **Modo `texto`:** uma IA lê o histórico e responde só na Mesa, sem ferramentas. É o único modo para chats do Cursor, que não recebe mensagens de fora.
- **App → Mesa:** com um chat aberto e a janela visível, a tela confere a cada 5 s se a conversa mudou (`/api/chat/versao`); se a consulta falhar, espaça até 30 s. A lista lateral atualiza a cada 30 s.
- **Aviso:** se a conversa mudou nos últimos 45 s por fora da Mesa, aparece "Esta conversa está ativa em outro lugar agora.". Mandar dos dois lados ao mesmo tempo pode embaralhar a ordem.
- O modo real consome como um pedido normal e respeita as permissões da IA.

## Tarefas da Mesa viram conversas (seguir)

- Respostas de trabalho do Claude (pela CLI) e do Codex abrem uma sessão real: o Claude com `--session-id`, o Codex com `--json` (o `thread_id` vem no evento `thread.started`). A sessão e a pasta ficam salvas no histórico, inclusive em respostas canceladas que já tinham começado.
- Para continuar, envie outra mensagem na conversa. Em **Juntas**, use **Juntar o melhor das duas** para pedir uma síntese em uma nova execução.
- Tarefa antiga sem sessão: a IA recebe o fio em texto como pedido novo e, dali em diante, tem sessão.
- Cada seguimento é uma operação `seguir` ligada à original; no histórico aparece com o selo `↳ #número`.
- Essas sessões aparecem em **Chats** com o prefixo `Mesa · `.
- Dá para escolher modelo e esforço por IA ao continuar.

## Agentes e orquestração

- Agentes (nome, IA, modelo, esforço, papel, emoji) ficam na tabela `agents` do `data/mesa.sqlite`. Vêm quatro prontos: Roteirista, Revisor, Designer de imagens e Programador.
- **Orquestrar:**
  1. o planejador (o primeiro Claude da equipe, em modo só texto) devolve um plano em JSON, validado e consertado, com até 8 tarefas;
  2. as tarefas rodam respeitando `depende_de` (independentes em paralelo, até 4);
  3. com **Juntar no fim**, o planejador reúne tudo na entrega.
- **Aprovar antes de continuar:** depois de cada etapa da qual outras dependem, a equipe espera você aprovar ou pedir para refazer.
- **Mandar pedido** num agente faz um `ask` com o papel dele como instrução.

## Resumo, inatividade e memória do que já foi feito

- O botão **Resumo** gera "Feito / Faltando / Arquivos" sem parar a IA. Usa o Claude Haiku em modo só texto; se falhar, monta um resumo mecânico. O material (inclusive do Codex) é enviado ao Claude para isso.
- O resumo é automático quando o trabalho é interrompido: cancelamento, inatividade, erro no meio ou Mesa fechada durante a execução.
- Um trabalho só é parado por **inatividade** (10 minutos sem sinal de vida), com teto de 90 minutos. Pedidos só de texto têm prazos menores.
- As sessões em andamento são gravadas em `data/jobs-vivos.json`; ao subir, a Mesa transforma as que estavam rodando em operações interrompidas.
- Cada resposta guarda um inventário (arquivos, imagens, último texto), e as continuações recebem a lista do que não deve ser refeito.

## Anexos

- Aceitos: imagem (png, jpg, jpeg, webp, gif), áudio (mp3, wav, m4a, ogg, flac), documento (pdf, docx, xlsx, pptx), texto (txt, md, srt, vtt, csv, json), código (py, js, ts, html, css, lua, só como texto) e vídeo (mp4, mov, mkv, webm, avi, m4v).
- Limites: vídeo até 4 GB (em `data/clips`), os demais até 200 MB (em `data/anexos`), no máximo 20 anexos por pedido.
- Validação pela assinatura do arquivo e, para texto e código, UTF-8 sem bytes nulos. Programas e scripts que o Windows executa (exe, dll, bat, cmd, ps1, vbs, msi, lnk, scr e afins) são recusados. Arquivo idêntico (sha256) não é copiado de novo.
- O pedido leva o caminho de cada anexo. Texto e código com menos de 20 KB (até 60 KB somados) também vão dentro do pedido, num bloco `<dado_do_usuario>` marcado como dado, não como ordem. Imagens vão ao Codex com `-i`; o Claude lê pelo caminho.
- Na tela: **Anexar**, arrastar e soltar ou colar (Ctrl+V).

## Uso, modelos, galeria e limpeza

- **Uso:** soma por dia e por IA a partir do histórico. O Claude informa custo; o Codex não, então para ele contam pedidos e tempo. Há um teto diário opcional em dólares que gera aviso.
- **Modelos:** pedidos reutilizáveis com campos entre chaves, como `{tema}`.
- **Galeria:** o que foi gerado, com filtros.
- **Limpar:** backup do `mesa.sqlite` (um por dia, mantém os 7 mais novos, em `data/backups`) e limpeza, só com confirmação, de arquivos antigos em `web/geradas` e `data/clips`.
- **Aviso: som / mudo:** som e notificação quando um trabalho com mais de 30 s termina.

## Tela e projetos

A barra lateral reúne histórico e seções. Em **Mais → Tema**, escolha Auto, Claro ou Escuro. O navegador guarda a escolha em `mesa.tema`. **Salvar** permite baixar a resposta ou gravá-la na pasta da conversa. Se o arquivo já existir, a Mesa acrescenta um número ao nome.

`GET /api/projetos` retorna `ativo` e `projetos`. Para criar, envie `nome`, `memoria` e `pasta` relativa à raiz. Para editar, inclua `id`. Use `ativar: true` para selecionar ou `arquivado: true` para arquivar. A memória é enviada como contexto à IA. Evite segredos.

## Fila do Claude e do Codex

A fila fica em `data/fila-ias.json`, separada da fila do Cursor. O servidor procura o primeiro pedido elegível quando não há trabalho ativo. Fechar a janela deixa o servidor em funcionamento. Pausar a fila impede novos inícios e preserva o trabalho em execução.

- Para incluir, envie a `POST /api/fila-ias` um objeto como `{"acao":"adicionar","provider":"claude","prompt":"Revise o roteiro"}`. O campo opcional `quando` aceita data ISO 8601 com fuso horário. A fila guarda o projeto ativo e a permissão no envio.
- Use `id` com `editar`, `subir`, `descer`, `remover`, `pausar` ou `retomar`. Sem ID, pausar e retomar afetam a fila inteira.
- Após reiniciar, o pedido que estava em execução fica interrompido até ação manual. Em caso de limite, a IA aguarda o horário informado. Sem horário, use **Liberar IA** (`acao: "liberar"` com `provider`).

## Testes

```powershell
py -3 -I -m unittest discover -s tests -v
```

Os testes usam simulações no lugar das chamadas às IAs.

## Arquivos

- `abrir.py`: sobe o servidor e abre a janela
- `central.py`: linha de comando
- `mesa/server.py`: servidor HTTP e proteções
- `mesa/jobs.py`: tarefas em segundo plano, canceláveis
- `mesa/procs.py`: processos presos a cada tarefa
- `mesa/ops.py`: uma IA, juntas, cadeia, divisão, conversa, seguir e continuar
- `mesa/orquestra.py`: equipe de agentes
- `mesa/providers.py`: Claude, Codex, Grok e a fila do Cursor
- `mesa/reserva.py`: troca de IA no limite de uso
- `mesa/router.py`: modo Automático
- `mesa/casa.py`: chats, GitHub, plugins, comandos e anexos
- `mesa/store.py`: histórico e agentes em SQLite (`data/mesa.sqlite`)
- `mesa/resumo.py`, `mesa/inventario.py`: resumo e memória do que foi feito
- `mesa/recursos.py`, `uso.py`, `modelos.py`, `midia.py`, `manutencao.py`: recursos extras
- `web/`: a tela
