import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mesa import fila_ias as f


class TestFila(unittest.TestCase):
    def setUp(self):
        pasta = TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        for mod, key, value in [(f.config, "DATA", Path(pasta.name)),
                                (f.jobs, "ativos", lambda: 0),
                                (f.projetos, "listar", lambda: {"ativo": 17}),
                                (f.permissao, "efetiva", lambda modo: "segura")]:
            p = patch.object(mod, key, value)
            p.start()
            self.addCleanup(p.stop)
        for key, result in [("start", {"id": "abc"}), ("get", {"ended": False})]:
            p = patch.object(f.jobs, key, return_value=result)
            setattr(self, key, p.start())
            self.addCleanup(p.stop)

    def add(self, ia="claude", quando=None):
        return f.alterar(dict(acao="adicionar", prompt="teste", provider=ia, quando=quando))["items"][-1]["id"]

    def test_arquivo_estragado_nao_impede_a_mesa_de_abrir(self):
        arquivo = f.config.DATA / "fila-ias.json"
        arquivo.write_text('{"items": [', encoding="utf-8")
        with self.assertLogs(level="ERROR"):
            f._recuperar()
        self.assertEqual((f.estado()["items"], f.estado()["pausada"]), ([], True))
        guardado = list(f.config.DATA.glob("fila-ias.estragado-*.json"))
        self.assertEqual([g.read_text(encoding="utf-8") for g in guardado], ['{"items": ['])

    def test_operacoes(self):
        with self.assertRaises(ValueError):
            self.add("cursor")
        a = self.add()
        b = self.add("codex")
        f.alterar(dict(acao="subir", id=b))
        f.alterar(dict(acao="pausar", id=b))
        f.alterar(dict(acao="editar", id=a, prompt="novo"))
        f.alterar(dict(acao="pausar"))
        f.passo()
        self.start.assert_not_called()
        self.assertEqual(f.estado()["items"][0]["id"], b)
        f.alterar(dict(acao="retomar"))
        f.passo()
        f.passo()
        self.start.assert_called_once_with(dict(kind="ask", prompt="novo", provider="claude",
                                               permissao="segura", projeto_id=17, _fila_ia=True))
        self.assertEqual(len(f.alterar(dict(acao="remover", id=b))["items"]), 1)

    def test_hora_e_reinicio(self):
        a = self.add(quando="2099-02-12T00:00:00Z")
        f.passo()
        self.start.assert_not_called()
        f.alterar(dict(acao="editar", id=a, quando=None))
        with patch.object(f.jobs, "ativos", return_value=1):
            f.passo()
        self.start.assert_not_called()
        f.passo()
        f._recuperar()
        f.passo()
        self.assertEqual(f.estado()["items"][0]["status"], "interrompido")
        self.start.assert_called_once()

    def limite(self, volta):
        self.add()
        f.passo()
        self.get.return_value = dict(ended=True, status="done", outputs=[
            dict(ok=False, limite=dict(limite=True, libera_em=volta))])
        f.passo()
        f.passo()
        self.start.assert_called_once()

    def test_sem_previsao(self):
        self.limite(None)
        f._recuperar()
        f.passo()
        self.start.assert_called_once()
        f.alterar(dict(acao="liberar", provider="claude"))
        f.passo()
        self.assertEqual(self.start.call_count, 2)

    def test_com_previsao(self):
        volta = "2099-01-01T00:00:00Z"
        self.limite(volta)
        with patch.object(f.time, "time", return_value=f._hora(volta)):
            f.passo()
        self.assertEqual(self.start.call_count, 2)
