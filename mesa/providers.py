"""Provedores: Claude (CLI ou API) e Codex (aplicativo local)."""

from __future__ import annotations

import contextvars
import json
import os
import re
import shutil
import subprocess
import time
import uuid
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mesa import config, procs
from mesa.config import (
    ANTHROPIC_ALIASES,
    DEFAULT_ANTHROPIC_MODEL,
    DEFAULT_CLAUDE_MODEL,
    DEFAULT_CODEX_MODEL,
    env,
)

# Imagens anexadas ao pedido atual (a Mesa preenche em jobs._work). O Codex recebe com `-i`; o Claude lê pelo
# caminho que já está no texto do pedido. ContextVar: vale para as threads do job (copy_context no pool).
IMAGENS_ANEXAS: contextvars.ContextVar[tuple] = contextvars.ContextVar("mesa_imagens_anexas", default=())

SYSTEM_DEFAULT = (
    "Você está na Mesa, no computador da pessoa. "
    "Pode usar ferramentas, arquivos, comandos, plugins, conectores e geração de imagem. "
    "Responda em português, salvo se pedirem outro idioma, e entregue o trabalho feito."
)
REPLY_ONLY_SYSTEM = "Continue a conversa em português. Responda direto, só com o texto. Não use ferramentas."
CANCELLED = "Cancelado."
# Trabalho de verdade pode levar muito tempo: só para se ficar 10 min sem sinal de vida (teto: 90 min).
WORK_IDLE_S = 600
WORK_CAP_S = 5400
IDLE_MESSAGE = "O {ia} ficou 10 minutos sem sinal de vida e foi parado. O que ele já fez foi guardado."

EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultra")
EFFORT_ALIASES = {
    "baixo": "low",
    "medio": "medium",
    "médio": "medium",
    "alto": "high",
    "muito alto": "xhigh",
    "maximo": "max",
    "máximo": "max",
}
CODEX_NAMES = {"codex", "chatgpt", "openai", "gpt"}
CLAUDE_NAMES = {"claude", "anthropic"}
CURSOR_NAMES = {"cursor", "eu"}
GROK_NAMES = {"grok", "xai"}
DEFAULT_GROK_MODEL = "grok-4"

# Pedido de GERAR imagem: verbo de criação + objeto visual. "a foto do arquivo" não conta.
_IMAGE_VERB = r"(?:ger[ae]r?|gere|crie|criar|cria|desenhe|desenhar|desenha|fa[cç]a|fazer|faz|quero|preciso de|produza|produzir|monte|montar|pinte|pintar|ilustre|ilustrar)"
_IMAGE_NOUN = r"(?:imagem|imagens|ilustra[cç][aã]o|ilustra[cç][oõ]es|foto|fotos|arte|artes|logo|logotipo|desenho|desenhos|pintura|thumbnail|thumb|capa|[ií]cone|wallpaper|papel de parede)"
_IMAGE_RE = re.compile(
    rf"\b{_IMAGE_VERB}\b(?:\s+(?:me|pra mim|para mim))?"
    rf"(?:\s+(?:uma?|umas|uns|as|os|a|o|duas|dois|tr[eê]s|quatro|\d+))?"
    rf"(?:\s+[^\s,.;:!?]+)?\s+{_IMAGE_NOUN}\b",
    re.I,
)
# Verbos que já são pedido de imagem sozinhos: "desenhe um gato".
_DRAW_RE = re.compile(r"^\s*(?:por favor,?\s+)?(?:me\s+)?(?:desenhe|ilustre|pinte)\b", re.I)


@dataclass
class Reply:
    provider: str
    ok: bool
    text: str
    model: str
    ms: int
    error: str | None = None
    cost_usd: float | None = None
    effort: str | None = None
    task_id: str | None = None
    images: list[str] | None = None
    # Sessão real (Claude --session-id / thread do Codex) para continuar esta resposta depois.
    session_id: str | None = None
    cwd: str | None = None
    # Parou no meio (cancelado, sem sinal de vida, erro): o texto pode ser parcial.
    interrupted: bool = False
    # O que ela produziu (arquivos, imagens, último texto): a Mesa usa para lembrar e não refazer.
    inventario: dict | None = None
    # Bateu no limite de uso/cota: {"limite": True, "libera_em": iso|None}.
    limite: dict | None = None
    # Esta resposta veio de uma IA de reserva: {"provider", "libera_em", "repasse", "erro"} de quem parou.
    assumiu_de: dict | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "cwd": self.cwd,
            "provider": self.provider,
            "ok": self.ok,
            "text": self.text,
            "model": self.model,
            "ms": self.ms,
            "error": self.error,
            "cost_usd": self.cost_usd,
            "effort": self.effort,
            "task_id": self.task_id,
            "images": self.images or [],
            "interrupted": self.interrupted,
            "inventario": self.inventario,
            "limite": self.limite,
            "assumiu_de": self.assumiu_de,
        }


# Valores que vão para a linha de comando: só o formato esperado (nada de aspas, &, %, espaço ou "-" no início).
_MODEL_RE = re.compile(r"^[A-Za-z0-9][\w.:\-\[\]/]{0,79}$")
_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_CMD_META = re.compile(r'["&|<>^%!\r\n]')


def check_model(model: str | None) -> str | None:
    if model is None or not str(model).strip():
        return None
    value = str(model).strip()
    if not _MODEL_RE.fullmatch(value):
        raise ValueError("Modelo inválido.")
    return value


def check_session_id(value: str | None, nome: str = "sessão") -> str:
    """Ids de sessão do Claude e de thread do Codex são UUID. Qualquer outra coisa (ex.: "--last") é recusada."""
    text = str(value or "").strip()
    if not _UUID_RE.fullmatch(text):
        raise ValueError(f"Id de {nome} inválido.")
    return text


def _is_batch(binary: str) -> bool:
    return str(binary).lower().endswith((".cmd", ".bat"))


def _run(cmd: list[str], **kwargs):
    """procs.run com a checagem do .cmd/.bat: lá o cmd.exe reinterpreta aspas, & e % dos argumentos."""
    if cmd and _is_batch(cmd[0]) and any(_CMD_META.search(str(arg)) for arg in cmd[1:]):
        raise ValueError("Argumento inseguro para um atalho .cmd/.bat; instale a versão .exe da CLI.")
    return procs.run(cmd, **kwargs)


def write_root() -> Path:
    """Onde as IAs podem gravar (o Codex não recebe o HOME inteiro: Startup, atalhos e AppData ficam fora)."""
    return config.pasta_trabalho()


def _work_root() -> Path:
    root = write_root()
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return root if root.is_dir() else config.WORKDIR


def _env_claude() -> dict[str, str]:
    # Sem ANTHROPIC_API_KEY/XAI_API_KEY: a CLI usa o login dela.
    return config.child_env(keep={"CLAUDE_CODE_OAUTH_TOKEN"})


