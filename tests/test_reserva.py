"""Reserva por limite: detecção de limite de uso, repasse com inventário, ordem, Grok plugável.

Sem rede e sem IA de verdade. Rodar: py -3 -I -m unittest discover -s tests
"""

from __future__ import annotations

import sys
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mesa import jobs, ops, orquestra, procs, providers, reserva, store  # noqa: E402
from mesa.providers import Reply  # noqa: E402
from tests.test_mesa import ServerCase, TempData, fake_reply, wait_status  # noqa: E402


def falha(provider: str, error: str, text: str = "", **extra) -> Reply:
    reply = Reply(provider=provider, ok=False, text=text, model="m", ms=10, error=error)
    for key, value in extra.items():
        setattr(reply, key, value)
    return reply


LIMITES = [
    ("claude", "Claude AI usage limit reached|1762318800"),
    ("claude", "5-hour limit reached ∙ resets 9pm"),
    ("claude", "Weekly limit reached. Try again at 9:05 PM."),
    ("claude", "Anthropic recusou (429): rate_limit_error"),
    ("claude", "Anthropic recusou (529): overloaded_error"),
    ("codex", "You've hit your usage limit. Upgrade to Pro or try again in 2 hours 13 minutes."),
    ("codex", "stream error: 429 Too Many Requests"),
    ("codex", "insufficient_quota: You exceeded your current quota"),
    ("grok", "xAI recusou (429): rate limit exceeded"),
]
NAO_LIMITES = [
    ("claude", "O Claude não respondeu em 10 minutos."),
    ("codex", "Codex saiu com código 1"),
    ("claude", "Cancelado."),
    ("codex", "erro de sintaxe: o limite do roteiro é 60 s"),
    ("claude", "Falha ao iniciar o Claude: arquivo não encontrado"),
]


class TestDeteccao(unittest.TestCase):
    def test_mensagens_reais_de_limite(self):
        for provider, error in LIMITES:
            with self.subTest(error=error):
                self.assertTrue(providers.limit_hit(falha(provider, error)), error)

    def test_falsos_positivos(self):
        for provider, error in NAO_LIMITES:
            with self.subTest(error=error):
                self.assertIsNone(providers.limit_hit(falha(provider, error)))
        ok = fake_reply("claude", "Pronto. O limite do roteiro é 60 s e o rate limit da API do site é 429 por minuto.")
        self.assertIsNone(providers.limit_hit(ok), "resposta boa que fala de limite não dispara")

    def test_texto_ok_que_e_o_aviso_da_cli(self):
        self.assertTrue(providers.limit_hit(fake_reply("claude", "Claude AI usage limit reached|1762318800")))

    def test_horario_de_liberacao(self):
        epoch = providers.libera_em("Claude AI usage limit reached|1762318800")
        self.assertEqual(datetime.fromisoformat(epoch).timestamp(), 1762318800)
        now = datetime(2026, 11, 4, 18, 0).timestamp()
        depois = providers.libera_em("try again in 2 hours 13 minutes", now=now)
        self.assertEqual(datetime.fromisoformat(depois).timestamp(), now + 2 * 3600 + 13 * 60)
        noite = datetime.fromisoformat(providers.libera_em("Try again at 9:05 PM.", now=now))
        self.assertEqual((noite.hour, noite.minute), (21, 5))
        cedo = datetime.fromisoformat(providers.libera_em("resets 9am", now=now))
        self.assertEqual((cedo.day, cedo.hour), (5, 9), "9h já passou hoje: é amanhã")
        self.assertIsNone(providers.libera_em("usage limit reached"))


