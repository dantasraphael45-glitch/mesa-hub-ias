"""R2 · Modelos de pedido: textos prontos com campos {tema}, {duração}... + IA/modelo/esforço."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from mesa import recursos_db

PROVIDERS = {"", "auto", "claude", "codex", "cursor"}
EFFORTS = {"", "low", "medium", "high", "xhigh", "max", "ultra"}
CAMPO = re.compile(r"\{([^{}\n]{1,40})\}")

PADRAO = (
    {
        "nome": "Roteiro de reel",
        "texto": (
            "Escreva um roteiro de reel em português do Brasil sobre {tema}.\n"
            "Duração: {duração}. Tom: {tom}.\n"
            "Formato: gancho nos 3 primeiros segundos, depois cenas com [tempo] · o que aparece · o que se fala, "
            "e fechamento com chamada para ação. Frases curtas, do jeito que a pessoa fala."
        ),
        "provider": "claude",
        "model": "claude-sonnet-5-6",
        "effort": "medium",
        "fixado": 1,
    },
    {
        "nome": "10 ganchos",
        "texto": (
            "Me dê 10 ganchos diferentes (primeira frase do vídeo, até 12 palavras) para um reel sobre {tema}.\n"
            "Público: {público}. Misture curiosidade, polêmica leve, número e promessa. "
            "Marque os 3 melhores e diga em uma linha por que."
        ),
        "provider": "claude",
        "model": "claude-haiku-5-5",
        "effort": "low",
        "fixado": 1,
    },
    {
        "nome": "Legenda do reel",
        "texto": (
            "Escreva a legenda do post para este reel sobre {tema}.\n"
            "Até 3 linhas curtas, 1 pergunta no final para gerar comentário e 5 hashtags relevantes. "
            "Roteiro/ideia do vídeo: {roteiro}"
        ),
        "provider": "claude",
        "model": "claude-haiku-5-5",
        "effort": "low",
        "fixado": 1,
    },
    {
        "nome": "Revisar texto",
        "texto": (
            "Revise o texto abaixo em português do Brasil. Corrija erros, corte o que sobra e deixe mais direto, "
            "mantendo o meu jeito de falar. Mostre o texto revisado e, depois, uma lista curta do que mudou.\n\n"
            "Texto:\n{texto}"
        ),
        "provider": "claude",
        "model": "claude-haiku-5-5",
        "effort": "low",
        "fixado": 0,
    },
)


def campos(texto: str) -> list[str]:
    """Nomes dos campos {assim}, na ordem em que aparecem, sem repetir."""
    return list(dict.fromkeys(m.group(1).strip() for m in CAMPO.finditer(texto or "")))


def preencher(texto: str, valores: dict[str, str]) -> str:
    """Troca {campo} pelo valor; campo sem valor continua visível para a pessoa notar."""

    def troca(match: re.Match) -> str:
        nome = match.group(1).strip()
        valor = str(valores.get(nome) or "").strip()
        return valor if valor else match.group(0)

    return CAMPO.sub(troca, texto or "")


def _linha(row) -> dict[str, Any]:
    texto = row["texto"]
    return {
        "id": row["id"],
        "nome": row["nome"],
        "texto": texto,
        "provider": row["provider"],
        "model": row["model"],
        "effort": row["effort"],
        "fixado": bool(row["fixado"]),
        "campos": campos(texto),
    }


def _listar_linhas() -> list:
    """Lê os modelos; na primeira vez grava os prontos (marcado no banco para não voltarem se a pessoa apagar)."""
    with recursos_db.lock, recursos_db.conn() as c:
        feito = c.execute("SELECT 1 FROM recursos_config WHERE chave='modelos_semeados'").fetchone()
        if not feito:
            if c.execute("SELECT COUNT(*) FROM modelos_pedido").fetchone()[0] == 0:
                agora = datetime.now(timezone.utc).isoformat()
                for item in PADRAO:
                    c.execute(
                        "INSERT INTO modelos_pedido (nome, texto, provider, model, effort, fixado, criado) VALUES (?,?,?,?,?,?,?)",
                        (item["nome"], item["texto"], item["provider"], item["model"], item["effort"], item["fixado"], agora),
                    )
            c.execute("INSERT INTO recursos_config (chave, valor) VALUES ('modelos_semeados', 'true')")
        return c.execute("SELECT * FROM modelos_pedido ORDER BY fixado DESC, nome COLLATE NOCASE, id").fetchall()


def listar() -> list[dict[str, Any]]:
    return [_linha(r) for r in _listar_linhas()]


def _validar(data: dict) -> dict[str, Any]:
    nome = str(data.get("nome") or "").strip()
    texto = str(data.get("texto") or "").strip()
    provider = str(data.get("provider") or "").strip().lower()
    model = str(data.get("model") or "").strip()
    effort = str(data.get("effort") or "").strip().lower()
    if not nome:
        raise ValueError("Dê um nome ao modelo.")
    if len(nome) > 80:
        raise ValueError("Nome longo demais (máximo 80 letras).")
    if not texto:
        raise ValueError("Escreva o texto do modelo.")
    if len(texto) > 20000:
        raise ValueError("Texto longo demais (máximo 20000 letras).")
    if provider not in PROVIDERS:
        raise ValueError("IA inválida. Use auto, claude, codex ou cursor.")
    if effort not in EFFORTS:
        raise ValueError("Esforço inválido.")
    if len(model) > 80 or "\n" in model:
        raise ValueError("Modelo inválido.")
    return {"nome": nome, "texto": texto, "provider": provider, "model": model, "effort": effort, "fixado": 1 if data.get("fixado") else 0}


def salvar(data: dict) -> dict[str, Any]:
    campos_ok = _validar(data)
    listar()  # garante a semeadura antes de qualquer gravação
    with recursos_db.lock, recursos_db.conn() as c:
        raw_id = data.get("id")
        if raw_id not in (None, "", 0):
            try:
                mid = int(raw_id)
            except (TypeError, ValueError) as exc:
                raise ValueError("Modelo inválido.") from exc
            achou = c.execute("SELECT 1 FROM modelos_pedido WHERE id=?", (mid,)).fetchone()
            if not achou:
                raise KeyError(mid)
            c.execute(
                "UPDATE modelos_pedido SET nome=?, texto=?, provider=?, model=?, effort=?, fixado=? WHERE id=?",
                (*campos_ok.values(), mid),
            )
        else:
            c.execute(
                "INSERT INTO modelos_pedido (nome, texto, provider, model, effort, fixado, criado) VALUES (?,?,?,?,?,?,?)",
                (*campos_ok.values(), datetime.now(timezone.utc).isoformat()),
            )
            mid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        row = c.execute("SELECT * FROM modelos_pedido WHERE id=?", (mid,)).fetchone()
    return _linha(row)


def apagar(modelo_id) -> bool:
    try:
        mid = int(modelo_id)
    except (TypeError, ValueError) as exc:
        raise ValueError("Informe o modelo.") from exc
    with recursos_db.lock, recursos_db.conn() as c:
        return c.execute("DELETE FROM modelos_pedido WHERE id=?", (mid,)).rowcount > 0
