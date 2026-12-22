"""R1 · Uso e custo: soma cost_usd por dia e por IA a partir do histórico (somente leitura dos runs).

O Claude devolve custo; o Codex não, então para ele contamos pedidos e tempo.
Os runs novos entram sozinhos: a soma é feita na hora sobre a tabela runs.
"""

from __future__ import annotations

import json
import sqlite3
import time
from datetime import date, datetime, timedelta
from typing import Any, Iterator

from mesa import recursos_db

PADRAO_TETO = {"usd": 0.0, "avisar_em": 0.8}
_cache: dict[tuple, tuple[float, dict]] = {}
CACHE_S = 20


def teto() -> dict[str, Any]:
    atual = recursos_db.cfg_get("teto_diario", None)
    base = dict(PADRAO_TETO)
    if isinstance(atual, dict):
        try:
            base["usd"] = max(0.0, float(atual.get("usd") or 0))
        except (TypeError, ValueError):
            pass
    return base


def salvar_teto(usd) -> dict[str, Any]:
    try:
        valor = float(str(usd).replace(",", ".")) if str(usd).strip() else 0.0
    except ValueError as exc:
        raise ValueError("Teto inválido. Use um número em dólares, ex.: 2.50 (0 desliga).") from exc
    if valor < 0 or valor > 100000 or valor != valor:
        raise ValueError("Teto fora do intervalo (0 a 100000).")
    recursos_db.cfg_set("teto_diario", {"usd": round(valor, 4)})
    _cache.clear()
    return teto()


def respostas(payload: Any) -> Iterator[dict]:
    """Percorre o payload e devolve cada resposta de IA (dict com provider + ok + ms/custo), sem repetir."""
    if isinstance(payload, dict):
        if "provider" in payload and "ok" in payload and ("ms" in payload or "cost_usd" in payload):
            yield payload
            return
        for chave, valor in payload.items():
            if chave in ("inventario", "inventario_extra"):
                continue
            yield from respostas(valor)
    elif isinstance(payload, list):
        for item in payload:
            yield from respostas(item)


def _dia_local(created_at: str) -> str | None:
    try:
        quando = datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
    except ValueError:
        return None
    if quando.tzinfo is not None:
        quando = quando.astimezone()
    return quando.date().isoformat()


