"""Orquestração de agentes, resumo "Feito / Faltando", inatividade, inventário e recuperação.

Sem rede e sem IA de verdade: tudo mockado. Rodar: py -3 -I -m unittest discover -s tests
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mesa import config, inventario, jobs, ops, orquestra, procs, providers, resumo, store  # noqa: E402
from mesa.providers import Reply  # noqa: E402
from tests.test_mesa import ServerCase, TempData, wait_status  # noqa: E402

GERAR_REAL = resumo.gerar  # o TempData troca por um falso; este é o de verdade
SID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
TID = "01900000-0000-7000-8000-0000000000a1"


def rep(provider: str, text: str = "ok", *, ok: bool = True, **extra) -> Reply:
    reply = Reply(provider=provider, ok=ok, text=text if ok else extra.pop("partial", ""), model="m", ms=5, error=None if ok else extra.pop("error", "erro"))
    for key, value in extra.items():
        setattr(reply, key, value)
    return reply


class HomeCase(TempData):
    """Path.home() aponta para uma pasta temporária (sessões do Claude/Codex e imagens de mentira)."""

    def setUp(self) -> None:
        super().setUp()
        self.home = Path(self._tmp.name) / "home"
        self.home.mkdir()
        patch = mock.patch.object(Path, "home", return_value=self.home)
        patch.start()
        self._patches.append(patch)
        providers._session_paths.clear()

    def claude_session(self, sid: str, lines: list[dict]) -> Path:
        folder = self.home / ".claude" / "projects" / "C--proj"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{sid}.jsonl"
        path.write_text("\n".join(json.dumps(line) for line in lines) + "\n", encoding="utf-8")
        return path

    def codex_images(self, tid: str, count: int, mtime: float | None = None) -> list[Path]:
        folder = self.home / ".codex" / "generated_images" / tid
        folder.mkdir(parents=True, exist_ok=True)
        made = []
        for index in range(count):
            path = folder / f"ig_{index:02d}.png"
            path.write_bytes(b"\x89PNG fake")
            if mtime:
                os.utime(path, (mtime, mtime))
            made.append(path)
        return made

    def codex_rollout(self, tid: str) -> Path:
        folder = self.home / ".codex" / "sessions" / "2026" / "11" / "04"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"rollout-2026-11-04T17-52-44-{tid}.jsonl"
        path.write_text(json.dumps({"timestamp": "2026-11-04T20:52:44Z", "type": "session_meta", "payload": {"id": tid}}) + "\n", encoding="utf-8")
        return path


# ---------- agentes ----------


class TestAgentes(TempData):
    def test_semente_crud(self):
        nomes = [agent["nome"] for agent in store.list_agents()]
        self.assertEqual(nomes, ["Roteirista", "Revisor", "Designer de imagens", "Programador"])
        novo = store.save_agent({"nome": "Pesquisador", "provider": "claude", "model": "claude-haiku-5-5", "effort": "low", "papel": "pesquisa"})
        self.assertEqual(store.get_agent(novo["id"])["nome"], "Pesquisador")
        store.save_agent({"id": novo["id"], "nome": "Pesquisa", "provider": "codex"})
        self.assertEqual(store.get_agent(novo["id"])["provider"], "codex")
        for agent in store.list_agents():
            store.delete_agent(agent["id"])
        self.assertEqual(store.list_agents(), [], "apagou todos: a semente não volta")
        with self.assertRaises(ValueError):
            store.save_agent({"nome": "x", "provider": "gemini"})


class TestAgentesEndpoints(ServerCase):
    def test_crud_http(self):
        code, data = self.request("GET", "/api/agents")
        self.assertEqual(code, 200)
        self.assertEqual(len(data["agents"]), 4)
        code, data = self.request("POST", "/api/agents/salvar", {"nome": "Novo", "provider": "claude"})
        self.assertEqual(code, 200)
        code, _ = self.request("POST", "/api/agents/apagar", {"id": data["agent"]["id"]})
        self.assertEqual(code, 200)
        code, _ = self.request("POST", "/api/agents/apagar", {"id": 9999})
        self.assertEqual(code, 404)


# ---------- plano ----------


class TestPlano(TempData):
    def setUp(self):
        super().setUp()
        self.agentes = store.list_agents()

    def test_repara_nome_dependencia_e_imagem(self):
        bruto = {
            "tarefas": [
                {"agente": "roteirista", "titulo": "Roteiro", "pedido": "escreva", "depende_de": [3, -1]},
                {"agente": "Revisora", "titulo": "Revisão", "pedido": "revise", "depende_de": [0, 0, 1]},
                {"agente": "Fotógrafo", "titulo": "Fotos", "pedido": "gere uma imagem do sertão", "depende_de": ["0"]},
            ]
        }
        tarefas = orquestra.reparar_plano(bruto, self.agentes, "obj")
        self.assertEqual([t["agente"] for t in tarefas], ["Roteirista", "Revisor", "Designer de imagens"])
        self.assertEqual(tarefas[0]["depende_de"], [])
        self.assertEqual(tarefas[1]["depende_de"], [0])
        self.assertEqual(tarefas[2]["depende_de"], [0])

    def test_extrai_json_com_cerca(self):
        texto = 'Claro!\n```json\n{"tarefas": [{"agente": "Revisor", "titulo": "t", "pedido": "p"}]}\n```'
        self.assertEqual(orquestra._extrair_json(texto)["tarefas"][0]["agente"], "Revisor")
        with self.assertRaises(ValueError):
            orquestra._extrair_json("sem json")


class TestOrquestrar(TempData):
    def setUp(self):
        super().setUp()
        self.agentes = {agent["nome"]: agent for agent in store.list_agents()}

    def plano_json(self) -> str:
        return json.dumps(
            {
                "tarefas": [
                    {"agente": "Roteirista", "titulo": "Roteiro", "pedido": "escreva o roteiro", "depende_de": []},
                    {"agente": "Programador", "titulo": "Script", "pedido": "faça o script", "depende_de": []},
                    {"agente": "Revisor", "titulo": "Revisão", "pedido": "revise tudo", "depende_de": [0, 1]},
                ]
            }
        )

    def test_paralelo_dependencia_e_entrega(self):
        janelas: dict[str, tuple[float, float]] = {}
        pedidos: dict[str, str] = {}
        sistemas: dict[str, str] = {}

        def fake_ask(provider, prompt, *, system=None, model=None, effort=None, **kwargs):
            inicio = time.time()
            if "Sua parte (Roteiro)" in prompt or "Sua parte (Script)" in prompt:
                time.sleep(0.4)
            chave = "entrega" if "Entregue a versão final" in prompt else prompt.split("Sua parte (")[1].split(")")[0]
            pedidos[chave] = prompt
            sistemas[chave] = system or ""
            janelas[chave] = (inicio, time.time())
            return rep(provider, f"saída {chave}")

        planos = []
        with mock.patch.object(providers, "ask_text", return_value=rep("claude", self.plano_json())), mock.patch.object(
            providers, "ask", side_effect=fake_ask
        ):
            run = orquestra.orquestrar("vídeo do sertão", plano_cb=lambda p: planos.append(p))
        self.assertEqual(run["op"], "orquestrar")
        roteiro, script, revisao = janelas["Roteiro"], janelas["Script"], janelas["Revisão"]
        self.assertLess(max(roteiro[0], script[0]), min(roteiro[1], script[1]), "as duas independentes rodaram juntas")
        self.assertGreaterEqual(revisao[0], max(roteiro[1], script[1]) - 0.01, "a dependente esperou as duas")
        self.assertIn("saída Roteiro", pedidos["Revisão"])
        self.assertIn("saída Script", pedidos["Revisão"])
        self.assertEqual(sistemas["Roteiro"], self.agentes["Roteirista"]["papel"])
        ids = [item["task_id"] for item in run["outputs"]]
        self.assertEqual(ids[0], "plano")
        self.assertEqual(ids[-1], "entrega")
        self.assertIn("Revisor · Revisão", ids)
        self.assertTrue(all(t["estado"] == "pronto" for t in run["plano"]))
        self.assertTrue(any(t["estado"] == "trabalhando" for p in planos for t in p), "o plano ao vivo mostrou quem trabalhava")
        self.assertTrue(run["ok"])

    def test_plano_invalido_cai_no_padrao(self):
        with mock.patch.object(providers, "ask_text", return_value=rep("claude", "não sei")) as plan, mock.patch.object(
            providers, "ask", side_effect=lambda p, prompt, **k: rep(p, "feito")
        ):
            run = orquestra.orquestrar("objetivo", agentes_ids=[self.agentes["Revisor"]["id"]], juntar=False)
        self.assertEqual(plan.call_count, 2, "tentou de novo uma vez")
        self.assertEqual(len(run["plano"]), 1)
        self.assertIn("não devolveu um plano válido", run["outputs"][0]["text"])

    def test_falha_pula_dependente(self):
        def fake_ask(provider, prompt, **kwargs):
            if "Sua parte (Roteiro)" in prompt:
                return rep(provider, ok=False, error="quebrou")
            return rep(provider, "ok")

        with mock.patch.object(providers, "ask_text", return_value=rep("claude", self.plano_json())), mock.patch.object(
            providers, "ask", side_effect=fake_ask
        ):
            run = orquestra.orquestrar("x")
        estados = {t["titulo"]: t["estado"] for t in run["plano"]}
        self.assertEqual(estados, {"Roteiro": "erro", "Script": "pronto", "Revisão": "pulado"})
        self.assertFalse(run["ok"])

    def test_troca_de_modelo_so_desta_vez(self):
        rev = self.agentes["Revisor"]
        usados = []
        with mock.patch.object(
            providers, "ask_text", return_value=rep("claude", json.dumps({"tarefas": [{"agente": "Revisor", "titulo": "R", "pedido": "p"}]}))
        ), mock.patch.object(providers, "ask", side_effect=lambda p, prompt, **k: usados.append(k) or rep(p, "ok")):
            orquestra.orquestrar("x", agentes_ids=[rev["id"]], overrides={str(rev["id"]): {"model": "claude-opus-5-5", "effort": "high"}})
        self.assertEqual((usados[0]["model"], usados[0]["effort"]), ("claude-opus-5-5", "high"))
        self.assertEqual(store.get_agent(rev["id"])["model"], rev["model"], "o cadastro não mudou")

    def test_orquestrar_sobre_fio_entra_na_conversa(self):
        base = store.save_run("ask", "pedido", True, {"outputs": [rep("claude", "antes").as_dict()]})
        with mock.patch.object(providers, "ask_text", return_value=rep("claude", self.plano_json())) as plan, mock.patch.object(
            providers, "ask", side_effect=lambda p, prompt, **k: rep(p, "ok")
        ):
            run = orquestra.orquestrar("continue", run_id=base["id"], juntar=False)
        self.assertEqual(run["raiz"], base["id"])
        self.assertIn("antes", plan.call_args.args[1], "o contexto do fio foi para o planejador")
        self.assertEqual([r["id"] for r in store.fio(base["id"])], [base["id"], run["id"]])


class TestOrquestrarJob(ServerCase):
    def test_cancelar_no_meio(self):
        plano = json.dumps({"tarefas": [{"agente": "Revisor", "titulo": "Lento", "pedido": "p"}, {"agente": "Revisor", "titulo": "Depois", "pedido": "q", "depende_de": [0]}]})

        def slow(provider, prompt, **kwargs):
            try:
                procs.run([sys.executable, "-c", "import time; time.sleep(60)"], timeout=120)
            except procs.Cancelled:
                return rep(provider, ok=False, error=providers.CANCELLED)
            return rep(provider, "não devia")

        with mock.patch.object(providers, "ask_text", return_value=rep("claude", plano)), mock.patch.object(providers, "ask", side_effect=slow):
            _, data = self.request("POST", "/api/jobs", {"kind": "orquestrar", "objetivo": "x"})
            job_id = data["job"]["id"]
            end = time.time() + 10
            while time.time() < end and not procs._procs.get(job_id):
                time.sleep(0.05)
            code, _ = self.request("POST", f"/api/jobs/{job_id}/cancel", {})
            self.assertEqual(code, 200)
            done = wait_status(job_id, {"cancelled"})
        estados = {t["titulo"]: t["estado"] for t in done["plano"]}
        self.assertEqual(estados["Lento"], "cancelado")
        self.assertIn(estados["Depois"], {"cancelado", "pulado"})
        self.assertEqual(done["run"]["op"], "orquestrar")


# ---------- seguir com modelo por IA ----------


class TestSeguirModelos(TempData):
    def test_modelo_por_ia(self):
        claude = rep("claude", "c", session_id=SID, cwd="C:\\p")
        codex = rep("codex", "x", session_id=TID, cwd="C:\\p")
        base = store.save_run("council", "p", True, {"outputs": [claude.as_dict(), codex.as_dict()]})
        calls = {}
        with mock.patch.object(providers, "claude_session_exists", return_value=True), mock.patch.object(
            providers, "resume_claude", side_effect=lambda s, c, t, **k: calls.setdefault("claude", k) and rep("claude") or rep("claude")
        ), mock.patch.object(providers, "resume_codex", side_effect=lambda s, t, **k: calls.setdefault("codex", k) and rep("codex") or rep("codex")):
            ops.seguir(
                base["id"],
                "siga",
                modelos={"claude": {"model": "claude-opus-5-5", "effort": "max"}, "codex": {"model": "gpt-6-luna", "effort": ""}},
            )
        self.assertEqual(calls["claude"], {"model": "claude-opus-5-5", "effort": "max"})
        self.assertEqual(calls["codex"]["model"], "gpt-6-luna")

    def test_padrao_e_o_ultimo_usado(self):
        self.assertEqual(ops.escolha_modelo("claude", {"model": "claude-haiku-5-5", "effort": "low"}, None, None, None), ("claude-haiku-5-5", "low"))
        self.assertEqual(ops.escolha_modelo("claude", {"model": "a"}, "b", None, {"claude": {"model": "c"}})[0], "c")


# ---------- resumo ----------


class TestResumo(HomeCase):
    def test_coleta_sessao_claude(self):
        self.claude_session(
            SID,
            [
                {"type": "assistant", "timestamp": "2026-11-04T20:00:00Z", "message": {"content": [{"type": "text", "text": "Vou criar o roteiro."}]}},
                {
                    "type": "assistant",
                    "timestamp": "2026-11-04T20:00:05Z",
                    "message": {"content": [{"type": "tool_use", "name": "Write", "input": {"file_path": "C:\\Users\\x\\roteiro.md"}}]},
                },
            ],
        )
        job = {"kind": "ask", "prompt": "faça", "outputs": [{"provider": "claude", "ok": False, "error": "Cancelado.", "session_id": SID}]}
        material = resumo.coletar(job)
        self.assertIn("Vou criar o roteiro.", material["evidencia"])
        self.assertIn("C:\\Users\\x\\roteiro.md", material["arquivos"])

    def test_coleta_eventos_codex_ao_vivo(self):
        stdout = "\n".join(
            json.dumps(line)
            for line in [
                {"type": "thread.started", "thread_id": TID},
                {"type": "item.completed", "item": {"type": "command_execution", "command": "ffmpeg -i a.mp4"}},
                {"type": "item.completed", "item": {"type": "file_change", "changes": [{"path": "C:\\v\\corte.mp4", "kind": "add"}]}},
                {"type": "item.completed", "item": {"type": "agent_message", "text": "Cortei o primeiro trecho."}},
            ]
        )
        live = [{"provider": "codex", "session_id": TID, "started": 0, "stdout": stdout}]
        material = resumo.coletar({"kind": "ask", "prompt": "corte", "outputs": []}, live)
        self.assertIn("ffmpeg -i a.mp4", material["evidencia"])
        self.assertIn("C:\\v\\corte.mp4", material["arquivos"])
        self.assertEqual(material["ultimo_texto"], "Cortei o primeiro trecho.")

    def test_fallback_mecanico(self):
        material = {"evidencia": "x", "arquivos": ["C:\a.png"], "ferramentas": ["Write C:\a.png"], "ultimo_texto": "meio", "plano": []}
        with mock.patch.object(providers, "ask_text", return_value=rep("claude", ok=False, error="sem rede")):
            texto, estado = GERAR_REAL(material)
        self.assertEqual(estado, "mecanico")
        self.assertIn("**Feito:**", texto)
        self.assertIn("C:\a.png", texto)


class TestResumoJobs(ServerCase):
    def _slow_ask(self, provider, prompt, **kwargs):
        try:
            procs.run([sys.executable, "-c", "import time; time.sleep(60)"], timeout=120, meta={"provider": "claude", "session_id": SID})
        except procs.Cancelled:
            return rep(provider, ok=False, error=providers.CANCELLED, interrupted=True)
        return rep(provider, "fim")

    def test_botao_resumo_nao_interrompe(self):
        with mock.patch.object(providers, "ask", side_effect=self._slow_ask):
            _, data = self.request("POST", "/api/jobs", {"kind": "ask", "prompt": "demora", "provider": "claude"})
            job_id = data["job"]["id"]
            end = time.time() + 10
            while time.time() < end and not procs._procs.get(job_id):
                time.sleep(0.05)
            code, data = self.request("POST", f"/api/jobs/{job_id}/resumo", {})
            self.assertEqual(code, 200)
            end = time.time() + 10
            while time.time() < end and jobs.get(job_id)["resumo_estado"] == "gerando":
                time.sleep(0.05)
            job = jobs.get(job_id)
            self.assertEqual(job["status"], "running", "a IA continua trabalhando")
            self.assertEqual(job["resumo"], "**Feito:** teste")
            self.assertTrue(job["resumo_em"])
            self.request("POST", f"/api/jobs/{job_id}/cancel", {})
            wait_status(job_id, {"cancelled"})

    def test_resumo_automatico_ao_cancelar_vai_para_o_historico(self):
        with mock.patch.object(providers, "ask", side_effect=self._slow_ask):
            _, data = self.request("POST", "/api/jobs", {"kind": "ask", "prompt": "demora", "provider": "claude"})
            job_id = data["job"]["id"]
            end = time.time() + 10
            while time.time() < end and not procs._procs.get(job_id):
                time.sleep(0.05)
            self.request("POST", f"/api/jobs/{job_id}/cancel", {})
            done = wait_status(job_id, {"cancelled"})
            self.assertIn(done["resumo_estado"], {"gerando", "pronto"})
            end = time.time() + 10
            while time.time() < end and jobs.get(job_id)["resumo_estado"] == "gerando":
                time.sleep(0.05)
        self.assertEqual(store.get_run(done["run"]["id"])["resumo"], "**Feito:** teste")

    def test_resumo_automatico_em_timeout_e_erro(self):
        for error in (providers.IDLE_MESSAGE.format(ia="Codex"), "Codex saiu com código 1"):
            with self.subTest(error=error), mock.patch.object(
                providers, "ask", return_value=rep("codex", ok=False, error=error, interrupted=True, session_id=TID)
            ):
                _, data = self.request("POST", "/api/jobs", {"kind": "ask", "prompt": "x", "provider": "codex"})
                job_id = data["job"]["id"]
                done = wait_status(job_id, {"done"})
                end = time.time() + 10
                while time.time() < end and jobs.get(job_id)["resumo_estado"] != "pronto":
                    time.sleep(0.05)
                self.assertEqual(jobs.get(job_id)["resumo"], "**Feito:** teste")
                self.assertEqual(store.get_run(done["run"]["id"])["resumo"], "**Feito:** teste")


# ---------- inatividade ----------


class TestInatividade(HomeCase):
    def test_quem_emite_saida_nao_morre(self):
        code = "import time,sys\nfor i in range(8):\n    print(i, flush=True); time.sleep(0.25)\n"
        result = procs.run([sys.executable, "-c", code], timeout=30, idle=0.8)
        self.assertEqual(result.returncode, 0)
        self.assertIn("7", result.stdout)

    def test_mudo_morre_e_devolve_parcial(self):
        code = "import time\nprint('comecei', flush=True)\ntime.sleep(30)\n"
        started = time.time()
        with self.assertRaises(subprocess.TimeoutExpired) as caught:
            procs.run([sys.executable, "-c", code], timeout=60, idle=1.0)
        self.assertLess(time.time() - started, 10)
        self.assertIn("comecei", caught.exception.output)

    def test_watch_conta_como_sinal_de_vida(self):
        alvo = Path(self._tmp.name) / "vivo.txt"
        alvo.write_text("0")
        parar = threading.Event()

        def mexe():
            while not parar.is_set():
                alvo.write_text(str(time.time()))
                time.sleep(0.2)

        mexedor = threading.Thread(target=mexe, daemon=True)
        mexedor.start()
        try:
            result = procs.run(
                [sys.executable, "-c", "import time; time.sleep(2.5)"], timeout=30, idle=1.0, watch=lambda: alvo.stat().st_mtime
            )
        finally:
            parar.set()
        self.assertEqual(result.returncode, 0)

    def test_codex_cortado_publica_imagens_e_guarda_thread(self):
        self.codex_images(TID, 3)
        stdout = json.dumps({"type": "thread.started", "thread_id": TID}) + "\n"
        boom = subprocess.TimeoutExpired(["codex"], 5400, output=stdout)
        with mock.patch.object(providers, "find_codex", return_value="codex.exe"), mock.patch.object(providers.procs, "run", side_effect=boom), mock.patch.object(
            config, "WEB", Path(self._tmp.name) / "web"
        ):
            reply = providers.ask_codex("gere 20 imagens do sertão")
        self.assertFalse(reply.ok)
        self.assertTrue(reply.interrupted)
        self.assertEqual(reply.session_id, TID)
        self.assertEqual(len(reply.images), 3)
        self.assertIn("sem sinal de vida", reply.error)


# ---------- sessão gravada na hora, inventário e lembrar ----------


class TestSessaoAntecipada(ServerCase):
    def test_thread_do_codex_e_gravada_antes_do_fim(self):
        linha = json.dumps({"type": "thread.started", "thread_id": TID})
        code = f"import time\nprint({linha!r}, flush=True)\ntime.sleep(30)\n"
        seen = threading.Event()

        def fake_ask(provider, prompt, **kwargs):
            try:
                procs.run([sys.executable, "-c", code], timeout=60, meta={"provider": "codex"})
            except procs.Cancelled:
                return rep("codex", ok=False, error=providers.CANCELLED)
            return rep("codex")

        with mock.patch.object(providers, "ask", side_effect=fake_ask), mock.patch.object(resumo, "iniciar"):
            _, data = self.request("POST", "/api/jobs", {"kind": "ask", "prompt": "x", "provider": "codex"})
            job_id = data["job"]["id"]
            end = time.time() + 10
            vivos = {}
            while time.time() < end:
                vivos = jobs._vivos_ler()
                if vivos.get(job_id, {}).get("sessions"):
                    seen.set()
                    break
                time.sleep(0.05)
            self.request("POST", f"/api/jobs/{job_id}/cancel", {})
            wait_status(job_id, {"cancelled"})
        self.assertTrue(seen.is_set(), "a thread não foi gravada enquanto rodava")
        self.assertEqual(vivos[job_id]["sessions"][0]["session_id"], TID)
        self.assertNotIn(job_id, jobs._vivos_ler(), "terminou: sai da lista de vivos")


class TestRecuperar(HomeCase):
    def test_job_interrompido_por_reinicio_vira_run_com_resumo(self):
        jobs._vivos_gravar(
            {
                "abc123abc123": {
                    "kind": "seguir",
                    "prompt": "gere as imagens",
                    "started": time.time() - 60,
                    "raiz": None,
                    "parent": None,
                    "sessions": [{"provider": "codex", "session_id": TID, "model": "gpt-6-astra", "cwd": "C:\\p"}],
                    "outputs": [],
                    "plano": [],
                }
            }
        )
        self.codex_images(TID, 2)
        saved = jobs.recover(background=False)
        self.assertEqual(len(saved), 1)
        run = store.get_run(saved[0]["id"])
        output = run["outputs"][0]
        self.assertEqual(output["session_id"], TID)
        self.assertTrue(output["interrupted"])
        self.assertEqual(len(output["inventario"]["imagens"]), 2)
        self.assertEqual(run["resumo"], "**Feito:** teste")
        self.assertEqual(jobs._vivos_ler(), {})


class TestInventario(HomeCase):
    def test_lembrar_no_prompt_de_continuacao(self):
        imagens = [str(path) for path in self.codex_images(TID, 2)]
        out = rep("codex", ok=False, error="cortado", session_id=TID, cwd="C:\\p", interrupted=True)
        out.inventario = {"arquivos": ["C:\\v\\roteiro.md"], "imagens": imagens, "texto": ""}
        base = store.save_run("ask", "20 imagens", False, {"outputs": [out.as_dict()], "resumo": "**Feito:** 2 de 20"})
        enviados = []
        with mock.patch.object(providers, "resume_codex", side_effect=lambda s, texto, **k: enviados.append(texto) or rep("codex")):
            ops.seguir(base["id"], "", alvo="codex")
        texto = enviados[0]
        self.assertIn("NÃO refaça", texto)
        self.assertIn(imagens[0], texto)
        self.assertIn("C:\\v\\roteiro.md", texto)
        self.assertIn("2 de 20", texto)
        self.assertIn("gere só as que faltam", texto)

    def test_lembrar_no_modo_texto(self):
        out = rep("codex", ok=False, error="cortado")
        out.inventario = {"arquivos": [], "imagens": ["C:\\img\\01.png"], "texto": ""}
        base = store.save_run("ask", "x", False, {"outputs": [out.as_dict()]})
        with mock.patch.object(providers, "ask_codex", side_effect=lambda prompt, **k: rep("codex", prompt)) as ask:
            ops.seguir(base["id"], "continue", alvo="codex")
        self.assertIn("C:\\img\\01.png", ask.call_args.args[0])

    def test_backfill_por_janela_de_horario(self):
        fim = time.time() - 3600
        self.codex_images(TID, 15, mtime=fim - 120)
        self.codex_images("01a1a8ff-0000-7000-8000-000000000000", 2, mtime=fim - 86400)  # outra conversa, outro dia
        self.codex_rollout(TID)
        out = {"provider": "codex", "ok": False, "error": "O Codex não respondeu em 10 minutos.", "ms": 600000, "session_id": None}
        created = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(fim))
        run = store.save_run("seguir", "imagens", False, {"outputs": [out]})
        run["created_at"] = created
        store_run = dict(run)
        runs = inventario.backfill([store_run])
        novo = runs[0]["outputs"][0]
        self.assertEqual(len(novo["inventario"]["imagens"]), 15)
        self.assertEqual(novo["session_id"], TID, "a conversa real foi achada pela pasta")
        salvo = store.get_run(run["id"])["outputs"][0]
        self.assertEqual(len(salvo["inventario"]["imagens"]), 15, "o backfill ficou gravado")


class TestBackfillFio(HomeCase):
    def test_tentativa_perdida_da_mesa_entra_no_fio(self):
        agora = time.time()
        base = store.save_run("council", "imagens", False, {"outputs": [{"provider": "codex", "ok": False, "error": "Cancelado.", "ms": 1}]})
        self.codex_images(TID, 4, mtime=agora + 30)
        rollout = self.codex_rollout(TID)
        rollout.write_text(
            json.dumps({"type": "session_meta", "payload": {"id": TID, "originator": "codex_exec", "cwd": str(self.home / "aplicativo")}}) + "\n",
            encoding="utf-8",
        )
        outro = "01a1a8aa-0000-7000-8000-000000000000"
        self.codex_images(outro, 3, mtime=agora + 30)  # aberto por outro app: não é da Mesa
        seguir = store.save_run("seguir", "continue", False, {"outputs": [], "raiz": base["id"], "parent": base["id"]})
        runs = store.fio(base["id"])
        runs[-1]["created_at"] = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(agora + 120))
        runs = inventario.backfill_fio(runs)
        extra = runs[0]["inventario_extra"]
        self.assertEqual([(item["session_id"], len(item["imagens"])) for item in extra], [(TID, 4)])
        self.assertIn("Imagens que JÁ EXISTEM (4)", inventario.ja_feito(runs))
        self.assertTrue(store.get_run(base["id"])["inventario_extra_ok"])
        self.assertIsNotNone(seguir)


class TestErroClaude(HomeCase):
    def test_erro_no_meio_vira_interrompido_com_sessao(self):
        sessions = {}

        def fake_run(cmd, **kwargs):
            sid = cmd[cmd.index("--session-id") + 1]
            sessions["sid"] = sid
            self.claude_session(sid, [{"type": "assistant", "timestamp": "2026-11-04T20:00:00Z", "message": {"content": [{"type": "text", "text": "metade feita"}]}}])
            return procs.Result(1, "", "Claude caiu")

        with mock.patch.object(providers, "claude_binary", return_value="claude.exe"), mock.patch.object(providers.procs, "run", side_effect=fake_run):
            reply = providers.ask_claude("faça tudo")
        self.assertFalse(reply.ok)
        self.assertTrue(reply.interrupted)
        self.assertEqual(reply.session_id, sessions["sid"])
        self.assertEqual(reply.text, "metade feita")


if __name__ == "__main__":
    unittest.main()
