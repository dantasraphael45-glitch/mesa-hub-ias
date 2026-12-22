"""MESA_PASTA: a pasta de trabalho das IAs, sem ampliar permissões por engano."""

from __future__ import annotations

import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mesa import casa, config, procs, providers  # noqa: E402
from tests.test_mesa import TempData  # noqa: E402

TID = "11111111-2222-3333-4444-555555555555"


def definir(valor: str) -> None:
    os.environ["MESA_PASTA"] = valor  # o TempData devolve o ambiente no tearDown


class TestPasta(TempData):
    def setUp(self) -> None:
        super().setUp()
        self.home = Path.home().resolve()
        # Só o caminho: a validação não precisa da pasta no disco, e nada é criado no perfil.
        self.outra = self.home / "mesa-teste-pasta-inexistente"
        config._PASTAS_AVISADAS.clear()

    def test_padrao_sem_variavel(self):
        self.assertEqual(config.pasta_trabalho(), Path.home() / "aplicativo")
        definir("   ")
        self.assertEqual(config.pasta_trabalho(), Path.home() / "aplicativo")

    def test_configurada(self):
        for raw in (str(self.outra), str(self.outra).replace("\\", "/"), "~/mesa-teste-pasta-inexistente"):
            with self.subTest(raw=raw):
                definir(raw)
                self.assertEqual(config.pasta_trabalho(), self.outra)

    def test_env_carregado_depois_do_import(self):
        path = self.data.parent / "teste.env"
        path.write_text(f'MESA_PASTA="{self.outra}"\n', encoding="utf-8")
        with mock.patch.object(config, "DOTENV_KEYS", set()):
            config.load_dotenv(path)
        self.assertEqual(providers.write_root(), self.outra)

    def test_perigosas_recusadas(self):
        disco = self.home.drive + "\\"
        ruins = [
            "projetos", r".\projetos", r"..\projetos", "C:projetos", r"\projetos",
            r"\\host\share\x", "//host/share/x", r"\\?\C:\x", disco, self.home.drive,
            str(self.home), str(self.home) + "\\", str(self.home).upper(), "~", str(self.home.parent),
            str(self.home / "x" / ".."), str(self.home) + ".", str(self.home / "AppData"),
            str(self.home / "AppData" / "Roaming" / "Microsoft"), str(self.home / ".codex"),
            str(self.home / ".ssh" / "x"), str(self.home / "con"), str(self.home / "a*b"),
        ]
        for nome in ("SystemRoot", "ProgramFiles", "ProgramData", "LOCALAPPDATA", "APPDATA"):
            if os.environ.get(nome):
                ruins += [os.environ[nome], os.path.join(os.environ[nome], "sub")]
        for raw in ruins:
            with self.subTest(raw=raw), mock.patch.object(sys, "stderr", io.StringIO()):
                definir(raw)
                config._PASTAS_AVISADAS.clear()
                self.assertEqual(config.pasta_trabalho(), config.WORKDIR)
                self.assertIn("MESA_PASTA recusada", sys.stderr.getvalue())

    def test_avisa_uma_vez(self):
        definir("relativa")
        with mock.patch.object(sys, "stderr", io.StringIO()) as saida:
            config.pasta_trabalho()
            config.pasta_trabalho()
        self.assertEqual(saida.getvalue().count("recusada"), 1)


class TestPastaNoCodex(TempData):
    def _exec(self) -> list[str]:
        captured = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = cmd
            return procs.Result(0, json.dumps({"type": "thread.started", "thread_id": TID}) + "\n", "")

        with mock.patch.object(providers, "find_codex", return_value=r"C:\bin\codex.exe"), mock.patch.object(
            procs, "run", side_effect=fake_run
        ):
            providers.ask_codex("edite o arquivo")
        return captured["cmd"]

    def _raizes(self) -> str:
        cmd = providers.codex_resume_cmd("codex.exe", TID, Path("x.txt"), None, None)
        return next(arg for arg in cmd if arg.startswith("sandbox_workspace_write.writable_roots="))

    def test_usa_a_configurada(self):
        pasta = self.data.parent / "trabalho"
        with mock.patch.object(config, "pasta_trabalho", return_value=pasta):
            cmd = self._exec()
            raizes = self._raizes()
        self.assertEqual(cmd[cmd.index("-C") + 1], str(pasta))
        self.assertEqual(json.loads(raizes.split("=", 1)[1]), [str(pasta)])

    def test_invalida_fica_na_workdir(self):
        definir(str(Path.home()))
        with mock.patch.object(sys, "stderr", io.StringIO()):
            cmd = self._exec()
            raizes = self._raizes()
        self.assertEqual(cmd[cmd.index("-C") + 1], str(config.WORKDIR))
        self.assertEqual(json.loads(raizes.split("=", 1)[1]), [str(config.WORKDIR)])


class TestImagemComEspacoNoCaminho(TempData):
    def test_publica_imagem_citada(self):
        pasta = self.data.parent / "Maria Silva" / "aplicativo"
        pasta.mkdir(parents=True)
        imagem = pasta / "b.png"
        imagem.write_bytes(b"\x89PNG")
        with mock.patch.object(config, "WEB", self.data.parent / "web"), mock.patch.object(
            config, "pasta_trabalho", return_value=pasta
        ):
            for texto in (f"salvei {imagem}", json.dumps({"path": str(imagem)})):
                with self.subTest(texto=texto):
                    self.assertEqual(len(providers._publish_images(0, texto, None, scan_all=False)), 1)


class TestBotaoDaPasta(TempData):
    def test_abre_a_configurada(self):
        with mock.patch.object(config, "pasta_trabalho", return_value=self.data.parent), mock.patch.object(
            os, "startfile", create=True
        ) as start:
            out = casa.open_path("mesa:pasta")
        self.assertEqual(out["path"], str(self.data.parent.resolve()))
        start.assert_called_once()


if __name__ == "__main__":
    unittest.main()
