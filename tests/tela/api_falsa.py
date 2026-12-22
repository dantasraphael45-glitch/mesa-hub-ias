"""Servidor de mentira para os testes de tela: entrega a web/ de verdade (mesma lista de arquivos e mesma CSP) e responde
as rotas /api/* com dados guardados na memória. Nenhuma IA, nenhum disco do usuário."""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from mesa import config, server

MODELO = {"claude": "claude-sonnet-5-5", "codex": "gpt-6-astra", "cursor": "cursor"}


def quando(minutos: int = 0) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutos)).isoformat(timespec="seconds")


def resposta(provider: str = "claude", text: str = "Resposta pronta.", **extra) -> dict:
    ok = extra.pop("ok", True)
    base = {"provider": provider, "ok": ok, "text": text, "model": MODELO[provider], "effort": "medium", "ms": 42000,
            "error": None, "images": [], "inventario": None}
    if provider == "claude":
        base["cost_usd"] = 0.0231
    return {**base, **extra}


class Api:
    """Estado do servidor. Os testes mudam os campos direto e leem `recebidos`."""

    def __init__(self) -> None:
        self.trava = threading.RLock()
        self.recebidos: list[tuple[str, dict]] = []
        self.runs: list[dict] = []
        self.jobs: dict[str, dict] = {}
        self.falhar: dict[str, tuple[int, str]] = {}  # caminho -> (status, erro)
        self.respostas: list[list[dict]] = []  # próximas respostas, na ordem; vazio usa uma resposta simples
        self.segurar = False  # True: o trabalho fica rodando até terminar() ou cancelar
        self.demora: dict[str, float] = {}
        self.sem_ia = False
        self.limites: dict[str, dict] = {}
        self.fila = [{"n": 1, "effort": "low", "at": quando(30), "prompt": "Trocar a cor do botão"}]
        self.chat = [{"role": "user", "text": "Oi"}, {"role": "assistant", "text": "Olá, **tudo certo**.", "model": "claude-sonnet-5-5"}]
        self.agentes = [
            {"id": 1, "nome": "Roteirista", "emoji": "", "provider": "claude", "model": "claude-sonnet-5-5", "effort": "high", "papel": "Escreve roteiros curtos."},
            {"id": 2, "nome": "Designer", "emoji": "", "provider": "codex", "model": "gpt-6-astra", "effort": "medium", "papel": "Gera as imagens."},
        ]
        self.receitas = [
            {"id": 1, "nome": "Dez ganchos", "texto": "Dez ganchos sobre {tema}.", "provider": "claude", "model": "claude-haiku-5-5",
             "effort": "low", "fixado": True, "campos": ["tema"]},
        ]
        self.galeria: list[dict] = []
        self.config = {
            "auto_reserva": False, "permissao": None, "permissao_escolhida": False, "permissao_efetiva": "segura",
            "permissao_opcoes": [
                {"id": "segura", "nome": "Segura", "descricao": "Só mexe na pasta de trabalho."},
                {"id": "livre", "nome": "Livre", "descricao": "Age sem pedir confirmação."},
            ],
            "pasta_trabalho": "C:\\Exemplo\\Mesa", "reserva": {"claude": ["codex", "grok"], "codex": ["claude", "grok"], "grok": ["claude", "codex"]},
            "grok": {"id": "grok", "label": "Grok", "available": False},
        }
        self.midia: dict[str, int] = {}

    # ---------- dados ----------

    def guardar(self, op: str, prompt: str, outputs: list[dict], minutos: int = 0, **extra) -> dict:
        with self.trava:
            run = {"id": max([r["id"] for r in self.runs], default=0) + 1, "created_at": quando(minutos), "op": op, "prompt": prompt,
                   "ok": bool(outputs) and all(o["ok"] for o in outputs), "outputs": outputs, **extra}
            self.runs.append(run)
            return run

    def corpos(self, caminho: str) -> list[dict]:
        return [corpo for rota, corpo in self.recebidos if rota == caminho]

    def novo_job(self, data: dict) -> dict:
        kind = data["kind"]
        if kind == "refazer_etapa":
            prompt = next(r["prompt"] for r in self.runs if r["id"] == data["run_id"])
        else:
            prompt = data.get("objetivo") or data.get("prompt") or "Continue de onde parou e conclua o que ficou pendente."
        if data.get("anexos"):
            prompt += "\n\nAnexos: " + "; ".join(f"imagem {item}" for item in data["anexos"])
        job = {"id": f"{len(self.jobs) + 1:012x}", "kind": kind, "prompt": prompt, "status": "running", "ended": False, "outputs": [],
               "run": None, "error": None, "modo": data.get("modo"), "aviso": None, "parent": None, "raiz": None, "plano": [], "resumo": None,
               "resumo_estado": None, "resumo_em": None, "aprovar": bool(data.get("aprovar")), "_inicio": time.time(), "_data": data}
        if kind == "seguir":
            pai = next(r for r in self.runs if r["id"] == data["run_id"])
            job.update(parent=pai["id"], raiz=pai.get("raiz") or pai["id"])
        self.jobs[job["id"]] = job
        if not self.segurar:
            espera = threading.Timer(0.25, self.terminar, [job["id"]])
            espera.daemon = True
            espera.start()
        return job

    def _padrao(self, job: dict) -> list[dict]:
        if self.respostas:
            return self.respostas.pop(0)
        alvo = job["_data"].get("alvo") or job["_data"].get("provider")
        if job["kind"] == "council" or alvo == "todos":
            return [resposta("claude", "Versão do Claude."), resposta("codex", "Versão do Codex.")]
        return [resposta(alvo if alvo in ("claude", "codex") else "claude", "Resposta pronta.")]

    def terminar(self, job_id: str, outputs: list[dict] | None = None, status: str = "done", **extra) -> None:
        with self.trava:
            job = self.jobs.get(job_id)
            if not job or job["ended"]:
                return
            outputs = self._padrao(job) if outputs is None else outputs
            if job["kind"] != "continuar" or outputs:
                fio = {"raiz": job["raiz"], "parent": job["parent"]} if job["raiz"] else {}
                op = "orquestrar" if job["kind"] == "refazer_etapa" else job["kind"]
                if job["plano"]:
                    fio["plano"] = job["plano"]
                job["run"] = self.guardar(op, job["prompt"], outputs, **fio, **extra)
            job.update(outputs=outputs, status=status, ended=True, _fim=time.time())

    @staticmethod
    def publico(job: dict) -> dict:
        saida = {k: v for k, v in job.items() if not k.startswith("_")}
        saida["elapsed_ms"] = int((job.get("_fim", time.time()) - job["_inicio"]) * 1000)
        return saida

    # ---------- rotas ----------

    def get(self, path: str, q: dict) -> dict:
        if path == "/api/projetos":
            return {"ativo": 0, "projetos": []}
        if path == "/api/fila-ias":
            return {"items": [], "pausada": False, "limites": {}}
        if path == "/api/status":
            def ia(nome, label, detalhe):
                return {"id": nome, "label": label, "available": not self.sem_ia, "detail": detalhe, "limite": self.limites.get(nome)}
            return {"providers": [
                {"id": "cursor", "label": "Cursor", "available": True, "detail": "Este chat."},
                ia("claude", "Claude", "Claude Code nesta máquina"), ia("codex", "Codex", "Codex nesta máquina"),
                {"id": "grok", "label": "Grok", "available": False, "detail": "Grok: indisponível"}]}
        if path == "/api/config":
            return self.config
        if path == "/api/models":
            return {"cursor": [{"id": "grok-4.7", "name": "Grok 4.7 · este chat"}],
                    "claude": [{"id": "claude-haiku-5-5", "name": "Haiku 5.5"}, {"id": "claude-sonnet-5-5", "name": "Sonnet 5.5"},
                               {"id": "claude-opus-5-5", "name": "Opus 5.5"}],
                    "codex": [{"id": "gpt-6-astra", "name": "GPT-6-Astra"}, {"id": "gpt-6-sol", "name": "GPT-6-Sol"}]}
        if path == "/api/rota":
            return {"rota": {"provider": "claude", "model": "claude-sonnet-5-5", "effort": "medium", "porque": "O pedido é de texto."}}
        if path == "/api/history":
            busca = q.get("q", "").lower()
            runs = [dict(r) for r in sorted(self.runs, key=lambda r: -r["id"])]
            if q.get("antes_de"):
                runs = [r for r in runs if r["id"] < int(q["antes_de"])]
            achados = []
            for r in runs:
                r["continuacoes"] = sum(1 for x in self.runs if x.get("raiz") == r["id"])
                if busca:
                    onde = next((t for t in [r["prompt"], *(o["text"] for o in r["outputs"])] if busca in t.lower()), None)
                    if onde is None:
                        continue
                    r["achado"] = {"onde": "pedido" if onde == r["prompt"] else "resposta · claude", "trecho": onde[:120]}
                achados.append(r)
            limite = int(q.get("limit", "30"))
            return {"runs": achados[:limite], "mais": len(achados) > limite}
        achado = re.fullmatch(r"/api/history/(\d+)/fio", path)
        if achado:
            run = next((r for r in self.runs if r["id"] == int(achado[1])), None)
            if not run:
                raise KeyError(path)
            raiz = run.get("raiz") or run["id"]
            return {"runs": [r for r in self.runs if r["id"] == raiz or r.get("raiz") == raiz]}
        if path == "/api/jobs":
            return {"jobs": [self.publico(j) for j in self.jobs.values()]}
        if path.startswith("/api/jobs/"):
            return {"job": self.publico(self.jobs[path.rsplit("/", 1)[1]])}
        if path == "/api/fila":
            return {"items": self.fila}
        if path == "/api/agents":
            return {"agents": self.agentes}
        if path == "/api/chats":
            return {"chats": [{"id": f"{q['fonte']}-1", "title": f"Conversa do {q['fonte']}", "updated": quando(60)}]}
        if path == "/api/chat/versao":
            return {"versao": str(len(self.chat))}
        if path == "/api/chat":
            return {"title": f"Conversa do {q['fonte']}", "messages": self.chat}
        if path == "/api/github":
            return {"gh": False, "nota": "O gh não está instalado.", "repos": [{"name": "site", "path": "C:\\Exemplo\\site", "remote": "https://github.com/exemplo/site"}]}
        if path == "/api/plugins":
            return {"installed": [{"name": "exemplo-legendas", "kind": "skill", "origem": "Claude", "path": "C:\\Exemplo\\legendas"}],
                    "connectors": [{"origem": "Claude", "name": "exemplo-agenda"}]}
        if path == "/api/uso":
            dias = [{"dia": (datetime.now() - timedelta(days=n)).date().isoformat(), "custo": 0.1 * n, "pedidos": n, "ms": 1000,
                     "por_ia": {"claude": {"custo": 0.1 * n, "pedidos": n, "ms": 1000}}} for n in range(int(q.get("dias", 14)) - 1, -1, -1)]
            claude = {"custo": 0.42, "pedidos": 9, "ms": 90000, "por_ia": {"claude": {"custo": 0.42, "pedidos": 7, "ms": 60000}, "codex": {"custo": 0, "pedidos": 2, "ms": 30000}}}
            return {"hoje": {"dia": dias[-1]["dia"], **claude}, "sete_dias": claude, "periodo": {"dias": 14, "por_ia": claude["por_ia"]}, "dias": dias,
                    "maiores": [{"run_id": 1, "dia": dias[-1]["dia"], "provider": "claude", "model": "claude-sonnet-5-5", "custo": 0.2, "ms": 1, "prompt": "Roteiro"}],
                    "teto": {"usd": 2.0, "avisar_em": 0.8, "gasto_hoje": 0.42, "nivel": "ok", "aviso": ""}, "nota": "O Codex não informa custo."}
        if path == "/api/modelos-pedido":
            return {"modelos": self.receitas}
        if path == "/api/galeria":
            itens = [i for i in self.galeria if not q.get("tipo") or i["tipo"] == q["tipo"]]
            return {"total": len(itens), "itens": itens}
        if path == "/api/manutencao":
            return {"backups": [], "ultimo_backup": None, "manter": 7, "dias": 30, "aviso": "", "log_bytes": 0,
                    "limpeza": {"dias": 30, "total_arquivos": 1, "total_bytes": 2048, "total_humano": "2 KB",
                                "pastas": {"geradas": {"arquivos": 3, "bytes": 9000, "velhos": 1, "velhos_bytes": 2048,
                                                       "amostra": [{"nome": "velha.png", "bytes": 2048, "em": "2026-01-02"}]}}}}
        if path == "/api/midia" and q.get("info"):
            return {"existe": q["path"] in self.midia, "bytes": self.midia.get(q["path"], 0)}
        raise KeyError(path)

    def post(self, path: str, data: dict) -> dict:
        if path == "/api/juntar":
            from mesa.ops import pedido_juntar
            run = next(r for r in self.runs if r["id"] == data["origem"])
            pedido = dict(data, kind="seguir", prompt=pedido_juntar(run))
            return {"job": self.publico(self.novo_job(pedido))}
        if path == "/api/jobs":
            return {"job": self.publico(self.novo_job(data))}
        achado = re.fullmatch(r"/api/jobs/(\w+)/(cancel|resumo|etapa)", path)
        if achado:
            job = self.jobs[achado[1]]
            if achado[2] == "cancel":
                self.terminar(job["id"], [*job["outputs"], resposta("claude", "Só o começo.", ok=False, error="Cancelado.")] if job["kind"] != "orquestrar" else [], "cancelled")
            elif achado[2] == "resumo":
                job.update(resumo="**Feito:** começo.\n**Faltando:** o resto.", resumo_estado="pronto", resumo_em=quando())
            else:
                job["plano"][data["indice"]]["estado"] = "pronto" if data["acao"] == "aprovar" else "trabalhando"
            return {"job": self.publico(job)}
        if path == "/api/config":
            self.config.update({k: v for k, v in data.items() if k in self.config})
            if "permissao" in data:
                self.config.update(permissao_escolhida=True, permissao_efetiva=data["permissao"])
            return self.config
        if path == "/api/history/fixar":
            next(r for r in self.runs if r["id"] == data["id"])["fixadas"] = data["fixadas"]
            return {"fixadas": data["fixadas"]}
        if path == "/api/history/apagar":
            self.runs[:] = [r for r in self.runs if r["id"] != data["id"] and not (data.get("tudo") and r.get("raiz") == data["id"])]
            return {"ok": True}
        if path == "/api/contexto":
            return {"ias": [{"ia": "claude", "modo": "real", "texto": "", "acrescentado": "Só as regras."}], "fixadas": []}
        if path == "/api/contexto/chat":
            return {"texto": "Texto da conversa."}
        if path == "/api/agents/salvar":
            agente = {**data, "id": data["id"] or max(a["id"] for a in self.agentes) + 1}
            self.agentes[:] = [a for a in self.agentes if a["id"] != agente["id"]] + [agente]
            return {"agent": agente}
        if path == "/api/agents/apagar":
            self.agentes[:] = [a for a in self.agentes if a["id"] != data["id"]]
        if path == "/api/fila/limpar":
            self.fila.clear()
        if path == "/api/modelos-pedido/salvar":
            novo = {**data, "id": data["id"] or max([r["id"] for r in self.receitas], default=0) + 1, "campos": re.findall(r"\{([^{}]+)\}", data["texto"])}
            self.receitas[:] = [r for r in self.receitas if r["id"] != novo["id"]] + [novo]
        if path == "/api/modelos-pedido/apagar":
            self.receitas[:] = [r for r in self.receitas if r["id"] != data["id"]]
        if path == "/api/uso/teto":
            return {"teto": {"usd": float(data["usd"])}}
        if path == "/api/comando":
            return {"ok": True, "code": 0, "output": "saída do comando"}
        if path == "/api/clonar":
            return {"path": "C:\\Exemplo\\novo"}
        if path == "/api/manutencao/backup":
            return {"feito": True, "arquivo": "mesa.db"}
        if path == "/api/manutencao/limpar":
            return {"apagados": 1, "liberados": 2048, "liberados_humano": "2 KB", "erros": []}
        return {"ok": True}


