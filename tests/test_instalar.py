"""Instalação com 2 cliques: atalho e o arquivo .cmd. Nunca mexe na área de trabalho de verdade."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

import abrir  # noqa: E402


class InstalarTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.mesa = self.tmp / "Área d'água (1) $x"
        self.mesa.mkdir()
        area = "[Environment]::GetFolderPath('Desktop')"
        self.assertIn(area, abrir._ATALHO)
        pasta = "'" + str(self.mesa).replace("'", "''") + "'"
        troca = mock.patch.object(abrir, "_ATALHO", abrir._ATALHO.replace(area, pasta))
        troca.start()
        self.addCleanup(troca.stop)

    def nomes(self) -> list[str]:
        return sorted(item.name for item in self.mesa.iterdir())

    def test_atalho_nao_duplica_nem_troca_o_de_outra_pasta(self) -> None:
        self.assertTrue(abrir.criar_atalho())
        self.assertTrue(abrir.criar_atalho())
        self.assertEqual(self.nomes(), ["Mesa.lnk"])
        antes = (self.mesa / "Mesa.lnk").read_bytes()
        with mock.patch.object(abrir, "ROOT", self.tmp / "Outra pasta"):
            self.assertTrue(abrir.criar_atalho())
        self.assertEqual(self.nomes(), ["Mesa 2.lnk", "Mesa.lnk"])
        self.assertEqual((self.mesa / "Mesa.lnk").read_bytes(), antes)

    def test_cmd_chama_o_abrir_da_propria_pasta(self) -> None:
        pasta = self.tmp / "Mesa & cia (nova)"
        (pasta / "mesa").mkdir(parents=True)
        (pasta / "mesa" / "server.py").write_text("", encoding="utf-8")
        (pasta / "abrir.py").write_text(
            "import sys, pathlib\npathlib.Path(__file__).with_name('ok.txt').write_text(' '.join(sys.argv[1:]))\n", encoding="utf-8")
        comando = pasta / "Instalar Mesa.cmd"
        shutil.copyfile(RAIZ / "Instalar Mesa.cmd", comando)
        self.assertNotIn(b"\n", comando.read_bytes().replace(b"\r\n", b""))  # o cmd do Windows precisa de CRLF
        feito = subprocess.run(f'cmd /d /s /c ""{comando}""', stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        self.assertEqual(feito.returncode, 0, feito.stdout + feito.stderr)
        self.assertEqual((pasta / "ok.txt").read_text(), "--atalho")

    def test_cmd_fora_da_pasta_pede_para_extrair(self) -> None:
        comando = self.tmp / "Instalar Mesa.cmd"
        shutil.copyfile(RAIZ / "Instalar Mesa.cmd", comando)
        feito = subprocess.run(f'cmd /d /s /c ""{comando}""', stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        self.assertEqual(feito.returncode, 1)
        self.assertIn("Extraia o arquivo .zip", feito.stdout.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
