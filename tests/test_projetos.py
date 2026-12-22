import sqlite3
import subprocess
import threading
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mesa import config, fila_ias, jobs, projetos, providers, store


class Projetos(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.raiz = Path(pasta.name).resolve()
        self.enterContext(patch.multiple(config, DATA=self.raiz, WORKDIR=self.raiz))
        self.enterContext(patch.object(config, "pasta_trabalho", return_value=self.raiz))

    def test_memoria_e_arquivo(self):
        pid = projetos.salvar({"nome": "Loja", "memoria": "Tom breve", "pasta": "Loja"})["ativo"]
        token = projetos.atual.set(projetos.selecionar())
        try:
            self.assertEqual(providers.write_root(), self.raiz / "Loja")
            with patch.object(providers, "env", return_value=None), patch.object(providers, "_ask_claude_cli") as cli:
                providers.ask_claude.__wrapped__("Texto")
                self.assertEqual(cli.call_args.args[0].count("Tom breve"), 1)
            run = store.save_run("ask", "Texto", True, {})
        finally:
            projetos.atual.reset(token)
        self.assertEqual(run["prompt"], "Texto")
        self.assertEqual(run["projeto_id"], pid)
        self.assertEqual(projetos.pasta_run(run["id"]), self.raiz / "Loja")
        self.assertFalse(projetos.salvar({"id": pid, "arquivado": True})["ativo"])
        self.assertEqual(store.get_run(run["id"])["projeto_id"], pid)
        with self.assertRaises(ValueError):
            projetos.selecionar(pid)
        self.assertEqual(projetos.selecionar(pid, continuar=True)["memoria"], "Tom breve")
        self.assertEqual(projetos.contexto("Texto"), "Texto")

    def test_limites(self):
        for item in ({"pasta": "../fora"}, {"pasta": "C:/fora"}, {"memoria": "x"*12001}, {"pasta": "aux.txt"}):
            with self.assertRaises(ValueError):
                projetos.salvar({"nome": "Projeto", **item})
        self.assertEqual(projetos.listar()["projetos"], [])

    def test_migracao_busca_paginada(self):
        conn = sqlite3.connect(self.raiz / "mesa.sqlite")
        conn.execute("CREATE TABLE runs(id INTEGER PRIMARY KEY, created_at TEXT, op TEXT, prompt TEXT, ok INTEGER, payload TEXT)")
        conn.execute("INSERT INTO runs VALUES (1,'','ask','Café',1,'{}')")
        conn.commit()
        conn.close()
        pid = projetos.salvar({"nome": "Novo"})["ativo"]
        store.save_run("ask", "CAFÉ", True, {"projeto_id": pid})
        self.assertEqual(store.list_runs(q="cafe", antes_de=2)[0]["achado"]["trecho"], "Café")
        self.assertEqual([r["id"] for r in store.list_runs(projeto_id=pid)], [2])
        self.assertEqual([r["id"] for r in store.list_runs(projeto_id=0)], [1])

    def _isolar(self):
        self.chamadas = []
        def claude(cmd, prompt, cwd, *args, **kwargs):
            self.chamadas.append(("claude", prompt, Path(cwd)))
            return providers.Reply("claude", True, "OK", "claude", 1)

        def codex(cmd, **kwargs):
            self.chamadas.append(("codex", kwargs["input"], Path(kwargs["cwd"])))
            Path(cmd[cmd.index("-o") + 1]).write_text("OK", encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        self.enterContext(patch.multiple(providers, claude_binary=lambda: "claude-falso.exe",
                           find_codex=lambda: "codex-falso.exe", _run_claude=claude,
                           _run=codex, _publish_images=lambda *a, **kw: [],
                           claude_session_exists=lambda *_: False,
                           env=lambda key, default=None: default))
        self.enterContext(patch.object(jobs.inventario, "montar", return_value=None))
        self.enterContext(patch.object(jobs, "_jobs", {}))
        self.enterContext(patch.object(jobs.procs, "run", side_effect=AssertionError("CLI real")))
        self.enterContext(patch.object(jobs.permissao, "_teto", return_value="segura"))
        self.enterContext(patch.object(Path, "home", return_value=self.raiz))
        self.loja = projetos.salvar({"nome": "Loja", "pasta": "Loja", "memoria": "MEM-LOJA"})["ativo"]
        self.outro = projetos.salvar({"nome": "Outro", "pasta": "Outro", "memoria": "MEM-OUTRO"})["ativo"]

    def _fim(self, jid):
        for t in threading.enumerate():
            if t.name == "mesa-job-" + jid:
                t.join(10)
        job = jobs.get(jid)
        self.assertEqual(job["status"], "done", job.get("error"))
        self.assertTrue(job["run"]["ok"], job["outputs"])
        return job["run"]

    def _verificar_loja(self, run):
        self.assertEqual(run["projeto_id"], self.loja)
        self.assertNotIn("MEM-", run["prompt"])
        self.assertTrue(self.chamadas)
        for ia, pedido, pasta in self.chamadas:
            self.assertEqual(pasta, self.raiz / "Loja", ia)
            self.assertEqual(pedido.count("MEM-LOJA"), 1, ia)
            self.assertNotIn("MEM-OUTRO", pedido)
        self.chamadas.clear()

    def test_jobs_modos_e_seguir(self):
        self._isolar()
        for modo in ("ask", "conversa", "council", "chain", "orquestrar"):
            with self.subTest(modo=modo):
                job = jobs.start(dict(kind=modo, prompt="Uma frase", provider="claude", projeto_id=self.loja))
                run = self._fim(job["id"])
                self._verificar_loja(run)
                if modo == "council":
                    job = jobs.start(dict(kind="seguir", prompt="Revise", run_id=run["id"], projeto_id=self.outro))
                    self._verificar_loja(self._fim(job["id"]))
                if modo == "orquestrar":
                    job = jobs.start(dict(kind="refazer_etapa", indice=0, run_id=run["id"]))
                    self._verificar_loja(self._fim(job["id"]))

    def test_fila_entre_abas(self):
        self._isolar()
        for projeto in (self.loja, 0):
            fila_ias.alterar(dict(acao="adicionar", prompt="Texto", provider="claude", projeto_id=projeto))
        item = fila_ias.estado()["items"][0]
        fila_ias.alterar(dict(acao="editar", id=item["id"], prompt="Editar", projeto_id=self.outro))
        fila_ias.passo()
        self._verificar_loja(self._fim(fila_ias.estado()["items"][0]["job_id"]))
        fila_ias.passo()
        run = self._fim(fila_ias.estado()["items"][1]["job_id"])
        self.assertFalse(run.get("projeto_id"))
        self.assertEqual(self.chamadas, [("claude", "Texto", self.raiz)])
        with self.assertRaises(ValueError):
            fila_ias.alterar(dict(acao="adicionar", prompt="Texto", provider="claude", projeto_id=999))
