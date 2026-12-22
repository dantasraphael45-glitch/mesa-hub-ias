"""Histórico local das operações. SQLite, um arquivo em data/."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import unicodedata
from datetime import datetime, timezone
from typing import Any

from mesa import config

_lock = threading.Lock()
_prontos: set[str] = set()  # bancos cujo esquema/migração já foi conferido neste processo

MODEL_RE = re.compile(r"^[\w.:\-\[\]/]{0,80}$")  # sem aspas, &, %, espaço (vai em argv das CLIs)


def _txt(value: Any) -> str:
    """Texto que o SQLite aceita: surrogate solto (emoji cortado) vira '?' em vez de UnicodeEncodeError."""
    text = value if isinstance(value, str) else str(value)
    try:
        text.encode("utf-8")
        return text
    except UnicodeEncodeError:
        return text.encode("utf-8", "replace").decode("utf-8")


def _dump(payload: Any) -> str:
    return _txt(json.dumps(payload, ensure_ascii=False, default=str))


def _obj(raw: Any) -> dict:
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _ulower(value: Any) -> str | None:
    return None if value is None else "".join(
        c for c in unicodedata.normalize("NFD", str(value).lower()) if not unicodedata.combining(c)
    )


def _connect() -> sqlite3.Connection:
    config.ensure_dirs()
    path = config.DATA / "mesa.sqlite"
    if not path.exists():
        _prontos.discard(str(path))  # banco novo (ou apagado): cria o esquema de novo
    conn = sqlite3.connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=15000")
    # LIKE do SQLite só ignora maiúsculas em ASCII: a busca usa ulower() (str.lower do Python).
    conn.create_function("ulower", 1, _ulower, deterministic=True)
    if str(path) not in _prontos:
        try:
            _esquema(conn)
        except BaseException:
            conn.close()
            raise
        _prontos.add(str(path))
    return conn


def _esquema(conn: sqlite3.Connection) -> None:
    """Cria/migra uma vez por processo. Tolerante a dois processos (central.py e servidor) migrando juntos."""
    try:
        conn.execute("PRAGMA journal_mode=WAL")  # leitores não travam quem grava
    except sqlite3.OperationalError:
        pass
    novo = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='runs'").fetchone() is None
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            op TEXT NOT NULL,
            prompt TEXT NOT NULL,
            ok INTEGER NOT NULL,
            payload TEXT NOT NULL
        )
        """
    )
    # raiz: id do run que abriu a conversa. Os "seguir" apontam para ele; o fio é raiz + seguimentos.
    columns = {row[1] for row in conn.execute("PRAGMA table_info(runs)").fetchall()}
    conn.execute("""CREATE TABLE IF NOT EXISTS projetos (
        id INTEGER PRIMARY KEY, nome TEXT NOT NULL, memoria TEXT NOT NULL,
        pasta TEXT NOT NULL, arquivado INTEGER NOT NULL DEFAULT 0)""")
    if "projeto_id" not in columns:
        try:
            conn.execute("ALTER TABLE runs ADD COLUMN projeto_id INTEGER NOT NULL DEFAULT 0")
        except sqlite3.OperationalError as exc:
            if "duplicate column" not in str(exc).lower():
                raise
    conn.execute("CREATE INDEX IF NOT EXISTS runs_projeto ON runs(projeto_id,id)")
    if "raiz" not in columns:
        try:
            conn.execute("ALTER TABLE runs ADD COLUMN raiz INTEGER")
        except sqlite3.OperationalError as exc:  # o outro processo migrou primeiro
            if "duplicate column" not in str(exc).lower():
                raise
        conn.commit()
    conn.execute("CREATE INDEX IF NOT EXISTS runs_raiz ON runs(raiz)")  # sempre, não só na migração
    conn.execute("CREATE TABLE IF NOT EXISTS meta (chave TEXT PRIMARY KEY, valor TEXT)")
    if novo:  # histórico que começa nesta versão: nunca conta como instalação antiga
        conn.execute("INSERT OR IGNORE INTO meta (chave, valor) VALUES ('instalacao', '2')")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS agents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome TEXT NOT NULL,
            provider TEXT NOT NULL,
            model TEXT NOT NULL DEFAULT '',
            effort TEXT NOT NULL DEFAULT '',
            papel TEXT NOT NULL DEFAULT '',
            emoji TEXT NOT NULL DEFAULT '',
            ordem INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.commit()


