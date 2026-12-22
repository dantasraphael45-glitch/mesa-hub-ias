"""Jobs da tela: cada pedido roda numa thread, a tela acompanha e pode cancelar."""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from datetime import datetime, timezone
from typing import Any

from mesa import casa, config, inventario, ops, orquestra, permissao, procs, providers, resumo, store
from mesa.providers import Reply
from mesa import projetos

KINDS = ("ask", "conversa", "council", "chain", "continuar", "seguir", "orquestrar", "refazer_etapa")
KEEP_FINISHED_S = 600  # terminados aparecem na lista por 10 minutos
FORGET_S = 3600  # e somem da memória depois de 1 hora
MAX_ATIVOS = 6  # trabalhos rodando ao mesmo tempo (cada um abre CLIs de IA)
MAX_GUARDADOS = 200  # terminados na memória, no máximo (os mais antigos saem antes de 1 hora)
LOTADO = (
    "Já tem {n} trabalhos rodando ao mesmo tempo. Espere um terminar ou cancele algum antes de mandar outro."
)

_lock = threading.Lock()
_jobs: dict[str, "Job"] = {}


def limpar_texto(value: Any) -> Any:
    """Tira surrogates soltos (emoji cortado ao meio etc.) de textos, listas e dicts.

    Um `\\ud83d` sozinho não vira UTF-8: quebrava o JSON das respostas, o SQLite e o jobs-vivos.json."""
    if isinstance(value, str):
        try:
            value.encode("utf-8")
            return value
        except UnicodeEncodeError:
            return value.encode("utf-8", "replace").decode("utf-8")
    if isinstance(value, dict):
        return {limpar_texto(key): limpar_texto(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [limpar_texto(item) for item in value]
    return value


class Job:
    def __init__(self, kind: str, prompt: str) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind
        self.prompt = prompt
        self.projeto = None
        self.status = "running"
        self.started = time.time()
        self.started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.ended: float | None = None
        self.outputs: list[dict[str, Any]] = []
        self.run: dict[str, Any] | None = None
        self.error: str | None = None
        self.modo: str | None = None
        self.aviso: str | None = None
        self.parent: int | None = None  # seguir: run continuado
        self.raiz: int | None = None  # seguir: run que abriu o fio
        self.plano: list[dict] = []  # orquestrar: tarefas e estado de cada uma, ao vivo
        self.resumo: str | None = None  # "Feito / Faltando / Arquivos" (botão Resumo ou ao parar)
        self.resumo_estado: str | None = None  # gerando | pronto | falhou
        self.resumo_em: str | None = None
        self.auto_resumo = False  # parou no meio: o resumo automático já foi marcado como "gerando"
        self.sessions: list[dict] = []  # sessões reais abertas por este job (gravadas assim que existem)
        self.permissao = "segura"  # modo do Claude neste trabalho (start preenche com o que vale)
        self.aprovar = False  # orquestrar com "Aprovar antes de continuar"
        self._decisoes: dict[int, dict] = {}  # etapa -> {"acao": aprovar|refazer, "pedido"}
        self._lock = threading.Lock()

    def decidir(self, indice: int, acao: str, pedido: str = "") -> None:
        with self._lock:
            self._decisoes[int(indice)] = {"acao": acao, "pedido": pedido}

    def pegar_decisao(self, indice: int) -> dict | None:
        with self._lock:
            return self._decisoes.pop(int(indice), None)

    def add(self, reply: Reply) -> None:
        # Inventário na hora em que a resposta chega: vai junto para o histórico (o Reply é o mesmo objeto).
        if reply.provider in {"claude", "codex"} and reply.inventario is None:
            try:
                reply.inventario = inventario.montar(reply.as_dict(), since=self.started)
            except Exception:  # noqa: BLE001 - inventário nunca derruba o trabalho
                reply.inventario = None
        with self._lock:
            self.outputs.append(limpar_texto(reply.as_dict()))
        _vivos_salvar(self)

    def set_plano(self, plano: list[dict]) -> None:
        with self._lock:
            self.plano = [limpar_texto(dict(item)) for item in plano]

    def finish(self, status: str, *, run: dict | None = None, error: str | None = None) -> None:
        with self._lock:
            if self.status != "cancelled":
                self.status = status
            if run is not None:
                self.run = run
                if run.get("outputs"):
                    self.outputs = list(run["outputs"])
            if error:
                self.error = limpar_texto(str(error))
            # Já marca "gerando" junto com o fim: a tela nunca vê o job parado sem saber que o resumo vem.
            if self.status == "cancelled" or any(item.get("interrupted") for item in self.outputs):
                self.auto_resumo = True
                self.resumo_estado = "gerando"
            self.ended = time.time()

    def as_dict(self) -> dict[str, Any]:
        with self._lock:
            end = self.ended or time.time()
            return {
                "id": self.id,
                "kind": self.kind,
                "prompt": self.prompt,
                "projeto_id": (self.projeto or {}).get("id", 0),
                "status": self.status,
                "ended": self.ended is not None,
                "started_at": self.started_at,
                "elapsed_ms": int((end - self.started) * 1000),
                "outputs": list(self.outputs),
                "run": self.run,
                "error": self.error,
                "modo": self.modo,
                "aviso": self.aviso,
                "parent": self.parent,
                "raiz": self.raiz,
                "plano": [dict(item) for item in self.plano],
                "resumo": self.resumo,
                "resumo_estado": self.resumo_estado,
                "resumo_em": self.resumo_em,
                "aprovar": self.aprovar,
                "permissao": self.permissao,
            }


# ---------- jobs vivos em disco: a Mesa reiniciada não perde a sessão de quem estava rodando ----------

_vivos_lock = threading.Lock()
RESTART_ERROR = "A Mesa foi fechada ou reiniciada no meio deste trabalho. A sessão e o que já existia foram guardados."


def _vivos_path() -> Path:
    return config.DATA / "jobs-vivos.json"


def _vivos_ler() -> dict:
    try:
        data = json.loads(_vivos_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


_GRAVAR_ERROS = (OSError, ValueError, TypeError)  # ValueError cobre UnicodeEncodeError


def _vivos_gravar(data: dict) -> None:
    config.ensure_dirs()
    tmp = _vivos_path().with_suffix(".tmp")
    texto = json.dumps(data, ensure_ascii=False, default=str)
    tmp.write_text(texto, encoding="utf-8", errors="replace")
    tmp.replace(_vivos_path())


def _vivos_salvar(job: "Job") -> None:
    if job.ended is not None or getattr(job, "_fechando", False):
        return  # já acabou: callback tardio (ex.: sessão achada) não ressuscita a entrada
    snapshot = job.as_dict()
    with _vivos_lock:
        if getattr(job, "_fechando", False):
            return
        data = _vivos_ler()
        data[job.id] = {
            "kind": job.kind,
            "prompt": job.prompt,
            "projeto_id": (job.projeto or {}).get("id", 0),
            "started": job.started,
            "raiz": job.raiz,
            "parent": job.parent,
            "sessions": list(job.sessions),
            "outputs": snapshot["outputs"],
            "plano": snapshot["plano"],
        }
        try:
            _vivos_gravar(data)
        except _GRAVAR_ERROS:
            pass


def _vivos_tirar(job_id: str) -> None:
    with _vivos_lock:
        data = _vivos_ler()
        if data.pop(job_id, None) is not None:
            try:
                _vivos_gravar(data)
            except _GRAVAR_ERROS:
                pass


def _sessao_encontrada(job_id: str, meta: dict) -> None:
    """procs avisa: a sessão real deste processo existe. Grava já (não espera o fim)."""
    with _lock:
        job = _jobs.get(job_id)
    if not job:
        return
    with job._lock:
        if any(item.get("session_id") == meta.get("session_id") for item in job.sessions):
            return
        entry = {key: meta.get(key) for key in ("provider", "session_id", "model", "cwd")}
        entry["at"] = time.time()
        job.sessions.append(entry)
    _vivos_salvar(job)


procs.on_session = _sessao_encontrada


def recover(*, background: bool = True) -> list[dict]:
    """Ao subir: jobs que estavam rodando quando a Mesa caiu viram runs "interrompidos" no histórico,
    com a sessão real e o inventário, para dar para continuar de onde pararam."""
    with _vivos_lock:
        data = _vivos_ler()
        if not data:
            return []
        try:
            _vivos_path().unlink()
        except OSError:
            pass
    saved = []
    for entry in data.values():
        if not isinstance(entry, dict):
            continue
        try:
            started = float(entry.get("started") or time.time())
        except (TypeError, ValueError):
            started = time.time()
        outputs = [item for item in entry.get("outputs") or [] if isinstance(item, dict)]
        prontas = {item.get("session_id") for item in outputs if item.get("session_id")}
        for sess in entry.get("sessions") or []:
            if not isinstance(sess, dict) or not sess.get("session_id") or sess.get("session_id") in prontas:
                continue
            provider = sess.get("provider") or "claude"
            output = {
                "provider": provider,
                "ok": False,
                "text": "",
                "model": sess.get("model") or "",
                "ms": int((time.time() - started) * 1000),
                "error": RESTART_ERROR,
                "session_id": sess.get("session_id"),
                "cwd": sess.get("cwd") or str(config.pasta_trabalho()),
                "interrupted": True,
                "images": [],
                "task_id": "interrompido",
            }
            try:
                output["inventario"] = inventario.montar(output, since=started)
            except Exception:  # noqa: BLE001
                output["inventario"] = None
            outputs.append(output)
        payload = {"outputs": outputs, "interrompido": True}
        if not outputs:
            # Caiu antes da primeira resposta (planejando, API sem sessão...): o pedido não some.
            payload["erro"] = RESTART_ERROR + " Nenhuma IA tinha respondido ainda: mande o pedido de novo."
        if entry.get("projeto_id"):
            payload["projeto_id"] = entry["projeto_id"]
        if entry.get("plano"):
            payload["plano"] = entry["plano"]
        if entry.get("raiz") is not None:
            payload.update({"raiz": entry["raiz"], "parent": entry.get("parent")})
        try:
            run = store.save_run(str(entry.get("kind") or "ask"), str(entry.get("prompt") or ""), False, payload)
        except Exception:  # noqa: BLE001 - um registro estragado não impede os outros
            continue
        saved.append(run)
        # Interrompido pela queda da Mesa: também ganha o resumo "Feito / Faltando".
        if outputs:
            try:
                resumo.resumir_run(run, since=started, background=background)
            except Exception:  # noqa: BLE001
                pass
    return saved


def _text(data: dict, key: str) -> str:
    return limpar_texto(str(data.get(key) or "")).strip()


def _anexar(kind: str, data: dict) -> None:
    """`anexos`: caminhos de arquivos que a Mesa guardou (upload). Entram no pedido com o tipo de cada um;
    texto pequeno vai também por dentro, marcado como dado. Imagens ficam em `_imagens` para o Codex (-i)."""
    if not data.get("anexos"):
        data.pop("anexos", None)
        return
    bloco, imagens = casa.attachments_prompt(data.pop("anexos"))
    if not bloco:
        return
    campo = "objetivo" if kind == "orquestrar" else "prompt"
    atual = _text(data, campo)
    if not atual and kind == "seguir":
        atual = ops.SEGUIR_PADRAO
    elif not atual and kind == "continuar":
        atual = "Continue de onde este trabalho parou e conclua o que ficou pendente."
    data[campo] = (atual + "\n\n" + bloco) if atual else bloco
    data["_imagens"] = imagens


def _validate(kind: str, data: dict) -> str:
    """Confere o pedido antes de abrir a thread. Devolve o texto que vai no job."""
    if kind not in KINDS:
        raise ValueError(f"Tipo de tarefa desconhecido: {kind}. Use {', '.join(KINDS)}.")
    if kind == "continuar":
        if not _text(data, "fonte") or not _text(data, "id"):
            raise ValueError("Escolha a conversa que vai continuar.")
        providers.check_effort(_text(data, "effort") or None)
        fonte = _text(data, "fonte").lower()
        name = ops.continuar_provider(fonte, _text(data, "provider") or "codex")
        data["modo"] = ops.escolher_modo(fonte, name, _text(data, "modo") or None)
        return _text(data, "prompt") or "Continue de onde este trabalho parou e conclua o que ficou pendente."
    if kind == "refazer_etapa":
        try:
            run_id = int(data.get("run_id"))
            indice = int(data.get("indice"))
        except (TypeError, ValueError) as exc:
            raise ValueError("Escolha a orquestração e a etapa que vai refazer.") from exc
        run = store.get_run(run_id)
        if not run or run.get("op") != "orquestrar":
            raise ValueError("Essa orquestração não existe mais no histórico.")
        plano = run.get("plano") or []
        if not any(int(item.get("indice", -1)) == indice for item in plano):
            raise ValueError("Essa etapa não existe no plano.")
        data["run_id"], data["indice"] = run_id, indice
        data["raiz"] = int(run.get("raiz") or run["id"])
        titulo = next(item.get("titulo") for item in plano if int(item.get("indice", -1)) == indice)
        return f"Refazer etapa {indice + 1}: {titulo}"
    if kind == "orquestrar":
        objetivo = _text(data, "objetivo") or _text(data, "prompt")
        if not objetivo:
            raise ValueError("Escreva o objetivo da equipe.")
        orquestra.escolher_agentes(data.get("agentes"))
        if data.get("run_id") not in (None, ""):
            run = store.get_run(int(data["run_id"]))
            if run:
                data["raiz"] = int(run.get("raiz") or run["id"])
                data["parent"] = int(run["id"])
        return objetivo
    if kind == "seguir":
        try:
            run_id = int(data.get("run_id"))
        except (TypeError, ValueError) as exc:
            raise ValueError("Escolha a tarefa que vai continuar.") from exc
        run = store.get_run(run_id)
        if not run:
            raise ValueError("Essa tarefa não existe mais no histórico.")
        alvo = (_text(data, "alvo") or "todos").lower()
        if alvo not in ops.SEGUIR_ALVOS:
            raise ValueError("Escolha todos, claude ou codex.")
        providers.check_effort(_text(data, "effort") or None)
        for escolha in (data.get("modelos") or {}).values() if isinstance(data.get("modelos"), dict) else ():
            if isinstance(escolha, dict):
                providers.check_effort(str(escolha.get("effort") or "").strip() or None)
        data["run_id"] = run_id
        data["raiz"] = int(run.get("raiz") or run["id"])
        return _text(data, "prompt") or ops.SEGUIR_PADRAO
    prompt = _text(data, "prompt")
    if not prompt:
        raise ValueError("Escreva um pedido.")
    if kind == "ask":
        ops.normalize(_text(data, "provider") or "auto")
        providers.check_effort(_text(data, "effort") or None)
    if kind == "chain":
        steps = data.get("steps") or ["claude", "codex"]
        if not isinstance(steps, list):
            raise ValueError("steps precisa ser uma lista.")
        if len(steps) < 2:
            raise ValueError("A cadeia precisa de pelo menos duas IAs.")
        for step in steps:
            ops.parse_step(str(step))
    return prompt


def _execute(kind: str, data: dict, prompt: str, on_reply, job: "Job | None" = None) -> dict:
    system = _text(data, "system") or None
    if kind == "orquestrar":
        return orquestra.orquestrar(
            prompt,
            agentes_ids=data.get("agentes") or [],
            planejador_id=data.get("planejador"),
            juntar=data.get("juntar", True) is not False,
            run_id=data.get("run_id") or None,
            overrides=data.get("trocas") if isinstance(data.get("trocas"), dict) else None,
            on_reply=on_reply,
            plano_cb=job.set_plano if job else None,
            aprovar=bool(data.get("aprovar")),
            decisao=job.pegar_decisao if job else None,
        )
    if kind == "refazer_etapa":
        return orquestra.refazer_etapa(
            int(data["run_id"]),
            int(data["indice"]),
            _text(data, "ajuste"),
            overrides=data.get("trocas") if isinstance(data.get("trocas"), dict) else None,
            on_reply=on_reply,
            plano_cb=job.set_plano if job else None,
        )
    if kind == "ask":
        return ops.ask_one(
            _text(data, "provider") or "auto",
            prompt,
            system=system,
            model=_text(data, "model") or None,
            effort=_text(data, "effort") or None,
            allow_cursor=False,
            on_reply=on_reply,
        )
    if kind == "conversa":
        return ops.conversa(prompt, on_reply=on_reply)
    if kind == "council":
        return ops.council(prompt, system=system, on_reply=on_reply)
    if kind == "chain":
        steps = [str(step) for step in (data.get("steps") or ["claude", "codex"])]
        return ops.chain(steps, prompt, system=system, on_reply=on_reply)
    if kind == "seguir":
        return ops.seguir(
            int(data["run_id"]),
            _text(data, "prompt"),
            alvo=_text(data, "alvo") or "todos",
            model=_text(data, "model") or None,
            effort=_text(data, "effort") or None,
            modelos=data.get("modelos") if isinstance(data.get("modelos"), dict) else None,
            on_reply=on_reply,
        )
    return ops.continuar(
        _text(data, "fonte"),
        _text(data, "id"),
        _text(data, "prompt"),
        provider=_text(data, "provider") or "codex",
        model=_text(data, "model") or None,
        effort=_text(data, "effort") or None,
        modo=_text(data, "modo") or None,
        on_reply=on_reply,
    )


def _salvar_parcial(job: Job, *, cancelado: bool = False, erro: str | None = None) -> dict | None:
    """Guarda no histórico o que o job já tinha produzido. Nunca levanta: devolve None se não deu."""
    snapshot = job.as_dict()
    if not cancelado and not snapshot["outputs"]:
        return None  # erro antes de qualquer resposta (pedido inválido etc.): nada a guardar
    payload: dict[str, Any] = {"outputs": snapshot["outputs"]}
    if cancelado:
        payload["cancelled"] = True
    if erro:
        payload["erro"] = erro
    if job.raiz is not None:
        payload.update({"parent": job.parent, "raiz": job.raiz})
    if snapshot["plano"]:
        payload["plano"] = snapshot["plano"]
    try:
        return store.save_run(job.kind, job.prompt, False, payload)
    except Exception:  # noqa: BLE001 - banco travado/disco cheio: fica em jobs-vivos.json para o recover
        return None


def _work(job: Job, data: dict) -> None:
    """Corpo da thread do job. Aconteça o que acontecer, o job termina (nunca fica "running" eterno)
    e o que já foi feito é guardado (no histórico; se nem isso der, fica em jobs-vivos.json)."""
    status, run, error = "error", None, "Falha interna: o trabalho parou sem resposta."
    contexto_projeto = projetos.atual.set(job.projeto)
    guardar = False  # True: houve falha e o parcial ainda precisa ir para o histórico
    try:
        token = procs.bind(job.id)
        imgs = providers.IMAGENS_ANEXAS.set(tuple(str(x) for x in (data.get("_imagens") or [])))
        try:
            with permissao.usar(job.permissao):
                run = _execute(job.kind, data, job.prompt, job.add, job)
            status, error = ("cancelled" if procs.is_cancelled(job.id) else "done"), None
        except procs.Cancelled as exc:
            status, error, run = "cancelled", None, getattr(exc, "mesa_run", None)
            guardar = run is None
        except ValueError as exc:
            status, error, run = "error", str(exc), getattr(exc, "mesa_run", None)
            guardar = run is None
        except Exception as exc:  # noqa: BLE001 - a tela precisa ver o erro
            status, error, run = "error", f"Falha interna: {exc}", getattr(exc, "mesa_run", None)
            guardar = run is None
        finally:
            providers.IMAGENS_ANEXAS.reset(imgs)
            procs.unbind(token)
        if guardar:
            run = _salvar_parcial(job, cancelado=status == "cancelled", erro=error)
    except BaseException as exc:  # noqa: BLE001 - até SystemExit/erro no bind: o job tem de fechar
        error = error or f"Falha interna: {exc}"
        guardar = True
    finally:
        projetos.atual.reset(contexto_projeto)
        precisa_vivos = guardar and run is None and bool(job.outputs)
        try:
            procs.forget(job.id)
        except Exception:  # noqa: BLE001
            pass
        # Limpa o registro de vivos ANTES de anunciar o fim: quem vê o job terminado nunca o acha ainda
        # "rodando" em disco, e uma queda da Mesa neste intervalo não duplica o run no histórico.
        # Se o parcial não entrou no histórico, a cópia fica em disco e o próximo recover() o salva.
        job._fechando = True
        if not precisa_vivos:
            _vivos_tirar(job.id)
        job.finish(status, run=run, error=error)
        # Parou no meio (cancelado ou sem sinal de vida)? Resumo automático do que foi feito e do que falta.
        try:
            if job.auto_resumo:
                resumo.iniciar(job, auto=True)
        except Exception:  # noqa: BLE001
            pass


def _prune() -> None:
    now = time.time()
    with _lock:
        for job_id in [key for key, job in _jobs.items() if job.ended and now - job.ended > FORGET_S]:
            _jobs.pop(job_id, None)
        terminados = sorted((job for job in _jobs.values() if job.ended), key=lambda job: job.ended)
        for job in terminados[: max(0, len(terminados) - MAX_GUARDADOS)]:
            _jobs.pop(job.id, None)


def ativos() -> int:
    with _lock:
        return sum(1 for job in _jobs.values() if job.ended is None)


CLIENT_ID_S = 600  # um envio repetido (Ctrl+Enter duplo, rede que reenviou) em até 10 min volta o mesmo job
_client_ids: dict[str, tuple[str, float]] = {}


def start(data: dict) -> dict:
    data = limpar_texto(dict(data or {}))
    data.pop("_imagens", None)  # só a Mesa preenche isto (a partir de "anexos"), nunca o cliente
    kind = _text(data, "kind") or "ask"
    client_id = _text(data, "client_id")[:80]
    if client_id:
        now = time.time()
        with _lock:
            for key in [k for k, (_, at) in _client_ids.items() if now - at > CLIENT_ID_S]:
                _client_ids.pop(key, None)
            seen = _client_ids.get(client_id)
            known = _jobs.get(seen[0]) if seen else None
        if known is not None:
            return known.as_dict()
    modo = permissao.efetiva(data.get("permissao"))  # recusa "livre" quando a configuração é segura
    _anexar(kind, data)
    prompt = _validate(kind, data)
    _prune()
    job = Job(kind, prompt)
    origem = data.get("run_id") if kind in ("seguir", "orquestrar", "refazer_etapa", "juntar") else None
    if origem:
        base = store.get_run(int(origem))
        if not base:
            raise ValueError("Conversa de origem não encontrada.")
        job.projeto = projetos.selecionar(base.get("projeto_id", 0), continuar=True)
    else:
        job.projeto = projetos.selecionar(data.get("projeto_id"))
    job.permissao = modo
    if kind == "continuar":
        job.modo = data.get("modo")
        job.aviso = ops.conflito(_text(data, "fonte").lower(), _text(data, "id"))
    if kind == "seguir":
        job.parent = int(data["run_id"])
        job.raiz = int(data["raiz"])
    if kind == "orquestrar" and data.get("raiz") is not None:
        job.parent = int(data["parent"])
        job.raiz = int(data["raiz"])
    if kind == "orquestrar":
        job.aprovar = bool(data.get("aprovar"))
    if kind == "refazer_etapa":
        job.parent = int(data["run_id"])
        job.raiz = int(data["raiz"])
    with _lock:
        if client_id:
            seen = _client_ids.get(client_id)
            if seen and seen[0] in _jobs:  # dois pedidos iguais chegaram juntos: o segundo pega o primeiro
                return _jobs[seen[0]].as_dict()
        rodando = sum(1 for item in _jobs.values() if item.ended is None)
        if rodando >= MAX_ATIVOS or (data.get("_fila_ia") and rodando):
            raise ValueError(LOTADO.format(n=rodando))
        if client_id:
            _client_ids[client_id] = (job.id, time.time())
        _jobs[job.id] = job
    try:
        _vivos_salvar(job)
        threading.Thread(target=_work, args=(job, dict(data)), name=f"mesa-job-{job.id}", daemon=True).start()
    except Exception as exc:  # noqa: BLE001 - sem thread não pode existir job "running" (fantasma)
        with _lock:
            _jobs.pop(job.id, None)
            if client_id and _client_ids.get(client_id, ("",))[0] == job.id:
                _client_ids.pop(client_id, None)
        _vivos_tirar(job.id)
        raise ValueError(f"Não consegui começar o trabalho: {exc}") from exc
    return job.as_dict()


def get(job_id: str) -> dict:
    with _lock:
        job = _jobs.get(job_id)
    if not job:
        raise KeyError(job_id)
    dados = job.as_dict()
    dados["parcial"] = {} if dados["ended"] else limpar_texto(procs.parcial(job_id))
    return dados


def cancel(job_id: str) -> dict:
    with _lock:
        job = _jobs.get(job_id)
    if not job:
        raise KeyError(job_id)
    with job._lock:  # status lido e trocado sob o lock: não marca "cancelado" um job que acabou de concluir
        cancelar = job.status == "running" and job.ended is None
        if cancelar:
            job.status = "cancelled"
    if cancelar:
        procs.cancel(job_id)
    return job.as_dict()


def resumir(job_id: str) -> dict:
    """Botão Resumo: gera agora o "Feito / Faltando" sem interromper a IA."""
    with _lock:
        job = _jobs.get(job_id)
    if not job:
        raise KeyError(job_id)
    resumo.iniciar(job)
    return job.as_dict()


def list_jobs() -> list[dict]:
    _prune()
    now = time.time()
    with _lock:
        items = list(_jobs.values())
    visible = [job for job in items if job.ended is None or now - job.ended <= KEEP_FINISHED_S]
    visible.sort(key=lambda job: job.started, reverse=True)
    return [job.as_dict() for job in visible]


def decidir_etapa(job_id: str, indice, acao: str, pedido: str = "") -> dict:
    """Aprovar antes de continuar: a pessoa aprova a etapa (as dependentes andam) ou pede para refazer."""
    with _lock:
        job = _jobs.get(job_id)
    if not job:
        raise KeyError(job_id)
    acao = (acao or "").strip().lower()
    if acao not in {"aprovar", "refazer"}:
        raise ValueError("Use aprovar ou refazer.")
    try:
        indice = int(indice)
    except (TypeError, ValueError) as exc:
        raise ValueError("Informe a etapa.") from exc
    if job.status != "running":
        raise ValueError("Esse trabalho já terminou. Use Refazer só esta etapa no histórico.")
    estado = next((item.get("estado") for item in job.as_dict()["plano"] if item.get("indice") == indice), None)
    if estado != "aguardando":
        raise ValueError("Essa etapa não está esperando aprovação.")
    job.decidir(indice, acao, str(pedido or ""))
    return job.as_dict()
