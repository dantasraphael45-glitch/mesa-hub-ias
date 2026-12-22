"""Navegador sem janela para os testes de tela, só com a biblioteca padrão (protocolo CDP do Edge/Chrome)."""

from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path


def achar() -> str | None:
    """Caminho do Edge ou do Chrome. MESA_NAVEGADOR escolhe outro; vazio ("0") desliga os testes de tela."""
    pedido = os.environ.get("MESA_NAVEGADOR")
    if pedido is not None:
        return pedido if Path(pedido).is_file() else None
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        for resto in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
            if base and (Path(base) / resto).is_file():
                return str(Path(base) / resto)
    return shutil.which("msedge") or shutil.which("chrome")


class _WebSocket:
    """O mínimo do RFC 6455 para falar com o navegador local: texto, um cliente, sem extensões."""

    def __init__(self, url: str) -> None:
        resto = url.removeprefix("ws://")
        endereco, _, caminho = resto.partition("/")
        host, _, porta = endereco.partition(":")
        self.sock = socket.create_connection((host, int(porta)), timeout=20)
        chave = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(
            f"GET /{caminho} HTTP/1.1\r\nHost: {endereco}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {chave}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode()
        )
        self.buf = b""
        while b"\r\n\r\n" not in self.buf:
            self._mais()
        cabeca, self.buf = self.buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in cabeca.split(b"\r\n", 1)[0]:
            raise OSError("o navegador recusou a conexão")

    def _mais(self) -> None:
        parte = self.sock.recv(65536)
        if not parte:
            raise ConnectionError("o navegador fechou")
        self.buf += parte

    def _ler(self, n: int) -> bytes:
        while len(self.buf) < n:
            self._mais()
        parte, self.buf = self.buf[:n], self.buf[n:]
        return parte

    def enviar(self, texto: str) -> None:
        dados = texto.encode("utf-8")
        n = len(dados)
        tamanho = bytes([0x80 | n]) if n < 126 else b"\xfe" + struct.pack(">H", n) if n < 65536 else b"\xff" + struct.pack(">Q", n)
        mascara = os.urandom(4)
        chave = (mascara * (n // 4 + 1))[:n]
        corpo = (int.from_bytes(dados, "big") ^ int.from_bytes(chave, "big")).to_bytes(n, "big")
        self.sock.sendall(b"\x81" + tamanho + mascara + corpo)

    def receber(self) -> str:
        inteiro = b""
        while True:
            a, b = self._ler(2)
            n = b & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._ler(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._ler(8))[0]
            dados = self._ler(n)
            if a & 0x0F == 8:
                raise ConnectionError("o navegador fechou")
            if a & 0x0F in (9, 10):
                continue
            inteiro += dados
            if a & 0x80:
                return inteiro.decode("utf-8")


class Navegador:
    """Uma aba. `erros` junta exceções e mensagens de erro do console."""

    TECLAS = {
        "Enter": (13, "\r"), "Escape": (27, ""), "Backspace": (8, ""), "Tab": (9, ""), " ": (32, " "), "End": (35, ""), "Home": (36, ""),
        "ArrowLeft": (37, ""), "ArrowUp": (38, ""), "ArrowRight": (39, ""), "ArrowDown": (40, ""), "PageUp": (33, ""),
    }

    def __init__(self, programa: str) -> None:
        self.perfil = tempfile.mkdtemp(prefix="mesa-tela-")
        self.erros: list[str] = []
        self.proc = subprocess.Popen(
            [
                programa, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={self.perfil}", "--no-first-run",
                "--no-default-browser-check", "--disable-extensions", "--disable-sync", "--disable-background-networking",
                "--disable-component-update", "--disable-gpu", "--hide-scrollbars", "--mute-audio", "--lang=pt-BR", "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            self.ws = _WebSocket(self._endereco())
            self.n = 0
            for dominio in ("Page", "Runtime", "Log", "DOM"):
                self.cmd(f"{dominio}.enable")
        except BaseException:
            self.fechar()
            raise

    def _endereco(self) -> str:
        arquivo = Path(self.perfil) / "DevToolsActivePort"
        fim = time.time() + 20
        while time.time() < fim:
            try:
                porta = arquivo.read_text().splitlines()[0]
                with urllib.request.urlopen(f"http://127.0.0.1:{porta}/json/list", timeout=5) as resposta:
                    for alvo in json.load(resposta):
                        if alvo.get("type") == "page":
                            return alvo["webSocketDebuggerUrl"]
            except (OSError, IndexError, ValueError):
                pass
            time.sleep(0.1)
        raise OSError("o navegador não abriu a tempo")

    def fechar(self) -> None:
        try:
            self.cmd("Browser.close")
        except Exception:  # noqa: BLE001 - já fechou
            pass
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=5)
        if hasattr(self, "ws"):
            self.ws.sock.close()
        for _ in range(20):
            shutil.rmtree(self.perfil, ignore_errors=True)
            if not Path(self.perfil).exists():
                break
            time.sleep(0.1)

    def cmd(self, metodo: str, **params):
        self.n += 1
        meu = self.n
        self.ws.enviar(json.dumps({"id": meu, "method": metodo, "params": params}))
        while True:
            msg = json.loads(self.ws.receber())
            if msg.get("id") == meu:
                if "error" in msg:
                    raise AssertionError(f"{metodo}: {msg['error'].get('message')}")
                return msg.get("result") or {}
            self._evento(msg)

    def _evento(self, msg: dict) -> None:
        p = msg.get("params") or {}
        if msg.get("method") == "Runtime.exceptionThrown":
            d = p["exceptionDetails"]
            self.erros.append((d.get("exception") or {}).get("description") or d.get("text") or "exceção")
        elif msg.get("method") == "Runtime.consoleAPICalled" and p.get("type") == "error":
            self.erros.append(" ".join(str(a.get("value") or a.get("description")) for a in p.get("args") or []))
        elif msg.get("method") == "Log.entryAdded" and p["entry"].get("level") == "error":
            self.erros.append(f"{p['entry'].get('text')} {p['entry'].get('url') or ''}")

    # ---------- ações ----------

    def tamanho(self, largura: int, altura: int, celular: bool = False) -> None:
        self.cmd("Emulation.setDeviceMetricsOverride", width=largura, height=altura, deviceScaleFactor=1, mobile=celular)

    def midia(self, tema: str = "light", movimento: str = "reduce") -> None:
        self.cmd("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": tema}, {"name": "prefers-reduced-motion", "value": movimento}])

    def abrir(self, url: str) -> None:
        self.cmd("Page.navigate", url=url)
        self.esperar("document.readyState === 'complete' && location.href !== 'about:blank'")

    def js(self, codigo: str):
        r = self.cmd("Runtime.evaluate", expression=codigo, awaitPromise=True, returnByValue=True, userGesture=True)
        if "exceptionDetails" in r:
            d = r["exceptionDetails"]
            raise AssertionError((d.get("exception") or {}).get("description") or d.get("text"))
        return r["result"].get("value")

    def esperar(self, condicao: str, segundos: float = 8):
        fim = time.time() + segundos
        while True:
            try:
                valor = self.js(condicao)
            except AssertionError:
                valor = None  # a página ainda está trocando
            if valor:
                return valor
            if time.time() > fim:
                raise AssertionError(f"não aconteceu em {segundos} s: {condicao}")
            time.sleep(0.04)

    def visivel(self, seletor: str) -> bool:
        return bool(self.js(f"(() => {{ const n = document.querySelector({json.dumps(seletor)}); "
                            "return !!n && n.checkVisibility({visibilityProperty: true}) && n.getClientRects().length > 0; })()"))

    def ver(self, seletor: str, segundos: float = 8) -> None:
        fim = time.time() + segundos
        while not self.visivel(seletor):
            if time.time() > fim:
                raise AssertionError(f"não apareceu: {seletor}")
            time.sleep(0.04)

    def sumir(self, seletor: str, segundos: float = 8) -> None:
        fim = time.time() + segundos
        while self.visivel(seletor):
            if time.time() > fim:
                raise AssertionError(f"continua na tela: {seletor}")
            time.sleep(0.04)

    def texto(self, seletor: str = "body") -> str:
        return self.js(f"(document.querySelector({json.dumps(seletor)}) || {{innerText: ''}}).innerText") or ""

    def clicar(self, seletor: str, texto: str | None = None) -> None:
        """Clique de mouse de verdade: falha se outra coisa estiver por cima."""
        self.ver(seletor)
        ponto = self.js(f"""(() => {{
          const n = [...document.querySelectorAll({json.dumps(seletor)})].find((x) => x.checkVisibility()
            && ({json.dumps(texto)} === null || x.innerText.includes({json.dumps(texto)})));
          if (!n) return null;
          n.scrollIntoView({{block: 'nearest', inline: 'nearest'}});
          let r = n.getBoundingClientRect();
          let no = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
          if (!(no && (n.contains(no) || no.contains(n)))) {{
            n.scrollIntoView({{block: 'center'}});
            r = n.getBoundingClientRect();
            no = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
          }}
          return {{x: r.x + r.width / 2, y: r.y + r.height / 2, livre: !!no && (n.contains(no) || no.contains(n)),
            cobre: no ? (no.id || no.className.baseVal || no.className || no.tagName) : 'fora da tela'}};
        }})()""")
        if not ponto:
            raise AssertionError(f"não achei {seletor} com o texto {texto!r}")
        if not ponto["livre"]:
            raise AssertionError(f"{seletor} está coberto por {ponto['cobre']}")
        for tipo in ("mousePressed", "mouseReleased"):
            self.cmd("Input.dispatchMouseEvent", type=tipo, x=ponto["x"], y=ponto["y"], button="left", clickCount=1)

    def tecla(self, nome: str, *, ctrl: bool = False, shift: bool = False) -> None:
        codigo, texto = self.TECLAS.get(nome) or (ord(nome.upper()), nome)
        base = {"key": nome, "code": nome if len(nome) > 1 else "Space" if nome == " " else f"Key{nome.upper()}",
                "windowsVirtualKeyCode": codigo, "modifiers": (2 if ctrl else 0) | (8 if shift else 0)}
        self.cmd("Input.dispatchKeyEvent", type="keyDown", **base, **({"text": texto} if texto and not ctrl else {}))
        self.cmd("Input.dispatchKeyEvent", type="keyUp", **base)

    def escrever(self, seletor: str, texto: str) -> None:
        self.ver(seletor)
        self.js(f"(() => {{ const n = document.querySelector({json.dumps(seletor)}); n.focus(); n.select && n.select(); }})()")
        if texto:
            self.cmd("Input.insertText", text=texto)
        else:
            self.tecla("Backspace")

    def arquivos(self, seletor: str, caminhos: list[str]) -> None:
        raiz = self.cmd("DOM.getDocument")["root"]["nodeId"]
        no = self.cmd("DOM.querySelector", nodeId=raiz, selector=seletor)["nodeId"]
        self.cmd("DOM.setFileInputFiles", nodeId=no, files=caminhos)

    def foto(self, destino: str) -> None:
        dados = self.cmd("Page.captureScreenshot", format="png")["data"]
        Path(destino).write_bytes(base64.b64decode(dados))
