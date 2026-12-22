"""Acha caminhos de arquivo do Windows dentro de um texto, inclusive com espaço ("C:\\Users\\Maria Silva\\nota final.md").

Sem espaço, vale o texto como está. Com espaço o fim do caminho é ambíguo, então só conta quando há prova:
- veio entre aspas, crases ou <>; ou
- começa pela pasta do usuário ou de trabalho (o espaço está nela) e o resto não tem espaço; ou
- existe no disco, dentro de uma dessas pastas.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from mesa import config

_INICIO = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/]")  # o (?<!) evita ler "https://" como disco "s:"
_SIMPLES = re.compile(r"[A-Za-z]:[\\/][^\s\"'<>|*?`]+\.[A-Za-z0-9]{1,6}")
_RESTO = r"[^\s\"'<>|*?`]+\.[A-Za-z0-9]{1,6}"
_INTEIRO = re.compile(r"[A-Za-z]:[\\/][^\"<>|*?`:\r\n]*\.[A-Za-z0-9]{1,6}")
_FIM_EXT = re.compile(r"\.[A-Za-z0-9]{1,6}(?![\w\\/])")
_FECHA = {'"': '"', "'": "'", "`": "`", "<": ">"}
MAX_TRECHO = 400
MAX_TENTATIVAS = 12  # consultas ao disco por caminho
MAX_CONSULTAS = 200  # e por texto


def _pastas() -> list[Path]:
    casa = Path.home()
    pastas = [config.pasta_trabalho(casa), casa]
    for pasta in list(pastas):
        try:
            pastas.append(pasta.resolve())
        except OSError:
            pass
    return list(dict.fromkeys(pastas))


def _padrao_pasta(pasta: Path) -> re.Pattern:
    partes = [re.escape(parte) for parte in re.split(r"[\\/]+", str(pasta)) if parte]
    return re.compile(r"[\\/]{1,2}".join(partes) + r"[\\/]{1,2}" + _RESTO, re.I)


def _existe(texto: str, pastas: list[Path]) -> bool:
    from mesa import casa

    for pasta in pastas:
        alvo = casa.local_path(texto, inside=pasta)  # confere o texto antes de tocar no disco
        if alvo is not None:
            try:
                return alvo.is_file()
            except OSError:
                return False
    return False


def achar(texto: str) -> list[str]:
    """Os caminhos citados, na ordem em que aparecem."""
    texto = texto or ""
    achados: list[str] = []
    pastas: list[Path] | None = None
    padroes: list[re.Pattern] = []
    fim = consultas = 0
    for inicio in _INICIO.finditer(texto):
        pos = inicio.start()
        if pos < fim:
            continue
        simples = _SIMPLES.match(texto, pos)
        trecho = re.split(r"[\"<>|*?`\r\n]", texto[pos : pos + MAX_TRECHO], maxsplit=1)[0]
        trecho = trecho[:2] + trecho[2:].split(":", 1)[0]  # outro disco ("... C:\\b.txt") ou "arquivo.md: nota"
        if not re.search(r"\s", trecho.strip()):
            if simples:
                achados.append(simples.group(0))
                fim = simples.end()
            continue
        fecha = _FECHA.get(texto[pos - 1]) if pos else None
        if fecha:
            ate = texto.find(fecha, pos, pos + MAX_TRECHO)
            if ate > 0 and _INTEIRO.fullmatch(texto, pos, ate):
                achados.append(texto[pos:ate])
                fim = ate
                continue
        if pastas is None:
            pastas = _pastas()
            padroes = [_padrao_pasta(pasta) for pasta in pastas]
        escolhido = ""
        cortes = [item.end() for item in _FIM_EXT.finditer(trecho)][-MAX_TENTATIVAS:]
        for corte in reversed(cortes):
            if consultas >= MAX_CONSULTAS:
                break
            candidato = trecho[:corte]
            if re.search(r"\s", candidato):
                consultas += 1
                if _existe(candidato, pastas):
                    escolhido = candidato
                    break
        if not escolhido:
            for padrao in padroes:
                achado = padrao.match(texto, pos)
                if achado:
                    escolhido = achado.group(0)
                    break
        if not escolhido and simples and not _corta_pasta(simples.group(0), pastas):
            escolhido = simples.group(0)
        if escolhido:
            achados.append(escolhido)
            fim = pos + len(escolhido)
    return achados


def _corta_pasta(caminho: str, pastas: list[Path]) -> bool:
    """ "C:\\Users\\joao.silva" cortado de "C:\\Users\\joao.silva junior\\...": é pedaço da pasta, não arquivo."""
    alvo = os.path.normcase(caminho)
    return any(os.path.normcase(str(pasta)).startswith(alvo + " ") for pasta in pastas)
