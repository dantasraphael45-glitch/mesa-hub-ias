"""Abre a Mesa numa janela própria. O atalho da área de trabalho aponta para cá.

Distingue três casos antes de abrir a janela:
- a Mesa já está rodando → só abre a janela;
- outro programa ocupa a porta 8787 → avisa e não abre nada;
- a Mesa não conseguiu subir → avisa e mostra o fim do log (data/servidor.log).

A janela abre com um bilhete de uso único (mesa.acesso), que prova ao servidor que é a sua conta do Windows. Para uma
Mesa iniciada à mão em outra porta (`central.py serve --port N`): `abrir.py --port N`.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mesa import acesso  # noqa: E402

PORT = 8787
URL = f"http://127.0.0.1:{PORT}/"
LOG = ROOT / "data" / "servidor.log"


def port_open() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=0.4):
            return True
    except OSError:
        return False


def ping() -> dict | None:
    """A resposta de /api/ping, ou None se quem está na porta não é a Mesa."""
    try:
        with urllib.request.urlopen(f"{URL}api/ping", timeout=1.5) as response:
            data = json.loads(response.read().decode("utf-8"))
        return data if isinstance(data, dict) and data.get("app") == "mesa" else None
    except Exception:  # noqa: BLE001
        return None


def is_mesa() -> bool:
    """True só se quem responde na porta é a Mesa (rota /api/ping)."""
    return ping() is not None


def warn(message: str) -> None:
    """Caixa de aviso do Windows (o atalho roda sem console)."""
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "Mesa", 0x30)
    except Exception:  # noqa: BLE001
        print(message, file=sys.stderr)


def python_launcher() -> list[str]:
    args = [str(ROOT / "central.py"), "serve", "--port", str(PORT)]
    pyw = shutil.which("pyw")
    if pyw:
        return [pyw, "-3", *args]
    py = shutil.which("py")
    if py:
        return [py, "-3", *args]
    return [sys.executable, *args]


def browser_app() -> Path | None:
    roots = [
        os.environ.get("PROGRAMFILES", ""),
        os.environ.get("PROGRAMFILES(X86)", ""),
        os.environ.get("LOCALAPPDATA", ""),
    ]
    relatives = [
        Path("Microsoft/Edge/Application/msedge.exe"),
        Path("Google/Chrome/Application/chrome.exe"),
    ]
    for root in roots:
        if not root:
            continue
        for relative in relatives:
            candidate = Path(root) / relative
            if candidate.is_file():
                return candidate
    return None


def log_tail(lines: int = 12) -> str:
    try:
        text = LOG.read_text(encoding="utf-8", errors="replace").strip().splitlines()
    except OSError:
        return ""
    return "\n".join(text[-lines:])


LOG_MAX = 1_000_000


def rotate_log() -> None:
    """Guarda o log anterior (servidor.log.1) quando passa de 1 MB, em vez de apagar a cada abertura."""
    try:
        if LOG.is_file() and LOG.stat().st_size > LOG_MAX:
            LOG.replace(LOG.with_name(LOG.name + ".1"))
    except OSError:
        pass


def start_server() -> subprocess.Popen:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    rotate_log()
    handle = LOG.open("a", encoding="utf-8")  # "a": dois cliques seguidos não apagam o log do servidor vivo
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"  # linhas aparecem no log na hora
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.Popen(
        python_launcher(),
        cwd=str(ROOT),
        stdout=handle,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def endereco() -> str:
    """Onde a janela abre: /entrar com um bilhete novo. Uma Mesa antiga ainda no ar não conhece o bilhete."""
    if not (ping() or {}).get("acesso"):
        return URL
    return f"{URL}entrar#{acesso.criar_bilhete(PORT)}"


def open_window() -> None:
    try:
        url = endereco()
    except OSError as exc:
        warn(f"Não consegui preparar o acesso à Mesa em {acesso.pasta()}.\n\nDetalhe: {exc.strerror or type(exc).__name__}")
        return
    browser = browser_app()
    if browser:
        subprocess.Popen([str(browser), f"--app={url}"])
        return
    webbrowser.open(url)


_ATALHO = r"""
$ErrorActionPreference = 'Stop'
$casca = New-Object -ComObject WScript.Shell
$mesa = [Environment]::GetFolderPath('Desktop')
$argumentos = '"' + $env:MESA_ABRIR + '"'
foreach ($n in 1..20) {
  $nome = if ($n -eq 1) { 'Mesa' } else { "Mesa $n" }
  $caminho = Join-Path $mesa "$nome.lnk"
  if (-not (Test-Path -LiteralPath $caminho)) { break }
  if ($casca.CreateShortcut($caminho).Arguments -eq $argumentos) { break }
}
$atalho = $casca.CreateShortcut($caminho)
$atalho.TargetPath = $env:MESA_PYTHON
$atalho.Arguments = $argumentos
$atalho.WorkingDirectory = Split-Path $env:MESA_ABRIR
$atalho.IconLocation = $env:MESA_ICONE
$atalho.Description = 'Claude e Codex na mesma tela'
$atalho.Save()
"""


def criar_atalho() -> bool:
    """Atalho na área de trabalho (a de verdade, mesmo no OneDrive). Nunca troca o atalho de outra pasta."""
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    env = dict(os.environ)
    env["MESA_PYTHON"] = str(pythonw if pythonw.is_file() else sys.executable)
    env["MESA_ABRIR"] = str(ROOT / "abrir.py")
    env["MESA_ICONE"] = str(ROOT / "mesa.ico")
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        feito = subprocess.run(
            [str(powershell), "-NoProfile", "-NonInteractive", "-Command", _ATALHO],
            env=env, capture_output=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return feito.returncode == 0


def usar_porta(port: int) -> None:
    global PORT, URL
    PORT = port
    URL = f"http://127.0.0.1:{port}/"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="abrir", description="Abre a janela da Mesa")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--atalho", action="store_true", help="cria o atalho na área de trabalho antes de abrir")
    opcoes = parser.parse_args(argv)
    usar_porta(opcoes.port)
    if opcoes.atalho and not criar_atalho():
        warn(f"Não consegui criar o atalho na área de trabalho. A Mesa abre mesmo assim por {ROOT / 'abrir.py'}.")
    if port_open():
        if is_mesa():
            open_window()
            return
        warn(
            f"Outro programa está usando a porta {PORT}, então a Mesa não pode abrir.\n\n"
            "Feche esse programa (ou reinicie o PC) e abra a Mesa de novo."
        )
        return
    process = start_server()
    deadline = time.time() + 20
    while time.time() < deadline:
        if is_mesa():
            open_window()
            return
        if process.poll() is not None:  # o servidor morreu ao subir
            break
        time.sleep(0.25)
    detail = log_tail()
    warn(
        "A Mesa não conseguiu iniciar."
        + (f"\n\nÚltimas linhas do log ({LOG}):\n\n{detail}" if detail else f"\n\nVeja o log em {LOG}.")
    )


if __name__ == "__main__":
    main()
