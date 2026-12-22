"""Tela local da Mesa. Só escuta em 127.0.0.1.

Proteções: Host precisa ser 127.0.0.1/localhost na porta da Mesa (barra DNS rebinding);
Origin, quando vier, precisa ser a própria Mesa (barra CSRF), também em GET; POST exige application/json,
que outro site não consegue mandar sem preflight. Toda rota /api/* (menos /api/ping e /api/entrar) exige o token
desta execução: vem no cookie HttpOnly SameSite=Strict ou no header X-Mesa-Token. O cookie só sai em /api/entrar, para
quem apresenta o bilhete de uso único do abrir.py (mesa.acesso); sem ele, GET / mostra como abrir a Mesa.
"""

from __future__ import annotations

import errno
import hmac
import json
import re
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from mesa import __version__, projetos, fila_ias, exportar
from mesa import acesso, casa, catalogo, config, inventario, jobs, ops, permissao, providers, recursos, reserva, store

HOST = "127.0.0.1"
PORT = 8787
JSON_LIMIT = 2_000_000
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/favicon.ico": ("favicon.ico", "image/x-icon"),
}
IMAGE_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}
# --- recursos ---
STATIC.update(recursos.STATIC)
# --- /recursos ---
JOB_PATH = re.compile(r"^/api/jobs/([a-f0-9]{12})$")
JOB_CANCEL = re.compile(r"^/api/jobs/([a-f0-9]{12})/cancel$")
JOB_RESUMO = re.compile(r"^/api/jobs/([a-f0-9]{12})/resumo$")
JOB_ETAPA = re.compile(r"^/api/jobs/([a-f0-9]{12})/etapa$")
FIO_PATH = re.compile(r"^/api/history/(\d{1,9})/fio$")

# Token aleatório por inicialização: sem ele nenhuma rota /api/* responde (exceto /api/ping).
TOKEN = secrets.token_urlsafe(32)
COOKIE = "mesa_token"  # o navegador recebe mesa_token_<porta>: cookie não separa portas, e pode haver duas Mesas
COOKIE_DURA_S = 30 * 86400  # sobrevive a fechar o navegador (janela restaurada); o token morre com o servidor
SEM_TOKEN = {"/api/ping", "/api/entrar"}
MAX_CONEXOES = 64
SOCKET_TIMEOUT = 30  # segundos sem receber nada numa conexão: ela é fechada (a thread não fica presa)
LOG_LIMITE = 5_000_000  # bytes de log por execução; depois disso só um aviso
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
    "media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)
_log_lock = threading.Lock()
_log_bytes = 0


def _log(line: str) -> None:
    """Uma linha curta no stdout (que o atalho manda para data/servidor.log), com teto por execução."""
    global _log_bytes
    if not sys.stdout:
        return
    with _log_lock:
        if _log_bytes > LOG_LIMITE:
            return
        text = f"[mesa] {line[:300]}"
        _log_bytes += len(text) + 1
        if _log_bytes > LOG_LIMITE:
            text = "[mesa] log chegou ao limite desta execução; próximas linhas omitidas."
        try:
            print(text, flush=True)
        except (OSError, ValueError, UnicodeError):
            pass


def _clean(value):
    """Tira surrogates soltos (emoji cortado) que quebrariam a gravação em UTF-8 lá na frente."""
    if isinstance(value, str):
        return value.encode("utf-8", "replace").decode("utf-8")
    if isinstance(value, list):
        return [_clean(item) for item in value]
    if isinstance(value, dict):
        return {_clean(key) if isinstance(key, str) else key: _clean(item) for key, item in value.items()}
    return value


class MesaServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # no Windows, reuse deixaria duas Mesas na mesma porta

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._slots = threading.BoundedSemaphore(MAX_CONEXOES)

    def process_request(self, request, client_address):
        # Teto de conexões ao mesmo tempo: a 65ª é recusada na hora em vez de abrir mais uma thread.
        if not self._slots.acquire(blocking=False):
            try:
                request.sendall(b"HTTP/1.0 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()

    def handle_error(self, request, client_address):
        # Cliente que caiu no meio não vira traceback de 40 linhas no log.
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionError, TimeoutError)):
            return
        _log(f"erro na conexão: {type(exc).__name__}")


