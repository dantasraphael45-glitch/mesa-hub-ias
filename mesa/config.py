"""Caminhos e variáveis da Mesa. Chaves ficam no ambiente ou no .env."""

from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
WORKDIR = ROOT / "workdir"
WEB = ROOT / "web"
ENV_FILE = ROOT / ".env"
# Fora da pasta do projeto (que o Codex pode gravar): se existir, tem prioridade sobre o .env daqui.
ENV_FILE_SEGURO = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "Mesa" / ".env"

DEFAULT_CLAUDE_MODEL = "sonnet"
DEFAULT_ANTHROPIC_MODEL = "claude-sonnet-5-5"
DEFAULT_CODEX_MODEL = "gpt-6-astra"

ANTHROPIC_ALIASES = {
    "haiku": "claude-haiku-5-5",
    "sonnet": "claude-sonnet-5-5",
    "opus": "claude-opus-5-5",
    "fable": "claude-fable-5-1",
}


# Nomes que vieram do .env: nunca vão para o ambiente dos processos filhos (IA, PowerShell, git).
DOTENV_KEYS: set[str] = set()
_SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|COOKIE", re.I)


def load_dotenv(path: Path | None = None) -> None:
    paths = [path] if path is not None else [ENV_FILE_SEGURO, ENV_FILE]
    for item in paths:
        if item.is_file():
            _load_one(item)


def _load_one(path: Path) -> None:
    try:
        # utf-8-sig: o Bloco de Notas grava BOM; errors=replace: um .env em ANSI não derruba a Mesa.
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return
    for raw in text.splitlines():
        line = raw.strip().lstrip("\ufeff")
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.lower().startswith("export "):
            line = line[7:].strip()
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        if not key or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            continue
        DOTENV_KEYS.add(key.upper())
        if key not in os.environ:
            os.environ[key] = value


def child_env(keep: tuple[str, ...] | set[str] = (), extra: dict[str, str] | None = None) -> dict[str, str]:
    """Ambiente para um processo filho: sem as chaves do .env nem variáveis com cara de segredo.

    `keep` libera nomes que aquele programa precisa (ex.: CURSOR_API_KEY para o cursor-agent)."""
    allowed = {name.upper() for name in keep}
    out: dict[str, str] = {}
    for key, value in os.environ.items():
        upper = key.upper()
        if upper not in allowed and (upper in DOTENV_KEYS or _SECRET_NAME.search(upper)):
            continue
        out[key] = value
    if extra:
        out.update(extra)
    return out


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def ensure_dirs() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    WORKDIR.mkdir(parents=True, exist_ok=True)
