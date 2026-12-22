"""Testes da Mesa. Sem rede e sem chamar IA de verdade.

Rodar na pasta central-ias:  py -3 -I -m unittest discover -s tests -v
"""

from __future__ import annotations

import http.client
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mesa import casa, config, jobs, ops, procs, providers, resumo, router, server, store  # noqa: E402
from mesa.providers import Reply  # noqa: E402


class TempData(unittest.TestCase):
    """Aponta data/ e workdir/ para uma pasta temporária (nunca mexe no mesa.sqlite real).

    CONFIG é o data/config.json inicial: por padrão, o de uma instalação antiga (Claude livre, reserva ligada).
    None = instalação nova."""

    CONFIG: dict | None = {"permissao": "livre", "auto_reserva": True}

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name).resolve()  # TEMP pode vir em nome curto (RUNNER~1)
        self._patches = [
            mock.patch.dict(os.environ),  # tearDown devolve o ambiente como estava
            mock.patch.object(config, "DATA", base / "data"),
            mock.patch.object(config, "WORKDIR", base / "workdir"),
            # Nenhum teste chama IA de verdade: quem precisa de uma CLI põe a falsa por cima.
            mock.patch.object(providers, "claude_binary", return_value=None),
            mock.patch.object(providers, "find_codex", return_value=None),
            # O resumo automático (ao cancelar) chamaria o Haiku de verdade: nos testes ele é falso.
            mock.patch.object(resumo, "gerar", return_value=("**Feito:** teste", "pronto")),
        ]
        for patch in self._patches:
            patch.start()
        os.environ.pop("MESA_PASTA", None)  # os testes valem para a pasta padrão
        os.environ["LOCALAPPDATA"] = str(base / "local")  # bilhetes de entrada (mesa.acesso)
        self.data = base / "data"
        if self.CONFIG is not None:
            self.data.mkdir()
            (self.data / "config.json").write_text(json.dumps(self.CONFIG), encoding="utf-8")

    def tearDown(self) -> None:
        # Espera o que ficou em segundo plano (resumo automático) antes de desfazer os patches: senão a thread
        # grava no data/ de verdade, ou segura o mesa.sqlite temporário e a limpeza falha no Windows.
        for thread in threading.enumerate():
            if thread.name.startswith(("mesa-job-", "mesa-resumo-")):
                thread.join(10)
        for patch in reversed(self._patches):
            patch.stop()
        self._tmp.cleanup()


def fake_reply(provider: str, text: str = "ok", ok: bool = True) -> Reply:
    return Reply(provider=provider, ok=ok, text=text if ok else "", model="teste", ms=1, error=None if ok else text)


class ServerCase(TempData):
    def setUp(self) -> None:
        super().setUp()
        self.httpd = server.make_server(0)
        self.port = self.httpd.server_port
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        super().tearDown()

    def request(self, method: str, path: str, body=None, headers: dict | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        final = {"Host": f"127.0.0.1:{self.port}", "Cookie": f"{server.COOKIE}={server.TOKEN}"}
        final.update(headers or {})
        if isinstance(body, dict):
            body = json.dumps(body).encode("utf-8")
            final.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=body, headers=final)
        response = conn.getresponse()
        raw = response.read()
        conn.close()
        try:
            data = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            data = raw
        return response.status, data


