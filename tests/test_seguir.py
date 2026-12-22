"""Tarefas da Mesa viram conversas continuáveis ("seguir")."""

from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mesa import jobs, ops, providers, store  # noqa: E402
from mesa.providers import Reply  # noqa: E402
from tests.test_mesa import ServerCase, TempData  # noqa: E402

SID = "11111111-2222-4333-8444-555555555555"
TID = "01900000-0000-7000-8000-0000000000b2"


def reply(provider: str, text: str = "ok", *, ok: bool = True, session: str | None = None, error: str | None = None) -> Reply:
    return Reply(
        provider=provider,
        ok=ok,
        text=text if ok else "",
        model="m-" + provider,
        ms=1,
        error=error if not ok else None,
        session_id=session,
        cwd="C:\\pasta" if session else None,
    )


class TestComandos(unittest.TestCase):
    def test_claude_trabalho_tem_session_id_e_persiste(self) -> None:
        cmd = providers.claude_work_cmd("claude", SID, "haiku", "low", [], [])
        self.assertIn("--session-id", cmd)
        self.assertEqual(cmd[cmd.index("--session-id") + 1], SID)
        self.assertNotIn("--no-session-persistence", cmd)
        self.assertNotIn("--fork-session", cmd)

    def test_thread_do_codex_lida_do_json(self) -> None:
        out = '{"type":"thread.started","thread_id":"%s"}\n{"type":"turn.started"}\n' % TID
        self.assertEqual(providers.codex_thread_id(out), TID)
        self.assertIsNone(providers.codex_thread_id("texto solto\n"))

    def test_codex_trabalho_usa_json_e_guarda_thread(self) -> None:
        seen = {}

        def fake_run(cmd, **kwargs):
            seen["cmd"] = cmd
            Path(cmd[cmd.index("-o") + 1]).write_text("pronto", encoding="utf-8")
            return mock.Mock(returncode=0, stdout='{"type":"thread.started","thread_id":"%s"}\n' % TID, stderr="")

        with mock.patch.object(providers, "find_codex", return_value="codex"), mock.patch.object(
            providers.procs, "run", side_effect=fake_run
        ), mock.patch.object(providers.config, "ensure_dirs"):
            out = providers.ask_codex("faça x", effort="low")
        self.assertIn("--json", seen["cmd"])
        self.assertNotIn("--ephemeral", seen["cmd"])
        self.assertEqual(out.session_id, TID)
        self.assertTrue(out.ok)

    def test_codex_cancelado_ainda_guarda_thread(self) -> None:
        def fake_run(cmd, **kwargs):
            raise providers.procs.Cancelled('{"type":"thread.started","thread_id":"%s"}\n' % TID)

        with mock.patch.object(providers, "find_codex", return_value="codex"), mock.patch.object(
            providers.procs, "run", side_effect=fake_run
        ), mock.patch.object(providers.config, "ensure_dirs"):
            out = providers.ask_codex("faça x")
        self.assertFalse(out.ok)
        self.assertEqual(out.error, providers.CANCELLED)
        self.assertEqual(out.session_id, TID)

    def test_continuar_no_codex_cancelado_guarda_o_que_chegou(self) -> None:
        linha = '{"type":"item.completed","item":{"type":"agent_message","text":"Primeira parte."}}\n'
        with mock.patch.object(providers, "find_codex", return_value="codex"), mock.patch.object(
            providers.procs, "run", side_effect=providers.procs.Cancelled(linha)
        ), mock.patch.object(providers.config, "ensure_dirs"), mock.patch.object(
            providers, "_publish_images", return_value=[]
        ):
            out = providers.resume_codex(TID, "siga")
        self.assertEqual((out.ok, out.error, out.text), (False, providers.CANCELLED, "Primeira parte."))
        self.assertTrue(out.interrupted)

    def test_as_dict_leva_sessao(self) -> None:
        data = reply("claude", session=SID).as_dict()
        self.assertEqual(data["session_id"], SID)
        self.assertEqual(data["cwd"], "C:\\pasta")


