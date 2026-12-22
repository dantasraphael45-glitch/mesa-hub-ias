"""Robustez de jobs, orquestração, processos e histórico (achados S1-S3, S7-S14, S18-S20, S25, G5, G8, G9, G11).

Sem rede e sem IA de verdade: tudo mockado ou com processos `python -c` locais.
Rodar: py -3 -I -m unittest discover -s tests
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mesa import inventario, jobs, orquestra, procs, providers, store  # noqa: E402
from mesa.providers import Reply  # noqa: E402
from tests.test_mesa import TempData  # noqa: E402

SURROGATE = "oi \ud83d fim"  # emoji cortado ao meio: surrogate solitário


def rep(provider: str, text: str = "ok", ok: bool = True, error: str | None = None) -> Reply:
    return Reply(provider=provider, ok=ok, text=text, model="m", ms=1, error=error)


def esperar_fim(job_id: str, timeout: float = 10) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        job = jobs.get(job_id)
        if job["ended"]:
            return job
        time.sleep(0.05)
    raise AssertionError(f"job não terminou: {jobs.get(job_id)}")


def vivo(pid: int) -> bool:
    """O processo ainda existe? (Windows, sem psutil)."""
    import ctypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.OpenProcess.argtypes = [ctypes.c_uint, ctypes.c_int, ctypes.c_uint]
    handle = k32.OpenProcess(0x1000, 0, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    try:
        code = ctypes.c_ulong()
        k32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        k32.GetExitCodeProcess(handle, ctypes.byref(code))
        return code.value == 259  # STILL_ACTIVE
    finally:
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        k32.CloseHandle(handle)


def esperar_morte(pid: int, timeout: float = 5) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if not vivo(pid):
            return True
        time.sleep(0.1)
    return False


def matar(pid: int) -> None:
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)


class JobsCase(TempData):
    def setUp(self) -> None:
        super().setUp()
        with jobs._lock:
            self._antes = dict(jobs._jobs)
            jobs._jobs.clear()

    def tearDown(self) -> None:
        with jobs._lock:
            jobs._jobs.clear()
            jobs._jobs.update(self._antes)
        super().tearDown()


# ---------- S1: surrogate no prompt ----------


class TestSurrogate(JobsCase):
    def test_prompt_com_surrogate_nao_cria_job_fantasma(self):
        def execute(kind, data, prompt, on_reply, job=None):
            on_reply(rep("claude", "resposta " + SURROGATE))
            return store.save_run(kind, prompt, True, {"outputs": job.as_dict()["outputs"]})

        with mock.patch.object(jobs, "_execute", side_effect=execute):
            job = jobs.start({"kind": "ask", "provider": "claude", "prompt": SURROGATE})
            fim = esperar_fim(job["id"])
        self.assertEqual(fim["status"], "done")
        # GET /api/jobs e /api/jobs/<id> codificam a lista em UTF-8: não pode quebrar.
        json.dumps({"jobs": jobs.list_jobs()}, ensure_ascii=False).encode("utf-8")
        json.dumps({"job": jobs.get(job["id"])}, ensure_ascii=False).encode("utf-8")
        self.assertEqual(jobs._vivos_ler(), {})
        self.assertTrue(store.get_run(fim["run"]["id"]))

    def test_save_run_e_vivos_toleram_surrogate(self):
        run = store.save_run("ask", SURROGATE, True, {"outputs": [{"text": SURROGATE}]})
        self.assertIn("?", store.get_run(run["id"])["prompt"])
        run["prompt"].encode("utf-8")
        jobs._vivos_gravar({"x": {"prompt": SURROGATE}})  # antes: UnicodeEncodeError
        self.assertIn("x", jobs._vivos_ler())

    def test_thread_que_nao_abre_nao_deixa_job_running(self):
        with mock.patch.object(jobs.threading.Thread, "start", side_effect=RuntimeError("sem threads")):
            with self.assertRaises(ValueError):
                jobs.start({"kind": "ask", "provider": "claude", "prompt": "oi"})
        self.assertEqual(jobs._jobs, {})
        self.assertEqual(jobs._vivos_ler(), {})


# ---------- S3: qualquer erro termina o job e guarda o parcial ----------


class TestWork(JobsCase):
    def test_erro_depois_de_respostas_salva_o_parcial(self):
        def execute(kind, data, prompt, on_reply, job=None):
            on_reply(rep("claude", "parte pronta"))
            raise RuntimeError("quebrou no fim")

        with mock.patch.object(jobs, "_execute", side_effect=execute):
            job = jobs.start({"kind": "ask", "provider": "claude", "prompt": "faça"})
            fim = esperar_fim(job["id"])
        self.assertEqual(fim["status"], "error")
        self.assertIn("quebrou no fim", fim["error"])
        salvo = store.get_run(fim["run"]["id"])
        self.assertEqual(salvo["outputs"][0]["text"], "parte pronta")
        self.assertIn("quebrou", salvo["erro"])

    def test_cancelado_com_banco_travado_termina_e_guarda_em_vivos(self):
        def execute(kind, data, prompt, on_reply, job=None):
            on_reply(rep("claude", "meio caminho"))
            raise procs.Cancelled()

        with mock.patch.object(jobs, "_execute", side_effect=execute), mock.patch.object(
            store, "save_run", side_effect=sqlite3.OperationalError("database is locked")
        ):
            job = jobs.start({"kind": "ask", "provider": "claude", "prompt": "faça"})
            fim = esperar_fim(job["id"])
        self.assertEqual(fim["status"], "cancelled")
        self.assertTrue(fim["ended"])
        # Não deu para salvar no histórico: a cópia fica em disco para o recover() salvar depois.
        self.assertIn(job["id"], jobs._vivos_ler())
        saved = jobs.recover(background=False)
        self.assertEqual(saved[0]["outputs"][0]["text"], "meio caminho")

    def test_cancel_nao_marca_job_ja_concluido(self):
        job = jobs.Job("ask", "x")
        job.finish("done", run={"id": 1, "outputs": []})
        jobs._jobs[job.id] = job
        with mock.patch.object(procs, "cancel") as cancel:
            self.assertEqual(jobs.cancel(job.id)["status"], "done")
        cancel.assert_not_called()

    def test_teto_de_jobs_simultaneos(self):
        for _ in range(jobs.MAX_ATIVOS):
            job = jobs.Job("ask", "x")
            jobs._jobs[job.id] = job
        with self.assertRaises(ValueError) as ctx:
            jobs.start({"kind": "ask", "provider": "claude", "prompt": "mais um"})
        self.assertIn(f"{jobs.MAX_ATIVOS} trabalhos", str(ctx.exception))

    def test_poda_terminados_alem_do_teto(self):
        with mock.patch.object(jobs, "MAX_GUARDADOS", 3):
            for index in range(6):
                job = jobs.Job("ask", "x")
                job.finish("done")
                job.ended = time.time() - 100 + index
                jobs._jobs[job.id] = job
            jobs._prune()
            self.assertEqual(len(jobs._jobs), 3)

    def test_recover_sem_resposta_guarda_o_pedido(self):
        jobs._vivos_gravar({"semnada00001": {"kind": "ask", "prompt": "meu pedido", "started": time.time(), "sessions": [], "outputs": []}})
        saved = jobs.recover(background=False)
        self.assertEqual(len(saved), 1)
        run = store.get_run(saved[0]["id"])
        self.assertEqual(run["prompt"], "meu pedido")
        self.assertIn("mande o pedido de novo", run["erro"])


# ---------- S2, S10, S14, S25: orquestração ----------


class TestOrquestra(TempData):
    def agentes(self, *nomes_providers):
        ids = []
        for nome, provider in nomes_providers:
            ids.append(store.save_agent({"nome": nome, "provider": provider, "effort": "low"})["id"])
        return ids

    def test_save_agent_valida_esforco_e_modelo(self):
        with self.assertRaises(ValueError):
            store.save_agent({"nome": "X", "provider": "claude", "effort": "banana"})
        with self.assertRaises(ValueError):
            store.save_agent({"nome": "X", "provider": "claude", "model": 'x" & echo PWNED & "'})
        ok = store.save_agent({"nome": "X", "provider": "claude", "model": "claude-opus-5-5[1m]", "effort": "HIGH"})
        self.assertEqual(ok["effort"], "high")

    def test_entrega_que_levanta_nao_perde_o_trabalho(self):
        ids = self.agentes(("Alfa", "claude"), ("Beta", "codex"))
        plano = json.dumps({"tarefas": [{"agente": "Alfa", "titulo": "A", "pedido": "a"}, {"agente": "Beta", "titulo": "B", "pedido": "b"}]})

        def ask(provider, prompt, **kw):
            if kw.get("system") == orquestra.ENTREGA_SYSTEM:
                raise ValueError("Esforço inválido.")
            return rep(provider, "feito " + provider)

        with mock.patch.object(providers, "ask_text", return_value=rep("claude", plano)), mock.patch.object(providers, "ask", side_effect=ask):
            run = orquestra.orquestrar("objetivo", agentes_ids=ids)
        salvo = store.get_run(run["id"])
        textos = [item["text"] for item in salvo["outputs"]]
        self.assertIn("feito claude", textos)
        self.assertIn("feito codex", textos)
        entrega = next(item for item in salvo["outputs"] if item["task_id"] == "entrega")
        self.assertFalse(entrega["ok"])
        self.assertIn("entrega final falhou", entrega["error"])

    def test_erro_no_meio_salva_e_anexa_o_run(self):
        ids = self.agentes(("Alfa", "claude"))
        plano = json.dumps({"tarefas": [{"agente": "Alfa", "titulo": "A", "pedido": "a"}]})
        chamadas = []

        def plano_cb(itens):
            chamadas.append(itens)
            if len(chamadas) >= 3:  # depois da tarefa pronta
                raise RuntimeError("tela quebrou")

        with mock.patch.object(providers, "ask_text", return_value=rep("claude", plano)), mock.patch.object(
            providers, "ask", return_value=rep("claude", "parte A")
        ):
            with self.assertRaises(RuntimeError) as ctx:
                orquestra.orquestrar("objetivo", agentes_ids=ids, plano_cb=plano_cb)
        run = getattr(ctx.exception, "mesa_run", None)
        self.assertIsNotNone(run, "o parcial devia ter sido salvo")
        salvo = store.get_run(run["id"])
        self.assertFalse(salvo["ok"])
        self.assertIn("parte A", [item["text"] for item in salvo["outputs"]])

    def test_depende_de_inteiro_solto(self):
        agentes = [{"id": 1, "nome": "A1", "provider": "claude"}]
        bruto = {"tarefas": [{"agente": "A1", "pedido": "x"}, {"agente": "A1", "pedido": "y", "depende_de": 0}]}
        tarefas = orquestra.reparar_plano(bruto, agentes, "obj")
        self.assertEqual(tarefas[1]["depende_de"], [0])

    def test_achar_agente_por_palavra_inteira(self):
        agentes = [{"id": 1, "nome": "Al", "provider": "claude"}, {"id": 2, "nome": "Programador", "provider": "codex"}]
        self.assertEqual(orquestra._achar_agente("Algoritmo", agentes, "x", 1)["nome"], "Programador")
        agentes = [{"id": 1, "nome": "A", "provider": "claude"}, {"id": 2, "nome": "Revisor", "provider": "claude"}]
        self.assertEqual(orquestra._achar_agente("Revisor geral", agentes, "x", 0)["nome"], "Revisor")

    def test_nota_do_planejador_mostra_o_erro_real(self):
        ids = self.agentes(("Alfa", "claude"))
        falha = rep("claude", "", ok=False, error="claude saiu com código 7")
        with mock.patch.object(providers, "ask_text", return_value=falha), mock.patch.object(providers, "ask", return_value=rep("claude", "x")):
            run = orquestra.orquestrar("objetivo", agentes_ids=ids)
        plano = next(item for item in run["outputs"] if item["task_id"] == "plano")
        self.assertIn("código 7", plano["text"])

    def test_refazer_com_pool_cheio_nao_some(self):
        ids = self.agentes(("Alfa", "claude"), ("Beta", "claude"), ("Gama", "claude"))
        plano = json.dumps(
            {
                "tarefas": [
                    {"agente": "Alfa", "titulo": "A", "pedido": "a"},
                    {"agente": "Beta", "titulo": "B", "pedido": "b", "depende_de": [0]},
                    {"agente": "Gama", "titulo": "C", "pedido": "c"},
                ]
            }
        )
        estado = {"c_rodando": False, "refazer_dado": False, "a_vezes": 0}

        def ask(provider, prompt, **kw):
            if "Sua parte (C)" in prompt:
                estado["c_rodando"] = True
                time.sleep(0.8)
                estado["c_rodando"] = False
            if "Sua parte (A)" in prompt:
                estado["a_vezes"] += 1
            return rep(provider, "ok")

        def decisao(indice):
            if indice != 0:
                return None
            if estado["c_rodando"] and not estado["refazer_dado"]:
                estado["refazer_dado"] = True
                return {"acao": "refazer", "pedido": "melhore"}
            if estado["refazer_dado"] and estado["a_vezes"] >= 2:
                return {"acao": "aprovar"}
            return None

        resultado = {}

        def rodar():
            with mock.patch.object(providers, "ask_text", return_value=rep("claude", plano)), mock.patch.object(
                providers, "ask", side_effect=ask
            ), mock.patch.object(orquestra, "MAX_PARALELO", 1), mock.patch.object(orquestra, "APROVACAO_POLL_S", 0.05):
                resultado["run"] = orquestra.orquestrar("obj", agentes_ids=ids, aprovar=True, juntar=False, decisao=decisao)

        thread = threading.Thread(target=rodar, daemon=True)
        thread.start()
        thread.join(15)
        if thread.is_alive():
            self.fail("o refazer pedido com o pool cheio foi perdido: a etapa ficou aguardando para sempre")
        self.assertTrue(estado["refazer_dado"])
        self.assertEqual(estado["a_vezes"], 2)


# ---------- S7, S8, S9/G5, S18, S19: processos ----------

NETO = (
    "import subprocess, sys, time\n"
    "g = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
    "print(g.pid, flush=True)\n"
    "time.sleep(float(sys.argv[1]))\n"
)


@unittest.skipUnless(os.name == "nt", "Job Object é do Windows")
class TestProcs(unittest.TestCase):
    def test_timeout_mata_a_arvore_e_volta_na_hora(self):
        began = time.time()
        with self.assertRaises(subprocess.TimeoutExpired) as ctx:
            procs.run([sys.executable, "-c", NETO, "30"], timeout=1.5)
        gasto = time.time() - began
        pid = int(str(ctx.exception.output).split()[0])
        try:
            self.assertLess(gasto, 5, "o neto segurando o pipe atrasou o timeout")
            self.assertTrue(esperar_morte(pid), "o neto ficou órfão depois do timeout")
        finally:
            matar(pid)

    def test_saida_normal_nao_espera_10s_pelo_neto(self):
        began = time.time()
        result = procs.run([sys.executable, "-c", NETO, "0"], timeout=30)
        gasto = time.time() - began
        pid = int(result.stdout.split()[0])
        try:
            self.assertLess(gasto, 4, f"run demorou {gasto:.1f}s (antes: +10 s)")
            self.assertEqual(result.returncode, 0)
        finally:
            matar(pid)

    def test_mesa_morre_e_os_filhos_morrem_junto(self):
        with tempfile.TemporaryDirectory() as tmp:
            pidfile = Path(tmp) / "filho.pid"
            filho = f"import os, time; open({str(pidfile)!r}, 'w').write(str(os.getpid())); time.sleep(60)"
            mesa = (
                f"import sys; sys.path.insert(0, {str(ROOT)!r})\n"
                "from mesa import procs\n"
                f"procs.run([sys.executable, '-c', {filho!r}], timeout=120)\n"
            )
            pai = subprocess.Popen([sys.executable, "-I", "-c", mesa], creationflags=procs.NO_WINDOW)
            try:
                end = time.time() + 15
                while time.time() < end and not (pidfile.exists() and pidfile.read_text()):
                    time.sleep(0.1)
                pid = int(pidfile.read_text())
                self.assertTrue(vivo(pid))
                # Mata SÓ a Mesa (sem /T), como uma queda: o Job Object tem de levar o filho junto.
                subprocess.run(["taskkill", "/F", "/PID", str(pai.pid)], capture_output=True)
                pai.wait(10)
                self.assertTrue(esperar_morte(pid), "o filho da Mesa ficou órfão")
            finally:
                if pai.poll() is None:
                    matar(pai.pid)
                if pidfile.exists() and pidfile.read_text():
                    matar(int(pidfile.read_text()))

    def test_stdin_sem_crlf_e_filho_que_nao_le_nao_trava(self):
        code = "import sys; sys.stdout.write(repr(sys.stdin.buffer.read()))"
        result = procs.run([sys.executable, "-c", code], input="a\nb", timeout=20)
        self.assertEqual(result.stdout, "b'a\\nb'")
        began = time.time()
        with self.assertRaises(subprocess.TimeoutExpired):
            procs.run([sys.executable, "-c", "import time; time.sleep(30)"], input="x" * 4_000_000, timeout=1)
        self.assertLess(time.time() - began, 5, "escrever o stdin travou o timeout")


class TestCancelados(unittest.TestCase):
    def test_cancel_depois_do_forget_nao_vaza(self):
        procs.cancel("job-que-ja-acabou")
        with mock.patch.object(procs, "CANCELLED_KEEP_S", -1):
            procs.cancel("outro")
        self.assertNotIn("job-que-ja-acabou", procs._cancelled)
        procs.forget("outro")


# ---------- S11, banco ----------


class TestStore(TempData):
    def test_busca_ignora_maiusculas_com_acento(self):
        store.save_run("ask", "Preciso de água gelada", True, {"outputs": []})
        self.assertEqual(len(store.list_runs(q="ÁGUA")), 1)
        self.assertEqual(len(store.list_runs(q="água")), 1)

    def test_busca_por_palavra_de_chave_json_acha_o_antigo(self):
        store.save_run("ask", "ok computador", True, {"outputs": []})
        for _ in range(40):
            store.save_run("ask", "x", True, {"outputs": [{"text": "nada", "ok": True}]})
        achados = store.list_runs(limit=5, q="ok")
        self.assertEqual([run["prompt"] for run in achados], ["ok computador"])

    def test_wal_e_indice(self):
        store.list_runs()
        conn = sqlite3.connect(self.data / "mesa.sqlite")
        try:
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            nomes = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
            self.assertIn("runs_raiz", nomes)
        finally:
            conn.close()


class TestInventario(unittest.TestCase):
    def test_rollout_so_aceita_uuid(self):
        self.assertIsNone(inventario.codex_rollout("--last"))
        self.assertIsNone(inventario.codex_rollout("*"))


if __name__ == "__main__":
    unittest.main()