class TestSeguranca(ServerCase):
    def test_status_local(self):
        code, data = self.request("GET", "/api/status")
        self.assertEqual(code, 200)
        self.assertEqual([item["id"] for item in data["providers"]], ["cursor", "claude", "codex", "grok"])

    def test_host_falso_barrado(self):
        code, _ = self.request("GET", "/api/status", headers={"Host": "evil.com"})
        self.assertEqual(code, 403)

    def test_origin_externa_barrada(self):
        with mock.patch.object(casa, "run_command") as run:
            code, _ = self.request("POST", "/api/comando", {"command": "echo x"}, {"Origin": "http://evil.com"})
        self.assertEqual(code, 403)
        run.assert_not_called()

    def test_text_plain_barrado(self):
        with mock.patch.object(casa, "run_command") as run:
            code, _ = self.request(
                "POST", "/api/comando", b'{"command":"echo x"}', {"Content-Type": "text/plain"}
            )
        self.assertEqual(code, 415)
        run.assert_not_called()

    def test_origin_propria_passa(self):
        with mock.patch.object(casa, "run_command", return_value={"ok": True, "code": 0, "output": "oi"}):
            code, data = self.request(
                "POST", "/api/comando", {"command": "echo oi"}, {"Origin": f"http://127.0.0.1:{self.port}"}
            )
        self.assertEqual(code, 200)
        self.assertEqual(data["output"], "oi")

    def test_put_com_origin_externa_barrado(self):
        code, _ = self.request(
            "PUT", "/api/upload?name=a.mp4", b"x" * 10, {"Origin": "http://evil.com"}
        )
        self.assertEqual(code, 403)
        self.assertFalse((self.data / "clips").exists())

    def test_json_invalido(self):
        code, data = self.request("POST", "/api/ask", b"{nao", {"Content-Type": "application/json"})
        self.assertEqual(code, 400)
        self.assertIn("error", data)

    def test_previa_fora_de_casa(self):
        code, _ = self.request("GET", "/api/previa?path=C:/Windows/web/wallpaper/Windows/img0.jpg")
        self.assertEqual(code, 404)

    def test_traversal_no_chat(self):
        evil = str(casa.CLAUDE_PROJECTS / ".." / "settings.json")
        code, data = self.request("GET", "/api/chat?fonte=claude&id=" + quote(evil.replace("\\", "/")))
        self.assertEqual(code, 400)


MP4_HEAD = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00"


class TestUpload(ServerCase):
    def test_put_grava_em_blocos(self):
        payload = MP4_HEAD + bytes(range(256)) * 9000  # ~2,3 MB, mais de um bloco, com assinatura de mp4
        code, data = self.request(
            "PUT",
            "/api/upload?name=" + "meu%20clipe%C3%A9.mp4",
            payload,
            {"Content-Type": "application/octet-stream"},
        )
        self.assertEqual(code, 200, data)
        saved = Path(data["file"]["path"])
        self.assertTrue(saved.is_file())
        self.assertEqual(saved.read_bytes(), payload)
        self.assertEqual(data["file"]["bytes"], len(payload))
        self.assertEqual(data["file"]["name"], "meu clipeé.mp4")
        self.assertEqual(saved.parent, self.data / "clips")
        self.assertEqual(list((self.data / "clips").glob("*.parte")), [])

    def test_put_extensao_errada(self):
        code, data = self.request("PUT", "/api/upload?name=virus.exe", b"MZ", {"Content-Type": "application/octet-stream"})
        self.assertEqual(code, 400)
        self.assertIn("programa ou script", data["error"])

    def test_nome_com_caminho_vira_so_nome(self):
        code, data = self.request(
            "PUT", "/api/upload?name=..%5C..%5Cfora.mp4", MP4_HEAD + b"abc", {"Content-Type": "application/octet-stream"}
        )
        self.assertEqual(code, 200, data)
        self.assertEqual(Path(data["file"]["path"]).parent, self.data / "clips")

    def test_post_multipart_antigo_removido(self):
        code, _ = self.request("POST", "/api/upload", b"--x--", {"Content-Type": "multipart/form-data; boundary=x"})
        self.assertEqual(code, 415)


class TestHistoricoEFila(ServerCase):
    def test_busca_e_apagar(self):
        a = store.save_run("ask", "roteiro do vídeo 100%", True, {"outputs": []})
        store.save_run("ask", "outra coisa", True, {"outputs": []})
        code, data = self.request("GET", "/api/history?q=roteiro")
        self.assertEqual(code, 200)
        self.assertEqual([run["id"] for run in data["runs"]], [a["id"]])
        code, data = self.request("GET", "/api/history?q=100%25")
        self.assertEqual([run["id"] for run in data["runs"]], [a["id"]])
        code, data = self.request("GET", "/api/history?q=_")
        self.assertEqual(data["runs"], [])
        code, data = self.request("POST", "/api/history/apagar", {"id": a["id"]})
        self.assertEqual((code, data), (200, {"ok": True}))
        self.assertEqual(len(store.list_runs()), 1)
        code, _ = self.request("POST", "/api/history/apagar", {"id": a["id"]})
        self.assertEqual(code, 404)

    def test_fila(self):
        providers.ask_cursor("planeje o vídeo", effort="low")
        code, data = self.request("GET", "/api/fila")
        self.assertEqual(code, 200)
        self.assertEqual(len(data["items"]), 1)
        item = data["items"][0]
        self.assertEqual((item["n"], item["prompt"], item["effort"]), (1, "planeje o vídeo", "low"))
        self.assertTrue(item["at"])
        code, data = self.request("POST", "/api/fila/limpar", {})
        self.assertEqual((code, data), (200, {"ok": True}))
        self.assertEqual(providers.fila(), [])