def _env_codex() -> dict[str, str]:
    return config.child_env(keep={"OPENAI_API_KEY", "CODEX_API_KEY"})


def _env_cursor() -> dict[str, str]:
    return config.child_env(keep={"CURSOR_API_KEY"})


def check_effort(effort: str | None) -> str | None:
    if effort is None or not str(effort).strip():
        return None
    value = EFFORT_ALIASES.get(str(effort).strip().lower(), str(effort).strip().lower())
    if value not in EFFORTS:
        raise ValueError("Esforço inválido. Use low, medium, high, xhigh, max ou ultra.")
    return value


# "Não crie uma imagem", "sem imagem", "nada de foto": a negação desliga o pedido de imagem.
_NEG_BEFORE = re.compile(r"\b(?:n[aã]o|nunca|nem|jamais|sem\s+precisar\s+de)\s+(?:\w+\s+){0,2}$", re.I)
_NO_IMAGE_RE = re.compile(rf"\b(?:sem|nada\s+de|nenhuma?|dispenso|dispensa)\s+(?:\w+\s+)?{_IMAGE_NOUN}\b", re.I)


def wants_image(prompt: str) -> bool:
    """True só quando o pedido é para gerar uma imagem (e não diz para NÃO gerar)."""
    text = prompt or ""
    for match in _IMAGE_RE.finditer(text):
        before = text[max(0, match.start() - 40) : match.start()]
        if not _NEG_BEFORE.search(before):
            return True
    if _DRAW_RE.search(text):
        return True
    return False


def denies_image(prompt: str) -> bool:
    """O pedido diz explicitamente que NÃO quer imagem."""
    text = prompt or ""
    if _NO_IMAGE_RE.search(text):
        return True
    for match in _IMAGE_RE.finditer(text):
        before = text[max(0, match.start() - 40) : match.start()]
        if _NEG_BEFORE.search(before):
            return True
    return False


# Nome antigo, mantido para quem importava.
_wants_image = wants_image


# ---------- limite de uso / cota (não é erro comum: dispara a reserva) ----------

_LIMIT_RE = re.compile(
    r"usage limit|limit reached|rate[ _-]?limit|5[- ]hour limit|weekly limit|daily limit|"
    r"hit your (?:\w+ )?limit|(?:session|opus|sonnet) limit (?:reached|hit)|out of (?:credits|quota)|insufficient[_ ]quota|quota (?:exceeded|exhausted)|"
    r"exceeded your (?:current )?quota|too many requests|overloaded_error|"
    r"\(\s*(?:429|529)\s*\)|\b(?:http|status|code|error|erro|api error)\W{0,3}(?:429|529)\b|\b(?:429|529)\s+(?:too many|overloaded)|"
    r"limite de uso|limite (?:di[aá]rio|semanal) (?:atingido|esgotado)|cota (?:esgotada|excedida)",
    re.I,
)
# Texto "ok" que na verdade é o aviso de limite (a CLI às vezes devolve como resultado normal).
_LIMIT_OK_RE = re.compile(
    r"^\s*(?:Claude AI usage limit reached|You've hit your (?:\w+ )?limit|You have hit your (?:\w+ )?limit)", re.I
)
_EPOCH_RE = re.compile(r"\|(\d{10})\b")
_AT_RE = re.compile(
    r"(?:try again|available again|resets?|reset|libera(?:do)?|volta)\s+(?:at|after|às|as|em)?\s*"
    r"(\d{1,2})(?:[:h](\d{2}))?\s*([ap]\.?m\.?)?",
    re.I,
)
_IN_RE = re.compile(
    r"(?:try again|retry|resets?|available again)\s+in\s+(?:about\s+)?"
    r"(\d+)\s*(hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)\b(?:\s*(?:and\s*)?(\d+)\s*(minutes?|mins?|m|seconds?|secs?|s)\b)?",
    re.I,
)


def _unit_s(unit: str) -> int:
    unit = unit.lower()
    if unit.startswith("h"):
        return 3600
    if unit.startswith("m"):
        return 60
    return 1


def libera_em(text: str, now: float | None = None) -> str | None:
    """Quando o limite volta, se o aviso disser (epoch do Claude, "try again at 9:05 PM", "in 2 hours")."""
    text = text or ""
    now = time.time() if now is None else now
    match = _EPOCH_RE.search(text)
    if match:
        return datetime.fromtimestamp(int(match.group(1))).astimezone().isoformat(timespec="minutes")
    match = _IN_RE.search(text)
    if match:
        seconds = int(match.group(1)) * _unit_s(match.group(2))
        if match.group(3):
            seconds += int(match.group(3)) * _unit_s(match.group(4))
        return datetime.fromtimestamp(now + seconds).astimezone().isoformat(timespec="minutes")
    match = _AT_RE.search(text)
    if match:
        hour = int(match.group(1))
        minute = int(match.group(2) or 0)
        ampm = (match.group(3) or "").lower().replace(".", "")
        if ampm == "pm" and hour < 12:
            hour += 12
        if ampm == "am" and hour == 12:
            hour = 0
        if hour > 23 or minute > 59:
            return None
        base = datetime.fromtimestamp(now).astimezone()
        when = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if when.timestamp() <= now:  # já passou hoje: é amanhã
            when = datetime.fromtimestamp(when.timestamp() + 86400).astimezone()
        return when.isoformat(timespec="minutes")
    return None


def limit_hit(reply: "Reply") -> dict | None:
    """A IA parou por limite de uso/cota? {"limite": True, "libera_em": iso|None}. Erro comum → None.

    Só olha o ERRO de respostas que falharam (e o texto curto que é exatamente o aviso da CLI):
    "o limite do roteiro é 60 s" numa resposta boa nunca dispara."""
    if reply is None:
        return None
    if reply.ok:
        text = (reply.text or "").strip()
        if len(text) < 400 and _LIMIT_OK_RE.search(text):
            return {"limite": True, "libera_em": libera_em(text)}
        return None
    if reply.error == CANCELLED:
        return None
    # Só o ERRO: o texto parcial de uma resposta cortada pode citar "rate limit" sem ter batido em limite.
    text = reply.error or ""
    if not _LIMIT_RE.search(text):
        return None
    return {"limite": True, "libera_em": libera_em(text)}


# ---------- Grok (plugável): Cursor Agent CLI ou API da xAI ----------


def find_cursor_agent() -> str | None:
    found = shutil.which("cursor-agent")
    if found:
        return found
    roots = [Path(os.environ.get("LOCALAPPDATA", "")) / "cursor-agent", Path.home() / ".local" / "bin"]
    for root in roots:
        if not str(root) or not root.is_dir():
            continue
        for name in ("cursor-agent.exe", "cursor-agent.cmd", "cursor-agent"):
            for candidate in [root / name, *root.glob(f"*/{name}")]:
                if candidate.is_file():
                    return str(candidate)
    return None