def instalacao_antiga() -> bool:
    """True se já havia histórico antes de existirem a permissão do Claude e a marca abaixo."""
    with _lock:
        conn = _connect()
        try:
            if conn.execute("SELECT 1 FROM meta WHERE chave='instalacao'").fetchone():
                return False
            return conn.execute("SELECT 1 FROM runs LIMIT 1").fetchone() is not None
        finally:
            conn.close()


def marcar_instalacao() -> None:
    with _lock:
        conn = _connect()
        try:
            conn.execute("INSERT OR IGNORE INTO meta (chave, valor) VALUES ('instalacao', '2')")
            conn.commit()
        finally:
            conn.close()


# ---------- agentes ----------

AGENTES_PADRAO = (
    {
        "nome": "Roteirista",
        "provider": "claude",
        "model": "claude-sonnet-5-6",
        "effort": "high",
        "emoji": "✍️",
        "papel": (
            "Você é roteirista de vídeos curtos (Reels, Shorts, TikTok) em português do Brasil.\n"
            "Objetivo: texto pronto para gravar, com gancho nos primeiros 2–3 segundos, frases faladas "
            "(como a pessoa fala, não como se escreve artigo), ritmo rápido e fechamento com chamada clara.\n"
            "Formato da entrega:\n"
            "1) Título curto sugerido\n"
            "2) Duração alvo (ex.: 30 s / 45 s / 60 s)\n"
            "3) Roteiro por cenas: [tempo] · o que aparece na tela · o que se fala\n"
            "4) Sugestão de texto na tela (legendas curtas), se ajudar\n"
            "Regras: respeite duração, tom e público pedidos; não invente dados; se faltar briefing, "
            "faça 1 pergunta objetiva ou declare a hipótese e siga. Não gere imagens — só o roteiro."
        ),
    },
    {
        "nome": "Revisor",
        "provider": "claude",
        "model": "claude-haiku-5-5",
        "effort": "medium",
        "emoji": "🔎",
        "papel": (
            "Você é revisor de texto e roteiro em português do Brasil.\n"
            "Leia só o material recebido. Não invente fatos, cenas ou números que não estejam lá.\n"
            "Entrega em duas partes:\n"
            "1) Problemas — lista curta e concreta (clareza, gramática, ritmo, coerência, duração, tom, público)\n"
            "2) Versão revisada completa — o texto inteiro já corrigido, pronto para usar\n"
            "Mantenha a intenção do original. Se algo estiver bom, não reescreva à toa. "
            "Se o pedido for só apontar erros, faça só a lista; senão, entregue sempre a versão revisada."
        ),
    },
    {
        "nome": "Designer de imagens",
        "provider": "codex",
        "model": "gpt-6-astra",
        "effort": "medium",
        "emoji": "🎨",
        "papel": (
            "Você é diretor de arte. Seu trabalho é GERAR as imagens pedidas com a ferramenta de imagens "
            "(não descreva só — produza o arquivo).\n"
            "Consistência: nas várias imagens do mesmo pedido, mantenha os mesmos personagens "
            "(rosto, idade, cabelo, roupa), a mesma paleta e o mesmo tipo de cenário, mudando só o que o pedido pedir.\n"
            "Estilo: siga à risca estilo, cores e restrições do pedido (ex.: só preto e branco, 16:9, realista). "
            "Se o pedido for vago, escolha um estilo limpo e cinematográfico e declare em uma linha.\n"
            "Entrega: salve cada imagem, diga o caminho do arquivo e, em uma frase, o que cada uma mostra. "
            "Não reescreva o roteiro; foque nas imagens."
        ),
    },
    {
        "nome": "Programador",
        "provider": "codex",
        "model": "gpt-6-astra",
        "effort": "medium",
        "emoji": "💻",
        "papel": (
            "Você é programador sênior neste computador (Windows).\n"
            "Antes de mudar: leia o código e o entorno que já existem; não recomece o projeto do zero.\n"
            "Mudanças: pequenas, localizadas e alinhadas ao estilo do repositório. Não refatore o que não foi pedido. "
            "Não invente APIs, arquivos ou dependências.\n"
            "Segurança: não copie nem mostre senhas, tokens ou arquivos de autenticação.\n"
            "Entrega no fim:\n"
            "1) O que mudou (arquivos e porquê, em poucas linhas)\n"
            "2) Como testar (comandos concretos)\n"
            "3) O que ficou pendente, se houver\n"
            "Responda em português do Brasil."
        ),
    },
)

