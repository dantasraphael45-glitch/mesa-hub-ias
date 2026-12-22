"""R11 · Manutenção: backup diário do mesa.sqlite (guarda 7) e limpeza de arquivos velhos.

Padrão: AVISAR, nunca apagar sozinho. A limpeza só roda com confirmação, depois de mostrar
quantos arquivos e quantos bytes vão embora, e só dentro de web/geradas e data/clips.
"""

from __future__ import annotations

import os
import sqlite3
import threading
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

from mesa import config, recursos_db

MANTER_BACKUPS = 7
DIAS_PADRAO = 30
AVISO_BYTES = 200 * 1024 * 1024  # só incomoda a pessoa se o que é velho passar disso
_lock = threading.Lock()


def pasta_backups() -> Path:
    return config.DATA / "backups"


def _alvos() -> dict[str, Path]:
    return {"geradas": config.WEB / "geradas", "clips": config.DATA / "clips"}


def tamanho_humano(n: int) -> str:
    valor = float(n)
    for unidade in ("B", "KB", "MB", "GB"):
        if valor < 1024 or unidade == "GB":
            return f"{valor:.0f} {unidade}" if unidade == "B" else f"{valor:.1f} {unidade}"
        valor /= 1024
    return f"{n} B"


# ---------- backup ----------


def _lista_backups() -> list[dict[str, Any]]:
    pasta = pasta_backups()
    if not pasta.is_dir():
        return []
    itens = []
    for arq in pasta.glob("mesa-*.sqlite"):
        try:
            st = arq.stat()
        except OSError:
            continue
        itens.append({"nome": arq.name, "bytes": st.st_size, "em": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")})
    itens.sort(key=lambda item: item["nome"], reverse=True)
    return itens


def backup(forcar: bool = False, hoje: date | None = None) -> dict[str, Any]:
    """Cópia consistente (API de backup do sqlite, não cópia crua). Um por dia; mantém os 7 mais novos."""
    hoje = hoje or date.today()
    origem = recursos_db.db_path()
    if not origem.is_file():
        return {"feito": False, "motivo": "Ainda não há banco para copiar."}
    pasta = pasta_backups()
    destino = pasta / f"mesa-{hoje.isoformat()}.sqlite"
    with _lock:
        if destino.is_file() and not forcar:
            return {"feito": False, "motivo": "O backup de hoje já existe.", "arquivo": str(destino)}
        pasta.mkdir(parents=True, exist_ok=True)
        tmp = destino.with_suffix(".tmp")
        tmp.unlink(missing_ok=True)
        src = sqlite3.connect(f"file:{origem.as_posix()}?mode=ro", uri=True, timeout=10)
        dst = sqlite3.connect(tmp)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        os.replace(tmp, destino)
        for velho in _lista_backups()[MANTER_BACKUPS:]:
            (pasta / velho["nome"]).unlink(missing_ok=True)
    return {"feito": True, "arquivo": str(destino), "bytes": destino.stat().st_size}


def backup_do_dia() -> dict[str, Any]:
    try:
        return backup(False)
    except (OSError, sqlite3.Error) as exc:
        return {"feito": False, "motivo": f"Backup falhou: {exc}"}


# ---------- espaço e limpeza ----------


def dias_aviso() -> int:
    valor = recursos_db.cfg_get("limpeza_dias", DIAS_PADRAO)
    try:
        return max(1, min(int(valor), 3650))
    except (TypeError, ValueError):
        return DIAS_PADRAO


def salvar_dias(dias) -> int:
    try:
        n = int(dias)
    except (TypeError, ValueError) as exc:
        raise ValueError("Informe os dias como número inteiro.") from exc
    if n < 1 or n > 3650:
        raise ValueError("Use de 1 a 3650 dias.")
    recursos_db.cfg_set("limpeza_dias", n)
    return n


def _arquivos(pasta: Path) -> list[Path]:
    if not pasta.is_dir():
        return []
    achados = []
    for arq in pasta.iterdir():
        try:
            if arq.is_file() and not arq.is_symlink():
                achados.append(arq)
        except OSError:
            continue
    return achados


def candidatos(dias: int, agora: float | None = None) -> dict[str, Any]:
    """O que seria apagado: arquivos com mais de `dias` dias, por pasta."""
    limite = (agora if agora is not None else time.time()) - dias * 86400
    saida: dict[str, Any] = {}
    total_n = total_b = 0
    for nome, pasta in _alvos().items():
        todos = _arquivos(pasta)
        velhos = []
        tudo_b = 0
        for arq in todos:
            try:
                st = arq.stat()
            except OSError:
                continue
            tudo_b += st.st_size
            if st.st_mtime < limite:
                velhos.append({"nome": arq.name, "bytes": st.st_size, "em": datetime.fromtimestamp(st.st_mtime).date().isoformat()})
        velhos.sort(key=lambda item: item["em"])
        soma = sum(item["bytes"] for item in velhos)
        saida[nome] = {
            "pasta": str(pasta),
            "arquivos": len(todos),
            "bytes": tudo_b,
            "velhos": len(velhos),
            "velhos_bytes": soma,
            "amostra": velhos[:30],
        }
        total_n += len(velhos)
        total_b += soma
    return {"dias": dias, "pastas": saida, "total_arquivos": total_n, "total_bytes": total_b, "total_humano": tamanho_humano(total_b)}


def status() -> dict[str, Any]:
    dias = dias_aviso()
    cand = candidatos(dias)
    backups = _lista_backups()
    aviso = ""
    if cand["total_bytes"] >= AVISO_BYTES:
        aviso = (
            f"Há {cand['total_arquivos']} arquivos com mais de {dias} dias ocupando {cand['total_humano']} "
            "(imagens geradas e clipes). Nada é apagado sozinho: use Limpar quando quiser."
        )
    log = config.DATA / "servidor.log"
    return {
        "backups": backups,
        "ultimo_backup": backups[0] if backups else None,
        "manter": MANTER_BACKUPS,
        "dias": dias,
        "limpeza": cand,
        "aviso": aviso,
        "log_bytes": log.stat().st_size if log.is_file() else 0,
    }


def limpar(dias, esperado_bytes, esperado_arquivos, confirmar: bool) -> dict[str, Any]:
    """Apaga o que passou de `dias`. Exige confirmação e que o total bata com o que a pessoa viu."""
    if confirmar is not True:
        raise ValueError("Falta a confirmação. Nada foi apagado.")
    try:
        dias = int(dias)
    except (TypeError, ValueError) as exc:
        raise ValueError("Informe os dias.") from exc
    if dias < 1:
        raise ValueError("Use pelo menos 1 dia.")
    cand = candidatos(dias)
    try:
        bate = int(esperado_bytes) == cand["total_bytes"] and int(esperado_arquivos) == cand["total_arquivos"]
    except (TypeError, ValueError):
        bate = False
    if not bate:
        raise ValueError("A lista mudou desde que você a viu. Abra o Limpar de novo para conferir o tamanho.")
    limite = time.time() - dias * 86400
    apagados = liberados = 0
    erros: list[str] = []
    for pasta in _alvos().values():
        base = pasta.resolve()
        for arq in _arquivos(pasta):
            try:
                if base not in arq.resolve().parents or arq.stat().st_mtime >= limite:
                    continue
                tamanho = arq.stat().st_size
                arq.unlink()
                apagados += 1
                liberados += tamanho
            except OSError as exc:
                erros.append(f"{arq.name}: {exc}")
    return {"apagados": apagados, "liberados": liberados, "liberados_humano": tamanho_humano(liberados), "erros": erros[:10]}
