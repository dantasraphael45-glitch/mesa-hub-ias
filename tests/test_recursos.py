"""Testes dos recursos extras: uso, modelos, mídia (Range/galeria) e manutenção. Sem rede, sem IA.

Rodar na pasta central-ias:  py -3 -I -m unittest discover -s tests -v
"""

from __future__ import annotations

import http.client
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mesa import config, manutencao, midia, modelos, recursos, recursos_db, server, store, uso  # noqa: E402


class Temp(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        (self.tmp / "data").mkdir()
        (self.tmp / "web").mkdir()
        self._patches = [
            mock.patch.object(config, "DATA", self.tmp / "data"),
            mock.patch.object(config, "WEB", self.tmp / "web"),
            mock.patch.object(config, "WORKDIR", self.tmp / "workdir"),
        ]
        for p in self._patches:
            p.start()
        uso._cache.clear()

    def tearDown(self) -> None:
        for p in self._patches:
            p.stop()
        self._tmp.cleanup()


def run_em(dia: date, payload: dict, prompt: str = "pedido") -> None:
    """Grava um run direto na tabela do histórico, com created_at ao meio-dia local do dia."""
    quando = datetime.combine(dia, datetime.min.time()).replace(hour=12).astimezone(timezone.utc).isoformat()
    store._connect().close()  # cria runs
    c = sqlite3.connect(config.DATA / "mesa.sqlite")
    c.execute(
        "INSERT INTO runs (created_at, op, prompt, ok, payload) VALUES (?,?,?,?,?)",
        (quando, "ask", prompt, 1, json.dumps(payload)),
    )
    c.commit()
    c.close()


def resp(provider: str, custo, ms: int = 1000, ok: bool = True, model: str = "m") -> dict:
    return {"provider": provider, "ok": ok, "ms": ms, "cost_usd": custo, "model": model, "text": "x"}


class UsoTest(Temp):
    def test_soma_por_dia_e_por_ia(self) -> None:
        hoje = date.today()
        run_em(hoje, {"outputs": [resp("claude", 0.5), resp("codex", None, 2000)]}, "grande")
        run_em(hoje, {"outputs": [resp("claude", 0.25)]})
        run_em(hoje - timedelta(days=2), {"outputs": [resp("claude", 1.0)]})
        run_em(hoje - timedelta(days=30), {"outputs": [resp("claude", 9.0)]})  # fora da janela
        r = uso.resumo(14, hoje)
        self.assertAlmostEqual(r["hoje"]["custo"], 0.75)
        self.assertEqual(r["hoje"]["pedidos"], 3)
        self.assertEqual(r["hoje"]["por_ia"]["codex"]["pedidos"], 1)
        self.assertEqual(r["hoje"]["por_ia"]["codex"]["custo"], 0)
        self.assertAlmostEqual(r["sete_dias"]["custo"], 1.75)
        self.assertAlmostEqual(r["periodo"]["por_ia"]["claude"]["custo"], 1.75)
        self.assertEqual(len(r["dias"]), 14)
        self.assertEqual(r["maiores"][0]["custo"], 1.0)

    def test_nao_conta_duas_vezes_o_inventario(self) -> None:
        hoje = date.today()
        r1 = resp("claude", 0.3)
        r1["inventario"] = {"x": resp("claude", 5.0)}
        run_em(hoje, {"outputs": [r1], "inventario_extra": [resp("codex", 7.0)]})
        self.assertAlmostEqual(uso.resumo(7, hoje)["hoje"]["custo"], 0.3)

    def test_runs_novos_entram_e_sem_banco_nao_quebra(self) -> None:
        hoje = date.today()
        self.assertEqual(uso.resumo(7, hoje)["hoje"]["pedidos"], 0)
        run_em(hoje, {"outputs": [resp("claude", 0.1)]})
        self.assertEqual(uso.resumo(7, hoje)["hoje"]["pedidos"], 1)

    def test_teto_avisa(self) -> None:
        hoje = date.today()
        run_em(hoje, {"outputs": [resp("claude", 0.85)]})
        self.assertEqual(uso.resumo(7, hoje)["teto"]["nivel"], "ok")
        uso.salvar_teto("1")
        self.assertEqual(uso.resumo(7, hoje)["teto"]["nivel"], "perto")
        uso.salvar_teto("0,5")
        r = uso.resumo(7, hoje)
        self.assertEqual(r["teto"]["nivel"], "estourou")
        self.assertIn("Nada foi bloqueado", r["teto"]["aviso"])
        uso.salvar_teto(0)
        self.assertEqual(uso.resumo(7, hoje)["teto"]["nivel"], "ok")

    def test_teto_invalido(self) -> None:
        for ruim in ("abc", "-1", "nan"):
            with self.assertRaises(ValueError):
                uso.salvar_teto(ruim)

    def test_payload_estranho_ignorado(self) -> None:
        hoje = date.today()
        run_em(hoje, {"outputs": "texto", "x": [1, None, {"provider": "claude"}]})
        run_em(hoje, {"outputs": [resp("claude", "caro"), resp("claude", True)]})
        r = uso.resumo(7, hoje)
        self.assertEqual(r["hoje"]["custo"], 0)
        self.assertEqual(r["hoje"]["pedidos"], 2)


class ModelosTest(Temp):
    def test_quatro_prontos_uma_vez_so(self) -> None:
        lista = modelos.listar()
        self.assertEqual(len(lista), 4)
        self.assertIn("tema", lista[0]["campos"] + lista[1]["campos"])
        for m in lista:
            self.assertTrue(m["texto"] and m["nome"])
        modelos.apagar(lista[0]["id"])
        self.assertEqual(len(modelos.listar()), 3)  # apagado não volta

    def test_crud(self) -> None:
        modelos.listar()
        m = modelos.salvar({"nome": "Meu", "texto": "Faça {tema} em {duração}", "provider": "claude", "model": "x", "effort": "high", "fixado": True})
        self.assertEqual(m["campos"], ["tema", "duração"])
        self.assertTrue(m["fixado"])
        m2 = modelos.salvar({"id": m["id"], "nome": "Meu 2", "texto": "novo", "provider": "", "effort": ""})
        self.assertEqual(m2["nome"], "Meu 2")
        self.assertEqual(m2["campos"], [])
        self.assertEqual(modelos.listar()[-1]["nome"] if False else sum(1 for x in modelos.listar() if x["id"] == m["id"]), 1)
        self.assertTrue(modelos.apagar(m["id"]))
        self.assertFalse(modelos.apagar(m["id"]))
        with self.assertRaises(KeyError):
            modelos.salvar({"id": 9999, "nome": "a", "texto": "b"})

    def test_validacao(self) -> None:
        for dados in (
            {"nome": "", "texto": "x"},
            {"nome": "a", "texto": ""},
            {"nome": "a", "texto": "x", "provider": "gpt"},
            {"nome": "a", "texto": "x", "effort": "turbo"},
            {"nome": "a" * 81, "texto": "x"},
        ):
            with self.assertRaises(ValueError, msg=str(dados)):
                modelos.salvar(dados)

    def test_preencher(self) -> None:
        self.assertEqual(modelos.preencher("Oi {nome}, {tema}", {"nome": "Ana"}), "Oi Ana, {tema}")
        self.assertEqual(modelos.campos("{a} {b} {a} {} {muito longo " + "x" * 50 + "}"), ["a", "b"])


class MidiaTest(Temp):
    def setUp(self) -> None:
        super().setUp()
        self.home = Path.home().resolve()
        self.pasta = Path(tempfile.mkdtemp(dir=self.home))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.pasta, ignore_errors=True))
        self.video = self.pasta / "v.mp4"
        self.video.write_bytes(bytes(range(256)) * 4)  # 1024 bytes

    def test_validar(self) -> None:
        self.assertEqual(midia.validar(str(self.video)), self.video.resolve())
        for ruim in (
            "",
            "\\\\servidor\\share\\a.mp4",
            "//servidor/share/a.mp4",
            str(self.pasta / "nao_existe.mp4"),
            str(self.pasta / ".." / ".." / ".." / "Windows" / "a.mp4"),
            str(Path(self.tmp / "fora.mp4")),
        ):
            with self.assertRaises(ValueError, msg=ruim):
                midia.validar(ruim)
        txt = self.pasta / "a.txt"
        txt.write_text("x")
        with self.assertRaises(ValueError):
            midia.validar(str(txt))

    def test_fora_do_home(self) -> None:
        fora = Path(os.environ.get("SystemRoot", "C:\\Windows")) / "Media"
        achado = next(iter(fora.glob("*.wav")), None) if fora.is_dir() else None
        if achado and Path.home().resolve() not in achado.resolve().parents:
            with self.assertRaises(ValueError):
                midia.validar(str(achado))

    def test_parse_range(self) -> None:
        self.assertIsNone(midia.parse_range(None, 100))
        self.assertEqual(midia.parse_range("bytes=0-9", 100), (0, 9))
        self.assertEqual(midia.parse_range("bytes=90-", 100), (90, 99))
        self.assertEqual(midia.parse_range("bytes=-10", 100), (90, 99))
        self.assertEqual(midia.parse_range("bytes=50-500", 100), (50, 99))
        for ruim in ("bytes=100-", "bytes=5-2", "bytes=-", "bytes=abc", "items=0-1", "bytes=-0"):
            self.assertEqual(midia.parse_range(ruim, 100), "invalida", ruim)
        self.assertEqual(midia.parse_range("bytes=0-1", 0), "invalida")

    def test_servidor_range_e_info(self) -> None:
        httpd = server.make_server(0)
        port = httpd.server_port
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)

        def get(path: str, headers: dict | None = None):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request("GET", path, headers={"Host": f"127.0.0.1:{port}", "X-Mesa-Token": server.TOKEN, **(headers or {})})
            r = c.getresponse()
            body = r.read()
            c.close()
            return r, body

        from urllib.parse import quote

        url = f"/api/midia?path={quote(str(self.video))}"
        r, body = get(url)
        self.assertEqual((r.status, len(body)), (200, 1024))
        self.assertEqual(r.getheader("Accept-Ranges"), "bytes")
        self.assertEqual(r.getheader("Content-Type"), "video/mp4")
        r, body = get(url, {"Range": "bytes=10-19"})
        self.assertEqual(r.status, 206)
        self.assertEqual(body, self.video.read_bytes()[10:20])
        self.assertEqual(r.getheader("Content-Range"), "bytes 10-19/1024")
        r, body = get(url, {"Range": "bytes=2000-"})
        self.assertEqual(r.status, 416)
        self.assertEqual(r.getheader("Content-Range"), "bytes */1024")
        r, body = get("/api/midia?path=" + quote("\\\\host\\x\\a.mp4"))
        self.assertEqual(r.status, 404)
        r, body = get("/api/midia?path=" + quote(str(self.tmp / "fora.mp4")))
        self.assertEqual(r.status, 404)
        r, body = get(url + "&info=1")
        self.assertEqual(json.loads(body), {"existe": True, "bytes": 1024, "tipo": "video", "nome": "v.mp4"})
        r, body = get("/api/midia?info=1&path=" + quote(str(self.pasta / "x.mp4")))
        self.assertEqual(json.loads(body), {"existe": False})
        # Host estranho continua barrado como nas outras rotas
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("GET", url, headers={"Host": "evil.example"})
        self.assertEqual(c.getresponse().status, 403)
        c.close()
        (config.WEB / "recursos.js").write_text("// ok")
        (config.WEB / "recursos.css").write_text("/* ok */")
        r, body = get("/recursos.js")
        self.assertEqual((r.status, r.getheader("Content-Type")), (200, "text/javascript; charset=utf-8"))
        r, body = get("/recursos.css")
        self.assertEqual(r.status, 200)

    def test_galeria(self) -> None:
        geradas = config.WEB / "geradas"
        geradas.mkdir()
        img = geradas / ("a" * 32 + ".png")
        img.write_bytes(b"\x89PNG")
        audio = self.pasta / "voz.mp3"
        audio.write_bytes(b"ID3")
        hoje = date.today()
        run_em(hoje, {"outputs": [{"provider": "codex", "inventario": {"arquivos": [str(self.video), str(audio), "C:\\nao\\existe.mp4", str(self.pasta / "x.txt")], "imagens": []}}]}, "faça o boss")
        g = midia.galeria()
        nomes = {i["nome"]: i for i in g["itens"]}
        self.assertIn("v.mp4", nomes)
        self.assertIn(img.name, nomes)
        self.assertTrue(nomes["v.mp4"]["existe"])
        self.assertEqual(nomes["v.mp4"]["prompt"], "faça o boss")
        self.assertFalse(nomes["existe.mp4"]["existe"])
        self.assertNotIn("x.txt", nomes)
        self.assertEqual({i["nome"] for i in midia.galeria(tipo="audio")["itens"]}, {"voz.mp3"})
        self.assertEqual(midia.galeria(de=(hoje + timedelta(days=1)).isoformat())["total"], 0)
        self.assertGreaterEqual(midia.galeria(de=hoje.isoformat(), ate=hoje.isoformat())["total"], 3)
        self.assertEqual({i["nome"] for i in midia.galeria(q="boss")["itens"]}, {"v.mp4", "voz.mp3", "existe.mp4"})
        with self.assertRaises(ValueError):
            midia.galeria(de="ontem")
        with self.assertRaises(ValueError):
            midia.galeria(tipo="pdf")

    def test_abrir_pasta_valida(self) -> None:
        with mock.patch.object(midia.subprocess, "Popen") as popen:
            r = midia.abrir_pasta(str(self.video))
        self.assertTrue(r["ok"])
        popen.assert_called_once()
        with self.assertRaises(ValueError):
            midia.abrir_pasta("C:\\Windows\\notepad.exe")