class TestCasa(TempData):  # TempData: a auditoria de run_command não vai para o data/ de verdade
    def test_inside_bloqueia_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "projects"
            (root / "p").mkdir(parents=True)
            good = root / "p" / "chat.jsonl"
            good.write_text("{}", encoding="utf-8")
            outside = Path(tmp) / "segredo.jsonl"
            outside.write_text("{}", encoding="utf-8")
            other = root / "p" / "nota.txt"
            other.write_text("x", encoding="utf-8")
            self.assertEqual(casa._inside(str(good), root), good.resolve())
            self.assertIsNone(casa._inside(str(root / "p" / ".." / ".." / "segredo.jsonl"), root))
            self.assertIsNone(casa._inside(str(outside), root))
            self.assertIsNone(casa._inside(str(other), root))
            self.assertIsNone(casa._inside(str(root / "nao-existe.jsonl"), root))
            self.assertIsNone(casa._inside("", root))

    def test_clone_recusa_ponto(self):
        for url in ("https://github.com/a/..", "https://github.com/a/.", "https://github.com/../x", "https://github.com/a/.git"):
            with self.subTest(url=url), mock.patch.object(casa.subprocess, "run") as run:
                with self.assertRaises(ValueError):
                    casa.clone_github(url)
                run.assert_not_called()

    def test_comando_usa_powershell(self):
        # run_command agora usa procs.run (timeout que mata a árvore inteira).
        with mock.patch("mesa.procs.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="oi", stderr="")
            out = casa.run_command("Get-Date")
        cmd = run.call_args.args[0]
        self.assertIn("powershell", Path(cmd[0]).name.lower())
        self.assertIn("-NoProfile", cmd)
        self.assertIn("-NonInteractive", cmd)
        self.assertTrue(cmd[-1].endswith("Get-Date"))
        self.assertEqual(run.call_args.kwargs["timeout"], 90)
        self.assertEqual(out["output"], "oi")


class TestRouter(unittest.TestCase):
    def test_imagem(self):
        for text in ("Crie uma imagem do homem na lua", "gere 3 imagens de gato", "faça um logo", "desenhe um gato"):
            with self.subTest(text=text):
                self.assertTrue(providers.wants_image(text))
                self.assertEqual(router.escolher(text)["provider"], "codex")
        for text in ("renomeie a foto do arquivo", "quero um resumo da foto", "revise o roteiro sobre fotografia"):
            with self.subTest(text=text):
                self.assertFalse(providers.wants_image(text))

    def test_allow_cursor(self):
        self.assertEqual(router.escolher("oi, tudo bem?")["provider"], "cursor")
        tela = router.escolher("oi, tudo bem?", allow_cursor=False)
        self.assertEqual((tela["provider"], tela["model"], tela["effort"]), ("claude", "claude-sonnet-5-5", "medium"))

    def test_codigo(self):
        self.assertEqual(router.escolher("tem um bug no python")["provider"], "codex")

    def test_claude_redirecionado_avisa(self):
        with mock.patch.object(providers, "ask_codex", return_value=fake_reply("codex", "Imagem pronta.")) as codex, \
                mock.patch.object(providers, "ask_claude") as claude:
            reply = providers.ask("claude", "crie uma imagem de um gato")
        claude.assert_not_called()
        codex.assert_called_once()
        self.assertIn("Codex", reply.text)
        self.assertIn("imagem", reply.text.lower())

    def test_apelidos_anthropic(self):
        self.assertEqual(providers.anthropic_model("sonnet"), "claude-sonnet-5-5")
        self.assertEqual(providers.anthropic_model("opus"), "claude-opus-5-5")
        self.assertEqual(providers.anthropic_model("claude-haiku-5-5"), "claude-haiku-5-5")


class TestClaudeCli(TempData):
    def test_prompt_vai_por_stdin(self):
        long_prompt = "x" * 50_000
        result = procs.Result(0, json.dumps({"result": "feito", "total_cost_usd": 0.01}), "")
        with mock.patch.object(providers, "claude_binary", return_value=r"C:\bin\claude.exe"), \
                mock.patch.object(providers.procs, "run", return_value=result) as run, \
                mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": ""}):
            reply = providers.ask_claude(long_prompt, model="sonnet")
        self.assertTrue(reply.ok)
        self.assertEqual(reply.text, "feito")
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[0], r"C:\bin\claude.exe")
        self.assertNotIn(long_prompt, cmd)
        self.assertEqual(run.call_args.kwargs["input"], long_prompt)

    def test_codex_apaga_arquivo_temporario_em_erro(self):
        with mock.patch.object(providers, "find_codex", return_value=r"C:\bin\codex.exe"), \
                mock.patch.object(providers.procs, "run", side_effect=RuntimeError("quebrou")):
            reply = providers.ask_codex("oi")
        self.assertFalse(reply.ok)
        self.assertEqual(list(self.data.glob("codex-last-*.txt")), [])


