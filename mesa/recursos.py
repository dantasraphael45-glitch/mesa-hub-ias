"""Rotas dos recursos extras (R1 uso, R2 modelos, R3/R7 mídia e galeria, R11 manutenção).

server.py chama tratar_get / tratar_post dentro do bloco `# --- recursos ---`; a autenticação,
o Host e o Origin são os mesmos das demais rotas /api/*.
"""

from __future__ import annotations

import threading

from mesa import manutencao, midia, modelos, uso

STATIC = {
    "/projetos.js": ("projetos.js", "text/javascript; charset=utf-8"),
    "/fila-ias.js": ("fila-ias.js", "text/javascript; charset=utf-8"),
    "/recursos.js": ("recursos.js", "text/javascript; charset=utf-8"),
    "/recursos.css": ("recursos.css", "text/css; charset=utf-8"),
    "/tema.js": ("tema.js", "text/javascript; charset=utf-8"),
    "/mesa-ui.js": ("mesa-ui.js", "text/javascript; charset=utf-8"),
}
_backup_lock = threading.Lock()
_backup_tentado: set[str] = set()


def _backup_uma_vez_por_dia() -> None:
    """Primeira abertura do dia: copia o banco em segundo plano (barato, e só roda 1x por dia/processo)."""
    from datetime import date

    hoje = date.today().isoformat()
    with _backup_lock:
        if hoje in _backup_tentado:
            return
        _backup_tentado.add(hoje)
    threading.Thread(target=manutencao.backup_do_dia, daemon=True).start()


def tratar_get(handler, path: str, arg) -> bool:
    """True se a rota é dos recursos (e já respondeu)."""
    if path == "/api/midia":
        if arg("info"):
            handler._json(200, midia.info(arg("path")))
        else:
            midia.servir(handler, arg("path"), handler.headers.get("Range"))
        return True
    if path == "/api/uso":
        try:
            dias = int(arg("dias", "14"))
        except ValueError:
            dias = 14
        handler._json(200, uso.resumo(dias))
        return True
    if path == "/api/modelos-pedido":
        handler._json(200, {"modelos": modelos.listar()})
        return True
    if path == "/api/galeria":
        handler._json(200, midia.galeria(arg("tipo"), arg("de"), arg("ate"), arg("q")))
        return True
    if path == "/api/manutencao":
        _backup_uma_vez_por_dia()
        handler._json(200, manutencao.status())
        return True
    return False


def tratar_post(path: str, data: dict):
    """Dict de resposta, ou None se a rota não é dos recursos. KeyError/ValueError viram 404/400 no servidor."""
    if path == "/api/uso/teto":
        return {"teto": uso.salvar_teto(data.get("usd"))}
    if path == "/api/modelos-pedido/salvar":
        return {"modelo": modelos.salvar(data)}
    if path == "/api/modelos-pedido/apagar":
        if not modelos.apagar(data.get("id")):
            raise KeyError(data.get("id"))
        return {"ok": True}
    if path == "/api/galeria/abrir":
        return midia.abrir_pasta(str(data.get("path") or ""))
    if path == "/api/manutencao/backup":
        return manutencao.backup(forcar=True)
    if path == "/api/manutencao/dias":
        return {"dias": manutencao.salvar_dias(data.get("dias"))}
    if path == "/api/manutencao/limpar":
        return manutencao.limpar(
            data.get("dias"), data.get("esperado_bytes"), data.get("esperado_arquivos"), data.get("confirmar") is True
        )
    return None
