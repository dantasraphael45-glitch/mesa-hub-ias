"""R3 + R7 · Prévia de vídeo/áudio/imagem com Range e galeria do que foi gerado.

Segurança: só serve arquivos de mídia que estejam dentro da pasta do usuário (HOME);
rejeita UNC (\\\\servidor\\pasta), '..' e qualquer extensão fora da lista.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from mesa import casa, config, recursos_db

TIPOS = {
    ".png": ("image/png", "imagem"),
    ".jpg": ("image/jpeg", "imagem"),
    ".jpeg": ("image/jpeg", "imagem"),
    ".webp": ("image/webp", "imagem"),
    ".gif": ("image/gif", "imagem"),
    ".mp4": ("video/mp4", "video"),
    ".m4v": ("video/mp4", "video"),
    ".mov": ("video/quicktime", "video"),
    ".webm": ("video/webm", "video"),
    ".mkv": ("video/x-matroska", "video"),
    ".mp3": ("audio/mpeg", "audio"),
    ".wav": ("audio/wav", "audio"),
    ".m4a": ("audio/mp4", "audio"),
    ".ogg": ("audio/ogg", "audio"),
    ".flac": ("audio/flac", "audio"),
}
CHUNK = 256 * 1024


def _local(raw: str) -> Path | None:
    """O arquivo dentro do HOME, ou None. casa.local_path confere o TEXTO antes de qualquer resolve(): caminho de
    rede ou de outro disco nunca chega a ser consultado (sem SMB, sem hash NTLM)."""
    home = Path.home()
    achado = casa.local_path(raw, inside=home)
    if achado is None:  # perfil atrás de junção ou nome curto: o caminho já resolvido também vale
        achado = casa.local_path(raw, inside=home.resolve())
    return achado


def validar(raw: str) -> Path:
    """Caminho de mídia seguro dentro do HOME, ou ValueError."""
    texto = str(raw or "").strip().strip('"')
    if not texto or "\0" in texto:
        raise ValueError("Arquivo não encontrado.")
    if texto.startswith(("\\\\", "//")):
        raise ValueError("Caminhos de rede não são aceitos.")
    alvo = _local(texto)
    if alvo is None or alvo.suffix.lower() not in TIPOS:
        raise ValueError("Arquivo não encontrado.")
    if not alvo.is_file():
        raise ValueError("Arquivo não encontrado.")
    return alvo


def info(raw: str) -> dict[str, Any]:
    try:
        alvo = validar(raw)
    except ValueError:
        return {"existe": False}
    return {"existe": True, "bytes": alvo.stat().st_size, "tipo": TIPOS[alvo.suffix.lower()][1], "nome": alvo.name}


def parse_range(header: str | None, tamanho: int):
    """None = sem Range (200 completo); (ini, fim) inclusivo; 'invalida' = 416."""
    if not header:
        return None
    m = re.fullmatch(r"\s*bytes=(\d*)-(\d*)\s*", header)
    if not m or (m.group(1) == "" and m.group(2) == ""):
        return "invalida"
    if tamanho <= 0:
        return "invalida"
    if m.group(1) == "":
        n = int(m.group(2))
        if n == 0:
            return "invalida"
        return (max(0, tamanho - n), tamanho - 1)
    ini = int(m.group(1))
    fim = int(m.group(2)) if m.group(2) else tamanho - 1
    if ini >= tamanho or fim < ini:
        return "invalida"
    return (ini, min(fim, tamanho - 1))


def servir(handler, raw: str, range_header: str | None) -> None:
    """Responde 200/206/416 direto no handler, em pedaços (não carrega o arquivo na memória)."""
    try:
        alvo = validar(raw)
    except ValueError:
        handler._json(404, {"error": "Arquivo não encontrado."})
        return
    tamanho = alvo.stat().st_size
    mime = TIPOS[alvo.suffix.lower()][0]
    faixa = parse_range(range_header, tamanho)
    if faixa == "invalida":
        handler.send_response(416)
        handler.send_header("Content-Range", f"bytes */{tamanho}")
        handler.send_header("Content-Length", "0")
        handler.cabecalhos_seguros()
        handler.end_headers()
        return
    ini, fim = (0, tamanho - 1) if faixa is None else faixa
    handler.send_response(200 if faixa is None else 206)
    handler.send_header("Content-Type", mime)
    handler.send_header("Accept-Ranges", "bytes")
    handler.send_header("Content-Length", str(max(0, fim - ini + 1)))
    if faixa is not None:
        handler.send_header("Content-Range", f"bytes {ini}-{fim}/{tamanho}")
    handler.cabecalhos_seguros()
    handler.end_headers()
    try:
        with alvo.open("rb") as arq:
            arq.seek(ini)
            falta = fim - ini + 1
            while falta > 0:
                bloco = arq.read(min(CHUNK, falta))
                if not bloco:
                    break
                handler.wfile.write(bloco)
                falta -= len(bloco)
    except (ConnectionError, OSError):
        handler.close_connection = True  # o navegador fechou (normal ao pular no vídeo)


def abrir_pasta(raw: str) -> dict[str, Any]:
    alvo = validar(raw)
    if os.name == "nt":
        subprocess.Popen(["explorer", f"/select,{alvo}"])  # noqa: S603,S607 - abre a pasta com o arquivo marcado
    else:
        os.startfile(alvo.parent)  # type: ignore[attr-defined]  # pragma: no cover
    return {"ok": True, "pasta": str(alvo.parent)}


# ---------- galeria ----------


def _runs(limite: int = 500) -> list[sqlite3.Row]:
    caminho = recursos_db.db_path()
    if not caminho.is_file():
        return []
    c = sqlite3.connect(f"file:{caminho.as_posix()}?mode=ro", uri=True, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        return c.execute("SELECT id, created_at, prompt, payload FROM runs ORDER BY id DESC LIMIT ?", (limite,)).fetchall()
    except sqlite3.Error:
        return []
    finally:
        c.close()


def _caminhos_do_payload(payload: Any) -> list[tuple[str, str]]:
    """(caminho, provider) de tudo que o inventário e as imagens do run citam."""
    achados: list[tuple[str, str]] = []

    def visita(obj: Any, provider: str = "") -> None:
        if isinstance(obj, dict):
            prov = str(obj.get("provider") or provider)
            inv = obj.get("inventario")
            for bloco in (inv, obj if "imagens" in obj else None):
                if isinstance(bloco, dict):
                    for chave in ("imagens", "arquivos"):
                        for item in bloco.get(chave) or []:
                            if isinstance(item, str):
                                achados.append((item, prov))
            for valor in obj.values():
                if isinstance(valor, (dict, list)):
                    visita(valor, prov)
        elif isinstance(obj, list):
            for item in obj:
                visita(item, provider)

    visita(payload)
    return achados


def _mtime_dia(ts: float) -> str:
    return datetime.fromtimestamp(ts).date().isoformat()


def galeria(tipo: str = "", de: str = "", ate: str = "", q: str = "", limite: int = 300) -> dict[str, Any]:
    for valor in (de, ate):
        if valor:
            try:
                date.fromisoformat(valor)
            except ValueError as exc:
                raise ValueError("Data inválida. Use AAAA-MM-DD.") from exc
    if tipo and tipo not in {"imagem", "video", "audio"}:
        raise ValueError("Tipo inválido.")
    itens: dict[str, dict[str, Any]] = {}

    def adiciona(caminho: str, provider: str = "", run: sqlite3.Row | None = None) -> None:
        ext = Path(caminho).suffix.lower()
        if ext not in TIPOS:
            return
        if caminho.startswith("~"):
            caminho = str(Path.home()) + caminho[1:]
        if not re.match(r"[A-Za-z]:[\\/]", caminho):
            return  # rede, relativo ou dispositivo: nem entra na lista
        local = _local(caminho)
        # Fora do HOME (ou recusado) aparece como "não existe", sem tocar no disco.
        chave = os.path.normcase(str(local) if local is not None else os.path.normpath(caminho))
        atual = itens.get(chave)
        if atual is not None:
            if run is not None and atual["run_id"] is None:
                atual.update(run_id=run["id"], prompt=str(run["prompt"] or "")[:160], provider=provider)
            return
        existe = False
        mtime = 0.0
        tamanho = 0
        try:
            validar(chave)
            st = Path(chave).stat()
            existe, mtime, tamanho = True, st.st_mtime, st.st_size
        except (ValueError, OSError):
            pass
        if not mtime and run is not None:
            try:
                mtime = datetime.fromisoformat(str(run["created_at"]).replace("Z", "+00:00")).timestamp()
            except ValueError:
                mtime = 0.0
        itens[chave] = {
            "path": str(Path(caminho)),
            "nome": Path(caminho).name,
            "tipo": TIPOS[ext][1],
            "existe": existe,
            "bytes": tamanho,
            "dia": _mtime_dia(mtime) if mtime else "",
            "mtime": mtime,
            "run_id": run["id"] if run is not None else None,
            "prompt": str(run["prompt"] or "")[:160] if run is not None else "",
            "provider": provider,
            "url": f"/api/midia?path={quote(chave)}" if existe else "",
        }

    pasta = config.WEB / "geradas"
    if pasta.is_dir():
        for arq in pasta.iterdir():
            if arq.is_file():
                adiciona(str(arq))
    for run in _runs():
        try:
            payload = json.loads(run["payload"])
        except ValueError:
            continue
        for caminho, provider in _caminhos_do_payload(payload):
            adiciona(caminho, provider, run)
        # imagens publicadas como /geradas/<nome>.png ligam o arquivo ao pedido
        for m in re.finditer(r"/geradas/([a-f0-9]{32}\.(?:png|jpe?g|webp|gif))", run["payload"]):
            adiciona(str(pasta / m.group(1)), "", run)

    lista = list(itens.values())
    termo = q.strip().lower()
    saida = []
    for item in lista:
        if tipo and item["tipo"] != tipo:
            continue
        if de and (not item["dia"] or item["dia"] < de):
            continue
        if ate and (not item["dia"] or item["dia"] > ate):
            continue
        if termo and termo not in (item["prompt"] + " " + item["nome"]).lower():
            continue
        saida.append(item)
    saida.sort(key=lambda item: item["mtime"], reverse=True)
    return {"total": len(saida), "itens": saida[: max(1, min(int(limite), 1000))]}
