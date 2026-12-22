"""Resumo "Feito / Faltando / Arquivos" de um trabalho — no meio dele ou depois de parar.

Coleta o que a IA já fez sem interromper nada:
- Claude: os passos gravados no .jsonl da sessão real (textos e ferramentas usadas);
- Codex: os eventos --json que já saíram no stdout (ou os de quem já terminou);
- Orquestrar: o estado de cada tarefa do plano.
Depois um modelo barato (Haiku, só texto) escreve o resumo. Se ele falhar, sai um resumo mecânico.
"""

from __future__ import annotations

import re
import threading
from datetime import datetime, timezone
from typing import Any

from mesa import inventario, procs, providers, store

MODEL = "claude-haiku-5-5"
TIMEOUT_S = 60
_EVIDENCIA_LIMIT = 14_000

SYSTEM = (
    "Você resume o andamento de um trabalho de IA para a pessoa não ficar perdida. Português do Brasil, curto. "
    "Use SOMENTE o que está no material; não invente. Se quase nada foi feito, diga isso. "
    "Ignore o modo ou as limitações do SEU ambiente: você só lê o material. Em Faltando, ponha só o que falta "
    "para cumprir o pedido (não sugira refazer ou reconferir o que já foi feito). Formato exato:\n"
    "**Feito:** itens curtos do que já foi concluído\n"
    "**Faltando:** o que ainda falta para terminar o pedido\n"
    "**Arquivos:** caminhos completos criados ou alterados (ou \"nenhum\")"
)

_PATH_RE = re.compile(r"[A-Za-z]:[\\/][^\s\"'<>|*?]+\.[A-Za-z0-9]{1,6}")
_WRITE_TOOLS = {"write", "edit", "multiedit", "notebookedit", "arquivo"}


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _eventos_saida(item: dict[str, Any], since: float) -> list[dict]:
    """Passos de uma IA: pela sessão (Claude) ou pelos eventos --json (Codex)."""
    provider = item.get("provider")
    if provider == "claude":
        return providers.claude_session_events(item.get("session_id"), since)
    if provider == "codex":
        return providers.codex_events(item.get("stdout") or "")
    return []


def coletar(job: dict[str, Any], live: list[dict] | None = None, since: float = 0.0) -> dict[str, Any]:
    """Junta o material do job: pedido, plano, respostas prontas e o que está rodando agora."""
    partes: list[str] = [f"Pedido da pessoa ({job.get('kind')}):\n{job.get('prompt') or ''}"]
    arquivos: list[str] = []
    ferramentas: list[str] = []
    ultimo_texto = ""

    plano = job.get("plano") or []
    if plano:
        linhas = [f"- {tarefa.get('agente')} · {tarefa.get('titulo')}: {tarefa.get('estado')}" for tarefa in plano]
        partes.append("Plano da equipe (estado de cada tarefa):\n" + "\n".join(linhas))

    vistos: set[str] = set()
    for output in job.get("outputs") or []:
        quem = f"{output.get('provider')}" + (f" ({output['task_id']})" if output.get("task_id") else "")
        if output.get("ok"):
            texto = str(output.get("text") or "")
            partes.append(f"{quem} TERMINOU:\n{texto[:2500]}")
            ultimo_texto = texto or ultimo_texto
        else:
            partes.append(f"{quem} PAROU: {output.get('error') or 'erro'}" + (f"\nTexto parcial:\n{str(output.get('text'))[:2000]}" if output.get("text") else ""))
            if output.get("provider") == "claude" and output.get("session_id"):
                vistos.add(str(output["session_id"]))
                passos = providers.claude_session_events(output["session_id"], since)
                partes.append(_passos_texto(quem, passos, arquivos, ferramentas))
            elif output.get("provider") == "codex" and output.get("session_id"):
                vistos.add(str(output["session_id"]))
                passos = inventario.codex_rollout_events(output["session_id"], since)
                partes.append(_passos_texto(quem, passos, arquivos, ferramentas))
        inv = output.get("inventario") or {}
        arquivos.extend(inv.get("arquivos") or [])
        arquivos.extend(inv.get("imagens") or [])
        for image in output.get("images") or []:
            arquivos.append(str(image))
        arquivos.extend(_PATH_RE.findall(str(output.get("text") or "")))

    for item in live or []:
        sid = str(item.get("session_id") or "")
        if sid and sid in vistos:
            continue
        quem = f"{item.get('provider')} (ainda trabalhando)"
        passos = _eventos_saida(item, item.get("started") or since)
        partes.append(_passos_texto(quem, passos, arquivos, ferramentas))
        textos = [passo["texto"] for passo in passos if passo["tipo"] == "texto"]
        if textos:
            ultimo_texto = textos[-1]

    unicos = list(dict.fromkeys(arquivos))
    evidencia = "\n\n".join(parte for parte in partes if parte.strip())
    return {
        "evidencia": evidencia[-_EVIDENCIA_LIMIT:],
        "arquivos": unicos,
        "ferramentas": list(dict.fromkeys(ferramentas)),
        "ultimo_texto": ultimo_texto,
        "plano": plano,
    }


