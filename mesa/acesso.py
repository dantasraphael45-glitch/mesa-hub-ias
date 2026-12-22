"""Quem pode abrir a tela: só quem prova que é o mesmo usuário do Windows que roda a Mesa.

O abrir.py sorteia um bilhete, grava o sha256 dele em %LOCALAPPDATA%\\Mesa\\entrada (pasta que as outras contas não leem
nem gravam) e abre a janela em /entrar#<bilhete>. A página tira o bilhete do endereço e o manda por POST; o servidor
confere o arquivo, apaga (uso único) e só então entrega o cookie. O bilhete vai depois do `#`, que o navegador não manda
ao servidor: não aparece em log. No disco fica só o hash.

Limites conhecidos:
- o bilhete passa pela linha de comando do navegador. No Windows, outra conta comum não lê a linha de comando dos seus
  processos; administradores e programas da SUA conta leem. Ele vale 3 minutos e uma vez só;
- um programa rodando na sua conta pode fazer o mesmo que o abrir.py. Isto separa contas, não programas da mesma conta;
- o navegador manda cookies de 127.0.0.1 para qualquer porta: um servidor local de outra pessoa que você visite pode
  ler o cookie da Mesa.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

VALE_S = 180
_BILHETE_RE = re.compile(r"[A-Za-z0-9_-]{43}")

_uso = threading.Lock()


def pasta() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "Mesa" / "entrada"


def _arquivo(bilhete: str) -> Path:
    return pasta() / (hashlib.sha256(bilhete.encode("ascii")).hexdigest() + ".json")


def _limpar_vencidos() -> None:
    try:
        antigos = list(pasta().glob("*.json"))
    except OSError:
        return
    for item in antigos:
        try:
            if time.time() - item.stat().st_mtime > VALE_S:
                item.unlink()
        except OSError:
            pass


def criar_bilhete(port: int) -> str:
    """Bilhete novo para a Mesa desta porta. Levanta OSError se a pasta do usuário não aceitar gravação."""
    pasta().mkdir(parents=True, exist_ok=True)
    _limpar_vencidos()
    bilhete = secrets.token_urlsafe(32)
    with _arquivo(bilhete).open("x", encoding="utf-8") as handle:
        json.dump({"porta": int(port), "ate": time.time() + VALE_S}, handle)
    return bilhete


def usar_bilhete(bilhete, port: int) -> bool:
    """True uma única vez por bilhete válido. Consumir é apagar o arquivo; a trava é necessária porque no Windows dois
    unlink() simultâneos do mesmo arquivo podem dar certo os dois (e só o servidor desta porta aceita o bilhete)."""
    if not isinstance(bilhete, str) or not _BILHETE_RE.fullmatch(bilhete):
        return False
    arquivo = _arquivo(bilhete)
    try:
        with _uso:
            dados = json.loads(arquivo.read_text(encoding="utf-8"))
            arquivo.unlink()
        falta = float(dados["ate"]) - time.time()
        return dados["porta"] == port and 0 < falta <= VALE_S + 5
    except (OSError, ValueError, TypeError, KeyError):
        return False


# ---------- páginas (ficam aqui, e não em web/, porque fazem parte da proteção) ----------

_PAGINA = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Mesa</title>
<style>
body {{ font: 16px/1.5 "Segoe UI", system-ui, sans-serif; background: #f6f5f2; color: #1f1f1d; margin: 0;
  min-height: 100vh; display: grid; place-items: center; }}
main {{ max-width: 34rem; padding: 2rem; }}
h1 {{ font-size: 1.35rem; margin: 0 0 .75rem; }}
code {{ background: #e7e5df; padding: .1rem .35rem; border-radius: 4px; }}
a {{ color: #1c5d99; }}
@media (prefers-color-scheme: dark) {{ body {{ background: #1c1c1a; color: #ecebe6; }} code {{ background: #33332f; }}
  a {{ color: #8fc1ee; }} }}
</style>
</head>
<body><main>{corpo}</main>{script}</body>
</html>
"""

_COMO_ABRIR = (
    "<p>Abra a Mesa pelo atalho da área de trabalho ou rode <code>py -3 abrir.py{porta}</code> na pasta do projeto. "
    "Isso garante que só a sua conta do Windows entra aqui.</p>"
)


def _como_abrir(port: int) -> str:
    return _COMO_ABRIR.format(porta="" if port == 8787 else f" --port {int(port)}")


def pagina_fechada(port: int) -> str:
    corpo = (
        "<h1>Abra a Mesa pelo abrir.py</h1>"
        "<p>Esta janela ainda não tem acesso, ou a Mesa foi reiniciada.</p>"
        f'{_como_abrir(port)}<p>Já abriu? <a href="/">Tentar de novo nesta janela</a>.</p>'
    )
    return _PAGINA.format(corpo=corpo, script="")


def pagina_entrar(port: int) -> str:
    corpo = (
        '<h1 id="titulo" role="status">Abrindo a Mesa…</h1>'
        f'<div id="ajuda" hidden><p>Este acesso já foi usado ou venceu.</p>{_como_abrir(port)}</div>'
        f"<noscript>{_como_abrir(port)}</noscript>"
    )
    return _PAGINA.format(corpo=corpo, script='<script src="/entrar.js"></script>')


JS_ENTRAR = """"use strict";
async function entrar() {
  const bilhete = location.hash.slice(1);
  history.replaceState(null, "", "/entrar"); // o segredo sai do endereço antes de qualquer outra coisa
  try {
    const resposta = await fetch("/api/entrar", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ bilhete }),
    });
    if (resposta.ok) {
      location.replace("/");
      return;
    }
  } catch (erro) {
    // sem conexão: cai na ajuda abaixo
  }
  document.getElementById("titulo").textContent = "Não deu para abrir a Mesa";
  document.getElementById("ajuda").hidden = false;
}
// Bilhete novo numa janela que já está em /entrar: mudar só o # não recarrega a página.
addEventListener("hashchange", () => location.hash.length > 1 && entrar());
entrar();
"""
