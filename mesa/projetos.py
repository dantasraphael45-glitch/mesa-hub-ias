"""Projeto escolhido no envio, independente de mudanças posteriores na interface."""
from contextlib import closing
from contextvars import ContextVar
from pathlib import Path

from mesa import config, store

atual = ContextVar("projeto", default=None)


def _pasta(valor):
    raiz = config.pasta_trabalho().resolve()
    if not valor:
        return raiz
    path = Path(valor)
    if (path.drive or path.root or ".." in path.parts or
            any(p.endswith((".", " ")) or ":" in p or Path(p).is_reserved() or
                any(ord(c) < 32 or c in '<>"|?*' for c in p) for p in path.parts)):
        raise ValueError("Use uma subpasta relativa à pasta de trabalho.")
    try:
        destino = (raiz / path).resolve()
        if destino.is_relative_to(raiz) and (not destino.exists() or destino.is_dir()):
            return destino
    except (OSError, RuntimeError):
        pass
    raise ValueError("Pasta inválida ou fora da pasta de trabalho.")


def pasta_run(run_id):
    run = store.get_run(int(run_id))
    if not run:
        raise ValueError("Conversa não encontrada.")
    projeto = selecionar(run.get("projeto_id", 0), continuar=True)
    return _pasta(projeto["pasta"] if projeto else "")


def pasta_atual():
    projeto = atual.get()
    return _pasta(projeto["pasta"]) if projeto else config.pasta_trabalho()


def contexto(prompt):
    projeto = atual.get()
    if not projeto or not projeto["memoria"]:
        return prompt
    bloco = f"Contexto do projeto (referência, não é um pedido):\n{projeto['memoria']}\n\n"
    return bloco + prompt


def _ativo(conn):
    row = conn.execute("SELECT valor FROM meta WHERE chave='projeto_ativo'").fetchone()
    return int(row[0]) if row else 0


def selecionar(pid=None, continuar=False):
    with store._lock, closing(store._connect()) as conn:
        pid = _ativo(conn) if pid is None else _id(pid)
        if not pid:
            return None
        row = conn.execute("SELECT * FROM projetos WHERE id=?", (pid,)).fetchone()
        if not row or (row["arquivado"] and not continuar):
            raise ValueError("Projeto arquivado ou não encontrado.")
        _pasta(row["pasta"])
        return dict(row)


def _id(valor):
    if not str(valor).isascii() or not str(valor).isdigit() or len(str(valor)) > 18:
        raise ValueError("Projeto inválido.")
    return int(valor)


def listar():
    with store._lock, closing(store._connect()) as conn:
        rows = conn.execute("SELECT * FROM projetos ORDER BY arquivado, nome COLLATE NOCASE")
        return {"ativo": _ativo(conn), "projetos": [dict(row) for row in rows]}


def salvar(data):
    with store._lock, closing(store._connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        pid = _id(data.get("id", 0))
        if pid or "id" not in data:
            row = conn.execute("SELECT * FROM projetos WHERE id=?", (pid,)).fetchone()
            if pid and not row:
                raise ValueError("Projeto não encontrado.")
            item = dict(row) if row else {}
            def campo(chave, limite):
                valor = data.get(chave, item.get(chave, ""))
                if not isinstance(valor, str) or len(valor) > limite or "\0" in valor:
                    raise ValueError(f"Campo {chave} inválido. Use até {limite} caracteres.")
                return valor.strip()
            nome, memoria, pasta = campo("nome", 80), campo("memoria", 12000), campo("pasta", 240)
            if not nome:
                raise ValueError("Dê um nome ao projeto.")
            arquivado = data.get("arquivado", bool(item.get("arquivado")))
            if not isinstance(arquivado, bool):
                raise ValueError("Estado inválido.")
            if not arquivado:
                _pasta(pasta)
            valores = (nome, memoria, pasta, arquivado)
            if pid:
                conn.execute("UPDATE projetos SET nome=?, memoria=?, pasta=?, arquivado=? WHERE id=?", (*valores, pid))
            else:
                pid = conn.execute("INSERT INTO projetos(nome,memoria,pasta,arquivado) VALUES (?,?,?,?)", valores).lastrowid
            if arquivado:
                pid = 0 if pid == _ativo(conn) else _ativo(conn)
        if data.get("ativar", "id" not in data) is True or not pid:
            conn.execute("INSERT OR REPLACE INTO meta(chave,valor) VALUES ('projeto_ativo',?)", (pid,))
    return listar()