def wait_status(job_id: str, wanted: set[str], timeout: float = 15) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        job = jobs.get(job_id)
        if job["status"] in wanted and job["run"] is not None:
            return job
        time.sleep(0.05)
    raise AssertionError(f"job não chegou em {wanted}: {jobs.get(job_id)}")


class TestJobs(ServerCase):
    def test_job_ask_termina(self):
        with mock.patch.object(providers, "ask", return_value=fake_reply("claude", "pronto")):
            code, data = self.request("POST", "/api/jobs", {"kind": "ask", "prompt": "oi", "provider": "claude"})
            self.assertEqual(code, 200)
            job = data["job"]
            self.assertRegex(job["id"], r"^[a-f0-9]{12}$")
            self.assertEqual(job["kind"], "ask")
            done = wait_status(job["id"], {"done"})
        self.assertEqual(done["outputs"][0]["text"], "pronto")
        self.assertEqual(done["run"]["op"], "ask")
        self.assertIsNone(done["error"])
        code, data = self.request("GET", f"/api/jobs/{job['id']}")
        self.assertEqual((code, data["job"]["status"]), (200, "done"))
        code, data = self.request("GET", "/api/jobs")
        self.assertIn(job["id"], [item["id"] for item in data["jobs"]])

    def test_auto_na_tela_nao_usa_cursor(self):
        seen = []

        def fake_ask(provider, prompt, **kwargs):
            seen.append(provider)
            return fake_reply(provider)

        with mock.patch.object(providers, "ask", side_effect=fake_ask):
            _, data = self.request("POST", "/api/jobs", {"kind": "ask", "prompt": "oi, tudo bem?", "provider": "auto"})
            wait_status(data["job"]["id"], {"done"})
        self.assertEqual(seen, ["claude"])

    def test_cadeia_ao_vivo(self):
        gate = threading.Event()
        calls = []

        def fake_ask(provider, prompt, **kwargs):
            calls.append(provider)
            if len(calls) == 2:
                gate.wait(10)
            return fake_reply(provider, f"resposta {len(calls)}")

        with mock.patch.object(providers, "ask", side_effect=fake_ask):
            _, data = self.request(
                "POST", "/api/jobs", {"kind": "chain", "prompt": "escreva", "steps": ["claude", "codex"]}
            )
            job_id = data["job"]["id"]
            end = time.time() + 10
            while time.time() < end and len(jobs.get(job_id)["outputs"]) < 1:
                time.sleep(0.05)
            live = jobs.get(job_id)
            self.assertEqual(live["status"], "running")
            self.assertEqual(len(live["outputs"]), 1)
            gate.set()
            done = wait_status(job_id, {"done"})
        self.assertEqual([item["text"] for item in done["outputs"]], ["resposta 1", "resposta 2"])

    def test_cancelar_mata_processo(self):
        def slow_ask(provider, prompt, **kwargs):
            started = time.perf_counter()
            try:
                procs.run([sys.executable, "-c", "import time; time.sleep(60)"], timeout=120)
            except procs.Cancelled:
                return Reply(provider, False, "", "teste", int((time.perf_counter() - started) * 1000), error="Cancelado.")
            return fake_reply(provider, "não devia terminar")

        with mock.patch.object(providers, "ask", side_effect=slow_ask):
            _, data = self.request("POST", "/api/jobs", {"kind": "ask", "prompt": "demora", "provider": "claude"})
            job_id = data["job"]["id"]
            end = time.time() + 10
            while time.time() < end and not procs._procs.get(job_id):
                time.sleep(0.05)
            self.assertTrue(procs._procs.get(job_id), "subprocesso não registrou no job")
            proc = next(iter(procs._procs[job_id]))
            started = time.time()
            code, data = self.request("POST", f"/api/jobs/{job_id}/cancel", {})
            self.assertEqual((code, data["job"]["status"]), (200, "cancelled"))
            done = wait_status(job_id, {"cancelled"})
        self.assertLess(time.time() - started, 15)
        self.assertIsNotNone(proc.poll(), "o processo continuou vivo")
        self.assertFalse(done["outputs"][0]["ok"])
        self.assertEqual(done["outputs"][0]["error"], "Cancelado.")
        self.assertIn(done["run"]["id"], [run["id"] for run in store.list_runs()])

    def test_cancelar_no_pool_do_conselho(self):
        def slow_claude(prompt, **kwargs):
            try:
                procs.run([sys.executable, "-c", "import time; time.sleep(60)"], timeout=120)
            except procs.Cancelled:
                return Reply("claude", False, "", "t", 0, error="Cancelado.")
            return fake_reply("claude")

        def slow_codex(prompt, **kwargs):
            try:
                procs.run([sys.executable, "-c", "import time; time.sleep(60)"], timeout=120)
            except procs.Cancelled:
                return Reply("codex", False, "", "t", 0, error="Cancelado.")
            return fake_reply("codex")

        with mock.patch.object(providers, "ask_claude", side_effect=slow_claude), \
                mock.patch.object(providers, "ask_codex", side_effect=slow_codex):
            _, data = self.request("POST", "/api/jobs", {"kind": "council", "prompt": "opinião"})
            job_id = data["job"]["id"]
            end = time.time() + 10
            while time.time() < end and len(procs._procs.get(job_id, ())) < 2:
                time.sleep(0.05)
            self.assertEqual(len(procs._procs.get(job_id, ())), 2, "os dois processos do pool não ficaram presos ao job")
            self.request("POST", f"/api/jobs/{job_id}/cancel", {})
            done = wait_status(job_id, {"cancelled"})
        self.assertEqual(sorted(item["error"] for item in done["outputs"]), ["Cancelado.", "Cancelado."])

    def test_validacao(self):
        cases = [
            {"kind": "ask", "prompt": ""},
            {"kind": "nada", "prompt": "x"},
            {"kind": "chain", "prompt": "x", "steps": ["claude"]},
            {"kind": "ask", "prompt": "x", "effort": "turbo"},
            {"kind": "continuar", "fonte": "", "id": ""},
        ]
        for body in cases:
            with self.subTest(body=body):
                code, data = self.request("POST", "/api/jobs", body)
                self.assertEqual(code, 400)
                self.assertIn("error", data)

    def test_job_inexistente(self):
        code, _ = self.request("GET", "/api/jobs/aaaaaaaaaaaa")
        self.assertEqual(code, 404)
        code, _ = self.request("POST", "/api/jobs/aaaaaaaaaaaa/cancel", {})
        self.assertEqual(code, 404)