AGENT_FIELDS = ("nome", "provider", "model", "effort", "papel", "emoji")


def _agent_row(row: sqlite3.Row) -> dict[str, Any]:
    return {key: row[key] for key in ("id", *AGENT_FIELDS)}


def list_agents() -> list[dict[str, Any]]:
    with _lock:
        conn = _connect()
        try:
            count = conn.execute("SELECT COUNT(*) FROM agents").fetchone()[0]
            if count == 0 and not _seeded(conn):
                for index, agent in enumerate(AGENTES_PADRAO):
                    conn.execute(
                        "INSERT INTO agents (nome, provider, model, effort, papel, emoji, ordem) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (agent["nome"], agent["provider"], agent["model"], agent["effort"], agent["papel"], agent["emoji"], index),
                    )
                conn.execute("CREATE TABLE IF NOT EXISTS meta (chave TEXT PRIMARY KEY, valor TEXT)")
                conn.execute("INSERT OR REPLACE INTO meta (chave, valor) VALUES ('agentes_semeados', '1')")
                conn.commit()
            rows = conn.execute("SELECT * FROM agents ORDER BY ordem, id").fetchall()
        finally:
            conn.close()
    return [_agent_row(row) for row in rows]


def _seeded(conn: sqlite3.Connection) -> bool:
    """Os 4 prontos só entram uma vez: se a pessoa apagar todos, a lista fica vazia mesmo."""
    conn.execute("CREATE TABLE IF NOT EXISTS meta (chave TEXT PRIMARY KEY, valor TEXT)")
    row = conn.execute("SELECT valor FROM meta WHERE chave='agentes_semeados'").fetchone()
    return bool(row)


def get_agent(agent_id: int) -> dict[str, Any] | None:
    list_agents()  # garante a semente
    with _lock:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM agents WHERE id=?", (int(agent_id),)).fetchone()
        finally:
            conn.close()
    return _agent_row(row) if row else None


