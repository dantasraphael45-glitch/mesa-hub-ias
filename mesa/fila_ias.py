"""Fila local. Reserva em disco antes de entregar ao executor da Mesa."""
import json
import logging
import threading
import time
import uuid
from datetime import datetime

from mesa import config, jobs, limites, permissao, projetos

_lock = threading.Lock()
_worker = None
IAS = ("claude", "codex")


def _arquivo():
    return config.DATA / "fila-ias.json"


def estado():
    with _lock:
        return _ler()


def _ler():
    try:
        return json.loads(_arquivo().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"items": [], "pausada": False, "limites": {}, "ignorados": {}}
    except ValueError:
        # Arquivo estragado (queda de luz): a Mesa precisa abrir. O original fica guardado e a fila volta pausada.
        _arquivo().replace(_arquivo().with_suffix(f".estragado-{int(time.time())}.json"))
        logging.error("A fila estava ilegível. Guardei o arquivo e comecei outra, pausada.")
        return _salvar({"items": [], "pausada": True, "limites": {}, "ignorados": {}})


def _salvar(fila):
    path = _arquivo()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(fila), encoding="utf-8")
    tmp.replace(path)
    return fila


def _hora(valor):
    if not valor:
        return 0
    try:
        data = datetime.fromisoformat(str(valor))
        if data.tzinfo:
            return data.timestamp()
    except (ValueError, OSError, OverflowError):
        pass
    raise ValueError("Informe data e hora com fuso horário.")


def _pedido(data):
    ia = data.get("provider")
    texto = data.get("prompt")
    if ia not in IAS or not isinstance(texto, str) or not texto.strip():
        raise ValueError("Escolha Claude ou Codex e escreva o pedido.")
    _hora(data.get("quando"))
    return dict(provider=ia, prompt=texto.strip(), quando=data.get("quando"),
                permissao=permissao.efetiva(data.get("permissao")))


def alterar(data):
    with _lock:
        fila = _ler()
        itens = fila["items"]
        acao = data.get("acao")
        if acao == "adicionar":
            # Cada aba pode estar trabalhando em um projeto diferente. Preservar
            # também o 0 explícito (sem projeto), inclusive depois de editar a fila.
            if data.get("projeto_id") is None:
                pid = projetos.listar()["ativo"]
            else:
                escolhido = projetos.selecionar(data["projeto_id"])
                pid = escolhido["id"] if escolhido else 0
            itens.append(dict(id=uuid.uuid4().hex, status="esperando",
                              projeto_id=pid, **_pedido(data)))
        elif acao in ("pausar", "retomar") and not data.get("id"):
            fila["pausada"] = acao == "pausar"
        elif acao == "liberar":
            ia = data.get("provider")
            if ia not in fila["limites"] or fila["limites"][ia]:
                raise ValueError("A IA não está aguardando liberação manual.")
            fila["limites"].pop(ia)
            fila["ignorados"][ia] = (limites.estado(ia) or {}).get("informado_em")
        else:
            item = next((i for i in itens if i["id"] == data.get("id")), None)
            if not item or item["status"] == "rodando":
                raise ValueError("Pedido indisponível ou já em execução.")
            pos = itens.index(item)
            if acao == "remover":
                itens.pop(pos)
            elif acao in ("subir", "descer"):
                alvo = pos + (1 if acao == "descer" else -1)
                if 0 <= alvo < len(itens):
                    itens[pos], itens[alvo] = itens[alvo], item
            elif acao == "editar" and item["status"] in ("esperando", "pausado"):
                item.update(_pedido({**item, **data}))
            elif acao == "pausar" and item["status"] == "esperando":
                item["status"] = "pausado"
            elif acao == "retomar" and item["status"] in ("pausado", "interrompido", "erro"):
                item.update(status="esperando", erro=None, job_id=None)
            else:
                raise ValueError("Ação inválida para este pedido.")
        return _salvar(fila)


def _bloquear(fila, ia, aviso):
    volta = aviso.get("libera_em")
    try:
        futuro = _hora(volta) > time.time()
    except ValueError:
        futuro = False
    fila["limites"][ia] = volta if futuro else None


def _acompanhar(fila, item):
    try:
        job = jobs.get(item["job_id"])
    except KeyError:
        item["status"] = "interrompido"
        return
    if not job["ended"]:
        return
    resposta = (job.get("outputs") or [{}])[-1]
    if job["status"] == "cancelled":
        item["status"] = "cancelado"
    elif resposta.get("limite") and not resposta.get("ok"):
        _bloquear(fila, item["provider"], resposta["limite"])
        item["status"] = "esperando"
    elif job["status"] == "done" and resposta.get("ok"):
        item["status"] = "concluído"
    else:
        item.update(status="erro", erro=job.get("error") or resposta.get("error"))


def passo():
    with _lock:
        fila = _ler()
        antes = json.dumps(fila)
        for item in fila["items"]:
            if item["status"] == "rodando":
                _acompanhar(fila, item)
                if item["status"] == "rodando":
                    return
        agora = time.time()
        for ia in IAS:
            volta = fila["limites"].get(ia)
            if volta and _hora(volta) <= agora:
                del fila["limites"][ia]
            if any(i["provider"] == ia and i["status"] == "esperando" for i in fila["items"]):
                aviso = limites.estado(ia)
                if aviso and aviso["ativo"] and (ia not in fila["ignorados"] or
                        aviso["informado_em"] != fila["ignorados"][ia]):
                    _bloquear(fila, ia, aviso)
        if antes != json.dumps(fila):
            _salvar(fila)
        if fila["pausada"] or jobs.ativos():
            return
        for item in fila["items"]:
            if (item["status"] != "esperando" or item["provider"] in fila["limites"]
                    or _hora(item["quando"]) > agora):
                continue
            item.update(status="rodando", job_id=None)
            _salvar(fila)
            try:
                dados = {k: item[k] for k in ("provider", "prompt", "permissao", "projeto_id")}
                item["job_id"] = jobs.start(dict(kind="ask", _fila_ia=True, **dados))["id"]
            except ValueError as exc:
                if any(str(exc) == jobs.LOTADO.format(n=n) for n in range(1, jobs.MAX_ATIVOS + 1)):
                    item["status"] = "esperando"
                else:
                    item.update(status="erro", erro=str(exc))
            except Exception:
                item["status"] = "interrompido"
            _salvar(fila)
            return


def _loop():
    while True:
        try:
            passo()
        except Exception:
            logging.exception("Falha ao processar a fila de IAs")
        time.sleep(2)


def iniciar():
    global _worker
    with _lock:
        if _worker and _worker.is_alive():
            return
        _recuperar()
        _worker = threading.Thread(target=_loop, daemon=True, name="fila-ias")
        _worker.start()


def _recuperar():
    fila = _ler()
    vivos = [i for i in fila["items"] if i["status"] == "rodando"]
    if vivos:
        for item in vivos:
            item["status"] = "interrompido"
        _salvar(fila)
