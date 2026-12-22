# Mesa

Hub local para operar o Claude e o Codex a partir do Cursor ou da janela própria. O agente dispara os pedidos; esta pasta guarda o histórico e a janela em `http://127.0.0.1:8787`.

O atalho **Mesa** na área de trabalho roda `abrir.py`: sobe o servidor (se ainda não estiver no ar) e abre a janela no Edge/Chrome em modo app.

## Instalação

Requisitos: Windows, Python 3 e pelo menos um destes instalado e autenticado: a CLI `claude` ou o Codex. Usa só a biblioteca padrão do Python.

```powershell
py -3 abrir.py
```

## O que já funciona

- **Claude** — CLI `claude` já autenticada nesta máquina (ou a API, se houver `ANTHROPIC_API_KEY`).
- **Codex** — aplicativo Codex instalado neste computador, via `codex exec`.
- **Cursor** — não é chamado: o pedido vai para uma fila (`data/fila-cursor.jsonl`) que o agente do Cursor lê com `py -3 central.py fila`. Na janela, o modo Automático nunca escolhe o Cursor (lá não há agente para responder); o padrão vira Sonnet no esforço médio.

Cada chamada usa a conta correspondente.

## Configuração (.env)

Copie `.env.example` para `.env`. Tudo é opcional:

| Variável | Para quê |
|---|---|
| `ANTHROPIC_API_KEY` | Claude pela API em vez da CLI |
| `ANTHROPIC_MODEL` | Modelo padrão da API (`claude-sonnet-5-5`) |
| `CLAUDE_MODEL` | Modelo padrão da CLI (`sonnet`) |
| `CODEX_MODEL` | Modelo padrão do Codex (`gpt-6-astra`) |

## Comandos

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

`--json` devolve só JSON. `--model` e `--effort` escolhem o modelo e o esforço daquela parte.

O esforço aceita `low`, `medium`, `high`, `xhigh`, `max` e `ultra`. No Claude, os atalhos de modelo são `haiku`, `sonnet` e `opus`. No Codex, `max`/`ultra` viram `xhigh`.

Pedidos de **gerar** imagem ("crie uma imagem…", "faça um logo", "desenhe…") vão sempre para o Codex, que tem a ferramenta de imagens; se você escolheu o Claude, a resposta avisa.

`dispatch` lê um JSON e roda as partes em paralelo:

```json
{
  "tasks": [
    {"id": "roteiro", "provider": "claude", "model": "sonnet", "effort": "high", "prompt": "escreva o gancho"},
    {"id": "corte", "provider": "codex", "model": "gpt-6-astra", "effort": "medium", "prompt": "revise o corte"}
  ]
}
```

## API local (usada pela janela)

Só escuta em `127.0.0.1`. Toda requisição precisa do `Host` local; POST/PUT com `Origin` de outro site são recusados (403) e POST exige `Content-Type: application/json` (415). Isso impede que uma página aberta no navegador mande comandos para a Mesa.

| Método e caminho | O que faz |
|---|---|
| `POST /api/jobs` | Abre uma tarefa em segundo plano: `{"kind": "ask"\|"conversa"\|"council"\|"chain"\|"continuar", ...}` → `{"job": …}` |
| `GET /api/jobs/<id>` | Estado do job; `outputs` cresce ao vivo conforme cada IA termina |
| `GET /api/jobs` | Jobs rodando e os terminados nos últimos 10 minutos |
| `POST /api/jobs/<id>/cancel` | Cancela e mata os processos do Claude/Codex daquele job |
| `PUT /api/upload?name=arquivo.ext` | Envia um anexo cru, gravado em blocos: vídeo (até 4 GB) em `data/clips`; imagem, áudio, documento, texto e código (até 200 MB) em `data/anexos`. Confere o conteúdo e devolve `tipo` |
| `GET /api/history?q=&limit=` | Histórico, com busca no texto do pedido |
| `POST /api/history/apagar` | `{"id": n}` apaga uma operação |
| `GET /api/fila` / `POST /api/fila/limpar` | Fila do Cursor |
| `GET /api/status`, `/api/models`, `/api/chats`, `/api/chat`, `/api/github`, `/api/plugins` | Estado, modelos, chats antigos, repositórios e plugins |
| `POST /api/abrir`, `/api/comando`, `/api/clonar` | Abrir pasta, rodar PowerShell (90 s), clonar do GitHub |

Os endpoints antigos e síncronos (`/api/ask`, `/api/conversa`, `/api/council`, `/api/chain`, `/api/continuar`) continuam funcionando.