def save_agent(data: dict[str, Any]) -> dict[str, Any]:
    nome = str(data.get("nome") or "").strip()[:60]
    provider = str(data.get("provider") or "").strip().lower()
    if not nome:
        raise ValueError("Dê um nome ao agente.")
    if provider not in {"claude", "codex"}:
        raise ValueError("O agente precisa ser Claude ou Codex.")
    from mesa import providers  # aqui dentro: providers não importa store, mas evita ciclo futuro

    model = str(data.get("model") or "").strip()
    if len(model) > 80 or not MODEL_RE.match(model):
        raise ValueError("Modelo inválido: use só letras, números e . : - _ / [ ] (até 80).")
    # Esforço inválido salvo aqui só estourava lá no fim da orquestração (e perdia o trabalho).
    effort = providers.check_effort(str(data.get("effort") or "").strip() or None) or ""
    values = {
        "nome": _txt(nome),
        "provider": provider,
        "model": model,
        "effort": effort,
        "papel": _txt(str(data.get("papel") or "").strip()[:8000]),
        "emoji": _txt(str(data.get("emoji") or "").strip()[:8]),
    }
    agent_id = data.get("id")
    list_agents()
    with _lock:
        conn = _connect()
        try:
            if agent_id not in (None, ""):
                cur = conn.execute(
                    "UPDATE agents SET nome=?, provider=?, model=?, effort=?, papel=?, emoji=? WHERE id=?",
                    (*[values[key] for key in AGENT_FIELDS], int(agent_id)),
                )
                if cur.rowcount == 0:
                    raise KeyError(agent_id)
                new_id = int(agent_id)
            else:
                ordem = conn.execute("SELECT COALESCE(MAX(ordem), -1) + 1 FROM agents").fetchone()[0]
                cur = conn.execute(
                    "INSERT INTO agents (nome, provider, model, effort, papel, emoji, ordem) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (*[values[key] for key in AGENT_FIELDS], ordem),
                )
                new_id = int(cur.lastrowid)
            conn.commit()
        finally:
            conn.close()
    return {"id": new_id, **values}


def delete_agent(agent_id: int) -> bool:
    list_agents()
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute("DELETE FROM agents WHERE id=?", (int(agent_id),))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def save_run(op: str, prompt: str, ok: bool, payload: dict[str, Any]) -> dict[str, Any]:
    created = datetime.now(timezone.utc).isoformat(timespec="seconds")
    op, prompt = _txt(op), _txt(prompt or "")
    from mesa.projetos import atual
    projeto_id = payload.get("projeto_id") or (atual.get() or {}).get("id", 0)
    if projeto_id:
        payload = {**payload, "projeto_id": projeto_id}
    texto = _dump(payload)
    payload = json.loads(texto)  # o que volta é o mesmo que foi gravado (já sem surrogate)
    raiz = payload.get("raiz")
    try:
        raiz = int(raiz) if raiz is not None else None
    except (TypeError, ValueError):
        raiz = None
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute(
                "INSERT INTO runs (created_at, op, prompt, ok, payload, raiz, projeto_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (created, op, prompt, 1 if ok else 0, texto, raiz, projeto_id),
            )
            conn.commit()
            run_id = int(cur.lastrowid)
        finally:
            conn.close()
    return {"id": run_id, "created_at": created, "op": op, "prompt": prompt, "ok": ok, **payload}


def update_run(run_id: int, extra: dict[str, Any]) -> bool:
    """Acrescenta campos ao payload de um run já salvo (ex.: o resumo que chegou depois)."""
    with _lock:
        conn = _connect()
        try:
            row = conn.execute("SELECT payload FROM runs WHERE id=?", (int(run_id),)).fetchone()
            if not row:
                return False
            try:
                payload = json.loads(row["payload"])
            except json.JSONDecodeError:
                payload = {}
            if not isinstance(payload, dict):
                payload = {}
            payload.update(extra)
            conn.execute("UPDATE runs SET payload=? WHERE id=?", (_dump(payload), int(run_id)))
            conn.commit()
            return True
        finally:
            conn.close()


def _row(row: sqlite3.Row) -> dict[str, Any]:
    try:
        payload = json.loads(row["payload"])
    except json.JSONDecodeError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    return {
        "id": row["id"],
        "created_at": row["created_at"],
        "op": row["op"],
        "prompt": row["prompt"],
        "ok": bool(row["ok"]),
        **payload,
    }


