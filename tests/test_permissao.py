"""Permissão do Claude (livre/segura), instalação nova x antiga, reserva e claude.cmd.

Sem rede e sem IA de verdade: a CLI é um claude.cmd falso. Rodar: py -3 -I -m unittest discover -s tests
"""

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

from mesa import config, jobs, ops, orquestra, permissao, procs, providers, reserva, store  # noqa: E402
from tests.test_mesa import ServerCase, TempData, fake_reply, wait_status  # noqa: E402

SID = "0b9d2c1e-1111-4222-8333-944455556666"
LIVRE = ["--dangerously-skip-permissions", "--permission-mode", "bypassPermissions"]

# Guarda o que recebeu (argumentos, pedido e o conteúdo dos arquivos citados) e responde como a CLI.
FALSO = r'''
import json, os, pathlib, sys
aqui = pathlib.Path(__file__).resolve().parent
args = sys.argv[1:]
arquivos = {}
for flag in ("--append-system-prompt-file", "--system-prompt-file", "--settings"):
    if flag in args:
        arquivos[flag] = pathlib.Path(args[args.index(flag) + 1]).read_text(encoding="utf-8")
visto = {"args": args, "stdin": sys.stdin.buffer.read().decode("utf-8"), "arquivos": arquivos, "cwd": os.getcwd()}
with (aqui / "vistos.jsonl").open("a", encoding="utf-8") as saida:
    saida.write(json.dumps(visto) + "\n")
resposta = aqui / "resposta.json"
if (aqui / "erro.txt").is_file():
    sys.stderr.write((aqui / "erro.txt").read_text())
    sys.exit(1)
print(resposta.read_text(encoding="utf-8") if resposta.is_file() else json.dumps({"result": "pronto", "is_error": False}))
'''