class TestSeguir(TempData):
    def _raiz(self) -> dict:
        outputs = [
            reply("claude", "roteiro", session=SID).as_dict(),
            reply("codex", ok=False, error="Cancelado.", session=TID).as_dict(),
        ]
        return store.save_run("council", "faça o vídeo", False, {"outputs": outputs})

    def test_alvos(self) -> None:
        runs = [self._raiz()]
        self.assertEqual(ops.seguir_alvos(runs, "todos"), ["claude", "codex"])
        self.assertEqual(ops.seguir_alvos(runs, "codex"), ["codex"])
        with self.assertRaises(ValueError):
            ops.seguir_alvos(runs, "grok")

    def test_seguir_real_retoma_as_duas_sessoes(self) -> None:
        raiz = self._raiz()
        with mock.patch.object(providers, "claude_session_exists", return_value=True), mock.patch.object(
            providers, "resume_claude", return_value=reply("claude", "claude seguiu", session=SID)
        ) as rc, mock.patch.object(
            providers, "resume_codex", return_value=reply("codex", "codex seguiu", session=TID)
        ) as rx:
            run = ops.seguir(raiz["id"], "agora a parte 2")
        rc.assert_called_once()
        self.assertEqual(rc.call_args.args[0], SID)
        self.assertEqual(rc.call_args.args[2], "agora a parte 2")
        rx.assert_called_once()
        self.assertEqual(rx.call_args.args[0], TID)
        self.assertEqual(run["op"], "seguir")
        self.assertEqual(run["raiz"], raiz["id"])
        self.assertEqual(run["parent"], raiz["id"])

    def test_prompt_vazio_continua_de_onde_parou(self) -> None:
        raiz = self._raiz()
        with mock.patch.object(providers, "resume_codex", return_value=reply("codex", "terminei", session=TID)) as rx:
            run = ops.seguir(raiz["id"], "", alvo="codex")
        self.assertEqual(rx.call_args.args[1], ops.SEGUIR_PADRAO)
        self.assertEqual(run["prompt"], ops.SEGUIR_PADRAO)

    def test_sem_sessao_cai_no_texto_com_o_fio(self) -> None:
        antigo = store.save_run(
            "ask", "escreva o roteiro", True, {"outputs": [{"provider": "claude", "ok": True, "text": "ROTEIRO-A", "model": "x"}]}
        )
        with mock.patch.object(providers, "ask_claude", return_value=reply("claude", "novo", session=SID)) as ac, mock.patch.object(
            providers, "resume_claude"
        ) as rc:
            run = ops.seguir(antigo["id"], "melhore o final")
        rc.assert_not_called()
        built = ac.call_args.args[0]
        self.assertIn("escreva o roteiro", built)
        self.assertIn("ROTEIRO-A", built)
        self.assertIn("melhore o final", built)
        # a resposta nova tem sessão: dali em diante o fio é real
        self.assertEqual(run["outputs"][0]["session_id"], SID)

    def test_fio_agrupa_seguimentos(self) -> None:
        raiz = self._raiz()
        with mock.patch.object(providers, "resume_codex", return_value=reply("codex", "a", session=TID)):
            primeiro = ops.seguir(raiz["id"], "um", alvo="codex")
            segundo = ops.seguir(primeiro["id"], "dois", alvo="codex")
        outro = store.save_run("ask", "outra coisa", True, {"outputs": []})
        ids = [run["id"] for run in store.fio(segundo["id"])]
        self.assertEqual(ids, [raiz["id"], primeiro["id"], segundo["id"]])
        self.assertNotIn(outro["id"], ids)
        self.assertEqual(segundo["raiz"], raiz["id"])

    def test_session_ids_para_marcar_mesa(self) -> None:
        self._raiz()
        self.assertEqual(store.session_ids(), {SID, TID})


class TestEndpoints(ServerCase):
    def test_job_seguir_e_fio(self) -> None:
        raiz = store.save_run("ask", "pedido", True, {"outputs": [reply("codex", "x", session=TID).as_dict()]})
        with mock.patch.object(providers, "resume_codex", return_value=reply("codex", "seguiu", session=TID)):
            code, data = self.request("POST", "/api/jobs", {"kind": "seguir", "run_id": raiz["id"], "prompt": "mais", "alvo": "codex"})
            self.assertEqual(code, 200, data)
            job_id = data["job"]["id"]
            self.assertEqual(data["job"]["raiz"], raiz["id"])
            for _ in range(100):
                job = jobs.get(job_id)
                if job["status"] != "running":
                    break
                time.sleep(0.05)
        self.assertEqual(job["status"], "done", job)
        code, data = self.request("GET", f"/api/history/{raiz['id']}/fio")
        self.assertEqual(code, 200)
        self.assertEqual([run["op"] for run in data["runs"]], ["ask", "seguir"])

    def test_seguir_run_inexistente(self) -> None:
        code, data = self.request("POST", "/api/jobs", {"kind": "seguir", "run_id": 99999, "prompt": "x"})
        self.assertEqual(code, 400)
        code, _ = self.request("GET", "/api/history/99999/fio")
        self.assertEqual(code, 404)


if __name__ == "__main__":
    unittest.main()