def servir(api: Api, porta: int = 0) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args) -> None:
            pass

        def _sai(self, code: int, corpo: bytes, tipo: str) -> None:
            try:
                self.send_response(code)
                self.send_header("Content-Type", tipo)
                self.send_header("Content-Length", str(len(corpo)))
                self.send_header("Cache-Control", "no-store")
                if tipo.startswith("text/html"):
                    self.send_header("Content-Security-Policy", server.CSP)
                self.end_headers()
                self.wfile.write(corpo)
            except ConnectionError:
                pass

        def _api(self, path: str, tratar) -> None:
            time.sleep(api.demora.get(path, 0))
            if path in api.falhar:
                code, erro = api.falhar[path]
                return self._sai(code, json.dumps({"error": erro}).encode(), "application/json")
            try:
                with api.trava:
                    corpo = json.dumps(tratar()).encode()
                self._sai(200, corpo, "application/json")
            except (KeyError, StopIteration):
                self._sai(404, b'{"error": "nao encontrado"}', "application/json")

        def do_GET(self) -> None:  # noqa: N802
            url = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            if url.path.startswith("/api/") and not (url.path in ("/api/previa", "/api/midia") and not q.get("info")):
                return self._api(url.path, lambda: api.get(url.path, q))
            if url.path in server.STATIC and server.STATIC[url.path][0] != "favicon.ico":
                nome, tipo = server.STATIC[url.path]
                return self._sai(200, (config.WEB / nome).read_bytes(), tipo)
            # Imagem de exemplo: um quadro desenhado na hora (nada vem do disco).
            cor = f"hsl({sum(q.get('path', 'x').encode()) % 360} 45% 55%)"
            svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 60 80" width="600" height="800"><path fill="{cor}" d="M0 0h60v80H0z"/><circle cx="30" cy="46" r="16" fill="#fff" opacity=".7"/></svg>'
            self._sai(200, svg.encode(), "image/svg+xml")

        def do_POST(self) -> None:  # noqa: N802
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
            api.recebidos.append((self.path, data))
            self._api(self.path, lambda: api.post(self.path, data))

        def do_PUT(self) -> None:  # noqa: N802
            url = urlparse(self.path)
            corpo = self.rfile.read(int(self.headers["Content-Length"]))
            nome = unquote(parse_qs(url.query)["name"][0])
            api.recebidos.append((url.path, {"name": nome, "bytes": len(corpo)}))
            self._api(url.path, lambda: {"file": {"path": f"C:\\Exemplo\\anexos\\0123abcd-{nome}", "name": nome}})

    class Servidor(ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, request, client_address) -> None:
            pass

    servidor = Servidor(("127.0.0.1", porta), Handler)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    return servidor
