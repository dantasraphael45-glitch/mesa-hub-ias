"""Limite de uso por IA: horário de volta, fuso, virada do dia e /api/status.

Sem rede e sem IA. Rodar: py -3 -I -m unittest discover -s tests
"""

from __future__ import annotations

import sys
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mesa import limites, providers  # noqa: E402
from tests.test_mesa import ServerCase, TempData, fake_reply  # noqa: E402

SESSAO = "You've hit your session limit · resets 10:50pm (America/Sao_Paulo)"


def local(*args) -> float:
    return datetime(*args).timestamp()


class TestHorario(unittest.TestCase):
    def volta(self, texto: str, agora: float) -> float | None:
        iso = providers.libera_em(texto, now=agora)
        if iso is not None:
            self.assertIsNotNone(datetime.fromisoformat(iso).tzinfo, "sempre com fuso")
        return None if iso is None else datetime.fromisoformat(iso).timestamp()

    def test_hoje_e_virada_do_dia(self):
        with mock.patch.object(providers, "_fuso", return_value=None):  # máquina no fuso do aviso
            self.assertEqual(self.volta(SESSAO, local(2026, 12, 31, 20, 0)), local(2026, 12, 31, 22, 50))
            self.assertEqual(self.volta(SESSAO, local(2026, 12, 31, 23, 30)), local(2027, 1, 1, 22, 50))
            self.assertEqual(self.volta(SESSAO, local(2026, 12, 31, 22, 52)), local(2026, 12, 31, 22, 50), "acabou de voltar")
        self.assertEqual(self.volta("resets 12am", local(2026, 5, 1, 20, 0)), local(2026, 5, 2, 0, 0))
        self.assertEqual(self.volta("resets 12:30pm", local(2026, 5, 1, 9, 0)), local(2026, 5, 1, 12, 30))
        self.assertEqual(self.volta("libera às 14h", local(2026, 5, 1, 9, 0)), local(2026, 5, 1, 14, 0))

    def test_fuso(self):
        agora = datetime(2026, 5, 1, 23, 30, tzinfo=timezone.utc).timestamp()
        self.assertEqual(self.volta("resets 1am (UTC)", agora), datetime(2026, 5, 2, 1, tzinfo=timezone.utc).timestamp())
        with mock.patch.object(providers, "_fuso", return_value=timezone(timedelta(hours=9))) as fuso:
            # Em Tóquio já são 8:30 do dia 2.
            self.assertEqual(self.volta("resets 9am (Asia/Tokyo)", agora), agora + 1800)
        fuso.assert_called_with("Asia/Tokyo")
        self.assertIsNone(providers._fuso("Lugar/Nenhum"), "fuso desconhecido: vale o relógio daqui")

    def test_com_data(self):
        agora = local(2026, 12, 30, 12, 0)
        self.assertEqual(self.volta("Weekly limit reached · resets Jan 2, 10am", agora), local(2027, 1, 2, 10, 0))
        self.assertEqual(self.volta("resets Dec 31 at 9:15pm", agora), local(2026, 12, 31, 21, 15))
        self.assertEqual(self.volta("try again at Oct 14th, 2027 3:05 PM.", agora), local(2027, 10, 14, 15, 5))

    def test_daqui_a_pouco(self):
        agora = local(2026, 5, 1, 12, 0)
        self.assertEqual(self.volta("try again in 4 days 12 hours 3 minutes", agora), agora + 4 * 86400 + 12 * 3600 + 180)
        self.assertEqual(self.volta("try again in 1h 5m", agora), agora + 3900)

    def test_sem_horario(self):
        for texto in ("usage limit reached", "limit reset 5 times", "resets 13pm", "resets 25:00", "resets Feb 31, 9am", "resets Monday", "resets 0am"):
            with self.subTest(texto=texto):
                self.assertIsNone(self.volta(texto, local(2026, 5, 1, 12, 0)))


class TestGuardar(TempData):
    def anota(self, reply, inicio=None):
        limites.anotar(reply, time.time() if inicio is None else inicio, providers.limit_hit(reply))

    def test_ciclo(self):
        self.assertIsNone(limites.estado("claude"))
        self.anota(fake_reply("claude", "Claude AI usage limit reached|%d" % (time.time() + 3600), ok=False))
        atual = limites.estado("claude")
        self.assertTrue(atual["ativo"])
        self.assertIsNotNone(atual["libera_em"])
        self.assertIn("usage limit", atual["mensagem"])
        self.assertFalse(limites.estado("claude", time.time() + 3700)["ativo"], "passou da hora")
        self.assertIsNone(limites.estado("codex"), "por IA")
        self.anota(fake_reply("claude"), inicio=time.time() - 60)
        self.assertTrue(limites.estado("claude")["ativo"], "resposta que já rodava antes do aviso não prova nada")
        self.anota(fake_reply("claude"), inicio=time.time() + 2)
        self.assertFalse(limites.estado("claude")["ativo"], "voltou a responder")

    def test_sem_horario(self):
        self.anota(fake_reply("codex", "You've hit your usage limit.", ok=False))
        atual = limites.estado("codex")
        self.assertEqual((atual["ativo"], atual["libera_em"]), (True, None))
        self.assertFalse(limites.estado("codex", time.time() + limites.SEM_HORARIO_S + 1)["ativo"])
        self.anota(fake_reply("grok", "xAI recusou (429): too many requests", ok=False))
        self.assertFalse(limites.estado("grok", time.time() + limites.RITMO_S + 1)["ativo"])

    def test_nao_e_limite(self):
        self.anota(fake_reply("claude", "Anthropic recusou (529): overloaded_error", ok=False))
        self.anota(fake_reply("claude", "Codex saiu com código 1", ok=False))
        self.assertIsNone(limites.estado("claude"))

    def test_limite_de_um_modelo(self):
        self.anota(fake_reply("claude", "Opus weekly limit reached · resets 9pm", ok=False))
        self.assertEqual(limites.estado("claude")["modelo"], "opus")
        haiku = fake_reply("claude")
        haiku.model = "claude-haiku-5-5"
        self.anota(haiku, inicio=time.time() + 2)
        self.assertEqual(limites._ler()["claude"]["voltou"], False)
        haiku.model = "claude-opus-5-6"
        self.anota(haiku, inicio=time.time() + 2)
        self.assertEqual(limites._ler()["claude"]["voltou"], True)

    def test_arquivo_estragado(self):
        for ruim in ("{", "[]", '{"claude": 1}', '{"claude": {"informado_em": "x"}}'):
            (self.data / "limites.json").write_text(ruim, encoding="utf-8")
            self.assertIsNone(limites.estado("claude"))


class TestStatus(ServerCase):
    def test_pela_cli_ate_a_tela(self):
        aviso = mock.Mock(returncode=1, stdout="", stderr=SESSAO)
        with mock.patch.object(providers, "claude_binary", return_value="claude.exe"), mock.patch.object(
            providers.procs, "run", return_value=aviso
        ):
            providers.ask_claude("oi")
        _, data = self.request("GET", "/api/status")
        por_id = {item["id"]: item for item in data["providers"]}
        self.assertEqual(
            set(por_id["claude"]["limite"]), {"ativo", "informado_em", "libera_em", "mensagem", "modelo"}
        )
        self.assertIsNotNone(por_id["claude"]["limite"]["libera_em"])
        self.assertIsNone(por_id["codex"]["limite"])


if __name__ == "__main__":
    unittest.main()
