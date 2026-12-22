"""Entrada na tela pelo bilhete de uso único do abrir.py, e headers da mídia.

Sem rede e sem IA. Rodar: py -3 -I -m unittest discover -s tests
"""

from __future__ import annotations

import http.client
import json
import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import abrir  # noqa: E402
from mesa import acesso, casa, midia, server  # noqa: E402
from tests.test_mesa import ServerCase, TempData  # noqa: E402

JSON = {"Content-Type": "application/json"}


class Cru(ServerCase):
    def raw(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        if isinstance(body, dict):
            body = json.dumps(body).encode("utf-8")
        conn.request(method, path, body=body, headers={"Host": f"127.0.0.1:{self.port}", **(headers or {})})
        response = conn.getresponse()
        data = response.read()
        conn.close()
        return response, data

    def entrar(self, bilhete, headers=None):
        return self.raw("POST", "/api/entrar", {"bilhete": bilhete}, {**JSON, **(headers or {})})


class TestEntrada(Cru):
    def test_caminho_feliz_e_uso_unico(self):
        bilhete = acesso.criar_bilhete(self.port)
        response, _ = self.entrar(bilhete)
        self.assertEqual(response.status, 200)
        cookie = response.getheader("Set-Cookie")
        self.assertIn(f"{server.COOKIE}_{self.port}={server.TOKEN}", cookie)
        for parte in ("HttpOnly", "SameSite=Strict", "Path=/", "Max-Age="):
            self.assertIn(parte, cookie)
        meu = {"Cookie": "lixo[=1; " + cookie.split(";")[0]}
        for _ in range(2):  # abrir e F5
            response, data = self.raw("GET", "/", headers=meu)
            self.assertEqual(response.status, 200)
            self.assertIn(b"app.js", data)
        self.assertEqual(self.raw("GET", "/api/status", headers=meu)[0].status, 200)
        response, _ = self.entrar(bilhete)
        self.assertEqual(response.status, 403)
        self.assertIsNone(response.getheader("Set-Cookie"))
        # janela que já tem acesso e volta a /entrar com bilhete gasto
        response, _ = self.entrar(bilhete, meu)
        self.assertEqual(response.status, 200)
        self.assertIsNone(response.getheader("Set-Cookie"))

    def test_recusas(self):
        outro = acesso.criar_bilhete(self.port + 1)
        for ruim in (None, "", "x" * 43, "../" * 14 + "a", 5, ["a"], outro):
            with self.subTest(ruim=ruim):
                response, _ = self.entrar(ruim)
                self.assertEqual(response.status, 403)
                self.assertIsNone(response.getheader("Set-Cookie"))
        bom = acesso.criar_bilhete(self.port)
        for headers in ({"Origin": "http://evil.com"}, {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}, {"Host": "evil.com"}):
            with self.subTest(headers=headers):
                self.assertEqual(self.entrar(bom, headers)[0].status, 403)
        self.assertEqual(self.raw("GET", f"/api/entrar?bilhete={bom}")[0].status, 404)
        self.assertEqual(self.entrar(bom)[0].status, 200, "recusa por origem não gasta o bilhete")

    def test_vencido(self):
        bilhete = acesso.criar_bilhete(self.port)
        with mock.patch.object(acesso.time, "time", return_value=time.time() + acesso.VALE_S + 1):
            self.assertFalse(acesso.usar_bilhete(bilhete, self.port))
        self.assertFalse(acesso.usar_bilhete(bilhete, self.port))

    def test_corrida_so_um_entra(self):
        bilhete = acesso.criar_bilhete(self.port)
        ganhou = []
        largada = threading.Barrier(8)

        def tenta():
            largada.wait()
            if acesso.usar_bilhete(bilhete, self.port):
                ganhou.append(1)

        threads = [threading.Thread(target=tenta) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(ganhou), 1)

    def test_disco_guarda_so_o_hash(self):
        bilhete = acesso.criar_bilhete(self.port)
        arquivos = list(acesso.pasta().iterdir())
        self.assertTrue(str(acesso.pasta()).startswith(os.environ["LOCALAPPDATA"]))
        self.assertEqual(len(arquivos), 1)
        self.assertNotIn(bilhete, arquivos[0].name + arquivos[0].read_text(encoding="utf-8"))

    def test_paginas(self):
        for path in ("/", "/index.html"):
            response, data = self.raw("GET", path, headers={"Cookie": "mesa_token=velho"})
            self.assertEqual(response.status, 403)
            self.assertIn(f"abrir.py --port {self.port}", data.decode("utf-8"))
        response, data = self.raw("GET", "/entrar")
        self.assertEqual(response.status, 200)
        self.assertIn("script-src 'self'", response.getheader("Content-Security-Policy"))
        response, data = self.raw("GET", "/entrar.js")
        self.assertLess(data.index(b"replaceState"), data.index(b"fetch("), "o segredo sai do endereço antes de tudo")

    def test_log_sem_segredo(self):
        bilhete = acesso.criar_bilhete(self.port)
        with mock.patch.object(server, "_log") as log:
            self.entrar("x" * 43)
            self.entrar(bilhete)
        texto = " ".join(str(chamada) for chamada in log.call_args_list)
        self.assertNotIn(bilhete, texto)
        self.assertNotIn(server.TOKEN, texto)


class TestAbrir(Cru):
    def setUp(self):
        super().setUp()
        antes = (abrir.PORT, abrir.URL)
        self.addCleanup(lambda: (setattr(abrir, "PORT", antes[0]), setattr(abrir, "URL", antes[1])))

    def test_reabrir_com_servidor_no_ar(self):
        vistos = []
        with mock.patch.object(abrir, "browser_app", return_value=Path("msedge.exe")), mock.patch.object(
            abrir.subprocess, "Popen", side_effect=lambda cmd: vistos.append(cmd)
        ), mock.patch.object(abrir, "start_server") as sobe:
            abrir.main(["--port", str(self.port)])
            abrir.main(["--port", str(self.port)])
        sobe.assert_not_called()
        bilhetes = []
        for cmd in vistos:
            url = cmd[1].removeprefix("--app=")
            self.assertTrue(url.startswith(f"http://127.0.0.1:{self.port}/entrar#"))
            bilhetes.append(url.split("#")[1])
        self.assertNotEqual(*bilhetes)
        for bilhete in bilhetes:
            self.assertEqual(self.entrar(bilhete)[0].status, 200)

    def test_mesa_antiga_no_ar(self):
        abrir.usar_porta(self.port)
        with mock.patch.object(abrir, "ping", return_value={"app": "mesa"}):
            self.assertEqual(abrir.endereco(), f"http://127.0.0.1:{self.port}/")

    def test_sem_onde_gravar_avisa(self):
        abrir.usar_porta(self.port)
        with mock.patch.object(acesso, "criar_bilhete", side_effect=PermissionError(13, "negado")), mock.patch.object(
            abrir, "warn"
        ) as warn, mock.patch.object(abrir.subprocess, "Popen") as popen:
            abrir.open_window()
        warn.assert_called_once()
        popen.assert_not_called()


class TestMidia(Cru):
    REDE = ("\\\\servidor\\x\\a.png", "//servidor/x/a.png", "\\\\?\\UNC\\servidor\\x\\a.png", "/\\servidor\\x\\a.png")

    def test_nada_de_rede_no_disco(self):
        with mock.patch.object(Path, "resolve", autospec=True, side_effect=Path.resolve) as resolve:
            for ruim in (*self.REDE, "Z:\\rede\\a.png", "C:\\Windows\\CON.png", "a.png"):
                with self.subTest(ruim=ruim), self.assertRaises(ValueError):
                    midia.validar(ruim)
            consultados = [str(chamada.args[0]) for chamada in resolve.call_args_list]
        self.assertEqual([item for item in consultados if item != str(Path.home())], [])

    def test_galeria_nao_consulta_fora_do_perfil(self):
        payload = {"outputs": [{"provider": "codex", "inventario": {"imagens": [*self.REDE, "Z:\\rede\\a.png"], "arquivos": []}}]}
        run = {"id": 1, "created_at": "2026-01-01T00:00:00+00:00", "prompt": "p", "payload": json.dumps(payload)}
        with mock.patch.object(midia, "_runs", return_value=[run]), mock.patch.object(
            Path, "resolve", autospec=True, side_effect=Path.resolve
        ) as resolve, mock.patch.object(midia.config, "WEB", self.data / "web"):
            itens = midia.galeria()["itens"]
            consultados = [str(chamada.args[0]) for chamada in resolve.call_args_list]
        self.assertEqual([(item["path"], item["existe"], item["url"]) for item in itens], [("Z:\\rede\\a.png", False, "")])
        self.assertEqual([item for item in consultados if item != str(Path.home())], [])

    def test_mesmos_headers(self):
        home = self.data.parent / "perfil"
        home.mkdir()
        (home / "a b.png").write_bytes(b"\x89PNG")
        meu = {"X-Mesa-Token": server.TOKEN}
        with mock.patch.object(Path, "home", return_value=home), mock.patch.object(casa, "HOME", home):
            alvo = f"/api/midia?path={quote(str(home / 'a b.png'))}"
            respostas = [
                self.raw("GET", alvo, headers=meu)[0],
                self.raw("GET", alvo, headers={**meu, "Range": "bytes=0-1"})[0],
                self.raw("GET", alvo, headers={**meu, "Range": "bytes=99-"})[0],
            ]
        self.assertEqual([item.status for item in respostas], [200, 206, 416])
        base = self.raw("GET", "/api/ping")[0]
        for response in respostas:
            for nome in ("Cache-Control", "X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy", "Cross-Origin-Resource-Policy"):
                self.assertEqual(response.getheader(nome), base.getheader(nome), nome)
                self.assertTrue(response.getheader(nome))


class TestCaminhos(TempData):
    """Caminhos com espaço (perfil "Maria Silva") no texto das IAs."""

    def setUp(self):
        super().setUp()
        self.home = self.data.parent / "Maria Silva"
        self.trab = self.home / "aplicativo"
        self.trab.mkdir(parents=True)
        patch = mock.patch.object(Path, "home", return_value=self.home)
        patch.start()
        self._patches.append(patch)

    def achar(self, texto):
        from mesa import caminhos

        return caminhos.achar(texto)

    def test_sem_espaco_como_sempre(self):
        self.assertEqual(self.achar(r"Fiz C:\x\a.md e D:/y/b.png, fim."), [r"C:\x\a.md", "D:/y/b.png"])
        self.assertEqual(self.achar("veja https://site.com/a.png"), [])
        self.assertEqual(self.achar(r"C:\pasta sem arquivo"), [])

    def test_perfil_com_espaco(self):
        a = self.trab / "roteiro.md"  # nem precisa existir: o espaço está na pasta conhecida
        self.assertEqual(self.achar(f"Salvei em {a} e pronto."), [str(a)])
        self.assertEqual(self.achar(f"({a})"), [str(a)])
        barras = str(a).replace("\\", "/")
        self.assertEqual(self.achar(f"em {barras}."), [barras])

    def test_nome_com_espaco(self):
        a, b = self.trab / "meu roteiro final.md", self.trab / "capa 2.png"
        a.write_text("x")
        b.write_text("x")
        self.assertEqual(self.achar(f"Fiz {a} e {b}. Fim"), [str(a), str(b)])
        self.assertEqual(self.achar(f"- {a}: roteiro"), [str(a)])
        self.assertEqual(self.achar(r'Fiz "D:\Outra pasta\nao existe.md" hoje'), [r"D:\Outra pasta\nao existe.md"])
        self.assertEqual(self.achar(r"Fiz `D:\Outra pasta\b.md` hoje"), [r"D:\Outra pasta\b.md"])

    def test_nao_inventa(self):
        falso = self.trab / "nao existe mesmo.md"
        self.assertEqual(self.achar(f"Faltou {falso} hoje"), [])
        self.assertEqual(self.achar(r"C:\Program Files\App\leia me.txt"), [])
        with mock.patch.object(Path, "home", return_value=Path(r"C:\Users\joao.silva jr")):
            self.assertEqual(self.achar(r"em C:\Users\joao.silva jr\nota nova.md"), [])

    def test_texto_enorme_nao_trava(self):
        inicio = time.perf_counter()
        self.achar((str(self.trab) + r"\a b.c d.e f.g h.i ") * 3000)
        self.assertLess(time.perf_counter() - inicio, 5)

    def test_inventario_e_resumo(self):
        from mesa import inventario, resumo

        img, doc = self.trab / "capa final.png", self.trab / "notas.md"
        img.write_text("x")
        texto = f"Pronto: {img}\nE {doc}"
        inv = inventario.montar({"provider": "grok", "text": texto})
        self.assertEqual((inv["imagens"], inv["arquivos"]), ([str(img)], [str(doc)]))
        material = resumo.coletar({"kind": "ask", "prompt": "p", "outputs": [{"provider": "grok", "ok": True, "text": texto}]})
        self.assertEqual(material["arquivos"], [str(img), str(doc)])


if __name__ == "__main__":
    unittest.main()
