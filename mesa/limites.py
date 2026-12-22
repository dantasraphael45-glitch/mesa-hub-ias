"""Limite de uso por IA: quando ela avisou e quando volta. Fica em data/limites.json e sai em /api/status."""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime
from typing import Any

from mesa import config

# Aviso sem horário de volta: vale até a IA responder de novo ou até este tempo passar.
SEM_HORARIO_S = 5 * 3600
RITMO_S = 600  # "muitos pedidos agora" (429) passa em minutos
_SOBRECARGA = re.compile(r"overload|\b529\b", re.I)  # servidor cheio não é limite da conta
_COTA = re.compile(r"usage limit|hit your|limit reached|quota|credits|(?:hour|weekly|daily) limit|limite|cota", re.I)
_MODELO = re.compile(r"\b(opus|sonnet|haiku|fable)\b[\w\s-]{0,20}\blimit", re.I)
_lock = threading.Lock()


def _path():
    return config.DATA / "limites.json"


def _ler() -> dict[str, Any]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _gravar(data: dict[str, Any]) -> None:
    config.ensure_dirs()
    tmp = _path().with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8", errors="replace")
    tmp.replace(_path())


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def _ts(iso) -> float | None:
    try:
        return datetime.fromisoformat(str(iso)).timestamp()
    except (ValueError, OSError, OverflowError):
        return None


def anotar(reply, inicio: float, limite: dict | None) -> None:
    """Chamado a cada resposta: guarda o limite avisado, ou marca que a IA voltou. Nunca derruba o trabalho."""
    try:
        if limite:
            texto = " ".join((reply.error or reply.text or "").split())
            if _SOBRECARGA.search(texto):
                return
            modelo = _MODELO.search(texto)
            entrada = {
                "informado_em": _iso(time.time()),
                "libera_em": limite.get("libera_em"),
                "mensagem": texto[:200],
                "modelo": modelo.group(1).lower() if modelo else None,
                "dura_s": SEM_HORARIO_S if _COTA.search(texto) else RITMO_S,
                "voltou": False,
            }
            with _lock:
                _gravar({**_ler(), reply.provider: entrada})
        elif reply.ok:
            with _lock:
                data = _ler()
                atual = data.get(reply.provider)
                if not isinstance(atual, dict) or atual.get("voltou"):
                    return
                if inicio <= (_ts(atual.get("informado_em")) or 0):
                    return  # já estava rodando quando o aviso chegou: não prova que o limite acabou
                if atual.get("modelo") and atual["modelo"] not in str(reply.model or "").lower():
                    return  # limite só do Opus: o Haiku responder não quer dizer que o Opus voltou
                atual["voltou"] = True
                _gravar(data)
    except Exception:  # noqa: BLE001
        pass


def estado(provider: str, agora: float | None = None) -> dict[str, Any] | None:
    """O último aviso de limite daquela IA, ou None se nunca houve."""
    item = _ler().get(provider)
    if not isinstance(item, dict) or _ts(item.get("informado_em")) is None:
        return None
    agora = time.time() if agora is None else agora
    volta = _ts(item["libera_em"]) if item.get("libera_em") else None
    dura = item.get("dura_s")
    fim = volta if volta is not None else _ts(item["informado_em"]) + (dura if isinstance(dura, (int, float)) else SEM_HORARIO_S)
    return {
        "ativo": not item.get("voltou") and agora < fim,
        "informado_em": item["informado_em"],
        "libera_em": item.get("libera_em") if volta is not None else None,
        "mensagem": str(item.get("mensagem") or ""),
        "modelo": item.get("modelo"),
    }
