"""Permissão do Claude nos pedidos de trabalho: "livre" ou "segura".

livre   sem confirmação, com o alcance do usuário do Windows (o comportamento de sempre).
segura  lê e edita só na pasta de trabalho, sem comandos, internet, plugins nem conectores. Quem aplica é a própria
        CLI: --restricted tira as ferramentas que executam, ignora settings/hooks do usuário e prende as de arquivo na
        pasta atual; --permission-prompts none nega na hora o que precisaria perguntar (`claude -p` não tem a quem).

A escolha fica em data/config.json (mesa.reserva). Enquanto a pessoa não escolhe, vale "segura". Cada pedido pode
mandar `permissao`, que só restringe. O Codex e o Grok não mudam com isto: o Codex segue no sandbox dele.
"""

from __future__ import annotations

import contextvars
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from mesa import config

MODOS = ("livre", "segura")
FERRAMENTAS = "Read,Edit,Write,Glob,Grep,NotebookEdit"
OPCOES = [
    {
        "id": "segura",
        "nome": "Segura",
        "descricao": "O Claude lê e edita só dentro da pasta de trabalho. Não roda comandos nem usa internet ou conectores.",
    },
    {
        "id": "livre",
        "nome": "Livre",
        "descricao": "O Claude age sem pedir confirmação, com o mesmo alcance do seu usuário do Windows.",
    },
]

# Modo do trabalho atual, fixado quando ele começa. Mudar a configuração para "livre" no meio não amplia quem já roda.
_ATUAL: contextvars.ContextVar[str | None] = contextvars.ContextVar("mesa_permissao", default=None)


def validar(valor) -> str | None:
    """None se não veio nada; "livre"/"segura"; qualquer outra coisa é recusada."""
    if valor is None or valor == "":
        return None
    texto = valor.strip().lower() if isinstance(valor, str) else ""
    if texto not in MODOS:
        raise ValueError("Permissão inválida. Use livre ou segura.")
    return texto


def _teto() -> str:
    from mesa import reserva

    try:
        return "livre" if reserva.ler_config().get("permissao") == "livre" else "segura"
    except Exception:  # noqa: BLE001 - configuração ilegível nunca libera
        return "segura"


def efetiva(pedido=None) -> str:
    """O modo que vale agora: o mais restrito entre a configuração, o trabalho atual e o `pedido`."""
    escolha = validar(pedido)
    teto = _teto()
    if escolha == "livre" and teto != "livre":
        raise ValueError("Este pedido não pode ser livre: a permissão do Claude nas configurações é a segura.")
    return "segura" if "segura" in (teto, escolha, _ATUAL.get()) else "livre"


@contextmanager
def usar(modo: str | None) -> Iterator[None]:
    """Fixa o modo para tudo que rodar aqui dentro (as threads do pool levam junto pelo copy_context)."""
    token = _ATUAL.set(validar(modo))
    try:
        yield
    finally:
        _ATUAL.reset(token)


# ---------- regras que vão para a CLI no modo seguro ----------


def _regra(pasta: Path) -> str:
    """Caminho no formato das regras do Claude (//c/pasta). Tudo que seria curinga ou sinal na regra vira `*`:
    com "Mesa (1) [x]" escrito ao pé da letra a regra não casa e a proteção some; com `*` ela só fica mais larga."""
    texto = str(pasta).replace("\\", "/")
    return "//" + texto[0].lower() + re.sub(r"\*+", "*", re.sub(r"[^A-Za-z0-9_\-. /]", "*", texto[2:]))


def ajustes() -> dict:
    """A pasta da Mesa pode estar DENTRO da pasta de trabalho: sem isto, o Claude no modo seguro editaria o próprio
    data/config.json (ou o código da Mesa) e se liberaria sozinho. Os anexos continuam legíveis."""
    raiz, dados, web = _regra(config.ROOT), _regra(config.DATA), _regra(config.WEB)
    editar = [f"{dados}/**", f"{web}/**", f"{raiz}/*.*"]
    editar += [f"{raiz}/{nome}/**" for nome in ("data", "mesa", "web", "tests", "docs", ".git", ".github")]
    ler = [f"{raiz}/.env*", f"{dados}/*.*", f"{dados}/backups/**"]
    regras = [f"Edit({item})" for item in editar] + [f"Read({item})" for item in ler]
    return {"permissions": {"deny": list(dict.fromkeys(regras))}}


def pastas_de_anexo(pedido: str) -> list[str]:
    """Pastas de anexos que o pedido cita: entram só para leitura (gravar nelas é negado em ajustes())."""
    texto = (pedido or "").lower()
    pastas = [config.DATA / "anexos", config.DATA / "clips"]
    return [str(pasta) for pasta in pastas if str(pasta).lower() in texto and pasta.is_dir()]