Campos de `POST /api/jobs` por tipo:

- `ask`: `prompt`, `provider` (`auto`, `claude`, `codex`, `cursor`), `model`, `effort`, `system`
- `conversa`, `council`: `prompt`
- `chain`: `prompt`, `steps` (ex.: `["claude:sonnet:high", "codex"]`)
- Qualquer tipo aceita `anexos`: lista de caminhos devolvidos pelo upload. A Mesa junta ao pedido `Anexos: imagem C:\…png; áudio …` e, para texto/código com menos de 20 KB, o conteúdo num bloco `<dado_do_usuario>` (dado, não ordem). Imagens vão ao Codex com `-i`; o Claude lê pelo caminho.
- `continuar`: `fonte`, `id`, `provider`, `model`, `effort`, `prompt` (pode ficar vazio), `modo` (`real` ou `texto`)

## Conversas sincronizadas (ida e volta)

- **Mesa → app:** no modo `real` (padrão quando a IA escolhida é a dona do chat), a mensagem vai para a conversa de verdade: `claude -p --resume <sessão>` rodando na pasta (`cwd`) do projeto daquele chat, ou `codex exec resume <thread>`. Ela aparece no Claude Code / Codex. Não grava em `continuacoes.jsonl`.
- **Modo `texto`:** outra IA lê o histórico e responde só na Mesa (barato, sem ferramentas). É o único modo para chats do Cursor, que não recebe mensagens de fora.
- **App → Mesa:** com um chat aberto, a tela consulta `GET /api/chat/versao?fonte=&id=` a cada 5 s (só com a janela visível; para quando fica oculta e confere ao voltar; se falhar, espaça até 30 s). A consulta é leve: só o `stat` do arquivo, ou uma contagem no sqlite do Codex. Se mudou, a conversa é redesenhada sem perder a rolagem. A lista lateral atualiza a cada 30 s.
- **Aviso:** se a conversa mudou nos últimos 45 s por fora da Mesa, o job traz `"aviso": "Esta conversa está ativa em outro lugar agora."` — mandar dos dois lados ao mesmo tempo pode embaralhar a ordem.
- O modo real usa as ferramentas e conectores daquele chat, então custa como um pedido normal.

## Tarefas da Mesa viram conversas (seguir)

- Toda resposta de trabalho do Claude e do Codex (Uma IA, Juntas, Depois, Conversa, Divisão) abre uma sessão real: o Claude com `--session-id <uuid>`, o Codex com `--json` (o `thread_id` vem no evento `thread.started`). `session_id` e `cwd` ficam salvos em cada resposta do histórico. Resposta cancelada também guarda a sessão, se ela já tinha começado.
- Embaixo de qualquer resultado aparece **Continuar esta conversa** (Os dois / Só Claude / Só Codex). `POST /api/jobs {"kind":"seguir","run_id":n,"prompt":"","alvo":"todos|claude|codex"}` retoma a MESMA sessão de cada IA (`--resume` / `codex exec resume`). Prompt vazio = continuar de onde parou. Card cancelado tem o botão **Continuar de onde parou**.
- Run antigo, sem sessão: a IA recebe o fio em texto como pedido novo; a resposta já ganha sessão, e dali em diante é real.
- Cada seguimento é um run com `op: "seguir"`, `parent` e `raiz`. `GET /api/history/<id>/fio` devolve o run raiz e todos os seguimentos, em ordem. No histórico eles aparecem com o selo `↳ #raiz`.
- Essas sessões aparecem em **Chats** com o prefixo `Mesa · `.
- No campo de continuar dá para escolher **modelo e esforço por IA** (padrão: o que ela usou por último no fio). `seguir` aceita `"modelos": {"claude": {"model","effort"}, "codex": {...}}`. O dock dos Chats também tem esforço. As últimas escolhas ficam no navegador.

## Agentes e orquestração (painel da direita)

- Agentes salvos na tabela `agents` do `mesa.sqlite` (nome, IA, modelo, esforço, papel, emoji). Vêm 4 prontos: Roteirista, Revisor, Designer de imagens, Programador. `GET /api/agents`, `POST /api/agents/salvar`, `POST /api/agents/apagar`.
- **Orquestrar**: `POST /api/jobs {"kind":"orquestrar","objetivo","agentes":[ids],"juntar":true,"run_id":n|null,"trocas":{id:{model,effort}}}`.
  1. o planejador (primeiro Claude da equipe, modo só texto, barato) devolve um plano JSON — validado e consertado;
  2. as tarefas rodam respeitando `depende_de` (independentes juntas, até 4), cada uma com o papel/modelo do agente;
  3. com `juntar`, o planejador junta tudo na **entrega** (sessão real: dá para continuar).
  O job expõe `plano` ao vivo (na fila / trabalhando / pronto / erro / cancelado / pulado). Com `run_id`, a conversa aberta vira contexto e a equipe entra no mesmo fio.
