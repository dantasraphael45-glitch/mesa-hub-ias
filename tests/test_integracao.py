"""Integração (S6): `image` é decidido no pedido da pessoa e viaja até providers.ask / reserva.tentar,
para o papel ou o contexto composto não desviar um agente Claude para o Codex.

Sem rede e sem IA de verdade. Rodar: py -3 -I -m unittest discover -s tests
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mesa import ops, orquestra, providers, reserva, store  # noqa: E402
from tests.test_mesa import TempData, fake_reply  # noqa: E402

IMG = "gere uma imagem de um gato"


class TestImagemDoPedido(TempData):
    def test_ask_one_passa_image_do_pedido(self):
        with mock.patch.object(providers, "ask", return_value=fake_reply("claude")) as ask:
            ops.ask_one("claude", "revise o texto", system="Designer")
            self.assertIs(ask.call_args.kwargs["image"], False)
            ops.ask_one("claude", IMG)
            self.assertIs(ask.call_args.kwargs["image"], True)
            # prompt composto (histórico) mas o pedido da pessoa não é imagem
            ops.ask_one("claude", f"Histórico: {IMG}\n\nresuma", image=False)
            self.assertIs(ask.call_args.kwargs["image"], False)

    def test_chain_nao_desvia_pelo_texto_da_etapa_anterior(self):
        with mock.patch.object(providers, "ask", side_effect=[fake_reply("claude", IMG), fake_reply("claude")]) as ask:
            ops.chain(["claude", "claude"], "escreva um roteiro")
        self.assertEqual([c.kwargs["image"] for c in ask.call_args_list], [False, False])

    def test_chain_imagem_pedida(self):
        with mock.patch.object(providers, "ask", return_value=fake_reply("codex")) as ask:
            ops.chain(["claude", "codex"], IMG)
        self.assertEqual([c.kwargs["image"] for c in ask.call_args_list], [True, True])

    def test_dispatch_por_tarefa(self):
        with mock.patch.object(providers, "ask", return_value=fake_reply("claude")) as ask:
            ops.dispatch(
                [
                    {"id": "a", "provider": "claude", "prompt": "revise"},
                    {"id": "b", "provider": "claude", "prompt": IMG},
                ]
            )
        por_id = {c.args[1]: c.kwargs["image"] for c in ask.call_args_list}
        self.assertIs(por_id["revise"], False)
        self.assertIs(por_id[IMG], True)

    def test_council_passa_para_a_reserva(self):
        with mock.patch.object(providers, "ask_claude", return_value=fake_reply("claude")), mock.patch.object(
            providers, "ask_codex", return_value=fake_reply("codex")
        ) as codex, mock.patch.object(reserva, "tentar", side_effect=lambda reply, **kw: reply) as tentar:
            ops.council("revise o texto", system="papel Designer")
        self.assertIs(codex.call_args.kwargs["image"], False)
        self.assertEqual([c.kwargs["image"] for c in tentar.call_args_list], [False, False])

    def test_reserva_do_seguir_usa_o_pedido(self):
        limitada = fake_reply("claude", "You've hit your limit", ok=False)
        run = store.save_run("ask", "tarefa", True, {"outputs": [{"provider": "claude", "ok": True, "text": "x", "model": "m"}]})
        with mock.patch.object(providers, "ask_claude", return_value=limitada), mock.patch.object(
            reserva, "tentar", side_effect=lambda reply, **kw: reply
        ) as tentar:
            ops.seguir(run["id"], "melhore o texto", alvo="claude")
        self.assertIs(tentar.call_args.kwargs["image"], False)

    def test_limite_de_sessao_do_claude(self):
        """Visto na prática: 'You've hit your session limit · resets 10:50pm' tem de disparar a reserva."""
        texto = "You've hit your session limit · resets 10:50pm (America/Sao_Paulo)"
        hit = providers.limit_hit(fake_reply("claude", texto, ok=False))
        self.assertTrue(hit and hit["libera_em"])
        self.assertTrue(providers.limit_hit(fake_reply("claude", texto)))
        self.assertIsNone(providers.limit_hit(fake_reply("claude", "o limite de sessão do app é 30 min")))

    def test_reserva_tentar_respeita_image_explicito(self):
        limitada = fake_reply("claude", "You've hit your limit", ok=False)
        with mock.patch.object(providers, "ask_codex", return_value=fake_reply("codex", "fiz")) as codex:
            reserva.tentar(limitada, pedido=f"Contexto: {IMG}", image=False)
        self.assertIs(codex.call_args.kwargs["image"], False)

    def test_orquestra_tarefa_e_entrega(self):
        plano = json.dumps({"tarefas": [{"agente": "Revisor", "titulo": "R", "pedido": "revise o texto", "depende_de": []},
                                        {"agente": "Revisor", "titulo": "S", "pedido": IMG, "depende_de": []}]})
        vistos: dict[str, bool] = {}

        def fake_ask(provider, prompt, *, system=None, model=None, effort=None, **kw):
            chave = "entrega" if "Entregue a versão final" in prompt else ("img" if IMG in prompt.split("Sua parte")[-1] else "txt")
            vistos[chave] = kw.get("image")
            return fake_reply(provider, f"saída {chave}")

        with mock.patch.object(providers, "ask_text", return_value=fake_reply("claude", plano)), mock.patch.object(
            providers, "ask", side_effect=fake_ask
        ):
            orquestra.orquestrar(f"objetivo: {IMG} e revisão", agentes_ids=[a["id"] for a in store.list_agents() if a["nome"] == "Revisor"])
        self.assertIs(vistos["txt"], False)
        self.assertIs(vistos["img"], True)
        self.assertIs(vistos["entrega"], False)


if __name__ == "__main__":
    unittest.main()