def _searchable(run: dict[str, Any]) -> list[tuple[str, str]]:
    """Onde a busca olha: pedido, respostas, resumos, arquivos/imagens do inventário."""
    found: list[tuple[str, str]] = [("pedido", str(run.get("prompt") or ""))]
    if run.get("resumo"):
        found.append(("resumo", str(run["resumo"])))
    for item in run.get("outputs") or []:
        if not isinstance(item, dict):
            continue
        who = str(item.get("provider") or "IA")
        if item.get("text"):
            found.append((f"resposta · {who}", str(item["text"])))
        if item.get("resumo"):
            found.append((f"resumo · {who}", str(item["resumo"])))
        inv = item.get("inventario") if isinstance(item.get("inventario"), dict) else {}
        for key in ("arquivos", "imagens"):
            for path in inv.get(key) or []:
                found.append(("arquivo", str(path.get("path") if isinstance(path, dict) else path)))
    return found


def _trecho(text: str, query: str, raio: int = 60) -> str | None:
    pos = _ulower(text).find(_ulower(query))
    if pos < 0:
        return None
    start = max(0, pos - raio)
    end = min(len(text), pos + len(query) + raio)
    clean = " ".join(text[start:end].split())
    return ("…" if start else "") + clean + ("…" if end < len(text) else "")


BUSCA_TETO = 5000  # runs candidatos lidos no máximo por busca


def _numero(valor):
    if not str(valor).isascii() or not str(valor).isdigit() or len(str(valor)) > 18:
        raise ValueError("Filtro de histórico inválido.")
    return int(valor)


def list_runs(limit: int = 30, q: str | None = None, projeto_id=None, antes_de=None) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), 100))
    query = _txt((q or "").strip())
    runs: list[dict[str, Any]] = []
    with _lock:
        conn = _connect()
        try:
            counts = dict(
                conn.execute("SELECT raiz, COUNT(*) FROM runs WHERE raiz IS NOT NULL GROUP BY raiz").fetchall()
            )
            sql = "SELECT id, created_at, op, prompt, ok, payload FROM runs WHERE 1"
            args = []
            if projeto_id not in (None, ""):
                sql += " AND projeto_id=?"
                args.append(_numero(projeto_id))
            if antes_de not in (None, ""):
                sql += " AND id<?"
                args.append(_numero(antes_de))
            if query:
                low = _ulower(query)
                escaped = low.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                # Busca no pedido E no payload (respostas, resumos, caminhos de arquivo), sem ligar para
                # maiúsculas também em acentos (ulower). O payload é JSON: caminhos têm "\\" escapado,
                # então procura as duas formas. Sem LIMIT fixo: casamento só em chave do JSON ("text",
                # "ok") não pode esconder os resultados reais mais antigos. Para no teto de leitura.
                sql += (
                    " AND (ulower(prompt) LIKE ? ESCAPE '\\' OR ulower(payload) LIKE ? ESCAPE '\\' "
                    "OR ulower(payload) LIKE ? ESCAPE '\\')"
                )
                args.extend([f"%{escaped}%", f"%{escaped}%", f"%{escaped.replace(chr(92) * 2, chr(92) * 4)}%"])
            args.append(BUSCA_TETO if query else limit)
            cursor = conn.execute(sql + " ORDER BY id DESC LIMIT ?", args)
            for row in cursor:
                run = _row(row)
                run["continuacoes"] = int(counts.get(run["id"], 0))
                if query:
                    achado = None
                    for onde, text in _searchable(run):
                        trecho = _trecho(text, query)
                        if trecho:
                            achado = {"onde": onde, "trecho": trecho}
                            break
                    if achado is None:
                        continue  # casou só em chave/estrutura do JSON, não em texto que a pessoa vê
                    run["achado"] = achado
                runs.append(run)
                if len(runs) >= limit:
                    break
        finally:
            conn.close()
    return runs


def get_run(run_id: int) -> dict[str, Any] | None:
    with _lock:
        conn = _connect()
        try:
            row = conn.execute(
                "SELECT id, created_at, op, prompt, ok, payload FROM runs WHERE id=?", (int(run_id),)
            ).fetchone()
        finally:
            conn.close()
    return _row(row) if row else None