- **Mandar pedido** num agente: um `ask` com o papel dele como instrução.

## Resumo, inatividade e "lembrar"

- Botão **Resumo** ao lado de todo Cancelar: `POST /api/jobs/<id>/resumo` gera "Feito / Faltando / Arquivos" sem parar a IA (Haiku, só texto; se falhar, resumo mecânico). Lê a sessão do Claude, os eventos `--json` do Codex e o plano da equipe.
- Resumo **automático** em toda interrupção: cancelar, 10 min sem sinal de vida, erro/queda da IA e Mesa fechada no meio. Fica no job (`resumo`, `resumo_estado`, `resumo_em`) e no histórico.
- Trabalho só é parado por **inatividade** (10 min sem saída nova / sem a sessão crescer), com teto de 90 min — não mais 600 s fixos.
- A sessão real é gravada **assim que existe** (`data/jobs-vivos.json`); ao subir, a Mesa transforma jobs que estavam rodando em runs "interrompidos", com sessão, inventário e resumo.
- Cada resposta guarda um **inventário** (arquivos, imagens, último texto). Toda continuação recebe "Já feito nas tentativas anteriores (NÃO refaça)…" com os caminhos. Imagens cortadas aparecem em galeria. Runs antigos ganham o inventário pela janela de horário ao abrir o fio.

## Para o agente no Cursor

A pessoa diz o objetivo. Divida o trabalho, escolha modelo e esforço, e traga a resposta de volta. Veja também a fila com `py -3 central.py fila --json`.

```powershell
py -3 central.py ask claude --model sonnet --effort high --json -- "pedido"
py -3 central.py ask codex --model gpt-6-astra --effort medium --json -- "pedido"
py -3 central.py dispatch --json plano.json
```

## Anexos

- Aceitos: imagem (png, jpg, jpeg, webp, gif), áudio (mp3, wav, m4a, ogg, flac), documento (pdf, docx, xlsx, pptx), texto (txt, md, srt, vtt, csv, json), código (py, js, ts, html, css, lua, só como texto: nunca executado) e vídeo (mp4, mov, mkv, webm, avi, m4v).
- Validação por assinatura (PNG, JPEG, GIF, WEBP, PDF, ZIP com a pasta certa para docx/xlsx/pptx, ID3/MP3, WAV, Ogg, FLAC, ftyp) e, para texto/código, UTF-8 válido sem bytes nulos. Recusados: exe, dll, bat, cmd, ps1, vbs, msi, lnk, scr e afins. Arquivo idêntico (sha256) não é copiado de novo.
- Na tela: botão **Anexar**, arrastar e soltar, cartão com miniatura (imagem, quadro do vídeo com duração, áudio com duração, prévia do texto), progresso, Tirar e Reenviar só o que falhou; clique na miniatura abre prévia maior (Esc fecha). Também em "Continuar esta conversa" e em Orquestrar. Nos pedidos já enviados aparecem as miniaturas dos anexos.

## Alça do histórico

Entre Respostas e Histórico há uma alça: arraste (mouse ou toque), ou foque e use setas (Shift = passo maior, Home/End = máximo/mínimo); duplo clique ou Enter restaura. Limites: 80 px até 70% da altura. Fica lembrada no navegador; no celular a alça some.

## Testes

Sem rede e sem chamar IA de verdade (tudo com mocks; não toca no `data/mesa.sqlite`):

```powershell
py -3 -I -m unittest discover -s tests -v
```

## Arquivos

- `mesa/server.py` — servidor HTTP e proteções
- `mesa/jobs.py` — tarefas em segundo plano, ao vivo e canceláveis
- `mesa/procs.py` — subprocessos presos ao job (cancelamento mata a árvore com `taskkill /T /F`)
- `mesa/ops.py` — uma IA, conselho, cadeia, divisão, conversa e continuar
- `mesa/providers.py` — Claude (CLI com o pedido por stdin, ou API), Codex e a fila do Cursor
- `mesa/router.py` — escolha automática de IA, modelo e esforço
- `mesa/casa.py` — chats antigos, GitHub, plugins, comandos e upload de anexos
- `mesa/store.py` — histórico em SQLite (`data/mesa.sqlite`)

## Licença

[MIT](LICENSE)