class TestOps(TempData):
    def test_on_reply_na_conversa(self):
        got = []
        with mock.patch.object(providers, "ask", side_effect=lambda p, *a, **k: fake_reply(p)):
            run = ops.conversa("revise o roteiro", on_reply=lambda reply: got.append(reply.task_id))
        self.assertEqual(got, ["pauta", "abertura", "réplica", "entrega"])
        self.assertTrue(run["ok"])

    def test_dispatch_on_reply(self):
        got = []
        tasks = [{"id": "a", "provider": "claude", "prompt": "1"}, {"id": "b", "provider": "codex", "prompt": "2"}]
        with mock.patch.object(providers, "ask", side_effect=lambda p, *a, **k: fake_reply(p)):
            run = ops.dispatch(tasks, on_reply=lambda reply: got.append(reply.task_id))
        self.assertEqual(sorted(got), ["a", "b"])
        self.assertEqual(run["op"], "dispatch")


class TestPorta(unittest.TestCase):
    def test_porta_em_uso(self):
        first = server.make_server(0)
        try:
            with self.assertRaises(OSError) as ctx:
                server.make_server(first.server_port)
            self.assertIn("já está em uso", str(ctx.exception))
        finally:
            first.server_close()


if __name__ == "__main__":
    unittest.main()