def fio(run_id: int) -> list[dict[str, Any]]:
    """O run que abriu a conversa e todos os seguimentos dele, em ordem."""
    run = get_run(run_id)
    if not run:
        return []
    raiz = int(run.get("raiz") or run["id"])
    with _lock:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT id, created_at, op, prompt, ok, payload FROM runs WHERE id=? OR raiz=? ORDER BY id",
                (raiz, raiz),
            ).fetchall()
        finally:
            conn.close()
    return [_row(row) for row in rows]


def session_ids() -> set[str]:
    """Sessões reais abertas pela Mesa (para marcar "Mesa · " na lista de chats)."""
    found: set[str] = set()
    with _lock:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT payload FROM runs WHERE payload LIKE '%\"session_id\": \"%' ORDER BY id DESC LIMIT 500"
            ).fetchall()
        finally:
            conn.close()
    for (raw,) in rows:
        payload = _obj(raw)
        outputs = payload.get("outputs")
        for item in outputs if isinstance(outputs, list) else []:
            if isinstance(item, dict) and item.get("session_id"):
                found.add(str(item["session_id"]))
    return found


def delete_run(run_id: int, *, tudo: bool = False) -> bool:
    """Apaga um run.

    tudo=True: apaga a conversa inteira (a raiz e todas as continuações).
    Apagar só a raiz mantendo continuações promove a primeira continuação a nova raiz,
    para o fio continuar abrindo (e as instruções fixadas vão junto)."""
    run_id = int(run_id)
    with _lock:
        conn = _connect()
        try:
            row = conn.execute("SELECT id, payload, raiz FROM runs WHERE id=?", (run_id,)).fetchone()
            if not row:
                return False
            raiz = int(row["raiz"] or row["id"])
            if tudo:
                conn.execute("DELETE FROM runs WHERE id=? OR raiz=?", (raiz, raiz))
                conn.commit()
                return True
            conn.execute("DELETE FROM runs WHERE id=?", (run_id,))
            if row["raiz"] is None:  # era a raiz: promove a primeira continuação
                filhos = conn.execute("SELECT id, payload FROM runs WHERE raiz=? ORDER BY id", (run_id,)).fetchall()
                if filhos:
                    nova = int(filhos[0]["id"])
                    try:
                        velho = _obj(row["payload"])
                    except json.JSONDecodeError:
                        velho = {}
                    try:
                        payload = _obj(filhos[0]["payload"])
                    except json.JSONDecodeError:
                        payload = {}
                    payload.pop("raiz", None)
                    payload.pop("parent", None)
                    if velho.get("fixadas") and not payload.get("fixadas"):
                        payload["fixadas"] = velho["fixadas"]
                    payload["promovida_de"] = run_id
                    conn.execute(
                        "UPDATE runs SET raiz=NULL, payload=? WHERE id=?", (_dump(payload), nova)
                    )
                    for filho in filhos[1:]:
                        try:
                            data = _obj(filho["payload"])
                        except json.JSONDecodeError:
                            data = {}
                        data["raiz"] = nova
                        if data.get("parent") == run_id:
                            data["parent"] = nova
                        conn.execute(
                            "UPDATE runs SET raiz=?, payload=? WHERE id=?",
                            (nova, _dump(data), int(filho["id"])),
                        )
            conn.commit()
            return True
        finally:
            conn.close()


def set_fixadas(run_id: int, items: list[str]) -> list[str]:
    """Instruções fixadas de um fio: ficam no run raiz."""
    run = get_run(int(run_id))
    if not run:
        raise KeyError(run_id)
    raiz = int(run.get("raiz") or run["id"])
    clean: list[str] = []
    for item in items or []:
        text = str(item or "").strip()
        if text and text not in clean:
            clean.append(text[:2000])
    update_run(raiz, {"fixadas": clean[:20]})
    return clean[:20]