def _passos_texto(quem: str, passos: list[dict], arquivos: list[str], ferramentas: list[str]) -> str:
    if not passos:
        return f"{quem}: nenhum passo registrado ainda."
    linhas = []
    for passo in passos[-60:]:
        if passo["tipo"] == "texto":
            linhas.append(f"- escreveu: {' '.join(passo['texto'].split())[:300]}")
        else:
            alvo = passo.get("alvo") or ""
            linhas.append(f"- {passo.get('nome')}: {alvo}")
            ferramentas.append(f"{passo.get('nome')} {alvo}".strip())
            if (passo["tipo"] == "arquivo" or str(passo.get("nome") or "").lower() in _WRITE_TOOLS) and alvo:
                arquivos.append(alvo)
            arquivos.extend(_PATH_RE.findall(alvo))
    return f"Passos de {quem}:\n" + "\n".join(linhas)


def mecanico(material: dict[str, Any]) -> str:
    """Resumo sem IA: o que dá para dizer só olhando os passos."""
    feitos = []
    for tarefa in material.get("plano") or []:
        feitos.append(f"{tarefa.get('agente')} · {tarefa.get('titulo')}: {tarefa.get('estado')}")
    feitos.extend(material.get("ferramentas")[-12:] if material.get("ferramentas") else [])
    linhas = ["**Feito:** " + ("; ".join(feitos) if feitos else "quase nada registrado ainda.")]
    texto = " ".join(str(material.get("ultimo_texto") or "").split())
    linhas.append("**Faltando:** não deu para avaliar automaticamente." + (f" Último texto: {texto[:400]}" if texto else ""))
    arquivos = material.get("arquivos") or []
    linhas.append("**Arquivos:** " + (", ".join(arquivos[:20]) if arquivos else "nenhum"))
    return "\n".join(linhas)


def gerar(material: dict[str, Any]) -> tuple[str, str]:
    """(texto, estado): estado 'pronto' com IA, 'mecanico' quando a IA falhou."""
    pedido = material["evidencia"]
    if material.get("arquivos"):
        pedido += "\n\nArquivos vistos: " + ", ".join(material["arquivos"][:30])
    try:
        reply = providers.ask_text("claude", pedido, system=SYSTEM, model=MODEL, effort="low", timeout=TIMEOUT_S)
    except Exception:  # noqa: BLE001 - o resumo nunca pode derrubar a Mesa
        reply = None
    if reply is not None and reply.ok and reply.text.strip():
        return reply.text.strip(), "pronto"
    return mecanico(material), "mecanico"


def iniciar(job, *, auto: bool = False) -> None:
    """Gera o resumo em segundo plano e guarda no job (e no histórico, se o job já virou run)."""
    with job._lock:
        if job.resumo_estado == "gerando" and not auto:
            return
        if auto and getattr(job, "_resumo_auto_feito", False):
            return
        if auto:
            job._resumo_auto_feito = True
        job.resumo_estado = "gerando"
    snapshot = job.as_dict()
    live = procs.live(job.id)
    since = job.started

    def trabalho() -> None:
        try:
            material = coletar(snapshot, live, since)
            texto, estado = gerar(material)
        except Exception as exc:  # noqa: BLE001
            texto, estado = f"Não consegui montar o resumo: {exc}", "falhou"
        quando = _agora()
        with job._lock:
            job.resumo = texto
            job.resumo_estado = "pronto" if estado in {"pronto", "mecanico"} else "falhou"
            job.resumo_em = quando
            run = job.run
        if run and run.get("id") is not None:
            try:
                store.update_run(int(run["id"]), {"resumo": texto, "resumo_em": quando})
                run["resumo"], run["resumo_em"] = texto, quando
            except Exception:  # noqa: BLE001 - banco travado não derruba o resumo
                pass

    threading.Thread(target=trabalho, name=f"mesa-resumo-{job.id}", daemon=True).start()


def precisa_auto(job_dict: dict[str, Any]) -> bool:
    """Resumo automático quando o trabalho parou no meio (cancelado ou sem sinal de vida)."""
    if job_dict.get("status") == "cancelled":
        return True
    return any(item.get("interrupted") for item in job_dict.get("outputs") or [])


def resumir_run(run: dict[str, Any], *, since: float = 0.0, background: bool = True) -> None:
    """Resumo de um run que já está no histórico (ex.: interrompido porque a Mesa fechou)."""

    def trabalho() -> None:
        job = {"kind": run.get("op"), "prompt": run.get("prompt"), "outputs": run.get("outputs") or [], "plano": run.get("plano") or []}
        try:
            texto, _ = gerar(coletar(job, None, since))
        except Exception as exc:  # noqa: BLE001
            texto = f"Não consegui montar o resumo: {exc}"
        try:
            store.update_run(int(run["id"]), {"resumo": texto, "resumo_em": _agora()})
        except Exception:  # noqa: BLE001 - sqlite3.Error não é OSError
            pass

    if background:
        threading.Thread(target=trabalho, name=f"mesa-resumo-run-{run.get('id')}", daemon=True).start()
    else:
        trabalho()