def _runs_desde(desde_iso: str) -> list[sqlite3.Row]:
    caminho = recursos_db.db_path()
    if not caminho.is_file():
        return []
    c = sqlite3.connect(f"file:{caminho.as_posix()}?mode=ro", uri=True, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        return c.execute(
            "SELECT id, created_at, op, prompt, payload FROM runs WHERE created_at >= ? ORDER BY id",
            (desde_iso,),
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        c.close()


def _vazio() -> dict:
    return {"custo": 0.0, "pedidos": 0, "ms": 0, "falhas": 0}


def _soma(alvo: dict, custo: float, ms: int, ok: bool) -> None:
    alvo["custo"] = round(alvo["custo"] + custo, 6)
    alvo["pedidos"] += 1
    alvo["ms"] += ms
    if not ok:
        alvo["falhas"] += 1


def _junta(alvo: dict, outro: dict) -> None:
    alvo["custo"] = round(alvo["custo"] + outro["custo"], 6)
    for campo in ("pedidos", "ms", "falhas"):
        alvo[campo] += outro[campo]


def resumo(dias: int = 14, hoje: date | None = None) -> dict[str, Any]:
    dias = max(1, min(int(dias), 90))
    hoje = hoje or date.today()
    inicio = hoje - timedelta(days=dias - 1)
    try:
        marca = recursos_db.db_path().stat()
        marca = (marca.st_mtime_ns, marca.st_size)
    except OSError:
        marca = (0, 0)
    chave = (str(recursos_db.db_path()), marca, dias, hoje.isoformat(), teto()["usd"])
    agora = time.time()
    em_cache = _cache.get(chave)
    if em_cache and agora - em_cache[0] < CACHE_S:
        return em_cache[1]

    # Um dia a mais para trás: created_at é UTC e o dia é local.
    corte = (datetime.combine(inicio, datetime.min.time()) - timedelta(days=1)).isoformat()
    por_dia: dict[str, dict] = {}
    maiores: list[dict] = []
    por_projeto = {}
    for row in _runs_desde(corte):
        dia = _dia_local(row["created_at"])
        if dia is None or dia < inicio.isoformat() or dia > hoje.isoformat():
            continue
        try:
            payload = json.loads(row["payload"])
        except ValueError:
            continue
        pid = str(payload.get("projeto_id") or 0) if isinstance(payload, dict) else "0"
        for resp in respostas(payload):
            ia = str(resp.get("provider") or "outra")
            custo = resp.get("cost_usd")
            custo = float(custo) if isinstance(custo, (int, float)) and not isinstance(custo, bool) else 0.0
            ms = resp.get("ms")
            ms = int(ms) if isinstance(ms, (int, float)) and not isinstance(ms, bool) else 0
            bloco = por_dia.setdefault(dia, {"total": _vazio(), "por_ia": {}})
            _soma(por_projeto.setdefault(pid, _vazio()), custo, ms, bool(resp.get("ok")))
            _soma(bloco["total"], custo, ms, bool(resp.get("ok")))
            _soma(bloco["por_ia"].setdefault(ia, _vazio()), custo, ms, bool(resp.get("ok")))
            if custo > 0:
                maiores.append(
                    {
                        "run_id": row["id"],
                        "dia": dia,
                        "provider": ia,
                        "model": str(resp.get("model") or ""),
                        "custo": round(custo, 6),
                        "ms": ms,
                        "prompt": str(row["prompt"] or "")[:140],
                    }
                )

    lista = []
    por_ia_periodo: dict[str, dict] = {}
    por_ia_7: dict[str, dict] = {}
    total_7 = _vazio()
    for n in range(dias):
        dia = (inicio + timedelta(days=n)).isoformat()
        bloco = por_dia.get(dia, {"total": _vazio(), "por_ia": {}})
        lista.append({"dia": dia, **bloco["total"], "por_ia": bloco["por_ia"]})
        ultimos_7 = (hoje - date.fromisoformat(dia)).days < 7
        for ia, dados in bloco["por_ia"].items():
            _junta(por_ia_periodo.setdefault(ia, _vazio()), dados)
            if ultimos_7:
                _junta(por_ia_7.setdefault(ia, _vazio()), dados)
        if ultimos_7:
            _junta(total_7, bloco["total"])

    bloco_hoje = por_dia.get(hoje.isoformat(), {"total": _vazio(), "por_ia": {}})
    limite = teto()
    gasto = bloco_hoje["total"]["custo"]
    nivel, aviso = "ok", ""
    if limite["usd"] > 0:
        razao = gasto / limite["usd"]
        if razao >= 1:
            nivel = "estourou"
            aviso = f"Você passou do teto de hoje: US$ {gasto:.2f} de US$ {limite['usd']:.2f}. Nada foi bloqueado."
        elif razao >= limite["avisar_em"]:
            nivel = "perto"
            aviso = f"Perto do teto de hoje: US$ {gasto:.2f} de US$ {limite['usd']:.2f}. Que tal Haiku ou Sonnet no médio?"
    maiores.sort(key=lambda item: item["custo"], reverse=True)
    resultado = {
        "hoje": {"dia": hoje.isoformat(), **bloco_hoje["total"], "por_ia": bloco_hoje["por_ia"]},
        "sete_dias": {**total_7, "por_ia": por_ia_7},
        "periodo": {"dias": dias, "por_ia": por_ia_periodo, "por_projeto": por_projeto},
        "dias": lista,
        "maiores": maiores[:10],
        "teto": {**limite, "gasto_hoje": round(gasto, 6), "nivel": nivel, "aviso": aviso},
        "nota": "O Codex não informa custo: aparece só a contagem de pedidos e o tempo.",
    }
    _cache[chave] = (agora, resultado)
    return resultado