def grok_status() -> dict[str, Any]:
    if find_cursor_agent():
        return {"id": "grok", "label": "Grok", "available": True, "mode": "cursor-agent", "detail": "Grok pelo Cursor Agent CLI"}
    if env("XAI_API_KEY"):
        return {"id": "grok", "label": "Grok", "available": True, "mode": "api", "detail": "Grok pela API da xAI"}
    return {
        "id": "grok",
        "label": "Grok",
        "available": False,
        "mode": "",
        "detail": "Grok: indisponível — instale o Cursor CLI ou coloque XAI_API_KEY no .env",
    }


def grok_available() -> bool:
    return bool(grok_status()["available"])


def ask_grok(prompt: str, *, system: str | None = None, model: str | None = None, effort: str | None = None) -> Reply:
    """Grok por um dos dois caminhos que existirem: Cursor Agent CLI (primeiro) ou API da xAI."""
    started = time.perf_counter()
    instruction = system or SYSTEM_DEFAULT
    binary = find_cursor_agent()
    if binary:
        chosen = model or env("GROK_MODEL") or DEFAULT_GROK_MODEL
        try:
            check_model(chosen)
        except ValueError as exc:
            return _fail("grok", "", started, str(exc), effort=effort)
        cmd = [binary, "-p", "--output-format", "json", "--model", chosen]
        work = _work_root()
        try:
            completed = _run(
                cmd,
                input=f"{instruction}\n\nPedido:\n{prompt}",
                timeout=WORK_CAP_S,
                idle=WORK_IDLE_S,
                cwd=str(work),
                env=_env_cursor(),
            )
        except procs.Cancelled:
            return _fail("grok", chosen, started, CANCELLED, effort=effort)
        except subprocess.TimeoutExpired:
            return _fail("grok", chosen, started, IDLE_MESSAGE.format(ia="Grok"), effort=effort)
        except Exception as exc:  # noqa: BLE001
            return _fail("grok", chosen, started, f"Falha ao iniciar o Cursor Agent: {exc}", effort=effort)
        raw = (completed.stdout or "").strip()
        text = raw
        try:
            payload = json.loads(raw.splitlines()[-1]) if raw else {}
            if isinstance(payload, dict):
                if payload.get("is_error"):
                    return _fail("grok", chosen, started, str(payload.get("result") or "erro no Grok"), effort=effort)
                text = str(payload.get("result") or payload.get("text") or "").strip()
        except (json.JSONDecodeError, IndexError):
            pass
        if completed.returncode != 0 and not text:
            err = (completed.stderr or "").strip()[:500] or f"cursor-agent saiu com código {completed.returncode}"
            return _fail("grok", chosen, started, err, effort=effort)
        if not text:
            return _fail("grok", chosen, started, "O Grok devolveu resposta vazia.", effort=effort)
        return Reply(provider="grok", ok=True, text=text, model=chosen, ms=_ms(started), effort=effort)
    key = env("XAI_API_KEY")
    chosen = model or env("XAI_MODEL") or DEFAULT_GROK_MODEL
    if not key:
        return _fail("grok", chosen, started, grok_status()["detail"], effort=effort)
    body = {
        "model": chosen,
        "messages": [{"role": "system", "content": instruction}, {"role": "user", "content": prompt}],
    }
    request = urllib.request.Request(
        "https://api.x.ai/v1/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        return _fail("grok", chosen, started, f"xAI recusou ({exc.code}): {detail}", effort=effort)
    except Exception as exc:  # noqa: BLE001
        return _fail("grok", chosen, started, f"Falha ao falar com a xAI: {exc}", effort=effort)
    choices = payload.get("choices") or []
    text = ""
    if choices and isinstance(choices[0], dict):
        text = str(((choices[0].get("message") or {}).get("content")) or "").strip()
    if not text:
        return _fail("grok", chosen, started, "Resposta da xAI sem texto.", effort=effort)
    return Reply(provider="grok", ok=True, text=text, model=str(payload.get("model") or chosen), ms=_ms(started), effort=effort)


def _publish_images(since: float, stdout: str, thread_id: str | None = None, *, scan_all: bool = True) -> list[str]:
    """Copia para a tela as imagens que o Codex gerou: as da pasta generated_images (só a da thread, quando se
    sabe qual é; `scan_all` olha a pasta inteira) e as citadas na saída, desde que estejam nessa pasta ou na
    pasta de trabalho e sejam desta execução. Nunca levanta: falha ao copiar uma imagem não derruba a resposta."""
    try:
        return _publish_images_inner(since, stdout or "", thread_id, scan_all)
    except Exception:  # noqa: BLE001
        return []


def _under(path: Path, root: Path) -> bool:
    try:
        return root.resolve() in path.resolve().parents
    except (OSError, ValueError):
        return False


def _publish_images_inner(since: float, stdout: str, thread_id: str | None, scan_all: bool) -> list[str]:
    exts = {".png", ".jpg", ".jpeg", ".webp"}
    base = Path.home() / ".codex" / "generated_images"
    thread_dir = base / thread_id if thread_id and re.fullmatch(r"[\w\-]{1,80}", thread_id) else None
    root = thread_dir if thread_dir is not None and thread_dir.is_dir() else (base if scan_all else None)
    allowed = [item for item in (root, _work_root()) if item is not None]
    found: list[tuple[float, Path]] = []
    seen: set[str] = set()

    def consider(path: Path) -> None:
        key = str(path).lower()
        if key in seen or path.suffix.lower() not in exts:
            return
        seen.add(key)
        try:
            stat = path.stat()
        except OSError:
            return
        if not path.is_file() or stat.st_mtime + 2 < since or stat.st_size > MAX_IMAGE_BYTES:
            return
        found.append((stat.st_mtime, path))

    resto = r"[^\"'\s>]+\.(?:png|jpg|jpeg|webp)"
    padroes = [r"[A-Za-z]:\\" + resto]
    # Perfil com espaço no nome (C:\Users\Maria Silva\...): a pasta permitida entra inteira no padrão.
    padroes += [re.escape(str(item)).replace(re.escape("\\"), r"\\{1,2}") + r"\\{1,2}" + resto for item in allowed]
    for match in (achado for padrao in padroes for achado in re.findall(padrao, stdout, flags=re.I)):
        path = Path(match)
        if any(_under(path, folder) for folder in allowed):
            consider(path)
    if root is not None and root.is_dir():
        for path in root.rglob("*"):
            consider(path)
    found.sort(key=lambda item: item[0])
    published = []
    folder = config.WEB / "geradas"
    folder.mkdir(parents=True, exist_ok=True)
    for _, source in found[:MAX_IMAGES]:
        target = folder / f"{uuid.uuid4().hex}{source.suffix.lower()}"
        try:
            shutil.copy2(source, target)
        except OSError:
            continue
        published.append(f"/geradas/{target.name}")
    return published


MAX_IMAGES = 24
MAX_IMAGE_BYTES = 30_000_000


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _fail(
    provider: str,
    model: str,
    started: float,
    message: str,
    *,
    effort: str | None = None,
    task_id: str | None = None,
) -> Reply:
    return Reply(
        provider=provider,
        ok=False,
        text="",
        model=model,
        ms=_ms(started),
        error=message,
        effort=effort,
        task_id=task_id,
    )


def claude_binary() -> str | None:
    return shutil.which("claude")


def claude_status() -> dict[str, Any]:
    if env("ANTHROPIC_API_KEY"):
        return {
            "id": "claude",
            "label": "Claude",
            "available": True,
            "mode": "api",
            "detail": "API Anthropic configurada",
        }
    if not claude_binary():
        return {
            "id": "claude",
            "label": "Claude",
            "available": False,
            "mode": "cli",
            "detail": "CLI claude não encontrada no PATH",
        }
    return {
        "id": "claude",
        "label": "Claude",
        "available": True,
        "mode": "cli",
        "detail": "Claude Code nesta máquina",
    }


def find_codex() -> str | None:
    """O codex.exe de verdade. Um codex.cmd do npm só serve de último recurso (o cmd.exe mexe nos argumentos)."""
    found = shutil.which("codex")
    if found and not _is_batch(found):
        return found
    if found:
        # Instalação pelo npm: o binário nativo vem junto em node_modules/@openai/codex/vendor/.../codex.exe.
        vendor = Path(found).parent / "node_modules" / "@openai" / "codex"
        try:
            natives = [path for path in vendor.rglob("codex.exe") if path.is_file()] if vendor.is_dir() else []
        except OSError:
            natives = []
        if natives:
            return str(natives[0])
    root = Path(os.environ.get("LOCALAPPDATA", "")) / "OpenAI" / "Codex" / "bin"
    try:
        candidates = [path for path in root.glob("*/codex.exe") if path.is_file()]
    except OSError:
        candidates = []
    if not candidates:
        return found
    newest = max(candidates, key=lambda path: path.stat().st_mtime)
    return str(newest)


def codex_status() -> dict[str, Any]:
    if not find_codex():
        return {
            "id": "codex",
            "label": "Codex",
            "available": False,
            "mode": "app",
            "detail": "Codex não encontrado neste computador",
        }
    return {
        "id": "codex",
        "label": "Codex",
        "available": True,
        "mode": "app",
        "detail": "Codex neste computador",
    }


def cursor_status() -> dict[str, Any]:
    pending = len(fila())
    detail = "Este chat. Eu escolho quem trabalha."
    if pending:
        detail += f" {pending} na fila."
    return {
        "id": "cursor",
        "label": "Cursor",
        "available": True,
        "mode": "chat",
        "detail": detail,
    }


def status() -> dict[str, Any]:
    return {"providers": [cursor_status(), claude_status(), codex_status(), grok_status()]}


def ask(
    provider: str,
    prompt: str,
    *,
    system: str | None = None,
    model: str | None = None,
    effort: str | None = None,
    reply_only: bool = False,
    failover: bool = True,
    image: bool | None = None,
) -> Reply:
    """Pergunta a uma IA. Se ela bater no limite de uso no meio, a reserva (mesa.reserva) assume sozinha.

    `image`: se o PEDIDO DA PESSOA é de imagem. Quem compõe o prompt (papel, contexto, etapas anteriores)
    deve decidir antes e passar aqui; sem ele, é avaliado no próprio prompt."""
    want = wants_image(prompt) if image is None else bool(image)
    reply = _ask_once(provider, prompt, system=system, model=model, effort=effort, reply_only=reply_only, image=want)
    if not failover or reply_only:
        return reply
    from mesa import reserva

    return reserva.tentar(reply, pedido=prompt, system=system, image=want)


def _ask_once(
    provider: str,
    prompt: str,
    *,
    system: str | None = None,
    model: str | None = None,
    effort: str | None = None,
    reply_only: bool = False,
    image: bool | None = None,
) -> Reply:
    provider = provider.strip().lower()
    chosen_effort = check_effort(effort)
    model = check_model(model)
    want = wants_image(prompt) if image is None else bool(image)
    if want and not reply_only and provider not in CURSOR_NAMES and provider not in GROK_NAMES:
        # O papel do agente (system) vai junto: um Designer "só preto e branco" não pode perder o estilo.
        if provider in CODEX_NAMES:
            return ask_codex(prompt, system=system, model=model, effort=chosen_effort, image=True)
        reply = ask_codex(prompt, system=system, effort=chosen_effort, image=True)
        if reply.ok:
            reply.text = f"O pedido era de imagem, então foi para o Codex, que gera imagens.\n\n{reply.text}".strip()
        return reply
    if provider in CODEX_NAMES:
        return ask_codex(prompt, system=system, model=model, effort=chosen_effort, reply_only=reply_only, image=False)
    if provider in CLAUDE_NAMES:
        return ask_claude(prompt, system=system, model=model, effort=chosen_effort, reply_only=reply_only)
    if provider in CURSOR_NAMES:
        return ask_cursor(prompt, effort=chosen_effort)
    if provider in GROK_NAMES:
        return ask_grok(prompt, system=system, model=model, effort=chosen_effort)
    started = time.perf_counter()
    return _fail(provider, model or "", started, "Provedor desconhecido. Use cursor, claude, codex ou grok.", effort=chosen_effort)


# ---------- Cursor: fila para o agente do Cursor responder ----------


def _fila_path() -> Path:
    return config.DATA / "fila-cursor.jsonl"


def fila() -> list[dict[str, Any]]:
    path = _fila_path()
    if not path.is_file():
        return []
    items = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        items.append(
            {
                "n": len(items) + 1,
                "prompt": str(obj.get("prompt") or ""),
                "effort": str(obj.get("effort") or "low"),
                "at": str(obj.get("at") or ""),
            }
        )
    return items


def limpar_fila() -> None:
    path = _fila_path()
    if path.exists():
        path.unlink()


def ask_cursor(prompt: str, *, effort: str | None = None) -> Reply:
    started = time.perf_counter()
    config.ensure_dirs()
    record = {
        "prompt": prompt,
        "effort": effort or "low",
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    with _fila_path().open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return Reply(
        provider="cursor",
        ok=True,
        text=(
            "Esta parte fica com o agente do Cursor, com as ferramentas deste computador. "
            "Não chamei o Claude nem o Codex. "
            "Guardei o pedido na fila da Mesa (py -3 central.py fila) para ele responder no chat."
        ),
        model="cursor",
        ms=_ms(started),
        effort=effort or "low",
    )


# ---------- Claude ----------


def ask_claude(
    prompt: str,
    *,
    system: str | None = None,
    model: str | None = None,
    effort: str | None = None,
    reply_only: bool = False,
) -> Reply:
    chosen_effort = check_effort(effort)
    if env("ANTHROPIC_API_KEY"):
        return _ask_anthropic_api(
            prompt,
            system=REPLY_ONLY_SYSTEM if reply_only else system,
            model=model,
            effort=chosen_effort,
        )
    return _ask_claude_cli(prompt, system=system, model=model, effort=chosen_effort, reply_only=reply_only)


def anthropic_model(model: str | None) -> str:
    chosen = (model or env("ANTHROPIC_MODEL") or DEFAULT_ANTHROPIC_MODEL).strip()
    return ANTHROPIC_ALIASES.get(chosen.lower(), chosen)


def _ask_anthropic_api(
    prompt: str, *, system: str | None, model: str | None, effort: str | None = None
) -> Reply:
    started = time.perf_counter()
    key = env("ANTHROPIC_API_KEY")
    chosen = anthropic_model(model)
    if procs.is_cancelled():
        return _fail("claude", chosen, started, CANCELLED, effort=effort)
    body = {
        "model": chosen,
        "max_tokens": 8192,
        "system": system or SYSTEM_DEFAULT,
        "messages": [{"role": "user", "content": prompt}],
    }
    request = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(body).encode("utf-8"),
        headers={
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        return _fail("claude", chosen, started, f"Anthropic recusou ({exc.code}): {detail}", effort=effort)
    except Exception as exc:
        return _fail("claude", chosen, started, f"Falha ao falar com a Anthropic: {exc}", effort=effort)
    if procs.is_cancelled():
        return _fail("claude", chosen, started, CANCELLED, effort=effort)
    parts = []
    if not isinstance(payload, dict):
        return _fail("claude", chosen, started, "Resposta da Anthropic inválida.", effort=effort)
    for block in payload.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text":
            parts.append(block.get("text") or "")
    text = "\n".join(parts).strip()
    if not text:
        return _fail("claude", chosen, started, "Resposta da Anthropic sem texto.", effort=effort)
    if payload.get("stop_reason") == "max_tokens":
        text += "\n\n(A resposta foi cortada no limite de tamanho. Peça para continuar.)"
    return Reply(
        provider="claude",
        ok=True,
        text=text,
        model=str(payload.get("model") or chosen),
        ms=_ms(started),
        effort=effort,
    )


def _ask_claude_cli(
    prompt: str,
    *,
    system: str | None,
    model: str | None,
    effort: str | None = None,
    reply_only: bool = False,
) -> Reply:
    started = time.perf_counter()
    chosen = model or env("CLAUDE_MODEL", DEFAULT_CLAUDE_MODEL)
    try:
        check_model(chosen)
    except ValueError as exc:
        return _fail("claude", "", started, str(exc), effort=effort)
    binary = claude_binary()
    if not binary:
        return _fail("claude", chosen, started, "CLI claude não encontrada no PATH", effort=effort)
    config.ensure_dirs()
    # O pedido vai por STDIN: na linha de comando o Windows corta em ~32 mil caracteres.
    if reply_only:
        cmd = [
            binary,
            "-p",
            "--output-format",
            "json",
            "--no-session-persistence",
            "--permission-mode",
            "plan",
            "--model",
            chosen,
            "--effort",
            "low",
            "--system-prompt",
            REPLY_ONLY_SYSTEM,
            "--tools",
            "",
            # Sem os conectores MCP: no modo só-texto eles não servem e multiplicam o custo (~1000x).
            "--strict-mcp-config",
        ]
        work = config.WORKDIR
        timeout = 120
    else:
        # Sem MESA_PASTA vale o padrão de sempre (se não existir, o perfil); configurada, ela é criada.
        work = _work_root() if env("MESA_PASTA") else write_root()
        if not work.is_dir():
            work = Path.home()
        session_id = str(uuid.uuid4())
        cmd = claude_work_cmd(binary, session_id, chosen, effort, system)
        reply = _run_claude(
            cmd, prompt, str(work), WORK_CAP_S, chosen, started, effort, IDLE_MESSAGE.format(ia="Claude"),
            idle=WORK_IDLE_S, session_id=session_id,
        )
        # Sessão real: a resposta pode ser continuada depois (aba "Continuar esta conversa").
        if not reply.ok and not reply.interrupted:
            reply = _interrupted(reply, session_id)  # erro/queda no meio do trabalho também é interrupção
        if claude_session_exists(session_id):
            reply.session_id = session_id
            reply.cwd = str(work)
        return reply
    return _run_claude(cmd, prompt, str(work), timeout, chosen, started, effort, "O Claude não respondeu a tempo.")


def claude_text_cmd(binary: str, model: str, effort: str | None, system: str) -> list[str]:
    """Só texto, sem ferramentas e sem conectores MCP: barato. Usado para planejar."""
    check_model(model)
    return [
        binary,
        "-p",
        "--output-format",
        "json",
        "--no-session-persistence",
        "--permission-mode",
        "plan",
        "--model",
        model,
        "--effort",
        "max" if effort == "ultra" else (effort or "low"),
        "--system-prompt",
        system,
        "--tools",
        "",
        "--strict-mcp-config",
    ]


def ask_text(
    provider: str, prompt: str, *, system: str, model: str | None = None, effort: str | None = None, timeout: float = 240
) -> Reply:
    """Pedido só de texto com instruções próprias (o planejador da orquestração usa isto)."""
    started = time.perf_counter()
    name = (provider or "claude").strip().lower()
    chosen_effort = check_effort(effort)
    if name in CODEX_NAMES:
        return ask_codex(f"{system}\n\n{prompt}", model=model, effort=chosen_effort or "low", reply_only=True)
    if env("ANTHROPIC_API_KEY"):
        return _ask_anthropic_api(prompt, system=system, model=model, effort=chosen_effort)
    chosen = model or env("CLAUDE_MODEL", DEFAULT_CLAUDE_MODEL)
    try:
        check_model(chosen)
    except ValueError as exc:
        return _fail("claude", "", started, str(exc), effort=chosen_effort)
    binary = claude_binary()
    if not binary:
        return _fail("claude", chosen, started, "CLI claude não encontrada no PATH", effort=chosen_effort)
    config.ensure_dirs()
    cmd = claude_text_cmd(binary, chosen, chosen_effort, system)
    return _run_claude(cmd, prompt, str(config.WORKDIR), timeout, chosen, started, chosen_effort, "O Claude não respondeu a tempo.")


def claude_work_cmd(binary: str, session_id: str, model: str, effort: str | None, system: str | None) -> list[str]:
    """Pedido de trabalho com sessão própria (--session-id), para poder continuar depois."""
    check_model(model)
    check_session_id(session_id)
    cmd = [
        binary,
        "-p",
        "--output-format",
        "json",
        "--session-id",
        session_id,
        "--dangerously-skip-permissions",
        "--permission-mode",
        "bypassPermissions",
        "--model",
        model,
        "--append-system-prompt",
        system or SYSTEM_DEFAULT,
    ]
    claude_effort = "max" if effort == "ultra" else effort
    if claude_effort:
        cmd.extend(["--effort", claude_effort])
    cmd.extend(["--add-dir", str(Path.home())])
    return cmd


def claude_session_exists(session_id: str) -> bool:
    """A sessão só existe se o Claude chegou a gravar o .jsonl dela."""
    root = Path.home() / ".claude" / "projects"
    if not session_id or not root.is_dir():
        return False
    return any(root.glob(f"*/{session_id}.jsonl"))


_session_paths: dict[str, Path] = {}


def claude_session_path(session_id: str | None) -> Path | None:
    if not session_id:
        return None
    cached = _session_paths.get(session_id)
    if cached and cached.is_file():
        return cached
    root = Path.home() / ".claude" / "projects"
    if not root.is_dir():
        return None
    for path in root.glob(f"*/{session_id}.jsonl"):
        _session_paths[session_id] = path
        return path
    return None


def claude_session_mtime(session_id: str | None) -> float | None:
    """Sinal de vida do Claude: o .jsonl da sessão cresce a cada passo, mesmo sem saída no stdout."""
    path = claude_session_path(session_id)
    return path.stat().st_mtime if path else None


def _parse_stamp(value) -> float:
    if not value:
        return 0.0
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def claude_session_events(session_id: str | None, since: float = 0.0) -> list[dict]:
    """Passos do Claude gravados na sessão desde `since`: textos e ferramentas usadas (para o resumo)."""
    path = claude_session_path(session_id)
    if not path:
        return []
    events: list[dict] = []
    try:
        handle = path.open(encoding="utf-8", errors="replace")
    except OSError:
        return []
    with handle:
        for raw in handle:
            if not raw.strip():
                continue
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if obj.get("type") != "assistant" or obj.get("isSidechain"):
                continue
            if since and _parse_stamp(obj.get("timestamp")) + 1 < since:
                continue
            content = (obj.get("message") or {}).get("content")
            if not isinstance(content, list):
                continue
            for block in content:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "text" and str(block.get("text") or "").strip():
                    events.append({"tipo": "texto", "texto": str(block["text"]).strip()})
                elif block.get("type") == "tool_use":
                    events.append({"tipo": "ferramenta", "nome": str(block.get("name") or ""), "alvo": tool_target(block.get("input"))})
    return events


def tool_target(data) -> str:
    """O alvo curto de uma ferramenta: arquivo, comando, busca."""
    if not isinstance(data, dict):
        return str(data or "")[:160]
    for key in ("file_path", "path", "notebook_path", "command", "cmd", "pattern", "url", "query", "description", "prompt"):
        value = data.get(key)
        if value:
            return " ".join(str(value).split())[:160]
    return ""


def _interrupted(reply: Reply, session_id: str | None) -> Reply:
    """Parou no meio: guarda a sessão (para continuar) e o último texto que o Claude chegou a escrever."""
    reply.interrupted = True
    if session_id and claude_session_exists(session_id):
        reply.session_id = session_id
        textos = [item["texto"] for item in claude_session_events(session_id) if item["tipo"] == "texto"]
        if textos:
            reply.text = textos[-1][:6000]
    return reply


def claude_resume_cmd(binary: str, session_id: str, model: str, effort: str | None) -> list[str]:
    """Continua a MESMA sessão do Claude: a mensagem cai na conversa real, visível no app."""
    check_model(model)
    check_session_id(session_id)
    cmd = [
        binary,
        "-p",
        "--resume",
        session_id,
        "--output-format",
        "json",
        "--dangerously-skip-permissions",
        "--permission-mode",
        "bypassPermissions",
        "--model",
        model,
    ]
    claude_effort = "max" if effort == "ultra" else effort
    if claude_effort:
        cmd.extend(["--effort", claude_effort])
    return cmd


def resume_claude(
    session_id: str,
    cwd: str,
    prompt: str,
    *,
    model: str | None = None,
    effort: str | None = None,
) -> Reply:
    started = time.perf_counter()
    chosen = model or env("CLAUDE_MODEL", DEFAULT_CLAUDE_MODEL)
    chosen_effort = check_effort(effort)
    session_id = check_session_id(session_id)
    check_model(chosen)
    binary = claude_binary()
    if not binary:
        return _fail("claude", chosen, started, "CLI claude não encontrada no PATH", effort=chosen_effort)
    cmd = claude_resume_cmd(binary, session_id, chosen, chosen_effort)
    reply = _run_claude(
        cmd, prompt, cwd, WORK_CAP_S, chosen, started, chosen_effort, IDLE_MESSAGE.format(ia="Claude"),
        idle=WORK_IDLE_S, session_id=session_id,
    )
    if not reply.ok and not reply.interrupted:
        reply = _interrupted(reply, session_id)
    reply.session_id = session_id
    reply.cwd = cwd
    return reply


def _run_claude(
    cmd: list[str],
    prompt: str,
    cwd: str,
    timeout: float,
    chosen: str,
    started: float,
    effort: str | None,
    timeout_message: str,
    *,
    idle: float | None = None,
    session_id: str | None = None,
) -> Reply:
    watch = (lambda: claude_session_mtime(session_id)) if session_id else None
    meta = {"provider": "claude", "session_id": session_id, "model": chosen}
    try:
        completed = _run(
            cmd, input=prompt, timeout=timeout, cwd=cwd, env=_env_claude(), idle=idle, watch=watch, meta=meta
        )
    except procs.Cancelled:
        return _interrupted(_fail("claude", chosen, started, CANCELLED, effort=effort), session_id)
    except subprocess.TimeoutExpired:
        return _interrupted(_fail("claude", chosen, started, timeout_message, effort=effort), session_id)
    except Exception as exc:
        return _fail("claude", chosen, started, f"Falha ao iniciar o Claude: {exc}", effort=effort)
    raw = completed.stdout.strip()
    if completed.returncode != 0 and not raw:
        err = completed.stderr.strip()[:500] or f"claude saiu com código {completed.returncode}"
        return _fail("claude", chosen, started, err, effort=effort)
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        if completed.returncode != 0:
            return _fail("claude", chosen, started, raw[:500] or "Claude devolveu saída inválida.", effort=effort)
        return Reply(provider="claude", ok=True, text=raw, model=chosen, ms=_ms(started), effort=effort)
    if not isinstance(payload, dict):
        return Reply(provider="claude", ok=True, text=raw, model=chosen, ms=_ms(started), effort=effort)
    if payload.get("is_error"):
        return _fail("claude", chosen, started, str(payload.get("result") or "erro no Claude"), effort=effort)
    text = str(payload.get("result") or "").strip()
    if not text:
        return _fail("claude", chosen, started, "Claude devolveu resposta vazia.", effort=effort)
    cost = payload.get("total_cost_usd")
    used = chosen
    usage = payload.get("modelUsage")
    if isinstance(usage, dict) and usage:
        used = max(usage, key=lambda name: (usage[name] or {}).get("costUSD", 0) if isinstance(usage[name], dict) else 0)
    return Reply(
        provider="claude",
        ok=True,
        text=text,
        model=str(used),
        ms=_ms(started),
        cost_usd=float(cost) if isinstance(cost, (int, float)) else None,
        effort=effort,
    )


# ---------- Codex ----------


def ask_codex(
    prompt: str,
    *,
    system: str | None = None,
    model: str | None = None,
    effort: str | None = None,
    reply_only: bool = False,
    image: bool | None = None,
) -> Reply:
    started = time.perf_counter()
    binary = find_codex()
    chosen = model or env("CODEX_MODEL") or DEFAULT_CODEX_MODEL
    chosen_effort = check_effort(effort)
    model = check_model(model)
    try:
        check_model(chosen)
    except ValueError as exc:
        return _fail("codex", "", started, str(exc), effort=chosen_effort)
    if not binary:
        return _fail("codex", chosen, started, "Codex não encontrado neste computador", effort=chosen_effort)
    config.ensure_dirs()
    # `image`: decidido no pedido da pessoa por quem chamou; sem ele, avalia o próprio prompt.
    image_mode = (wants_image(prompt) if image is None else bool(image)) and not reply_only
    if reply_only:
        instruction = (
            "Continue a conversa em português. Responda direto, só com o texto. "
            "Não use ferramentas, não edite arquivos e não execute comandos."
        )
        chosen_effort = chosen_effort or "low"
    else:
        instruction = system or SYSTEM_DEFAULT
    if image_mode:
        instruction += (
            " O pedido pede uma imagem. Use a ferramenta de imagens, "
            "salve o arquivo e descreva em uma frase o que foi gerado."
        )
    full_prompt = f"{instruction}\n\nPedido:\n{prompt}"
    work = config.WORKDIR if reply_only else _work_root()
    last_message = config.DATA / f"codex-last-{uuid.uuid4().hex}.txt"
    cmd = [
        binary,
        "exec",
    ]
    # Imagens anexadas: `-i` repetido, SEMPRE seguido de outra opção (o -i aceita vários valores e engoliria o "-").
    for image_path in IMAGENS_ANEXAS.get():
        if Path(image_path).is_file():
            cmd.extend(["-i", image_path])
    cmd.extend(
        [
            "--skip-git-repo-check",
            "--color",
            "never",
            "-C",
            str(work),
            "-o",
            str(last_message),
        ]
    )
    if reply_only:
        cmd.extend(["--ephemeral", "--sandbox", "read-only"])
    else:
        # --json: o primeiro evento traz o thread_id, que permite continuar esta conversa depois.
        # Sem --sandbox o exec cai no padrão somente-leitura e o Codex não consegue editar nada.
        # Escrita só na pasta de trabalho (MESA_PASTA): Startup, atalhos e o resto do perfil ficam fora.
        cmd.extend(["--json", "--sandbox", "workspace-write"])
    if image_mode:
        (Path.home() / ".codex" / "generated_images").mkdir(parents=True, exist_ok=True)
        cmd.extend(["--add-dir", str(Path.home() / ".codex" / "generated_images")])
    if model:
        cmd.extend(["-m", model])
    if chosen_effort:
        codex_effort = "xhigh" if chosen_effort in {"max", "ultra"} else chosen_effort
        cmd.extend(["-c", f'model_reasoning_effort="{codex_effort}"'])
    cmd.append("-")
    image_since = time.time()
    try:
        try:
            if reply_only:
                completed = _run(cmd, input=full_prompt, timeout=120, cwd=str(work), env=_env_codex())
            else:
                completed = _run(
                    cmd,
                    input=full_prompt,
                    timeout=WORK_CAP_S,
                    idle=WORK_IDLE_S,
                    cwd=str(work),
                    env=_env_codex(),
                    meta={"provider": "codex", "model": chosen, "cwd": str(work)},
                )
        except procs.Cancelled as exc:
            reply = _fail("codex", chosen, started, CANCELLED, effort=chosen_effort)
            return _codex_partial(reply, exc.stdout, work, reply_only, image_since, image_mode)
        except subprocess.TimeoutExpired as exc:
            if reply_only:
                return _fail("codex", chosen, started, "O Codex não respondeu a tempo. Tente de novo.", effort=chosen_effort)
            reply = _fail("codex", chosen, started, IDLE_MESSAGE.format(ia="Codex"), effort=chosen_effort)
            return _codex_partial(reply, str(exc.output or ""), work, reply_only, image_since, image_mode)
        except Exception as exc:
            return _fail("codex", chosen, started, f"Falha ao iniciar o Codex: {exc}", effort=chosen_effort)
        text = ""
        if last_message.is_file():
            text = last_message.read_text(encoding="utf-8", errors="replace").strip()
    finally:
        try:
            last_message.unlink(missing_ok=True)
        except OSError:
            pass
    thread = None if reply_only else codex_thread_id(completed.stdout)
    images = [] if reply_only else _publish_images(image_since, completed.stdout, thread, scan_all=image_mode)
    if completed.returncode != 0 and not text and not images:
        err = _codex_failure_text(completed)
        reply = _fail(
            "codex",
            chosen,
            started,
            err or f"Codex saiu com código {completed.returncode}",
            effort=chosen_effort,
        )
        return _codex_partial(reply, completed.stdout, work, reply_only, image_since, image_mode)
    if not text and not images:
        reply = _fail("codex", chosen, started, "Codex devolveu resposta vazia.", effort=chosen_effort)
        return _with_thread(reply, completed.stdout, work, reply_only)
    if images and not text:
        text = "Imagem pronta."
    reply = Reply(
        provider="codex",
        ok=True,
        text=text,
        model=chosen,
        ms=_ms(started),
        effort=chosen_effort,
        images=images,
    )
    return _with_thread(reply, completed.stdout, work, reply_only)


def codex_thread_id(stdout: str) -> str | None:
    """Lê o evento {"type":"thread.started","thread_id":...} da saída --json do Codex."""
    for raw in (stdout or "").splitlines():
        raw = raw.strip()
        if not raw.startswith("{") or "thread" not in raw:
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and obj.get("type") == "thread.started" and obj.get("thread_id"):
            return str(obj["thread_id"])
    return None


def _codex_error(stdout: str) -> str:
    """Com --json, o erro real vem num evento; o stderr só traz aviso de conector (rmcp)."""
    found = ""
    for raw in (stdout or "").splitlines():
        raw = raw.strip()
        if not raw.startswith("{"):
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        nodes = [obj]
        payload = obj.get("payload")
        if isinstance(payload, dict):
            nodes.append(payload)
        for node in nodes:
            kind = str(node.get("type") or "")
            if kind not in {"error", "turn.failed"} and not kind.endswith(".failed"):
                continue
            error = node.get("error")
            detail = node.get("message") or (error.get("message") if isinstance(error, dict) else error)
            if not detail and isinstance(error, dict):
                detail = error.get("detail") or error.get("code")
            if detail:
                found = str(detail)
    return found


def _codex_failure_text(completed) -> str:
    """O erro real está no evento JSON do stdout. O stderr começa com aviso de conector (rmcp)."""
    stdout = getattr(completed, "stdout", "") or ""
    real = _codex_error(stdout)
    if real.strip():
        return real.strip()[:2000]
    err = (getattr(completed, "stderr", "") or "").strip()
    plain = stdout.strip()
    if plain and not plain.startswith("{") and (not err or "rmcp::" in err.lower()):
        return plain[-500:]
    return err[-500:]


def codex_events(stdout: str) -> list[dict]:
    """Passos do Codex na saída --json: mensagens, comandos, arquivos mudados, ferramentas (para o resumo)."""
    events: list[dict] = []
    for raw in (stdout or "").splitlines():
        raw = raw.strip()
        if not raw.startswith("{"):
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict) or obj.get("type") != "item.completed":
            continue
        item = obj.get("item") or {}
        kind = str(item.get("type") or item.get("item_type") or "")
        if kind in {"agent_message", "assistant_message"} and item.get("text"):
            events.append({"tipo": "texto", "texto": str(item["text"]).strip()})
        elif kind == "command_execution":
            events.append({"tipo": "ferramenta", "nome": "comando", "alvo": " ".join(str(item.get("command") or "").split())[:160]})
        elif kind == "file_change":
            for change in item.get("changes") or []:
                if isinstance(change, dict) and change.get("path"):
                    events.append({"tipo": "arquivo", "nome": str(change.get("kind") or "mudou"), "alvo": str(change["path"])})
        elif kind in {"mcp_tool_call", "tool_call", "web_search", "image_generation"}:
            alvo = item.get("tool") or item.get("query") or item.get("name") or ""
            events.append({"tipo": "ferramenta", "nome": kind, "alvo": " ".join(str(alvo).split())[:160]})
    return events


def _codex_partial(reply: Reply, stdout: str, work: Path, reply_only: bool, since: float, image_mode: bool) -> Reply:
    """Parou no meio: guarda a thread, publica as imagens já geradas e o último texto que saiu."""
    reply = _with_thread(reply, stdout, work, reply_only)
    if reply_only:
        return reply
    reply.interrupted = True
    try:
        reply.images = _publish_images(since, stdout, reply.session_id, scan_all=image_mode)
    except OSError:
        reply.images = []
    textos = [item["texto"] for item in codex_events(stdout) if item["tipo"] == "texto"]
    if textos:
        reply.text = textos[-1][:6000]
    return reply


def _with_thread(reply: Reply, stdout: str, work: Path, reply_only: bool) -> Reply:
    if not reply_only:
        thread = codex_thread_id(stdout)
        if thread:
            reply.session_id = thread
            reply.cwd = str(work)
    return reply


def codex_resume_cmd(
    binary: str, thread_id: str, last_message: Path, model: str | None, effort: str | None
) -> list[str]:
    """`codex exec resume` não aceita -C, --color, --sandbox nem --add-dir: a pasta vem do cwd."""
    # --json: eventos ao vivo (sinal de vida e material para o resumo).
    cmd = [binary, "exec", "resume", "--skip-git-repo-check", "--json", "-o", str(last_message)]
    # O resume não aceita --sandbox/--add-dir; a mesma permissão de escrita vai por -c (só a pasta de trabalho).
    check_session_id(thread_id, "conversa do Codex")
    check_model(model)
    root = str(write_root()).replace("\\", "\\\\")
    cmd.extend(["-c", 'sandbox_mode="workspace-write"', "-c", f'sandbox_workspace_write.writable_roots=["{root}"]'])
    if model:
        cmd.extend(["-m", model])
    if effort:
        codex_effort = "xhigh" if effort in {"max", "ultra"} else effort
        cmd.extend(["-c", f'model_reasoning_effort="{codex_effort}"'])
    cmd.extend([thread_id, "-"])
    return cmd


def resume_codex(
    thread_id: str,
    prompt: str,
    *,
    model: str | None = None,
    effort: str | None = None,
) -> Reply:
    """Continua a MESMA conversa do Codex: a mensagem cai na thread real, visível no app."""
    started = time.perf_counter()
    binary = find_codex()
    chosen = model or env("CODEX_MODEL") or DEFAULT_CODEX_MODEL
    chosen_effort = check_effort(effort)
    thread_id = check_session_id(thread_id, "conversa do Codex")
    model = check_model(model)
    if not binary:
        return _fail("codex", chosen, started, "Codex não encontrado neste computador", effort=chosen_effort)
    config.ensure_dirs()
    work = _work_root()
    last_message = config.DATA / f"codex-last-{uuid.uuid4().hex}.txt"
    cmd = codex_resume_cmd(binary, thread_id, last_message, model, chosen_effort)

    def keep(reply: Reply) -> Reply:
        reply.session_id = thread_id
        reply.cwd = str(work)
        return reply

    since = time.time()

    def partial(reply: Reply, stdout: str) -> Reply:
        reply = keep(reply)
        reply.interrupted = True
        try:
            reply.images = _publish_images(since, stdout, thread_id, scan_all=False)
        except OSError:
            reply.images = []
        textos = [item["texto"] for item in codex_events(stdout) if item["tipo"] == "texto"]
        if textos:
            reply.text = textos[-1][:6000]
        return reply

    try:
        try:
            completed = _run(
                cmd,
                input=prompt,
                timeout=WORK_CAP_S,
                idle=WORK_IDLE_S,
                cwd=str(work),
                env=_env_codex(),
                meta={"provider": "codex", "session_id": thread_id, "model": chosen, "cwd": str(work)},
            )
        except procs.Cancelled as exc:
            return partial(_fail("codex", chosen, started, CANCELLED, effort=chosen_effort), exc.stdout)
        except subprocess.TimeoutExpired as exc:
            return partial(
                _fail("codex", chosen, started, IDLE_MESSAGE.format(ia="Codex"), effort=chosen_effort), str(exc.output or "")
            )
        except Exception as exc:
            return _fail("codex", chosen, started, f"Falha ao iniciar o Codex: {exc}", effort=chosen_effort)
        text = ""
        if last_message.is_file():
            text = last_message.read_text(encoding="utf-8", errors="replace").strip()
    finally:
        try:
            last_message.unlink(missing_ok=True)
        except OSError:
            pass
    images = _publish_images(since, completed.stdout, thread_id, scan_all=False)
    if not text and not images:
        err = _codex_failure_text(completed)
        if completed.returncode != 0:
            failed = _fail("codex", chosen, started, err or f"Codex saiu com código {completed.returncode}", effort=chosen_effort)
            return partial(failed, completed.stdout)
        return keep(_fail("codex", chosen, started, "Codex devolveu resposta vazia.", effort=chosen_effort))
    return keep(
        Reply(
            provider="codex", ok=True, text=text or "Imagem pronta.", model=chosen, ms=_ms(started),
            effort=chosen_effort, images=images,
        )
    )