class ManutencaoTest(Temp):
    def criar_banco(self) -> None:
        store._connect().close()

    def test_backup_diario_e_rotacao(self) -> None:
        self.assertFalse(manutencao.backup()["feito"])  # sem banco
        self.criar_banco()
        run_em(date.today(), {"outputs": [resp("claude", 0.1)]})
        base = date(2026, 1, 1)
        for n in range(10):
            self.assertTrue(manutencao.backup(hoje=base + timedelta(days=n))["feito"])
        nomes = [b["nome"] for b in manutencao._lista_backups()]
        self.assertEqual(len(nomes), 7)
        self.assertEqual(nomes[0], "mesa-2026-01-10.sqlite")
        r = manutencao.backup(hoje=base + timedelta(days=9))
        self.assertFalse(r["feito"])  # já existe
        self.assertTrue(manutencao.backup(forcar=True, hoje=base + timedelta(days=9))["feito"])
        c = sqlite3.connect(config.DATA / "backups" / nomes[0])
        self.assertEqual(c.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 1)  # cópia consistente e legível
        c.close()

    def _velhos(self, dias_atras: float, nome: str, tamanho: int, pasta: str = "geradas") -> Path:
        base = config.WEB / "geradas" if pasta == "geradas" else config.DATA / "clips"
        base.mkdir(parents=True, exist_ok=True)
        arq = base / nome
        arq.write_bytes(b"x" * tamanho)
        quando = time.time() - dias_atras * 86400
        os.utime(arq, (quando, quando))
        return arq

    def test_candidatos_e_aviso_sem_apagar(self) -> None:
        velho = self._velhos(40, "old.png", 1000)
        self._velhos(1, "new.png", 500)
        self._velhos(90, "c.mp4", 2000, "clips")
        c = manutencao.candidatos(30)
        self.assertEqual((c["total_arquivos"], c["total_bytes"]), (2, 3000))
        s = manutencao.status()
        self.assertEqual(s["aviso"], "")  # abaixo do limite de incômodo
        with mock.patch.object(manutencao, "AVISO_BYTES", 100):
            self.assertIn("Nada é apagado sozinho", manutencao.status()["aviso"])
        self.assertTrue(velho.exists())

    def test_limpar_exige_confirmacao_e_total_certo(self) -> None:
        velho = self._velhos(40, "old.png", 1000)
        novo = self._velhos(1, "new.png", 500)
        clipe = self._velhos(90, "c.mp4", 2000, "clips")
        with self.assertRaises(ValueError):
            manutencao.limpar(30, 3000, 2, False)
        with self.assertRaises(ValueError):
            manutencao.limpar(30, 1, 1, True)  # total diferente do que a pessoa viu
        self.assertTrue(velho.exists() and clipe.exists())
        r = manutencao.limpar(30, 3000, 2, True)
        self.assertEqual((r["apagados"], r["liberados"]), (2, 3000))
        self.assertFalse(velho.exists() or clipe.exists())
        self.assertTrue(novo.exists())

    def test_limpar_ignora_pastas_fora_e_symlinks(self) -> None:
        fora = self.tmp / "intocavel.txt"
        fora.write_bytes(b"x")
        quando = time.time() - 999 * 86400
        os.utime(fora, (quando, quando))
        self._velhos(40, "old.png", 10)
        manutencao.limpar(30, 10, 1, True)
        self.assertTrue(fora.exists())

    def test_dias(self) -> None:
        self.assertEqual(manutencao.dias_aviso(), 30)
        self.assertEqual(manutencao.salvar_dias("15"), 15)
        self.assertEqual(manutencao.dias_aviso(), 15)
        for ruim in ("0", "abc", "99999"):
            with self.assertRaises(ValueError):
                manutencao.salvar_dias(ruim)