class TestRepasse(TempData):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(providers, "grok_available", return_value=False)
        patch.start()
        self._patches.append(patch)

    def test_claude_no_limite_codex_assume_com_inventario(self):
        limitada = falha(
            "claude",
            "Claude AI usage limit reached|1762318800",
            text="Roteiro: cena 1 pronta, cena 2 pela metade",
            inventario={"arquivos": [r"C:\x\roteiro.md"], "imagens": [r"C:\x\gato.png"], "texto": ""},
        )
        with mock.patch.object(providers, "_ask_once", side_effect=[limitada]), mock.patch.object(
            providers, "ask_codex", return_value=fake_reply("codex", "terminei a cena 2")
        ) as codex:
            final = providers.ask("claude", "escreva o roteiro", system="Você é roteirista.")
        self.assertTrue(final.ok)
        self.assertEqual(final.provider, "codex")
        self.assertEqual(final.assumiu_de["provider"], "claude")
        self.assertIsNotNone(final.assumiu_de["libera_em"])
        pedido = codex.call_args.args[0]
        self.assertIn("escreva o roteiro", pedido)
        self.assertIn(r"C:\x\roteiro.md", pedido)
        self.assertIn(r"C:\x\gato.png", pedido)
        self.assertIn("cena 2 pela metade", pedido)
        self.assertIn("não refaça", pedido.lower())
        self.assertEqual(codex.call_args.kwargs["system"], "Você é roteirista.", "o papel vai junto")

    def test_erro_comum_nao_repassa(self):
        with mock.patch.object(providers, "_ask_once", return_value=falha("claude", "Codex saiu com código 1")), mock.patch.object(
            providers, "ask_codex"
        ) as codex:
            final = providers.ask("claude", "x")
        self.assertFalse(final.ok)
        codex.assert_not_called()

    def test_ordem_configuravel_e_cadeia(self):
        reserva.salvar_config({"reserva": {"codex": ["grok", "claude"]}})
        self.assertEqual(reserva.ordem("codex"), ["grok", "claude"])
        with mock.patch.object(providers, "_ask_once", return_value=falha("codex", "You've hit your usage limit")), mock.patch.object(
            providers, "ask_claude", return_value=fake_reply("claude", "assumi")
        ):
            final = providers.ask("codex", "faça")
        self.assertEqual(final.provider, "claude")
        self.assertIn("Grok indisponível", " ".join(final.assumiu_de["avisos"]))

    def test_grok_disponivel_entra_na_vez(self):
        reserva.salvar_config({"reserva": {"claude": ["grok", "codex"]}})
        with mock.patch.object(providers, "grok_available", return_value=True), mock.patch.object(
            providers, "_ask_once", return_value=falha("claude", "usage limit reached")
        ), mock.patch.object(providers, "ask_grok", return_value=fake_reply("grok", "grok aqui")) as grok:
            final = providers.ask("claude", "faça")
        self.assertEqual(final.provider, "grok")
        grok.assert_called_once()

    def test_reserva_tambem_no_limite_segue_adiante(self):
        reserva.salvar_config({"reserva": {"claude": ["codex", "grok"]}})
        with mock.patch.object(providers, "grok_available", return_value=True), mock.patch.object(
            providers, "_ask_once", return_value=falha("claude", "usage limit reached")
        ), mock.patch.object(providers, "ask_codex", return_value=falha("codex", "429 Too Many Requests")), mock.patch.object(
            providers, "ask_grok", return_value=fake_reply("grok", "fiz")
        ):
            final = providers.ask("claude", "faça")
        self.assertEqual(final.provider, "grok")
        self.assertEqual(final.assumiu_de["cadeia"], ["claude", "codex"])

    def test_desligado_nao_repassa(self):
        reserva.salvar_config({"auto_reserva": False})
        with mock.patch.object(providers, "_ask_once", return_value=falha("claude", "usage limit reached")), mock.patch.object(
            providers, "ask_codex"
        ) as codex:
            final = providers.ask("claude", "faça")
        codex.assert_not_called()
        self.assertTrue(final.limite)

    def test_sem_ninguem_disponivel_avisa(self):
        reserva.salvar_config({"reserva": {"claude": ["grok"]}})
        with mock.patch.object(providers, "_ask_once", return_value=falha("claude", "usage limit reached")):
            final = providers.ask("claude", "faça")
        self.assertFalse(final.ok)
        self.assertIn("Nenhuma outra IA", final.error)

    def test_agente_da_equipe_cai_mantendo_o_papel(self):
        agente = store.list_agents()[0]  # Roteirista (Claude)
        plano = '{"tarefas": [{"agente": "%s", "titulo": "Roteiro", "pedido": "escreva", "depende_de": []}]}' % agente["nome"]
        with mock.patch.object(providers, "ask_text", return_value=fake_reply("claude", plano)), mock.patch.object(
            providers, "_ask_once", return_value=falha("claude", "usage limit reached")
        ), mock.patch.object(providers, "ask_codex", return_value=fake_reply("codex", "roteiro")) as codex:
            run = orquestra.orquestrar("vídeo", agentes_ids=[agente["id"]], juntar=False)
        self.assertEqual(codex.call_args.kwargs["system"], agente["papel"])
        trabalho = [item for item in run["outputs"] if item["task_id"] != "plano"]
        self.assertEqual(trabalho[0]["assumiu_de"]["provider"], "claude")
        self.assertTrue(run["ok"])

    def test_seguir_repassa_com_o_fio(self):
        raiz = store.save_run("ask", "roteiro de 60 s", True, {"outputs": [fake_reply("claude", "v1").as_dict()]})
        with mock.patch.object(providers, "ask_claude", return_value=falha("claude", "usage limit reached")), mock.patch.object(
            providers, "ask_codex", return_value=fake_reply("codex", "v2")
        ) as codex:
            run = ops.seguir(raiz["id"], "melhore", alvo="claude")
        self.assertEqual(run["outputs"][0]["provider"], "codex")
        self.assertIn("roteiro de 60 s", codex.call_args.args[0], "o Codex recebe o fio em texto")

    def test_conselho_repassa(self):
        with mock.patch.object(providers, "ask_claude", return_value=falha("claude", "usage limit reached")), mock.patch.object(
            providers, "ask_codex", return_value=fake_reply("codex", "ok")
        ):
            run = ops.council("compare")
        provs = [item["provider"] for item in run["outputs"]]
        self.assertEqual(provs, ["codex", "codex"])
        self.assertEqual(run["outputs"][0]["assumiu_de"]["provider"], "claude")


