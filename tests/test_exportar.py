"""Exportação local em diretório descartável, sem rede ou provedores."""
import base64
import io
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mesa.exportar import exportar  # noqa: E402


class ExportarTest(unittest.TestCase):
    pedido = dict(nome="relatório", texto="Olá & <mundo>\n  ação 📝", formato="txt", destino="baixar")

    def test_formatos_e_destinos(self):
        with tempfile.TemporaryDirectory() as pasta:
            for formato in ("txt", "md", "docx"):
                with self.subTest(formato=formato):
                    pedido = dict(self.pedido, formato=formato)
                    download = exportar(pedido)
                    dados = base64.b64decode(download["base64"], validate=True)
                    salvo = exportar(dict(pedido, destino="pasta", pasta="ignorada"), pasta)
                    arquivo = Path(pasta) / f"relatório.{formato}"
                    self.assertEqual(arquivo, Path(salvo["caminho"]))
                    self.assertEqual(download["nome"], arquivo.name)
                    if formato == "docx":
                        for valor in (dados, arquivo.read_bytes()):
                            with ZipFile(io.BytesIO(valor)) as pacote:
                                for parte in ("[Content_Types].xml", "_rels/.rels", "word/document.xml"):
                                    raiz = ElementTree.fromstring(pacote.read(parte))
                                self.assertEqual("\n".join(raiz.itertext()), pedido["texto"])
                    else:
                        self.assertEqual(arquivo.read_bytes(), dados)
                        self.assertEqual(dados.decode("utf-8-sig"), pedido["texto"])

    def test_nao_sobrescreve(self):
        with tempfile.TemporaryDirectory() as pasta:
            pedido = dict(self.pedido, destino="pasta", nome="con")
            primeiro = exportar(pedido, pasta)
            segundo = exportar(dict(pedido, texto="novo"), pasta)
            self.assertEqual(segundo["nome"], "resposta-con (2).txt")
            self.assertEqual(Path(primeiro["caminho"]).read_text("utf-8-sig"), pedido["texto"])

    def test_invalido(self):
        for mudanca in (dict(nome="../x"), dict(nome=r"..\x"), dict(nome="a:b"),
                        dict(destino="pasta"), dict(formato="exe"), dict(texto=" "),
                        dict(destino="outro"), dict(formato=[])):
            with self.subTest(mudanca=mudanca), self.assertRaises(ValueError):
                exportar(dict(self.pedido, **mudanca))

    def test_word_markdown(self):
        texto = ("## Título\nTexto **forte** e `a<b`\n- Primeiro\n2. Segundo\n\n"
                 "| A | B |\n|:---|---:|\n| **1** | 2 & 3 |\n"
                 "```python\n  **literal**\n```\nFim")
        dados = exportar(dict(self.pedido, texto=texto, formato="docx"))
        with ZipFile(io.BytesIO(base64.b64decode(dados["base64"]))) as pacote:
            xml = ElementTree.fromstring(pacote.read("word/document.xml"))
        w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        self.assertEqual(xml.find(f".//{w}outlineLvl").get(w + "val"), "1")
        fortes = [r.find(w + "t").text for r in xml.iter(w + "r") if r.find(f"{w}rPr/{w}b") is not None]
        self.assertEqual(fortes, ["Título", "forte", "A", "B", "1"])
        self.assertEqual(len(list(xml.iter(w + "ind"))), 2)
        self.assertEqual(len(list(xml.iter(w + "tr"))), 2)
        self.assertEqual(len(list(xml.iter(w + "tc"))), 4)
        self.assertEqual(len(list(xml.iter(w + "rFonts"))), 2)
        visivel = "".join(xml.itertext())
        for trecho in ("a<b", "•Primeiro", "2.Segundo", "2 & 3", "  **literal**", "Fim"):
            self.assertIn(trecho, visivel)

    def test_limites_e_nomes(self):
        for mudanca in (dict(nome="x" * 81), dict(nome="NUL.txt"), dict(nome="a/b"),
                        dict(nome=".."), dict(nome="x\n"), dict(texto="á" * 1_000_001)):
            with self.subTest(campo=next(iter(mudanca))), self.assertRaises(ValueError):
                exportar(dict(self.pedido, **mudanca))
        for nome in ("COM1", "lpt²", "Nul", " AUX ", "prn"):
            self.assertTrue(exportar(dict(self.pedido, nome=nome))["nome"].startswith("resposta-"))