class ComCli(TempData):
    """Um claude.cmd de verdade (como o do npm) numa pasta com espaço, chamando um Python falso."""

    def setUp(self) -> None:
        super().setUp()
        base = self.data.parent
        self.bin = base / "npm global"
        self.bin.mkdir()
        (self.bin / "falso.py").write_text(FALSO, encoding="utf-8")
        cmd = self.bin / "claude.cmd"
        cmd.write_text(f'@echo off\r\n"{sys.executable}" -I "%~dp0falso.py" %*\r\n', encoding="utf-8", newline="")
        self.home = base / "Maria Silva"
        self.home.mkdir()
        for patch in (
            mock.patch.object(providers, "claude_binary", return_value=str(cmd)),
            mock.patch.object(Path, "home", return_value=self.home),
        ):
            patch.start()
            self._patches.append(patch)

    def vistos(self) -> list[dict]:
        path = self.bin / "vistos.jsonl"
        return [json.loads(linha) for linha in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []

    def assertSeguro(self, visto: dict) -> None:
        args = visto["args"]
        for flag in ("--restricted", "--strict-mcp-config", "--settings"):
            self.assertIn(flag, args)
        self.assertEqual(args[args.index("--permission-mode") + 1], "acceptEdits")
        self.assertEqual(args[args.index("--permission-prompts") + 1], "none")
        self.assertEqual(args[args.index("--tools") + 1], permissao.FERRAMENTAS)
        for proibido in ("--dangerously-skip-permissions", "bypassPermissions", str(self.home)):
            self.assertNotIn(proibido, args)
        self.assertEqual(Path(visto["cwd"]), self.home / "aplicativo", "a pasta atual é o alcance: nunca o perfil inteiro")

    def assertLivre(self, visto: dict) -> None:
        self.assertNotIn("--restricted", visto["args"])
        for flag in LIVRE:
            self.assertIn(flag, visto["args"])


class TestNova(ComCli):
    CONFIG = None

    def test_nao_escolhido_vale_segura(self):
        self.assertEqual(permissao.efetiva(), "segura")
        reply = providers.ask_claude("oi")
        self.assertTrue(reply.ok)
        self.assertEqual(reply.permissao, "segura")
        self.assertSeguro(self.vistos()[0])

    def test_escolher_livre(self):
        reserva.salvar_config({"permissao": "livre"})
        self.assertEqual(providers.ask_claude("oi").permissao, "livre")
        visto = self.vistos()[0]
        self.assertLivre(visto)
        self.assertEqual(visto["args"][visto["args"].index("--add-dir") + 1], str(self.home))

    def test_pedido_nao_amplia(self):
        with self.assertRaisesRegex(ValueError, "não pode ser livre"):
            jobs.start({"kind": "ask", "provider": "claude", "prompt": "oi", "permissao": "livre"})
        for ruim in ("bypass", "LIVRE!", True, 1, ["livre"]):
            with self.subTest(ruim=ruim), self.assertRaises(ValueError):
                jobs.start({"kind": "ask", "provider": "claude", "prompt": "oi", "permissao": ruim})
        self.assertEqual(self.vistos(), [])

    def test_arquivos_temporarios_somem(self):
        providers.ask_claude("oi", system='papel "x"\nlinha')
        self.assertEqual(list(self.data.glob("claude-*")), [])

    def test_regras_protegem_a_propria_mesa(self):
        providers.ask_claude("oi")
        negar = json.loads(self.vistos()[0]["arquivos"]["--settings"])["permissions"]["deny"]
        dados = permissao._regra(self.data)
        self.assertIn(f"Edit({dados}/**)", negar)
        self.assertIn(f"Read({dados}/*.*)", negar)
        self.assertTrue(any(item.startswith("Edit(") and item.endswith("/mesa/**)") for item in negar))

    def test_curinga_no_nome_da_pasta_nao_desliga_a_regra(self):
        self.assertEqual(permissao._regra(Path(r"D:\Mesa (1) [x] çã\data")), "//d/Mesa *1* *x* */data")

    def test_anexos_so_quando_citados(self):
        anexos = self.data / "anexos"
        anexos.mkdir(parents=True)
        providers.ask_claude("oi")
        providers.ask_claude(f"Anexos: imagem {anexos / 'a.png'}")
        sem, com = (visto["args"] for visto in self.vistos())
        self.assertNotIn("--add-dir", sem)
        self.assertEqual(com[com.index("--add-dir") + 1], str(anexos))

    def test_agentes_e_entrega(self):
        plano = {"tarefas": [{"agente": "Revisor", "titulo": "a", "pedido": "um"}, {"agente": "Revisor", "titulo": "b", "pedido": "dois"}]}
        (self.bin / "resposta.json").write_text(json.dumps({"result": json.dumps(plano)}), encoding="utf-8")
        ids = [item["id"] for item in store.list_agents() if item["nome"] == "Revisor"]
        run = orquestra.orquestrar("revise", agentes_ids=ids)
        self.assertTrue(run["ok"], run)
        planejar, *trabalho = self.vistos()
        self.assertEqual(planejar["args"][planejar["args"].index("--tools") + 1], "")
        self.assertIn("SOMENTE com JSON", planejar["arquivos"]["--system-prompt-file"])
        self.assertEqual(len(trabalho), 3)  # duas tarefas + entrega
        for visto in trabalho:
            self.assertSeguro(visto)

    def test_reserva_para_o_claude_continua_segura(self):
        reserva.salvar_config({"auto_reserva": True})
        with mock.patch.object(providers, "_ask_once", return_value=fake_reply("codex", "usage limit reached", ok=False)):
            final = providers.ask("codex", "faça")
        self.assertEqual((final.provider, final.permissao), ("claude", "segura"))
        self.assertSeguro(self.vistos()[0])

    def test_reserva_desligada(self):
        with mock.patch.object(providers, "_ask_once", return_value=fake_reply("codex", "usage limit reached", ok=False)):
            final = providers.ask("codex", "faça")
        self.assertEqual(final.provider, "codex")
        self.assertEqual(self.vistos(), [])


class TestLivre(ComCli):
    """Instalação que escolheu livre (ou já era assim)."""

    def test_job_pode_restringir(self):
        final = wait_status(jobs.start({"kind": "ask", "provider": "claude", "prompt": "oi", "permissao": "segura"})["id"], {"done"})
        self.assertEqual(final["permissao"], "segura")
        self.assertEqual(final["outputs"][0]["permissao"], "segura")
        self.assertSeguro(self.vistos()[0])
        final = wait_status(jobs.start({"kind": "ask", "provider": "claude", "prompt": "oi"})["id"], {"done"})
        self.assertEqual(final["permissao"], "livre")
        self.assertLivre(self.vistos()[1])

    def test_restricao_chega_nas_threads(self):
        """Conselho e equipe chamam as IAs em outras threads: o modo do pedido precisa ir junto."""
        plano = {"tarefas": [{"agente": "Revisor", "titulo": t, "pedido": "p"} for t in ("a", "b")]}
        (self.bin / "resposta.json").write_text(json.dumps({"result": json.dumps(plano)}), encoding="utf-8")
        ids = [item["id"] for item in store.list_agents() if item["nome"] == "Revisor"]
        for data in ({"kind": "council", "prompt": "oi"}, {"kind": "orquestrar", "prompt": "oi", "agentes": ids}):
            with self.subTest(kind=data["kind"]):
                (self.bin / "vistos.jsonl").unlink(missing_ok=True)
                wait_status(jobs.start({**data, "permissao": "segura"})["id"], {"done", "error"})
                trabalho = [v for v in self.vistos() if v["args"][v["args"].index("--tools") + 1 if "--tools" in v["args"] else 0] != ""]
                self.assertTrue(trabalho)
                for visto in trabalho:
                    self.assertSeguro(visto)

    def test_mudar_no_meio_so_restringe(self):
        with permissao.usar("segura"):
            self.assertEqual(permissao.efetiva(), "segura")
        with permissao.usar("livre"):
            reserva.salvar_config({"permissao": "segura"})
            self.assertEqual(permissao.efetiva(), "segura")

    def _sessao(self, cwd: Path) -> dict:
        pasta = self.home / ".claude" / "projects" / "p"
        pasta.mkdir(parents=True, exist_ok=True)
        (pasta / f"{SID}.jsonl").write_text(json.dumps({"cwd": str(cwd)}), encoding="utf-8")
        cwd.mkdir(parents=True, exist_ok=True)
        saida = {**fake_reply("claude", "antes").as_dict(), "session_id": SID, "cwd": str(cwd)}
        return store.save_run("ask", "p", True, {"outputs": [saida]})

    def test_continuar_dentro_da_pasta(self):
        run = self._sessao(self.home / "aplicativo")
        with permissao.usar("segura"):
            ops.seguir(run["id"], "siga", alvo="claude")
        visto = self.vistos()[0]
        self.assertEqual(visto["args"][visto["args"].index("--resume") + 1], SID)
        self.assertSeguro(visto)

    def test_continuar_de_outra_pasta(self):
        run = self._sessao(self.home / "documentos")
        outra = self._sessao(self.home / "documentos")
        with permissao.usar("segura"):
            recusa = providers.resume_claude(SID, str(self.home / "documentos"), "siga")
            self.assertFalse(recusa.ok)
            self.assertIn("modo seguro", recusa.error)
            self.assertEqual(self.vistos(), [])
            ops.seguir(run["id"], "siga", alvo="claude")  # o fio da Mesa segue em texto, na pasta de trabalho
        self.assertNotIn("--resume", self.vistos()[0]["args"])
        self.assertSeguro(self.vistos()[0])
        ops.seguir(outra["id"], "siga", alvo="claude")  # livre: continua podendo
        self.assertIn("--resume", self.vistos()[1]["args"])
        self.assertLivre(self.vistos()[1])

    def test_negado_vira_aviso_em_portugues(self):
        alvo = str(self.home / "segredo.txt")
        negado = {"tool_name": "Write", "tool_use_id": "t", "tool_input": {"file_path": alvo, "content": "x"}}
        (self.bin / "resposta.json").write_text(
            json.dumps({"result": "tentei", "permission_denials": [negado, negado]}), encoding="utf-8"
        )
        with permissao.usar("segura"):
            reply = providers.ask_claude("oi")
        self.assertTrue(reply.ok)
        self.assertIn("Modo seguro: o Claude tentou gravar", reply.text)
        self.assertNotIn(alvo, reply.text, "arquivo barrado não pode entrar no inventário como feito")
        self.assertEqual(reply.as_dict()["negado"], [{"ferramenta": "Write", "alvo": alvo}])
        (self.bin / "resposta.json").write_text(
            json.dumps({"result": "parou", "is_error": True, "permission_denials": [negado]}), encoding="utf-8"
        )
        with permissao.usar("segura"):
            reply = providers.ask_claude("oi")
        self.assertFalse(reply.ok)
        self.assertIn("Modo seguro", reply.error)

    def test_cli_antiga(self):
        (self.bin / "erro.txt").write_text("error: unknown option '--restricted'")
        with permissao.usar("segura"):
            reply = providers.ask_claude("oi")
        self.assertFalse(reply.ok)
        self.assertIn("antiga demais", reply.error)
        self.assertEqual(len(self.vistos()), 1, "não tenta de novo sem a proteção")

    def test_cmd_recebe_instrucao_por_arquivo(self):
        papel = 'Papel "com aspas"\ne quebra & calc %PATH% ^ <x> ção'
        reply = providers.ask_claude("pedido\ncom quebra & aspas \"", system=papel)
        self.assertTrue(reply.ok, reply.error)
        visto = self.vistos()[0]
        self.assertEqual(visto["arquivos"]["--append-system-prompt-file"], papel)
        self.assertEqual(visto["stdin"], 'pedido\ncom quebra & aspas "')
        self.assertNotIn("--append-system-prompt", visto["args"])

    def test_bloqueio_do_cmd_continua(self):
        with mock.patch.object(procs, "run") as run, self.assertRaises(ValueError):
            providers._run(["claude.cmd", "--append-system-prompt", "a\nb"], timeout=1)
        run.assert_not_called()

    def test_exe_segue_com_texto_direto(self):
        gravar = mock.Mock()
        self.assertEqual(providers._instrucao("claude.exe", "--system-prompt", 'a "b"\n', gravar), ["--system-prompt", 'a "b"\n'])
        gravar.assert_not_called()

    def test_limpa_sobra_antiga(self):
        velho, novo = self.data / f"claude-{'a' * 32}.txt", self.data / f"claude-{'b' * 32}.json"
        velho.write_text("x")
        novo.write_text("x")
        os.utime(velho, (time.time() - 90000,) * 2)
        providers.limpar_temporarios()
        self.assertEqual((velho.exists(), novo.exists()), (False, True))


class TestInstalacao(TempData):
    CONFIG = None

    def _antiga(self, runs: int = 1) -> None:
        """Banco como a versão anterior deixava: com histórico e sem a marca."""
        self.data.mkdir(exist_ok=True)
        conn = sqlite3.connect(self.data / "mesa.sqlite")
        conn.execute(
            "CREATE TABLE runs (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL, op TEXT NOT NULL, "
            "prompt TEXT NOT NULL, ok INTEGER NOT NULL, payload TEXT NOT NULL)"
        )
        for _ in range(runs):
            conn.execute("INSERT INTO runs (created_at, op, prompt, ok, payload) VALUES ('2026-01-01', 'ask', 'p', 1, '{}')")
        conn.commit()
        conn.close()

    def _escreve(self, texto: str) -> None:
        self.data.mkdir(exist_ok=True)
        (self.data / "config.json").write_text(texto, encoding="utf-8")

    def test_antiga_fica_como_estava(self):
        self._antiga()
        cfg = reserva.ler_config()
        self.assertEqual((cfg["permissao"], cfg["auto_reserva"]), ("livre", True))
        self.assertEqual(json.loads((self.data / "config.json").read_text(encoding="utf-8"))["permissao"], "livre")
        self.assertEqual(len(store.list_runs()), 1)

    def test_antiga_com_reserva_desligada(self):
        self._antiga()
        self._escreve('{"auto_reserva": false, "reserva": {"claude": ["grok"]}}')
        cfg = reserva.ler_config()
        self.assertEqual((cfg["permissao"], cfg["auto_reserva"], cfg["reserva"]["claude"]), ("livre", False, ["grok"]))

    def test_banco_antigo_sem_historico_e_nova(self):
        self._antiga(runs=0)
        self.assertIsNone(reserva.ler_config()["permissao"])

    def test_nova_nao_vira_antiga_com_o_uso(self):
        store.save_run("ask", "p", True, {"outputs": []})  # histórico antes da primeira leitura da configuração
        cfg = reserva.ler_config()
        self.assertEqual((cfg["permissao"], cfg["auto_reserva"]), (None, False))
        # A pessoa segue uma dica velha e troca o arquivo inteiro, ou apaga: continua sem "livre".
        self._escreve('{"auto_reserva": false}')
        self.assertIsNone(reserva.ler_config()["permissao"])
        (self.data / "config.json").unlink()
        self.assertIsNone(reserva.ler_config()["permissao"])

    def test_antiga_que_escolheu_segura_nao_volta(self):
        self._antiga()
        reserva.salvar_config({"permissao": "segura"})
        self._escreve('{"auto_reserva": false}')
        self.assertEqual(permissao.efetiva(), "segura")

    def test_arquivo_estragado_fecha(self):
        self._antiga()
        for ruim in ("{", "[]", '{"permissao": "LIVRE"}', '{"permissao": true}'):
            with self.subTest(ruim=ruim):
                self._escreve(ruim)
                self.assertEqual(permissao.efetiva(), "segura")
                self.assertFalse(reserva.ler_config()["auto_reserva"])
                self.assertEqual((self.data / "config.json").read_text(encoding="utf-8"), ruim)

    def test_banco_travado_fecha(self):
        with mock.patch.object(store, "instalacao_antiga", side_effect=sqlite3.OperationalError("locked")):
            self.assertEqual(permissao.efetiva(), "segura")


class TestApi(ServerCase):
    CONFIG = None

    def test_config(self):
        code, data = self.request("GET", "/api/config")
        self.assertEqual(code, 200)
        self.assertEqual(
            (data["permissao"], data["permissao_escolhida"], data["permissao_efetiva"], data["auto_reserva"]),
            (None, False, "segura", False),
        )
        self.assertEqual([item["id"] for item in data["permissao_opcoes"]], ["segura", "livre"])
        self.assertEqual(data["pasta_trabalho"], str(config.pasta_trabalho()))
        self.assertIn("grok", data)
        code, data = self.request("POST", "/api/config", {"permissao": "livre"})
        self.assertEqual((code, data["permissao"], data["permissao_escolhida"], data["permissao_efetiva"]), (200, "livre", True, "livre"))
        self.assertFalse(data["auto_reserva"], "mudar uma opção não mexe na outra")
        for ruim in (None, "", "total", 1):
            with self.subTest(ruim=ruim):
                self.assertEqual(self.request("POST", "/api/config", {"permissao": ruim})[0], 400)
        self.assertEqual(self.request("GET", "/api/config")[1]["permissao"], "livre")

    def test_rotas_nao_ampliam(self):
        with mock.patch.object(ops, "ask_one") as ask:
            for path in ("/api/jobs", "/api/ask"):
                code, data = self.request("POST", path, {"provider": "claude", "prompt": "oi", "permissao": "livre"})
                self.assertEqual(code, 400)
                self.assertIn("não pode ser livre", data["error"])
        ask.assert_not_called()

    def test_rota_direta_restringe(self):
        reserva.salvar_config({"permissao": "livre"})
        with mock.patch.object(ops, "ask_one", side_effect=lambda *a, **k: {"modo": permissao.efetiva()}):
            self.assertEqual(self.request("POST", "/api/ask", {"prompt": "oi", "permissao": "segura"})[1]["modo"], "segura")
            self.assertEqual(self.request("POST", "/api/ask", {"prompt": "oi"})[1]["modo"], "livre")


if __name__ == "__main__":
    unittest.main()
