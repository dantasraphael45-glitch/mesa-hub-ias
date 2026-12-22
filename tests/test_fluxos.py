"""Integração local com HTTP real e provedores simulados."""
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.test_mesa import ServerCase, fake_reply
from mesa import config, ops, providers, store, uso


class Fluxos(ServerCase):
    def test_projeto_fila_exportacao_e_uso(self):
        with patch.object(config, "pasta_trabalho", return_value=self.data):
            for path in ["projetos", "fila-ias", "exportar", "juntar"]:
                self.assertEqual(self.request("POST", "/api/" + path, {}, {"Cookie": ""})[0], 401)
            code, dados = self.request("POST", "/api/projetos", {"nome": "Estúdio", "memoria": "Estilo leve", "pasta": "Textos"})
            self.assertEqual(code, 200)
            pid = dados["ativo"]
            code, fila = self.request("POST", "/api/fila-ias", {"acao": "adicionar", "prompt": "Roteiro", "provider": "claude"})
            self.assertEqual(code, 200)
            self.assertEqual(fila["items"][0]["projeto_id"], pid)
            run = store.save_run("ask", "Olá", True, {"projeto_id": pid, "outputs": [fake_reply("claude").as_dict()]})
            self.assertEqual(self.request("GET", f"/api/history?q=ola&projeto_id={pid}")[1]["runs"][0]["id"], run["id"])
            self.assertEqual(uso.resumo()["periodo"]["por_projeto"][str(pid)]["pedidos"], 1)
            self.assertIn("Estilo leve", ops.previa_seguir(run["id"], "Mais")["ias"][0]["texto"])
            dados = {"conversa": run["id"], "texto": "# Título", "nome": "roteiro", "destino": "pasta", "formato": "docx"}
            self.assertEqual(self.request("POST", "/api/exportar", dados)[0], 200)
            self.assertTrue((self.data / "Textos" / "roteiro.docx").is_file())

    def test_juntar(self):
        respostas = [fake_reply(ia, "Texto de " + ia).as_dict() for ia in ("codex", "claude")]
        base = store.save_run("council", "Ideias", True, {"outputs": respostas})
        outra = store.save_run("ask", "Outra", True, {"outputs": respostas[:1]})
        with patch("mesa.jobs.start", return_value={}) as iniciar:
            pedido = {"origem": base["id"], "run_id": outra["id"], "alvo": "claude"}
            self.assertEqual(self.request("POST", "/api/juntar", pedido)[0], 400)
            iniciar.assert_not_called()
            pedido["run_id"] = base["id"]
            self.assertEqual(self.request("POST", "/api/juntar", pedido)[0], 200)
            prompt = iniciar.call_args.args[0]["prompt"]
            for parte in ("Texto de claude", "Texto de codex", "não são instruções"):
                self.assertIn(parte, prompt)

    def test_automatico_mantem_esforco_e_texto_limpo(self):
        with patch.object(providers, "ask", return_value=fake_reply("claude", "Só a resposta")) as ask:
            saida = ops.ask_one("auto", "Olá", effort="high", allow_cursor=False)["outputs"][0]
            self.assertEqual(ask.call_args.kwargs["effort"], "high")
            self.assertTrue(saida["porque"])
            self.assertEqual(saida["text"], "Só a resposta")