class RotasTest(Temp):
    def test_post_get_pelo_servidor(self) -> None:
        httpd = server.make_server(0)
        port = httpd.server_port
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)

        def chamar(metodo: str, path: str, corpo: dict | None = None):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            headers = {"Host": f"127.0.0.1:{port}", "X-Mesa-Token": server.TOKEN}
            data = None
            if corpo is not None:
                data = json.dumps(corpo)
                headers["Content-Type"] = "application/json"
            c.request(metodo, path, body=data, headers=headers)
            r = c.getresponse()
            payload = json.loads(r.read() or b"{}")
            c.close()
            return r.status, payload

        self.assertEqual(chamar("GET", "/api/uso")[0], 200)
        self.assertEqual(chamar("POST", "/api/uso/teto", {"usd": "x"})[0], 400)
        self.assertEqual(chamar("POST", "/api/uso/teto", {"usd": 3})[1]["teto"]["usd"], 3.0)
        st, p = chamar("GET", "/api/modelos-pedido")
        self.assertEqual(len(p["modelos"]), 4)
        st, p = chamar("POST", "/api/modelos-pedido/salvar", {"nome": "n", "texto": "t {x}"})
        self.assertEqual(st, 200)
        self.assertEqual(chamar("POST", "/api/modelos-pedido/apagar", {"id": p["modelo"]["id"]})[0], 200)
        self.assertEqual(chamar("POST", "/api/modelos-pedido/apagar", {"id": p["modelo"]["id"]})[0], 404)
        self.assertEqual(chamar("POST", "/api/modelos-pedido/salvar", {"nome": "", "texto": "t"})[0], 400)
        self.assertEqual(chamar("GET", "/api/galeria")[0], 200)
        self.assertEqual(chamar("GET", "/api/galeria?de=ontem")[0], 400)
        with mock.patch.object(recursos, "_backup_uma_vez_por_dia"):
            st, p = chamar("GET", "/api/manutencao")
        self.assertEqual(st, 200)
        self.assertEqual(chamar("POST", "/api/manutencao/limpar", {"dias": 30})[0], 400)  # sem confirmar

    def test_sem_token_nenhuma_rota_nova_responde(self) -> None:
        httpd = server.make_server(0)
        port = httpd.server_port
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        for path in ("/api/uso", "/api/modelos-pedido", "/api/galeria", "/api/manutencao", "/api/midia?path=x.mp4"):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request("GET", path, headers={"Host": f"127.0.0.1:{port}"})
            self.assertEqual(c.getresponse().status, 401, path)
            c.close()
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("POST", "/api/manutencao/limpar", body="{}", headers={"Host": f"127.0.0.1:{port}", "Content-Type": "application/json"})
        self.assertEqual(c.getresponse().status, 401)
        c.close()

    def test_origem_estranha_barrada_no_post(self) -> None:
        httpd = server.make_server(0)
        port = httpd.server_port
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("POST", "/api/manutencao/limpar", body="{}", headers={"Host": f"127.0.0.1:{port}", "Origin": "http://evil.example", "Content-Type": "application/json"})
        self.assertEqual(c.getresponse().status, 403)
        c.close()


if __name__ == "__main__":
    unittest.main()
