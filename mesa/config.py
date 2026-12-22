"""Caminhos e variáveis da Mesa. Chaves ficam no ambiente ou no .env."""

from __future__ import annotations

import os
import re
import sys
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


# ---------- pasta de trabalho das IAs (MESA_PASTA) ----------

_DEVICE_NAME = re.compile(r"^(?:con|prn|aux|nul|clock\$|conin\$|conout\$|com[0-9¹²³]|lpt[0-9¹²³])(?:\..*)?$", re.I)
_PASTAS_AVISADAS: set[str] = set()


def pasta_trabalho(home: Path | None = None) -> Path:
    """Pasta onde as IAs trabalham e podem gravar: MESA_PASTA ou, sem ela, <perfil>\\aplicativo.

    Lida a cada chamada, porque o .env só é carregado depois do import. MESA_PASTA recusada NUNCA cai numa
    pasta maior que a pedida: vale a workdir/ da própria Mesa, com um aviso."""
    home = home or Path.home()
    raw = env("MESA_PASTA")
    if not raw:
        return home / "aplicativo"
    pasta, motivo = _validar_pasta(raw, home)
    if pasta is not None:
        return pasta
    if raw not in _PASTAS_AVISADAS:
        _PASTAS_AVISADAS.add(raw)
        try:
            print(f"[mesa] MESA_PASTA recusada ({motivo}). Usando {WORKDIR}.", file=sys.stderr, flush=True)
        except (OSError, ValueError):
            pass  # sem console (pyw) ou console sem acento: o aviso não pode derrubar o pedido
    return WORKDIR


def _validar_pasta(raw: str, home: Path) -> tuple[Path | None, str]:
    """(pasta, "") se MESA_PASTA é aceitável; (None, motivo) se não."""
    text = raw
    if text == "~" or text.startswith(("~/", "~\\")):
        text = str(home) + text[1:]
    norm = text.replace("/", "\\")
    if not re.match(r"^[A-Za-z]:\\", norm):
        return None, "precisa ser um caminho completo, como D:\\projetos; rede não vale"
    for part in (item for item in norm[3:].split("\\") if item):
        if part == ".." or part[-1] in ". " or _DEVICE_NAME.match(part) or any(c in '<>:"|?*' or c < " " for c in part):
            return None, "tem um nome de pasta inválido"
    try:
        lexical = Path(os.path.normpath(norm))
        resolved = lexical.resolve()  # junção, link ou nome curto: vale o destino de verdade
        perfis = {Path(os.path.normpath(str(home))), home.resolve()}
    except (OSError, ValueError):
        return None, "não consegui conferir o caminho"
    if str(resolved).startswith("\\\\"):
        return None, "aponta para a rede"

    def dentro(filho: Path, pai: Path) -> bool:
        a, b = os.path.normcase(str(filho)), os.path.normcase(str(pai))
        return a == b or a.startswith(b.rstrip("\\") + "\\")

    sistema = [
        Path(os.environ[nome])
        for nome in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData", "APPDATA", "LOCALAPPDATA")
        if os.environ.get(nome)
    ]
    for pasta in (lexical, resolved):
        if pasta.parent == pasta:
            return None, "é a raiz do disco"
        for perfil in perfis:
            if dentro(perfil, pasta):
                return None, "é o perfil inteiro do usuário ou uma pasta acima dele"
            if dentro(pasta, perfil):
                primeira = os.path.relpath(str(pasta), str(perfil)).split(os.sep)[0]
                if primeira.lower() == "appdata" or primeira.startswith("."):
                    return None, "é uma pasta de configuração do perfil"
        for reservada in sistema:
            # Dentro do perfil, AppData já foi tratado acima.
            if dentro(reservada, pasta) or (dentro(pasta, reservada) and not any(dentro(reservada, p) for p in perfis)):
                return None, "é ou contém uma pasta do Windows ou de programas"
    return resolved, ""


def ensure_dirs() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    WORKDIR.mkdir(parents=True, exist_ok=True)