class Handler(BaseHTTPRequestHandler):
    server_version = "Mesa"
    sys_version = ""  # não anuncia a versão do Python
    timeout = SOCKET_TIMEOUT

    # ---------- log: só método, caminho SEM query e status; GET que deu certo nem entra ----------

    def log_request(self, code="-", size="-") -> None:
        try:
            status = int(code)
        except (TypeError, ValueError):
            status = 0
        if getattr(self, "command", "") == "GET" and 0 < status < 400:
            return  # polling da tela: não enche o log
        path = urlparse(getattr(self, "path", "") or "").path[:120]
        _log(f"{getattr(self, 'command', '-')} {path} {code}")

    def log_error(self, fmt: str, *args) -> None:
        _log("aviso: " + (fmt % args)[:160])

    def log_message(self, fmt: str, *args) -> None:
        _log((fmt % args)[:160])

    # ---------- respostas ----------

    def cabecalhos_seguros(self) -> None:
        """Vão em toda resposta (mesa.midia, que responde em pedaços, também usa)."""
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")

    def _send(self, code: int, body: bytes, content_type: str, extra: dict | None = None) -> None:
        try:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.cabecalhos_seguros()
            if content_type.startswith("text/html"):
                self.send_header("Content-Security-Policy", CSP)
            for key, value in (extra or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionError, TimeoutError):
            self.close_connection = True  # o cliente foi embora: nada a fazer

    def _json(self, code: int, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8", "replace")
        self._send(code, raw, "application/json; charset=utf-8")

    def _falha(self, exc: BaseException) -> None:
        # Detalhe (que pode ter caminho) fica fora da resposta; no log vai só o tipo do erro.
        _log(f"falha interna em {urlparse(self.path).path[:120]}: {type(exc).__name__}")
        self._json(500, {"error": "Falha interna. Veja data/servidor.log."})

    # ---------- proteções ----------

    def _allowed(self) -> set[str]:
        port = self.server.server_port
        return {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _host_ok(self) -> bool:
        return (self.headers.get("Host") or "").lower() in self._allowed()

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        return origin.lower() in {f"http://{item}" for item in self._allowed()}

    def _cookie(self) -> str:
        return f"{COOKIE}_{self.server.server_port}"

    def _token_ok(self) -> bool:
        dados = [self.headers.get("X-Mesa-Token") or ""]
        if not dados[0]:
            # Separado à mão: um cookie estranho de outro programa em 127.0.0.1 faria o SimpleCookie largar o resto.
            for parte in (self.headers.get("Cookie") or "").split(";"):
                nome, _, valor = parte.strip().partition("=")
                if nome in {self._cookie(), COOKIE}:
                    dados.append(valor)
        esperado = TOKEN.encode("utf-8")
        return any(item and hmac.compare_digest(item.encode("utf-8", "replace"), esperado) for item in dados)

    def _guard(self, path: str) -> bool:
        """Host e Origin em todo método; em /api/*, também Sec-Fetch-Site e o token."""
        if not self._host_ok() or not self._origin_ok():
            self._json(403, {"error": "Origem não permitida."})
            return False
        if path.startswith("/api/"):
            # same-site também fica fora: outra porta de 127.0.0.1 é "same-site" e receberia o cookie.
            if (self.headers.get("Sec-Fetch-Site") or "none").strip().lower() not in {"same-origin", "none"}:
                self._json(403, {"error": "Origem não permitida."})
                return False
            if path not in SEM_TOKEN and not self._token_ok():
                self._json(401, {"error": "Sessão da Mesa expirada ou ausente. Abra a Mesa de novo pelo atalho (abrir.py)."})
                return False
        return True

    def _guard_write(self) -> bool:
        return self._guard(urlparse(self.path).path)

    def _sem_metodo(self) -> None:
        if not self._host_ok():
            self._json(403, {"error": "Origem não permitida."})
            return
        self._json(405, {"error": "Método não permitido."})

    do_HEAD = do_OPTIONS = do_DELETE = do_PATCH = _sem_metodo  # noqa: N815

    # ---------- leitura ----------

    def _length(self) -> int:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError as exc:
            raise ValueError("Content-Length inválido.") from exc
        if length < 0:
            raise ValueError("Content-Length inválido.")
        return length

    def _read_json(self) -> dict:
        length = self._length()
        if length > JSON_LIMIT:
            raise ValueError("Pedido grande demais.")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("O pedido precisa estar em UTF-8.") from exc
        data = json.loads(text or "{}")
        if not isinstance(data, dict):
            raise ValueError("JSON inválido.")
        return _clean(data)

    # ---------- GET ----------

    def do_GET(self) -> None:  # noqa: N802
        if not self._guard(urlparse(self.path).path):
            return
        try:
            self._get()
        except KeyError:
            self._json(404, {"error": "Não encontrado."})
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            self._falha(exc)

    def _get(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        def arg(name: str, default: str = "") -> str:
            return (query.get(name) or [default])[0]

        if path == "/api/ping":
            # O atalho usa isto para saber que quem responde na porta é mesmo a Mesa.
            # `acesso`: esta Mesa pede bilhete (uma versão antiga, ainda no ar, entregava o cookie em GET /).
            self._json(200, {"app": "mesa", "versao": __version__, "acesso": 1})
            return
        if path == "/api/projetos":
            self._json(200, projetos.listar())
            return
        if path == "/api/fila-ias":
            self._json(200, fila_ias.estado())
            return
        if path == "/api/status":
            self._json(200, providers.status())
            return
        if path == "/api/config":
            self._json(200, reserva.config_publica())
            return
        if path == "/api/rota":
            # O que o modo Automático vai fazer com este pedido (mostrado ao lado do Enviar).
            from mesa import router

            # Também aceita POST (o prompt não precisa ir na URL); o log nunca grava a query.
            texto = arg("prompt")[:4000]
            escolha = router.escolher(texto, allow_cursor=False) if texto.strip() else None
            self._json(200, {"rota": escolha})
            return
        if path == "/api/history":
            try:
                limit = int(arg("limit", "30"))
            except ValueError:
                limit = 30
            self._json(200, {"runs": store.list_runs(limit, q=arg("q") or None, projeto_id=arg("projeto_id") or None, antes_de=arg("antes_de") or None)})
            return
        if path == "/api/jobs":
            self._json(200, {"jobs": jobs.list_jobs()})
            return
        match = JOB_PATH.match(path)
        if match:
            self._json(200, {"job": jobs.get(match.group(1))})
            return
        match = FIO_PATH.match(path)
        if match:
            runs = store.fio(int(match.group(1)))
            if not runs:
                raise KeyError(match.group(1))
            # Runs antigos sem inventário: associa as imagens geradas na janela de horário (lembra o que já existe).
            try:
                runs = inventario.backfill(runs)
                runs = inventario.backfill_fio(runs)
            except Exception:  # noqa: BLE001
                pass
            self._json(200, {"runs": runs})
            return
        if path == "/api/fila":
            self._json(200, {"items": providers.fila()})
            return
        if path == "/api/agents":
            self._json(200, {"agents": store.list_agents()})
            return
        if path == "/api/chats":
            self._json(200, {"chats": casa.list_chats(arg("fonte", "cursor"))})
            return
        if path == "/api/chat/versao":
            self._json(200, casa.chat_version(arg("fonte"), arg("id")))
            return
        if path == "/api/chat":
            self._json(200, casa.read_chat(arg("fonte"), arg("id")))
            return
        if path == "/api/github":
            self._json(200, casa.github_repos())
            return
        if path == "/api/plugins":
            self._json(200, casa.plugins())
            return
        if path == "/api/models":
            self._json(200, catalogo.list_models())
            return
        if path == "/entrar":
            self._send(200, acesso.pagina_entrar(self.server.server_port).encode("utf-8"), "text/html; charset=utf-8")
            return
        if path == "/entrar.js":
            self._send(200, acesso.JS_ENTRAR.encode("utf-8"), "text/javascript; charset=utf-8")
            return
        if path in STATIC:
            name, content_type = STATIC[path]
            if name == "favicon.ico":
                icon = config.ROOT / "mesa.ico"
                if icon.is_file():
                    self._send(200, icon.read_bytes(), content_type)
                    return
            if name == "index.html" and not self._token_ok():
                pagina = acesso.pagina_fechada(self.server.server_port)
                self._send(403, pagina.encode("utf-8"), "text/html; charset=utf-8")
                return
            self._file(name, content_type)
            return
        if path.startswith("/geradas/"):
            name = path.removeprefix("/geradas/")
            if re.fullmatch(r"[a-f0-9]{32}\.(?:png|jpe?g|webp|gif)", name):
                self._file(f"geradas/{name}", _image_type(name))
                return
        if path == "/api/previa":
            self._previa(arg("path"))
            return
        # --- recursos ---
        if recursos.tratar_get(self, path, arg):
            return
        # --- /recursos ---
        self._json(404, {"error": "Não encontrado."})

    def _entrar(self, data: dict) -> None:
        """Troca o bilhete do abrir.py pelo cookie, que o JS não lê (HttpOnly) e outro site não manda (Strict)."""
        porta = self.server.server_port
        extra = None
        if acesso.usar_bilhete(data.get("bilhete"), porta):
            extra = {"Set-Cookie": f"{self._cookie()}={TOKEN}; HttpOnly; SameSite=Strict; Path=/; Max-Age={COOKIE_DURA_S}"}
        elif not self._token_ok():  # janela que já tinha acesso e voltou a /entrar (F5, fixada) segue em frente
            self._json(403, {"error": "Este acesso já foi usado ou venceu. Abra a Mesa de novo pelo atalho (abrir.py)."})
            return
        self._send(200, b'{"ok": true}', "application/json; charset=utf-8", extra)

    def _file(self, name: str, content_type: str) -> None:
        web = config.WEB.resolve()
        target = (web / name).resolve()
        if web not in target.parents:
            self._json(404, {"error": "Não encontrado."})
            return
        if not target.is_file():
            self._json(404, {"error": "Arquivo ausente."})
            return
        self._send(200, target.read_bytes(), content_type)

    def _previa(self, raw: str) -> None:
        # Confere o texto do caminho ANTES de tocar no disco: UNC/\\?\/dispositivo nunca chega ao resolve().
        if not raw or Path(raw.replace("\\", "/")).suffix.lower() not in IMAGE_TYPES:
            self._json(404, {"error": "Imagem não encontrada."})
            return
        target = casa.local_path(raw, inside=Path.home())
        if target is None or target.suffix.lower() not in IMAGE_TYPES or not target.is_file():
            self._json(404, {"error": "Imagem não encontrada."})
            return
        if target.stat().st_size > 30_000_000:
            self._json(400, {"error": "Imagem grande demais."})
            return
        self._send(200, target.read_bytes(), _image_type(target.name))

    # ---------- PUT (upload de anexo: imagem, áudio, documento, texto, código, vídeo) ----------

    def do_PUT(self) -> None:  # noqa: N802
        if not self._guard_write():
            return
        parsed = urlparse(self.path)
        if parsed.path != "/api/upload":
            self._json(404, {"error": "Não encontrado."})
            return
        try:
            name = unquote((parse_qs(parsed.query).get("name") or [""])[0])
            length = self._length()
            if length > casa.attach_limit(name):
                self.close_connection = True
                raise ValueError("O arquivo passa de %s." % ("4 GB" if casa.attach_limit(name) == casa.CLIP_LIMIT else "200 MB"))
            saved = casa.save_attachment_stream(name, self.rfile, length)
            self._json(200, {"file": saved})
        except ValueError as exc:
            self.close_connection = True
            self._json(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            self.close_connection = True
            self._falha(exc)

    # ---------- POST ----------

    def do_POST(self) -> None:  # noqa: N802
        if not self._guard_write():
            return
        path = urlparse(self.path).path
        content_type = (self.headers.get("Content-Type") or "").lower().split(";", 1)[0].strip()
        if content_type != "application/json":
            self._json(415, {"error": "Use Content-Type: application/json."})
            return
        try:
            data = self._read_json()
            self._post(path, data)
        except KeyError:
            self._json(404, {"error": "Não encontrado."})
        except json.JSONDecodeError:
            self._json(400, {"error": "JSON inválido."})
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            self._falha(exc)

    def _post(self, path: str, data: dict) -> None:
        if path == "/api/entrar":
            self._entrar(data)
            return
        if path != "/api/config" and "permissao" in data:
            # /api/jobs confere de novo e guarda no job; nas rotas diretas é isto que restringe.
            with permissao.usar(permissao.efetiva(data["permissao"])):
                self._rotas_post(path, data)
            return
        self._rotas_post(path, data)

    def _rotas_post(self, path: str, data: dict) -> None:
        if path == "/api/projetos":
            self._json(200, projetos.salvar(data))
            return
        if path == "/api/fila-ias":
            self._json(200, fila_ias.alterar(data))
            return
        if path == "/api/exportar":
            pasta = None
            if data.get("destino") == "pasta":
                if data.get("conversa"):
                    pasta = projetos.pasta_run(int(str(data["conversa"])))
                else:
                    projeto = projetos.selecionar(data.get("projeto_id"))
                    pasta = projetos._pasta(projeto["pasta"] if projeto else "")
                pasta.mkdir(parents=True, exist_ok=True)
            self._json(200, exportar.exportar(data, pasta))
            return
        if path == "/api/juntar":
            origem = int(str(data.get("origem")))
            run = store.get_run(origem)
            atual = store.get_run(int(str(data.get("run_id"))))
            if not atual or not run or (atual.get("raiz") or atual["id"]) != (run.get("raiz") or origem):
                raise ValueError("Escolha duas respostas da mesma conversa.")
            pedido = {k: data[k] for k in ("run_id", "alvo", "modelos", "client_id") if k in data}
            pedido.update(kind="seguir", prompt=ops.pedido_juntar(run))
            self._json(200, {"job": jobs.start(pedido)})
            return
        if path == "/api/rota":
            from mesa import router

            texto = str(data.get("prompt") or "")[:4000]
            self._json(200, {"rota": router.escolher(texto, allow_cursor=False) if texto.strip() else None})
            return
        if path == "/api/jobs":
            self._json(200, {"job": jobs.start(data)})
            return
        match = JOB_CANCEL.match(path)
        if match:
            self._json(200, {"job": jobs.cancel(match.group(1))})
            return
        match = JOB_RESUMO.match(path)
        if match:
            self._json(200, {"job": jobs.resumir(match.group(1))})
            return
        match = JOB_ETAPA.match(path)
        if match:
            self._json(
                200,
                {"job": jobs.decidir_etapa(match.group(1), data.get("indice"), str(data.get("acao") or ""), str(data.get("pedido") or ""))},
            )
            return
        if path == "/api/config":
            reserva.salvar_config(data)
            self._json(200, reserva.config_publica())
            return
        if path == "/api/contexto":
            # Prévia "Contexto enviado": exatamente o que cada IA vai receber se continuar agora.
            try:
                run_id = int(data.get("run_id"))
            except (TypeError, ValueError) as exc:
                raise ValueError("Escolha a tarefa.") from exc
            self._json(200, ops.previa_seguir(run_id, str(data.get("prompt") or ""), str(data.get("alvo") or "todos")))
            return
        if path == "/api/contexto/chat":
            fonte = str(data.get("fonte") or "").strip().lower()
            chat_id = str(data.get("id") or "").strip()
            if not fonte or not chat_id:
                raise ValueError("Escolha a conversa.")
            self._json(200, {"texto": casa.follow_prompt(fonte, chat_id, str(data.get("prompt") or ""))})
            return
        if path == "/api/history/fixar":
            try:
                run_id = int(data.get("id"))
            except (TypeError, ValueError) as exc:
                raise ValueError("Informe a conversa.") from exc
            items = data.get("fixadas")
            if not isinstance(items, list):
                raise ValueError("fixadas precisa ser uma lista de textos.")
            self._json(200, {"fixadas": store.set_fixadas(run_id, [str(item) for item in items])})
            return
        if path == "/api/agents/salvar":
            self._json(200, {"agent": store.save_agent(data)})
            return
        if path == "/api/agents/apagar":
            try:
                agent_id = int(data.get("id"))
            except (TypeError, ValueError) as exc:
                raise ValueError("Informe o id do agente.") from exc
            if not store.delete_agent(agent_id):
                raise KeyError(agent_id)
            self._json(200, {"ok": True})
            return
        if path == "/api/fila/limpar":
            providers.limpar_fila()
            self._json(200, {"ok": True})
            return
        if path == "/api/history/apagar":
            try:
                run_id = int(data.get("id"))
            except (TypeError, ValueError) as exc:
                raise ValueError("Informe o id da operação.") from exc
            if not store.delete_run(run_id, tudo=bool(data.get("tudo"))):
                raise KeyError(run_id)
            self._json(200, {"ok": True})
            return
        if path == "/api/abrir":
            self._json(200, casa.open_path(str(data.get("path") or "")))
            return
        if path == "/api/comando":
            self._json(200, casa.run_command(str(data.get("command") or "")))
            return
        if path == "/api/clonar":
            self._json(200, casa.clone_github(str(data.get("url") or "")))
            return
        if path == "/api/continuar":
            fonte = str(data.get("fonte") or "").strip()
            chat_id = str(data.get("id") or "").strip()
            if not fonte or not chat_id:
                raise ValueError("Escolha a conversa que vai continuar.")
            self._json(
                200,
                ops.continuar(
                    fonte,
                    chat_id,
                    str(data.get("prompt") or "").strip(),
                    provider=str(data.get("provider") or "codex").strip(),
                    model=str(data.get("model") or "").strip() or None,
                    effort=str(data.get("effort") or "").strip() or None,
                    modo=str(data.get("modo") or "").strip() or None,
                ),
            )
            return

        # --- recursos ---
        resposta = recursos.tratar_post(path, data)
        if resposta is not None:
            self._json(200, resposta)
            return
        # --- /recursos ---

        prompt = str(data.get("prompt") or "").strip()
        if path not in {"/api/ask", "/api/conversa", "/api/council", "/api/chain"}:
            self._json(404, {"error": "Não encontrado."})
            return
        if not prompt:
            raise ValueError("Escreva um pedido.")
        system = str(data.get("system") or "").strip() or None
        if path == "/api/ask":
            self._json(
                200,
                ops.ask_one(
                    str(data.get("provider") or "claude"),
                    prompt,
                    system=system,
                    model=str(data.get("model") or "").strip() or None,
                    effort=str(data.get("effort") or "").strip() or None,
                    allow_cursor=False,
                ),
            )
            return
        if path == "/api/conversa":
            self._json(200, ops.conversa(prompt))
            return
        if path == "/api/council":
            self._json(200, ops.council(prompt, system=system))
            return
        steps = data.get("steps") or ["claude", "codex"]
        if not isinstance(steps, list):
            raise ValueError("steps precisa ser uma lista.")
        self._json(200, ops.chain([str(step) for step in steps], prompt, system=system))


def _image_type(name: str) -> str:
    return IMAGE_TYPES.get(Path(name).suffix.lower(), "application/octet-stream")


def make_server(port: int = PORT) -> MesaServer:
    try:
        return MesaServer((HOST, port), Handler)
    except OSError as exc:
        in_use = exc.errno in {errno.EADDRINUSE, 10048} or getattr(exc, "winerror", None) == 10048
        if in_use:
            raise OSError(
                f"A porta {port} já está em uso. A Mesa provavelmente já está aberta em http://{HOST}:{port} "
                f"— ou rode com --port outro número."
            ) from exc
        raise


def serve(port: int = PORT) -> None:
    httpd = make_server(port)
    try:
        reserva.ler_config()  # decide já se a instalação é nova ou antiga, antes de o histórico crescer
    except Exception:  # noqa: BLE001 - o pedido lê de novo; sem conseguir ler, vale a permissão segura
        pass
    providers.limpar_temporarios()
    try:
        jobs.recover()  # trabalhos que estavam rodando quando a Mesa caiu viram "interrompidos" no histórico
    except Exception:  # noqa: BLE001
        pass
    fila_ias.iniciar()
    if sys.stdout:
        comando = "py -3 abrir.py" + ("" if port == PORT else f" --port {port}")
        print(f"Mesa em http://{HOST}:{port}. Para abrir a janela: {comando}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        if sys.stdout:
            print("\nMesa encerrada.")
    finally:
        httpd.server_close()
