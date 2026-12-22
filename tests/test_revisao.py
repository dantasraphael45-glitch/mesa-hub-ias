"""Achados da revisão externa: envio duplicado, papel do agente na imagem, roteamento com negação,
cancelamento sem janela de inconsistência, upload validado, contexto/fixadas, busca, apagar fio,
aprovar/refazer etapa. Sem rede e sem IA de verdade.

Rodar: py -3 -I -m unittest discover -s tests
"""

from __future__ import annotations

import io
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mesa import casa, jobs, ops, orquestra, procs, providers, router, store  # noqa: E402
from mesa.providers import Reply  # noqa: E402
from tests.test_mesa import MP4_HEAD, ServerCase, TempData, fake_reply, wait_status  # noqa: E402


# ---------- 1. envio duplicado ----------


class TestEnvioDuplicado(ServerCase):
    def test_client_id_repetido_volta_o_mesmo_job(self):
        calls = []

        def slow(*args, **kwargs):
            calls.append(1)
            time.sleep(0.3)
            return fake_reply("claude", "feito")

        with mock.patch.object(providers, "ask", side_effect=slow):
            body = {"kind": "ask", "provider": "claude", "prompt": "oi", "client_id": "c-123"}
            results = []

            def send():
                results.append(self.request("POST", "/api/jobs", body))

            threads = [threading.Thread(target=send) for _ in range(3)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            ids = {data["job"]["id"] for code, data in results if code == 200}
            self.assertEqual(len(ids), 1, results)
            wait_status(ids.pop(), {"done"})
            # e depois de terminar, o mesmo client_id ainda devolve o mesmo job (não roda de novo)
            code, data = self.request("POST", "/api/jobs", body)
            self.assertEqual(code, 200)
        self.assertEqual(len(calls), 1)

    def test_sem_client_id_cria_jobs_diferentes(self):
        with mock.patch.object(providers, "ask", return_value=fake_reply("claude")):
            _, a = self.request("POST", "/api/jobs", {"kind": "ask", "provider": "claude", "prompt": "a"})
            _, b = self.request("POST", "/api/jobs", {"kind": "ask", "provider": "claude", "prompt": "a"})
        self.assertNotEqual(a["job"]["id"], b["job"]["id"])
        wait_status(a["job"]["id"], {"done"})
        wait_status(b["job"]["id"], {"done"})


# ---------- 2. papel do agente no caminho de imagem ----------


class TestPapelNaImagem(TempData):
    PAPEL = "Use apenas preto e branco."

    def test_ask_codex_recebe_o_papel(self):
        seen = {}

        def fake_run(cmd, input=None, **kwargs):  # noqa: A002
            seen["input"] = input
            return subprocess.CompletedProcess(cmd, 1, "", "falhou de propósito")

        with mock.patch.object(providers, "find_codex", return_value="codex.exe"), mock.patch.object(
            procs, "run", side_effect=fake_run
        ):
            providers.ask("codex", "gere uma imagem de um gato", system=self.PAPEL, model="gpt-6-astra")
        self.assertIn(self.PAPEL, seen["input"])
        self.assertIn("ferramenta de imagens", seen["input"])

    def test_redirecionamento_preserva_system_e_modelo(self):
        with mock.patch.object(providers, "ask_codex", return_value=fake_reply("codex")) as codex:
            providers.ask("codex", "crie uma imagem de um gato", system=self.PAPEL, model="gpt-6-luna")
            self.assertEqual(codex.call_args.kwargs["system"], self.PAPEL)
            self.assertEqual(codex.call_args.kwargs["model"], "gpt-6-luna")
            providers.ask("claude", "crie uma imagem de um gato", system=self.PAPEL, model="claude-haiku-5-5")
            self.assertEqual(codex.call_args.kwargs["system"], self.PAPEL)
            self.assertNotIn("model", codex.call_args.kwargs)  # modelo do Claude não serve para o Codex

    def test_designer_mandar_pedido(self):
        designer = next(agent for agent in store.list_agents() if agent["provider"] == "codex")
        store.save_agent({**designer, "papel": self.PAPEL})
        with mock.patch.object(providers, "ask_codex", return_value=fake_reply("codex")) as codex:
            job = jobs.start({"kind": "ask", "provider": "codex", "prompt": "gere uma imagem de um gato", "system": self.PAPEL})
            wait_status(job["id"], {"done"})
        self.assertEqual(codex.call_args.kwargs["system"], self.PAPEL)

    def test_designer_dentro_da_equipe(self):
        designer = next(agent for agent in store.list_agents() if agent["provider"] == "codex")
        store.save_agent({**designer, "papel": self.PAPEL})
        plano = (
            '{"tarefas": [{"agente": "%s", "titulo": "Imagem", "pedido": "gere uma imagem de um gato", "depende_de": []}]}'
            % designer["nome"]
        )
        with mock.patch.object(providers, "ask_text", return_value=fake_reply("claude", plano)), mock.patch.object(
            providers, "ask_codex", return_value=fake_reply("codex", "imagem pronta")
        ) as codex:
            orquestra.orquestrar("um gato", agentes_ids=[designer["id"]], juntar=False)
        self.assertEqual(codex.call_args.kwargs["system"], self.PAPEL)


# ---------- 3. roteamento com negação ----------


ROTAS = [
    ("Não crie uma imagem. Só revise este roteiro.", "claude"),
    ("Resuma este arquivo em uma frase", "claude-haiku-5-5"),
    ("gere uma imagem de um gato", "codex"),
    ("crie 3 imagens do sertão", "codex"),
    ("desenhe um cachorro", "codex"),
    ("faça uma foto do avô", "codex"),
    ("quero uma logo para padaria", "codex"),
    ("sem imagem, só o texto do post", "claude"),
    ("nada de foto, escreva a legenda", "claude"),
    ("não quero imagem, traduza para inglês", "claude-haiku-5-5"),
    ("nunca gere imagens, só revise", "claude"),
    ("conserte o bug no app.js", "codex"),
    ("implemente a função de login em python", "codex"),
    ("liste os arquivos da pasta Downloads", "codex"),
    ("traduza este parágrafo", "claude-haiku-5-5"),
    ("revise o roteiro do vídeo 1", "claude-sonnet-5-6"),
    ("escreva um roteiro de 60 s", "claude-sonnet-5-6"),
    ("me dá um título para o vídeo", "claude-haiku-5-5"),
    ("edite o arquivo config.json e salve", "codex"),
    ("o mais difícil: prove este teorema", "claude-opus-5-6"),
    ("analise o código do servidor", "codex"),
    ("qual a capital da França?", "claude"),
]


class TestRoteamento(unittest.TestCase):
    def test_tabela(self):
        erros = []
        for frase, esperado in ROTAS:
            escolha = router.escolher(frase, allow_cursor=False)
            got = escolha["model"] if esperado.startswith("claude-") else escolha["provider"]
            if got != esperado:
                erros.append(f"{frase!r}: esperava {esperado}, veio {got} ({escolha['porque']})")
        self.assertEqual(erros, [])

    def test_negacao_de_imagem(self):
        self.assertFalse(providers.wants_image("Não crie uma imagem. Só revise este roteiro."))
        self.assertFalse(providers.wants_image("não gere nenhuma foto"))
        self.assertTrue(providers.denies_image("sem imagem, por favor"))
        self.assertTrue(providers.wants_image("gere uma imagem do bolo"))

    def test_rota_endpoint(self):
        case = ServerCase("run")
        case.setUp()
        try:
            code, data = case.request("GET", "/api/rota?prompt=" + "resuma%20este%20arquivo")
            self.assertEqual(code, 200)
            self.assertEqual(data["rota"]["model"], "claude-haiku-5-5")
            code, data = case.request("GET", "/api/rota?prompt=")
            self.assertIsNone(data["rota"])
        finally:
            case.tearDown()


# ---------- 5. cancelamento: vivos limpo antes de anunciar ----------


class TestCancelamentoConsistente(TempData):
    def test_quem_ve_terminado_nao_acha_em_vivos(self):
        started = threading.Event()

        def slow(*args, **kwargs):
            started.set()
            for _ in range(100):
                if procs.is_cancelled():
                    raise procs.Cancelled()
                time.sleep(0.02)
            return fake_reply("claude")

        problemas = []
        with mock.patch.object(providers, "ask", side_effect=slow):
            for _ in range(5):
                started.clear()
                job = jobs.start({"kind": "ask", "provider": "claude", "prompt": "x"})
                started.wait(5)
                jobs.cancel(job["id"])
                end = time.time() + 5
                while time.time() < end:
                    current = jobs.get(job["id"])
                    if current["ended"]:
                        if job["id"] in jobs._vivos_ler():
                            problemas.append(job["id"])
                        break
                    time.sleep(0.005)
                # espera o resumo automático (thread) terminar de gravar antes do próximo
                for thread in threading.enumerate():
                    if thread.name.startswith("mesa-") and thread is not threading.current_thread():
                        thread.join(5)
        self.assertEqual(problemas, [])


# ---------- 6. upload validado e sem cópia repetida ----------


class TestUploadValidado(TempData):
    def test_texto_com_nome_de_mp4_recusado(self):
        with self.assertRaises(ValueError) as ctx:
            casa.save_clip_stream("video.mp4", io.BytesIO(b"hello"), 5)
        self.assertIn("não parece um vídeo", str(ctx.exception))
        self.assertEqual(list((self.data / "clips").glob("*")), [])

    def test_assinaturas(self):
        self.assertTrue(casa.video_signature_ok(MP4_HEAD, ".mp4"))
        self.assertTrue(casa.video_signature_ok(b"\x1a\x45\xdf\xa3" + b"\x00" * 8, ".webm"))
        self.assertTrue(casa.video_signature_ok(b"RIFF\x00\x00\x00\x00AVI LIST", ".avi"))
        self.assertFalse(casa.video_signature_ok(b"RIFF\x00\x00\x00\x00WAVEfmt ", ".avi"))
        self.assertFalse(casa.video_signature_ok(MP4_HEAD, ".mkv"))

    def test_mesmo_clipe_nao_duplica(self):
        payload = MP4_HEAD + b"x" * 5000
        a = casa.save_clip_stream("a.mp4", io.BytesIO(payload), len(payload))
        b = casa.save_clip_stream("b.mp4", io.BytesIO(payload), len(payload))
        self.assertEqual(a["path"], b["path"])
        self.assertTrue(b["repetido"])
        self.assertEqual(len([p for p in (self.data / "clips").glob("*.mp4")]), 1)


# ---------- 7. contexto e instruções fixadas ----------


class TestContexto(TempData):
    def test_pedido_original_sempre_inteiro(self):
        original = "REGRA: vídeo de 60 s, tom leve, público infantil. " + "x" * 3000
        raiz = store.save_run("ask", original, True, {"outputs": [fake_reply("claude", "y" * 6000).as_dict()]})
        for index in range(6):
            store.save_run("seguir", f"passo {index}", True, {"outputs": [fake_reply("claude", "z" * 6000).as_dict()], "raiz": raiz["id"], "parent": raiz["id"]})
        texto = ops.historico_fio(store.fio(raiz["id"]))
        self.assertIn("REGRA: vídeo de 60 s", texto)
        self.assertIn(original, texto)
        self.assertIn("passo 5", texto)
        self.assertLess(len(texto), len(original) + ops.CONTEXTO_LIMITE + 2000)

    def test_fixadas_vao_em_todo_seguir(self):
        raiz = store.save_run("ask", "roteiro", True, {"outputs": [fake_reply("claude", "v1").as_dict()]})
        store.set_fixadas(raiz["id"], ["Duração máxima 60 s", "Público infantil"])
        previa = ops.previa_seguir(raiz["id"], "melhore", "claude")
        with mock.patch.object(providers, "ask_claude", return_value=fake_reply("claude", "v2")) as claude:
            ops.seguir(raiz["id"], "melhore", alvo="claude")
        enviado = claude.call_args.args[0]
        self.assertIn("Duração máxima 60 s", enviado)
        self.assertIn("Público infantil", enviado)
        self.assertEqual(previa["ias"][0]["modo"], "texto")
        self.assertEqual(previa["ias"][0]["texto"], enviado, "a prévia mostra exatamente o que vai")
        self.assertEqual(previa["fixadas"], ["Duração máxima 60 s", "Público infantil"])

    def test_fixadas_na_orquestracao(self):
        raiz = store.save_run("ask", "roteiro", True, {"outputs": [fake_reply("claude", "v1").as_dict()]})
        store.set_fixadas(raiz["id"], ["Sempre em português de Portugal"])
        agente = store.list_agents()[0]
        plano = '{"tarefas": [{"agente": "%s", "titulo": "Parte", "pedido": "escreva", "depende_de": []}]}' % agente["nome"]
        with mock.patch.object(providers, "ask_text", return_value=fake_reply("claude", plano)), mock.patch.object(
            providers, "ask", return_value=fake_reply("claude", "feito")
        ) as ask:
            orquestra.orquestrar("continue", agentes_ids=[agente["id"]], juntar=False, run_id=raiz["id"])
        self.assertIn("Sempre em português de Portugal", ask.call_args.args[1])

    def test_follow_prompt_chat_guarda_primeira_mensagem(self):
        msgs = [{"role": "user", "text": "REGRA FIXA: 30 segundos"}] + [
            {"role": "assistant" if i % 2 else "user", "text": f"m{i} " + "w" * 1500} for i in range(20)
        ]
        with mock.patch.object(casa, "read_chat", return_value={"title": "t", "messages": msgs}):
            texto = casa.follow_prompt("claude", "x", "siga")
        self.assertIn("REGRA FIXA: 30 segundos", texto)
        self.assertIn("m19", texto)
        self.assertGreater(texto.count("\n\n"), 6, "cabe bem mais que 6 mensagens")


# ---------- 9. busca pelo resultado ----------


class TestBuscaPeloResultado(TempData):
    def test_acha_resposta_e_arquivo(self):
        store.save_run("ask", "faça uma lista de frutas", True, {"outputs": [fake_reply("claude", "banana, jabuticaba e caju").as_dict()]})
        out = fake_reply("codex", "pronto").as_dict()
        out["inventario"] = {"arquivos": [r"C:\Users\x\aplicativo\roteiro_final.md"], "imagens": [], "texto": ""}
        store.save_run("ask", "outro pedido", True, {"outputs": [out]})
        achados = store.list_runs(q="jabuticaba")
        self.assertEqual(len(achados), 1)
        self.assertEqual(achados[0]["achado"]["onde"], "resposta · claude")
        self.assertIn("jabuticaba", achados[0]["achado"]["trecho"])
        achados = store.list_runs(q="roteiro_final")
        self.assertEqual(achados[0]["achado"]["onde"], "arquivo")
        self.assertEqual(store.list_runs(q="outputs"), [], "não casa com nome de campo do JSON")


# ---------- 10. apagar parte da conversa ----------


class TestApagarFio(TempData):
    def test_apagar_raiz_promove_continuacao(self):
        raiz = store.save_run("ask", "raiz", True, {"outputs": [], "fixadas": ["regra"]})
        a = store.save_run("seguir", "a", True, {"outputs": [], "raiz": raiz["id"], "parent": raiz["id"]})
        b = store.save_run("seguir", "b", True, {"outputs": [], "raiz": raiz["id"], "parent": a["id"]})
        self.assertEqual(store.list_runs()[-1]["continuacoes"], 2)
        store.delete_run(raiz["id"])
        fio = store.fio(b["id"])
        self.assertEqual([run["id"] for run in fio], [a["id"], b["id"]])
        self.assertEqual(fio[0]["fixadas"], ["regra"])
        self.assertEqual(store.fio(a["id"])[0]["id"], a["id"])

    def test_apagar_conversa_inteira(self):
        raiz = store.save_run("ask", "raiz", True, {"outputs": []})
        a = store.save_run("seguir", "a", True, {"outputs": [], "raiz": raiz["id"], "parent": raiz["id"]})
        store.save_run("ask", "outra", True, {"outputs": []})
        store.delete_run(a["id"], tudo=True)
        self.assertEqual([run["prompt"] for run in store.list_runs()], ["outra"])


# ---------- 11. equipe: aprovar antes de continuar / refazer só uma etapa ----------


PLANO_2 = (
    '{"tarefas": [{"agente": "Roteirista", "titulo": "Roteiro", "pedido": "escreva", "depende_de": []},'
    ' {"agente": "Revisor", "titulo": "Revisão", "pedido": "revise", "depende_de": [0]}]}'
)


class TestEquipe(TempData):
    def test_aprovar_antes_de_continuar(self):
        ids = [agent["id"] for agent in store.list_agents()[:2]]
        chamadas = []

        def ask(provider, pedido, **kwargs):
            chamadas.append(pedido)
            return fake_reply("claude", f"saida {len(chamadas)}")

        with mock.patch.object(providers, "ask_text", return_value=fake_reply("claude", PLANO_2)), mock.patch.object(
            providers, "ask", side_effect=ask
        ):
            job = jobs.start({"kind": "orquestrar", "objetivo": "vídeo", "agentes": ids, "juntar": False, "aprovar": True})
            end = time.time() + 10
            while time.time() < end:
                plano = jobs.get(job["id"])["plano"]
                if plano and plano[0]["estado"] == "aguardando":
                    break
                time.sleep(0.05)
            self.assertEqual(plano[0]["estado"], "aguardando")
            time.sleep(0.6)
            self.assertEqual(len(chamadas), 1, "a revisão não anda sem aprovação")
            jobs.decidir_etapa(job["id"], 0, "refazer", "mais curto")
            end = time.time() + 10
            while time.time() < end and len(chamadas) < 2:
                time.sleep(0.05)
            self.assertIn("mais curto", chamadas[1])
            while time.time() < end and jobs.get(job["id"])["plano"][0]["estado"] != "aguardando":
                time.sleep(0.05)
            jobs.decidir_etapa(job["id"], 0, "aprovar")
            done = wait_status(job["id"], {"done"})
        self.assertEqual(len(chamadas), 3)
        self.assertIn("saida 2", chamadas[2], "a revisão recebe a versão refeita e aprovada")
        self.assertTrue(done["run"]["ok"])
        with self.assertRaises(ValueError):
            jobs.decidir_etapa(job["id"], 0, "aprovar")

    def test_refazer_so_uma_etapa(self):
        ids = [agent["id"] for agent in store.list_agents()[:2]]
        with mock.patch.object(providers, "ask_text", return_value=fake_reply("claude", PLANO_2)), mock.patch.object(
            providers, "ask", side_effect=[fake_reply("claude", "roteiro v1"), fake_reply("claude", "revisado v1")]
        ):
            run = orquestra.orquestrar("vídeo", agentes_ids=ids, juntar=False)
        self.assertEqual(set(run["resultados"]), {"0", "1"})
        with mock.patch.object(providers, "ask", return_value=fake_reply("claude", "revisado v2")) as ask:
            novo = orquestra.refazer_etapa(run["id"], 1, "mais engraçado")
        pedido = ask.call_args.args[1]
        self.assertIn("roteiro v1", pedido, "usa a entrada aprovada da dependência")
        self.assertIn("mais engraçado", pedido)
        self.assertEqual(novo["raiz"], run["id"])
        self.assertEqual(novo["resultados"]["1"]["text"], "revisado v2")
        self.assertEqual(novo["resultados"]["0"]["text"], "roteiro v1")
        # refazer a primeira deixa a revisão desatualizada
        with mock.patch.object(providers, "ask", return_value=fake_reply("claude", "roteiro v2")):
            terceiro = orquestra.refazer_etapa(novo["id"], 0)
        estados = {item["indice"]: item["estado"] for item in terceiro["plano"]}
        self.assertEqual(estados, {0: "pronto", 1: "desatualizada"})

    def test_refazer_etapa_pelo_job(self):
        ids = [agent["id"] for agent in store.list_agents()[:2]]
        with mock.patch.object(providers, "ask_text", return_value=fake_reply("claude", PLANO_2)), mock.patch.object(
            providers, "ask", return_value=fake_reply("claude", "ok")
        ):
            run = orquestra.orquestrar("vídeo", agentes_ids=ids, juntar=False)
            job = jobs.start({"kind": "refazer_etapa", "run_id": run["id"], "indice": 0})
            done = wait_status(job["id"], {"done"})
        self.assertEqual(done["raiz"], run["id"])
        with self.assertRaises(ValueError):
            jobs.start({"kind": "refazer_etapa", "run_id": run["id"], "indice": 9})


if __name__ == "__main__":
    unittest.main()
