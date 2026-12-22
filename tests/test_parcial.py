import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mesa import jobs, procs, providers


class TestParcial(unittest.TestCase):
    def test_somente_respostas(self):
        c = procs.Live(dict(provider="claude", stream_claude=True))
        x = procs.Live(dict(provider="codex"))
        def bloco(tipo):
            return dict(type="stream_event", event=dict(type="content_block_delta",
                        delta=dict(type=tipo, text="oi" if tipo == "text_delta" else "privado")))
        linhas = [bloco("thinking_delta"), bloco("input_json_delta"), bloco("text_delta"),
                  dict(bloco("text_delta"), parent_tool_use_id="sub"), bloco("text_delta")]
        procs._reader(io.StringIO("".join(json.dumps(i)+"\n" for i in linhas)), c.stdout, c)
        procs._reader(io.StringIO(json.dumps(bloco("text_delta"))), [], c)
        self.assertFalse(c.stdout)
        for tipo in ("agent_message", "command_execution", "reasoning"):
            x.receber(json.dumps(dict(type="item.completed", item=dict(type=tipo,
                        text="ola" if tipo == "agent_message" else "privado"))))
        job = jobs.Job("ask", "teste")
        with patch.dict(procs._live, {job.id: [c, x]}), patch.dict(jobs._jobs, {job.id: job}):
            self.assertEqual(jobs.get(job.id)["parcial"], {"claude": "oioi", "codex": "ola"})
        procs._reader(io.StringIO('{"type":"result","result":"final"}'), c.stdout, c)
        self.assertEqual(json.loads(c.stdout[0])["result"], "final")

    def test_fim(self):
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "fake.jsonl"
            def item(t):
                return json.dumps(dict(type="assistant", message=dict(content=[dict(type="text", text=t)])))
            arq.write_bytes((item("a")+"\n"+item("b")+"\n").encode())
            self.assertEqual(list(providers.linhas_do_fim(arq, 3)), [b"", item("b").encode(), item("a").encode()])
            with patch.object(providers, "claude_session_path", return_value=arq):
                self.assertEqual(providers.claude_ultimo_texto("fake"), "b")
                self.assertEqual([i["texto"] for i in providers.claude_session_events("fake")], ["a", "b"])
