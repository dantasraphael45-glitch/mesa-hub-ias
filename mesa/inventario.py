"""Inventário do que uma IA produziu: arquivos, imagens e o último texto.

Serve para a Mesa LEMBRAR: numa continuação (real ou texto), o prompt diz o que já existe e pede
para não refazer. Também recupera trabalho de tentativas que foram cortadas (timeout, cancelar,
Mesa reiniciada), inclusive de runs antigos sem sessão salva (por janela de horário).
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from mesa import config, providers, store

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
_PATH_RE = re.compile(r"[A-Za-z]:[\\/][^\s\"'<>|*?`]+\.[A-Za-z0-9]{1,6}")
_PATCH_RE = re.compile(r"\*\*\* (?:Add|Update) File: ([^\r\n]+)")
_WRITE_TOOLS = {"write", "edit", "multiedit", "notebookedit"}
MAX_ITENS = 60
_JANELA_FOLGA_S = 90


def _home() -> Path:
    return Path.home()


def _images_root() -> Path:
    return _home() / ".codex" / "generated_images"


def _stamp(value) -> float:
    if not value:
        return 0.0
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _unicos(items) -> list[str]:
    return list(dict.fromkeys(str(item).strip().rstrip(".,;:)") for item in items if str(item).strip()))[:MAX_ITENS]


def codex_rollout(thread_id: str | None) -> Path | None:
    # Só UUID: id como "--last" ou com curingas de glob não vira busca/argumento (G8).
    if not thread_id or not re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", str(thread_id)):
        return None
    root = _home() / ".codex" / "sessions"
    if not root.is_dir():
        return None
    for path in root.glob(f"*/*/*/rollout-*-{thread_id}.jsonl"):
        return path
    return None


def codex_rollout_events(thread_id: str | None, since: float = 0.0) -> list[dict]:
    """Passos do Codex gravados na thread (rollout), desde `since`."""
    path = codex_rollout(thread_id)
    if not path:
        return []
    events: list[dict] = []
    try:
        handle = path.open(encoding="utf-8", errors="replace")
    except OSError:
        return []
    with handle:
        for raw in handle:
            if '"response_item"' not in raw[:200]:
                continue
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if since and _stamp(obj.get("timestamp")) + 1 < since:
                continue
            payload = obj.get("payload") or {}
            kind = payload.get("type")
            if kind == "message" and payload.get("role") == "assistant":
                for block in payload.get("content") or []:
                    if isinstance(block, dict) and block.get("text"):
                        events.append({"tipo": "texto", "texto": str(block["text"]).strip()})
            elif kind in {"custom_tool_call", "function_call"}:
                entrada = str(payload.get("input") or payload.get("arguments") or "")
                for found in _PATCH_RE.findall(entrada):
                    events.append({"tipo": "arquivo", "nome": "patch", "alvo": found.strip()})
                events.append({"tipo": "ferramenta", "nome": str(payload.get("name") or kind), "alvo": " ".join(entrada.split())[:160]})
    return events


def imagens_thread(thread_id: str | None, since: float = 0.0, until: float | None = None) -> list[str]:
    if not thread_id:
        return []
    folder = _images_root() / thread_id
    return _imagens_em(folder, since, until)


def _imagens_em(folder: Path, since: float, until: float | None) -> list[str]:
    if not folder.is_dir():
        return []
    found = []
    for path in folder.rglob("*"):
        if path.suffix.lower() not in IMAGE_EXT or not path.is_file():
            continue
        mtime = path.stat().st_mtime
        if since and mtime + 2 < since:
            continue
        if until and mtime > until + 2:
            continue
        found.append((mtime, str(path)))
    found.sort()
    return [path for _, path in found][:MAX_ITENS]


def montar(output: dict[str, Any], since: float = 0.0, until: float | None = None) -> dict[str, Any]:
    """Inventário de uma resposta: o que existe de verdade no disco/sessão desde `since`."""
    provider = output.get("provider")
    session = str(output.get("session_id") or "") or None
    arquivos: list[str] = []
    imagens: list[str] = []
    texto = ""
    if provider == "claude" and session:
        for passo in providers.claude_session_events(session, since):
            if passo["tipo"] == "texto":
                texto = passo["texto"]
            elif str(passo.get("nome") or "").lower() in _WRITE_TOOLS and passo.get("alvo"):
                arquivos.append(passo["alvo"])
    elif provider == "codex" and session:
        for passo in codex_rollout_events(session, since):
            if passo["tipo"] == "texto":
                texto = passo["texto"]
            elif passo["tipo"] == "arquivo":
                arquivos.append(passo["alvo"])
        imagens = imagens_thread(session, since, until)
    corpo = str(output.get("text") or "")
    for path in _PATH_RE.findall(corpo):
        if Path(path).suffix.lower() in IMAGE_EXT:
            imagens.append(path)
        else:
            arquivos.append(path)
    imagens = [path for path in _unicos(imagens) if Path(path).is_file()]
    arquivos = [path for path in _unicos(arquivos) if path not in imagens]
    return {"arquivos": arquivos, "imagens": imagens, "texto": (texto or corpo)[-1500:]}


def vazio(inv: dict | None) -> bool:
    return not inv or not (inv.get("arquivos") or inv.get("imagens"))


# ---------- backfill: runs antigos sem inventário ----------


def backfill(runs: list[dict]) -> list[dict]:
    """Respostas do Codex sem inventário: procura imagens geradas na janela de horário daquela resposta.

    A pasta generated_images/<thread_id> tem o id da conversa; se a resposta não tinha sessão salva e essa
    conversa existe, ela passa a ter (aí "Continuar de onde parou" retoma a conversa real)."""
    root = _images_root()
    pastas = [folder for folder in root.iterdir() if folder.is_dir()] if root.is_dir() else []
    for run in runs:
        mudou = False
        fim = _stamp(run.get("created_at"))
        outputs = run.get("outputs") or []
        for output in outputs:
            if not isinstance(output, dict) or output.get("provider") != "codex" or "inventario" in output:
                continue
            ms = int(output.get("ms") or 0)
            inicio = fim - ms / 1000 - _JANELA_FOLGA_S if fim else 0
            inv = montar(output, inicio, fim + _JANELA_FOLGA_S if fim else None) if output.get("session_id") else None
            if vazio(inv) and fim:
                achadas: list[str] = []
                dono = None
                for folder in pastas:
                    if output.get("session_id") and folder.name != output.get("session_id"):
                        continue
                    imgs = _imagens_em(folder, inicio, fim + _JANELA_FOLGA_S)
                    if imgs:
                        achadas.extend(imgs)
                        dono = dono or folder.name
                if achadas:
                    inv = inv or {"arquivos": [], "imagens": [], "texto": ""}
                    inv["imagens"] = _unicos(inv.get("imagens", []) + achadas)
                    inv["origem"] = "horario"
                    if not output.get("session_id") and dono and codex_rollout(dono):
                        output["session_id"] = dono
                        output["cwd"] = str(config.pasta_trabalho(_home()))
                        output["session_origem"] = "horario"
            output["inventario"] = inv or {"arquivos": [], "imagens": [], "texto": ""}
            mudou = True
        if mudou and run.get("id") is not None:
            try:
                store.update_run(int(run["id"]), {"outputs": outputs})
            except (OSError, ValueError):
                pass
    return runs


def _rollout_meta(thread_id: str) -> dict:
    path = codex_rollout(thread_id)
    if not path:
        return {}
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            first = json.loads(handle.readline() or "{}")
    except (OSError, ValueError):
        return {}
    return first.get("payload") or {} if isinstance(first, dict) else {}


def backfill_fio(runs: list[dict]) -> list[dict]:
    """Tentativas perdidas do fio: conversas do Codex abertas PELA MESA (codex exec na pasta de trabalho)
    durante o fio, com imagens, que nenhuma resposta guardou (ex.: run apagado ou cortado antes de salvar).
    Ficam no run que abriu o fio como `inventario_extra`, para a continuação lembrar delas."""
    if not runs:
        return runs
    raiz = runs[0]
    if raiz.get("inventario_extra_ok"):
        return runs
    inicio = _stamp(raiz.get("created_at")) - 60
    fim = max(_stamp(run.get("created_at")) for run in runs) + _JANELA_FOLGA_S
    usados = {str(o.get("session_id")) for run in runs for o in run.get("outputs") or [] if isinstance(o, dict) and o.get("session_id")}
    root = _images_root()
    extra = []
    if inicio > 0 and root.is_dir():
        trabalho = str(config.pasta_trabalho(_home())).lower()
        for folder in root.iterdir():
            if not folder.is_dir() or folder.name in usados:
                continue
            imgs = _imagens_em(folder, inicio, fim)
            if not imgs:
                continue
            meta = _rollout_meta(folder.name)
            if meta.get("originator") != "codex_exec" or str(meta.get("cwd") or "").lower() != trabalho:
                continue
            extra.append({"session_id": folder.name, "imagens": imgs, "origem": "horario"})
    raiz["inventario_extra"] = extra
    raiz["inventario_extra_ok"] = True
    if raiz.get("id") is not None:
        try:
            store.update_run(int(raiz["id"]), {"inventario_extra": extra, "inventario_extra_ok": True})
        except (OSError, ValueError):
            pass
    return runs


# ---------- o que vai no prompt de continuação ----------


def ja_feito(runs: list[dict]) -> str:
    """Bloco "Já feito (NÃO refaça)" para qualquer continuação. Vazio quando não há nada a lembrar."""
    arquivos: list[str] = []
    imagens: list[str] = []
    resumo = ""
    for run in runs:
        if run.get("resumo"):
            resumo = str(run["resumo"])
        for extra in run.get("inventario_extra") or []:
            imagens.extend(extra.get("imagens") or [])
        for output in run.get("outputs") or []:
            inv = output.get("inventario") if isinstance(output, dict) else None
            if not inv:
                continue
            arquivos.extend(inv.get("arquivos") or [])
            imagens.extend(inv.get("imagens") or [])
    arquivos, imagens = _unicos(arquivos), _unicos(imagens)
    if not (arquivos or imagens or resumo):
        return ""
    partes = ["Já feito nas tentativas anteriores (NÃO refaça):"]
    if imagens:
        partes.append(
            f"Imagens que JÁ EXISTEM ({len(imagens)}) — reutilize/anexe estas e gere só as que faltam:\n"
            + "\n".join(f"- {path}" for path in imagens)
        )
    if arquivos:
        partes.append(
            "Arquivos já criados/alterados (não reescreva nem recrie; só abra se precisar de algo deles):\n"
            + "\n".join(f"- {path}" for path in arquivos)
        )
    if resumo:
        partes.append(f"Resumo do andamento:\n{resumo}")
    partes.append("Continue só o que falta.")
    return "\n\n".join(partes)