class TestCancelarNaReserva(TempData):
    def test_cancelar_para_quem_assumiu(self):
        assumiu = threading.Event()

        def codex_lento(prompt, **kwargs):
            assumiu.set()
            for _ in range(200):
                if procs.is_cancelled():
                    return falha("codex", providers.CANCELLED)
                time.sleep(0.02)
            return fake_reply("codex", "não devia terminar")

        with mock.patch.object(providers, "grok_available", return_value=True), mock.patch.object(
            providers, "_ask_once", return_value=falha("claude", "usage limit reached")
        ), mock.patch.object(providers, "ask_codex", side_effect=codex_lento), mock.patch.object(providers, "ask_grok") as grok:
            job = jobs.start({"kind": "ask", "provider": "claude", "prompt": "faça"})
            self.assertTrue(assumiu.wait(5))
            jobs.cancel(job["id"])
            done = wait_status(job["id"], {"cancelled"})
        grok.assert_not_called()  # cancelou: a cadeia parou, o Grok não foi chamado
        self.assertEqual(done["status"], "cancelled")
        for thread in threading.enumerate():
            if thread.name.startswith("mesa-") and thread is not threading.current_thread():
                thread.join(5)


class TestGrokPlugavel(TempData):
    def test_indisponivel_explica(self):
        with mock.patch.object(providers, "find_cursor_agent", return_value=None), mock.patch.dict("os.environ", {"XAI_API_KEY": ""}):
            status = providers.grok_status()
            self.assertFalse(status["available"])
            self.assertIn("XAI_API_KEY", status["detail"])
            reply = providers.ask_grok("oi")
        self.assertFalse(reply.ok)

    def test_cursor_agent(self):
        completed = mock.Mock(returncode=0, stdout='{"type":"result","result":"oi do grok"}', stderr="")
        with mock.patch.object(providers, "find_cursor_agent", return_value="cursor-agent.exe"), mock.patch.object(
            procs, "run", return_value=completed
        ) as run:
            reply = providers.ask_grok("oi", system="papel")
        self.assertTrue(reply.ok)
        self.assertEqual(reply.text, "oi do grok")
        self.assertIn("--model", run.call_args.args[0])
        self.assertIn("papel", run.call_args.kwargs["input"])

    def test_api_xai(self):
        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b'{"model":"grok-4","choices":[{"message":{"content":"ola"}}]}'

        with mock.patch.object(providers, "find_cursor_agent", return_value=None), mock.patch.dict(
            "os.environ", {"XAI_API_KEY": "teste"}
        ), mock.patch("urllib.request.urlopen", return_value=Resp()) as urlopen:
            reply = providers.ask_grok("oi")
        self.assertTrue(reply.ok)
        self.assertEqual(reply.text, "ola")
        self.assertEqual(urlopen.call_args.args[0].full_url, "https://api.x.ai/v1/chat/completions")

    def test_alias_grok(self):
        self.assertEqual(ops.normalize("grok"), "grok")


class TestConfigEndpoint(ServerCase):
    def test_get_post(self):
        code, data = self.request("GET", "/api/config")
        self.assertEqual(code, 200)
        self.assertTrue(data["auto_reserva"])
        self.assertEqual(data["reserva"]["claude"], ["codex", "grok"])
        code, data = self.request("POST", "/api/config", {"auto_reserva": False, "reserva": {"claude": ["grok", "codex"]}})
        self.assertEqual(code, 200)
        self.assertEqual(data["reserva"]["claude"], ["grok", "codex"])
        self.assertFalse(data["auto_reserva"])
        code, _ = self.request("POST", "/api/config", {"reserva": {"claude": ["gemini"]}})
        self.assertEqual(code, 400)


class TestErroCodex(TempData):
    def test_evento_json_vence_o_aviso_do_conector(self):
        stdout = "\n".join(
            [
                '{"type":"thread.started","thread_id":"t1"}',
                '{"type":"error","message":"You\'ve hit your usage limit. try again at 10:27 PM"}',
            ]
        )
        stderr = "rmcp::transport connector warning\n" * 40
        completed = procs.Result(1, stdout, stderr)
        with mock.patch.object(providers, "find_codex", return_value=r"C:\bin\codex.exe"), mock.patch.object(
            procs, "run", return_value=completed
        ):
            reply = providers.ask_codex("oi")
        self.assertFalse(reply.ok)
        self.assertIn("usage limit", reply.error)
        self.assertNotIn("rmcp", reply.error)
        self.assertIsNotNone(providers.limit_hit(reply))


if __name__ == "__main__":
    unittest.main()
