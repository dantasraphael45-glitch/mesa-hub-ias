"""Escolhe a IA, o modelo e o esforço mais baratos que ainda servem para o pedido.

Ordem de decisão:
1. Pedido de imagem (sem negação: "não crie uma imagem" não conta).
2. "O máximo" / Opus.
3. Ação de texto explícita no começo ou depois de "só" ("só revise", "resuma", "traduza", "liste"...):
   ganha de palavras soltas como "arquivo" ou "código" que aparecem só como objeto.
4. Trabalho de código.
5. Texto curto (resumo, tradução, título) → Haiku; texto com cuidado (roteiro, revisão) → Sonnet.
"""

from __future__ import annotations

import re

from mesa.providers import wants_image


def _has(text: str, words: tuple[str, ...]) -> bool:
    return any(re.search(rf"(?<!\w){re.escape(word)}", text) for word in words)


SHORT_TEXT = ("uma frase", "resumo", "resuma", "resumir", "liste", "listar", "traduz", "tradução", "traducao",
              "título", "titulo", "corrija isto", "corrija o texto", "corrija a ortografia")
CAREFUL_TEXT = ("design", "layout", "roteiro", "reescreva", "crítica", "critica", "revisão", "revisao",
                "revise", "revisar", "melhore o texto", "legenda")
CODE = ("código", "codigo", "bug", "refator", "terminal", "função", "funcao", "implementa", "python",
        "html", "css", "javascript", "script", "erro no", "compila", "programa")
# Verbos que dizem a AÇÃO pedida. Se o pedido começa com um deles (ou "só X"), a ação manda.
_ACTION_RE = re.compile(
    r"(?:^|[.!?;:\n]\s*|\bs[oó]\s+|\bapenas\s+|\bsomente\s+)"
    r"(?P<verbo>resum\w*|traduz\w*|tradu\w*|list\w*|revis\w*|revej\w*|corrij\w*|corrig\w*|reescrev\w*|"
    r"escrev\w*|explique|explica\w*|analis\w*|critiqu\w*|melhor\w*|sugir\w*|sugest\w*|d[eê]\s+um\s+t[ií]tulo)",
    re.I,
)
# Ação que é claramente de código mesmo começando a frase.
_CODE_ACTION_RE = re.compile(r"(?:^|[.!?;:\n]\s*)(?:implemente|programe|compile|rode|execute|depure|conserte o bug|refatore)", re.I)


def _action(text: str) -> str | None:
    match = _ACTION_RE.search(text)
    return match.group("verbo").lower() if match else None


def _short_answer(verbo: str) -> bool:
    return verbo.startswith(("resum", "traduz", "tradu", "list", "d")) or verbo.startswith(("corrij", "corrig"))


def escolher(prompt: str, *, allow_cursor: bool = True) -> dict[str, str]:
    """allow_cursor=False na tela: lá não há agente do Cursor para responder a fila."""
    text = (prompt or "")[:8000].lower().strip()  # teto: as regex rodam em cada tecla da tela
    if wants_image(text):
        return {
            "provider": "codex",
            "model": "gpt-6-astra",
            "effort": "low",
            "porque": "Pedido de imagem. O Codex usa a ferramenta de imagens.",
        }
    if _has(text, ("máxima", "maxima", "opus", "o mais difícil", "o mais dificil")):
        return {
            "provider": "claude",
            "model": "claude-opus-5-6",
            "effort": "max",
            "porque": "Você pediu o nível mais alto. Vai o Opus no esforço máximo.",
        }
    verbo = _action(text)
    if verbo and not _CODE_ACTION_RE.search(text):
        # "Resuma este arquivo", "só revise o roteiro": a ação é de texto, "arquivo" é só o objeto.
        mentions_code = _has(text, CODE)
        if verbo.startswith("list") and _has(text, ("arquivos", "pasta", "diretório", "diretorio")):
            # "liste os arquivos da pasta" precisa olhar o computador
            return {
                "provider": "codex",
                "model": "gpt-6-astra",
                "effort": "low",
                "porque": "Precisa olhar as pastas deste computador. O Codex trabalha com arquivos.",
            }
        if _short_answer(verbo) and not mentions_code:
            return {
                "provider": "claude",
                "model": "claude-haiku-5-5",
                "effort": "medium",
                "porque": "Pedido curto de texto. O Haiku resolve rápido e barato.",
            }
        if not mentions_code or verbo.startswith(("revis", "revej", "reescrev", "critiqu")):
            return {
                "provider": "claude",
                "model": "claude-sonnet-5-6",
                "effort": "high" if _has(text, CAREFUL_TEXT) else "medium",
                "porque": "Trabalho de texto. Sonnet cuida bem de revisão e escrita.",
            }
    if _has(text, CODE) or _CODE_ACTION_RE.search(text) or _has(text, ("arquivo", "pasta")) and _has(text, ("edite", "crie o arquivo", "salve", "mova", "renomeie")):
        effort = "high" if _has(text, ("grande", "inteiro", "vários", "varios", "difícil", "dificil")) else "medium"
        return {
            "provider": "codex",
            "model": "gpt-6-astra",
            "effort": effort,
            "porque": "É trabalho de código neste computador. O Codex trabalha com ferramentas e arquivos.",
        }
    if _has(text, SHORT_TEXT):
        return {
            "provider": "claude",
            "model": "claude-haiku-5-5",
            "effort": "medium",
            "porque": "Pedido curto. O Haiku resolve rápido e barato.",
        }
    if _has(text, CAREFUL_TEXT):
        return {
            "provider": "claude",
            "model": "claude-sonnet-5-6",
            "effort": "high",
            "porque": "Texto ou desenho que pede cuidado. Sonnet no esforço alto.",
        }
    if not allow_cursor:
        return {
            "provider": "claude",
            "model": "claude-sonnet-5-6",
            "effort": "medium",
            "porque": "Pedido geral. Sonnet no esforço médio responde bem sem gastar muito.",
        }
    return {
        "provider": "cursor",
        "model": "cursor",
        "effort": "low",
        "porque": "Planejamento e resposta direta ficam comigo neste chat, sem chamar outra conta.",
    }
