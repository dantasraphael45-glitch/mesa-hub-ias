"""Sincronia em duas vias: Mesa → conversa real (resume) e conversa real → Mesa (versão)."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mesa import casa, config, ops, providers  # noqa: E402
from tests.test_mesa import ServerCase, TempData, fake_reply  # noqa: E402

SESSION = "1b2c3d4e-0000-4000-8000-00000000abcd"


class ChatFiles(TempData):
    """Pastas falsas do Claude/Cursor/Codex dentro da pasta temporária."""

    def setUp(self) -> None:
        super().setUp()
        base = self.data.parent
        self.projects = base / "claude-projects"
        self.project_dir = base / "projeto-x"
        self.project_dir.mkdir(parents=True)
        (self.projects / "C--projeto-x").mkdir(parents=True)
        self.jsonl = self.projects / "C--projeto-x" / f"{SESSION}.jsonl"
        lines = [
            {"type": "user", "cwd": str(self.project_dir), "message": {"role": "user", "content": "oi"}},
            {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "olá"}]}},
        ]
        self.jsonl.write_text("\n".join(json.dumps(line) for line in lines) + "\n", encoding="utf-8")
        self.codex_db = base / "codex.sqlite"
        conn = sqlite3.connect(self.codex_db)
        conn.execute(
            "CREATE TABLE thread_items (thread_id TEXT, turn_id TEXT, item_id TEXT, rollout_ordinal INTEGER,"
            " created_at_ms INTEGER, item_json TEXT, item_type TEXT)"
        )
        conn.execute(
            "INSERT INTO thread_items VALUES ('0199a213-81c0-7800-8aa1-bbab2a035a53','a','1',0,?,?, 'userMessage')",
            (int(time.time() * 1000) - 120_000, json.dumps({"text": "oi codex"})),
        )
        conn.commit()
        conn.close()
        more = [
            mock.patch.object(casa, "CLAUDE_PROJECTS", self.projects),
            mock.patch.object(casa, "CODEX_DB", self.codex_db),
        ]
        for patch in more:
            patch.start()
        self._patches.extend(more)


class TestModo(unittest.TestCase):
    def test_padrao_real_so_para_a_dona_do_chat(self) -> None:
        self.assertEqual(ops.escolher_modo("claude", "claude"), "real")
        self.assertEqual(ops.escolher_modo("codex", "codex"), "real")
        self.assertEqual(ops.escolher_modo("claude", "codex"), "texto")
        self.assertEqual(ops.escolher_modo("cursor", "claude"), "texto")

    def test_texto_explicito_e_real_invalido(self) -> None:
        self.assertEqual(ops.escolher_modo("claude", "claude", "texto"), "texto")
        with self.assertRaises(ValueError):
            ops.escolher_modo("cursor", "claude", "real")
        with self.assertRaises(ValueError):
            ops.escolher_modo("claude", "codex", "real")
        with self.assertRaises(ValueError):
            ops.escolher_modo("claude", "claude", "outro")


class TestComandos(unittest.TestCase):
    def test_claude_resume(self) -> None:
        cmd = providers.claude_resume_cmd("claude.exe", SESSION, "claude-haiku-5-5", "low", [])
        self.assertIn("--resume", cmd)
        self.assertEqual(cmd[cmd.index("--resume") + 1], SESSION)
        self.assertNotIn("--no-session-persistence", cmd)
        self.assertNotIn("--fork-session", cmd)
        self.assertIn("-p", cmd)
        self.assertEqual(cmd[cmd.index("--effort") + 1], "low")
        # o prompt não vai na linha de comando (vai por stdin)
        self.assertNotIn("qual palavra?", cmd)

    def test_codex_resume(self) -> None:
        cmd = providers.codex_resume_cmd("codex.exe", "0199a213-81c0-7800-8aa1-bbab2a035a53", Path("ultimo.txt"), "gpt-6-luna", "max")
        self.assertEqual(cmd[:3], ["codex.exe", "exec", "resume"])
        self.assertEqual(cmd[-2:], ["0199a213-81c0-7800-8aa1-bbab2a035a53", "-"])
        self.assertIn('model_reasoning_effort="xhigh"', cmd)
        for proibida in ("--ephemeral", "-C", "--color", "--sandbox", "--add-dir"):
            self.assertNotIn(proibida, cmd)


class TestSessaoEVersao(ChatFiles):
    def test_session_e_cwd_do_jsonl(self) -> None:
        session, cwd = casa.claude_session(str(self.jsonl))
        self.assertEqual(session, SESSION)
        self.assertEqual(cwd, str(self.project_dir))

    def test_resume_claude_roda_na_pasta_do_projeto(self) -> None:
        captured = {}

        def fake_run(cmd, *, input, timeout, cwd, env, **kwargs):  # noqa: A002
            captured.update(cmd=cmd, input=input, cwd=cwd)
            payload = {"result": "GIRASSOL", "total_cost_usd": 0.001, "modelUsage": {"claude-haiku-5-5": {"costUSD": 0.001}}}
            return mock.Mock(returncode=0, stdout=json.dumps(payload), stderr="")

        with mock.patch.object(providers, "claude_binary", return_value="claude.exe"), mock.patch.object(
            providers.procs, "run", side_effect=fake_run
        ):
            result = ops.continuar("claude", str(self.jsonl), "qual palavra?", provider="claude", model="haiku")
        self.assertEqual(result["modo"], "real")
        self.assertTrue(result["ok"])
        self.assertEqual(captured["cwd"], str(self.project_dir))
        self.assertEqual(captured["input"], "qual palavra?")
        self.assertIn(SESSION, captured["cmd"])
        self.assertFalse((self.data / "continuacoes.jsonl").exists(), "modo real não grava continuações")

    def test_texto_grava_continuacao(self) -> None:
        with mock.patch.object(providers, "ask", return_value=fake_reply("codex", "resposta")):
            result = ops.continuar("claude", str(self.jsonl), "e aí?", provider="codex")
        self.assertEqual(result["modo"], "texto")
        self.assertTrue((self.data / "continuacoes.jsonl").exists())

    def test_versao_muda_com_o_arquivo(self) -> None:
        before = casa.chat_version("claude", str(self.jsonl))["versao"]
        time.sleep(0.02)
        with self.jsonl.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"type": "user", "message": {"content": "nova"}}) + "\n")
        after = casa.chat_version("claude", str(self.jsonl))["versao"]
        self.assertNotEqual(before, after)

    def test_versao_codex(self) -> None:
        before = casa.chat_version("codex", "0199a213-81c0-7800-8aa1-bbab2a035a53")
        conn = sqlite3.connect(self.codex_db)
        conn.execute(
            "INSERT INTO thread_items VALUES ('0199a213-81c0-7800-8aa1-bbab2a035a53','a','2',1,?,?, 'agentMessage')",
            (int(time.time() * 1000), json.dumps({"text": "olá"})),
        )
        conn.commit()
        conn.close()
        after = casa.chat_version("codex", "0199a213-81c0-7800-8aa1-bbab2a035a53")
        self.assertNotEqual(before["versao"], after["versao"])
        with self.assertRaises(ValueError):
            casa.chat_version("codex", "../x")

    def test_conflito(self) -> None:
        os.utime(self.jsonl, (time.time() - 600, time.time() - 600))
        self.assertIsNone(ops.conflito("claude", str(self.jsonl)))
        os.utime(self.jsonl, None)  # mexeram agora, por fora
        self.assertEqual(ops.conflito("claude", str(self.jsonl)), ops.CONFLICT_NOTICE)
        ops._mark_own("claude", str(self.jsonl))  # foi a própria Mesa
        self.assertIsNone(ops.conflito("claude", str(self.jsonl)))


class TestEndpointVersao(ChatFiles, ServerCase):
    def test_get_versao(self) -> None:
        from urllib.parse import quote

        status, data = self.request("GET", f"/api/chat/versao?fonte=claude&id={quote(str(self.jsonl))}")
        self.assertEqual(status, 200)
        self.assertIn("versao", data)
        self.assertIn("mudou_em", data)
        status, _ = self.request("GET", "/api/chat/versao?fonte=claude&id=C:/Windows/win.ini")
        self.assertEqual(status, 400)

    def test_job_continuar_real_traz_modo(self) -> None:
        with mock.patch.object(providers, "resume_codex", return_value=fake_reply("codex", "LIMAO")):
            status, data = self.request(
                "POST", "/api/jobs", {"kind": "continuar", "fonte": "codex", "id": "0199a213-81c0-7800-8aa1-bbab2a035a53", "provider": "codex", "prompt": "?"}
            )
            self.assertEqual(status, 200)
            self.assertEqual(data["job"]["modo"], "real")
            for _ in range(100):
                _, polled = self.request("GET", f"/api/jobs/{data['job']['id']}")
                if polled["job"]["status"] != "running":
                    break
                time.sleep(0.05)
        self.assertEqual(polled["job"]["status"], "done")
        self.assertEqual(polled["job"]["outputs"][0]["text"], "LIMAO")


if __name__ == "__main__":
    unittest.main()
