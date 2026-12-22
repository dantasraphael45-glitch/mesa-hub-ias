"""Exportação de respostas sem dependências externas."""
import base64
import io
import re
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

_MIME = {
    "txt": "text/plain;charset=utf-8",
    "md": "text/markdown;charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


_LIMITE = 2_000_000  # Mesmo teto em bytes do corpo JSON da Mesa.
_MARCAS = re.compile(r"(`[^`]+`|\*\*[^*]+\*\*|__[^_]+__)")
_FONTE_CODIGO = '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/>'


def _trecho(texto, negrito=False, codigo=False, tamanho=None):
    estilo = _FONTE_CODIGO if codigo else ""
    if negrito:
        estilo += "<w:b/>"
    if tamanho:
        estilo += f'<w:sz w:val="{tamanho}"/>'
    valor = escape(texto).replace("\t", '</w:t><w:tab/><w:t xml:space="preserve">')
    return f'<w:r><w:rPr>{estilo}</w:rPr><w:t xml:space="preserve">{valor}</w:t></w:r>'


def _paragrafo(linha, *, codigo=False, titulo=0, lista=False, cabecalho=False):
    if codigo:
        return ('<w:p><w:pPr><w:shd w:fill="F2F4F7"/><w:spacing w:after="0"/></w:pPr>'
                + _trecho(linha, codigo=True) + '</w:p>')
    props = ""
    tamanho = None
    if titulo:
        tamanho = (36, 32, 28, 26, 24, 22)[titulo - 1]
        props = (f'<w:keepNext/><w:spacing w:before="240" w:after="100"/>'
                 f'<w:outlineLvl w:val="{titulo - 1}"/>')
    if lista:
        props = '<w:ind w:left="720" w:hanging="360"/>'
    partes = [f"<w:p><w:pPr>{props}</w:pPr>"]
    for i, trecho in enumerate(_MARCAS.split(linha)):
        if not trecho:
            continue
        marcado = i % 2 == 1
        mono = marcado and trecho.startswith("`")
        if marcado:
            trecho = trecho[1:-1] if mono else trecho[2:-2]
        partes.append(_trecho(trecho, titulo or cabecalho or (marcado and not mono), mono, tamanho))
    return "".join(partes) + "</w:p>"


def _celulas(linha):
    return [c.strip() for c in linha.strip().strip("|").split("|")]


def _tabela(linhas, inicio):
    if inicio + 1 >= len(linhas) or "|" not in linhas[inicio] or "|" not in linhas[inicio + 1]:
        return None
    separadores = _celulas(linhas[inicio + 1])
    if not 1 <= len(separadores) <= 63 or not all(re.fullmatch(r":?-{2,}:?", c) for c in separadores):
        return None
    if len(_celulas(linhas[inicio])) != len(separadores):
        return None
    bordas = "".join(f'<w:{lado} w:val="single" w:sz="4" w:color="CBD5E1"/>'
                     for lado in ("top", "left", "bottom", "right", "insideH", "insideV"))
    grade = '<w:gridCol/>' * len(separadores)
    xml = [f'<w:tbl><w:tblPr><w:tblBorders>{bordas}</w:tblBorders></w:tblPr><w:tblGrid>{grade}</w:tblGrid>']
    i = inicio
    while i < len(linhas) and "|" in linhas[i]:
        celulas = _celulas(linhas[i])
        if len(celulas) != len(separadores):
            break
        xml.append("<w:tr>")
        for celula in celulas:
            xml.append("<w:tc>" + _paragrafo(celula, cabecalho=i == inicio) + "</w:tc>")
        xml.append("</w:tr>")
        i += 2 if i == inicio else 1
    return "".join(xml) + "</w:tbl>", i


def _blocos(texto):
    linhas = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", texto).splitlines()
    cerca = None
    i = 0
    while i < len(linhas):
        linha = linhas[i]
        i += 1
        if cerca:
            if linha.strip() == cerca:
                cerca = None
            else:
                yield _paragrafo(linha, codigo=True)
            continue
        abertura = re.match(r"^\s*(`{3,}|~{3,})", linha)
        if abertura:
            cerca = abertura[1]
            continue
        tabela = _tabela(linhas, i - 1)
        if tabela:
            bloco, i = tabela
            yield bloco
            continue
        titulo = re.match(r"^(#{1,6})\s+(.+)", linha)
        item = re.match(r"^\s*([-*+]|\d+[.)])\s+(.+)", linha)
        if titulo:
            yield _paragrafo(titulo[2], titulo=len(titulo[1]))
        elif item:
            marca = "•" if item[1] in "-*+" else item[1]
            yield _paragrafo(f"{marca}\t{item[2]}", lista=True)
        else:
            yield _paragrafo(linha)


def _docx(texto):
    """Pacote WordprocessingML mínimo. O conteúdo é sempre texto, sem relações externas."""
    buffer = io.BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as pacote:
        pacote.writestr("[Content_Types].xml", (
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '</Types>'
        ))
        pacote.writestr("_rels/.rels", (
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="word/document.xml" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"/>'
            '</Relationships>'
        ))
        with pacote.open("word/document.xml", "w") as doc:
            doc.write(b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>')
            for bloco in _blocos(texto):
                doc.write(bloco.encode())
            doc.write(b'<w:sectPr/></w:body></w:document>')
    return buffer.getvalue()


def exportar(body, pasta=None):
    """Apenas o servidor escolhe a pasta. Nunca sobrescreve arquivos existentes."""
    formato, destino = body.get("formato"), body.get("destino")
    nome, texto = body.get("nome", "resposta"), body.get("texto")
    if not isinstance(formato, str) or formato not in _MIME or destino not in ("baixar", "pasta"):
        raise ValueError("Formato ou destino inválido.")
    if not isinstance(texto, str) or not texto.strip():
        raise ValueError("Não há texto para salvar.")
    if not isinstance(nome, str) or not re.fullmatch(r"[\w -]{1,80}", nome) or not nome.strip():
        raise ValueError("Nome de arquivo inválido.")
    if len(texto) > _LIMITE or len(texto.encode("utf-8")) > _LIMITE:
        raise ValueError("A resposta excede o limite de 2 MB para exportação.")
    nome = nome.strip()
    if re.fullmatch(r"con|prn|aux|nul|(?:com|lpt)[0-9¹²³]", nome, re.I):
        nome = "resposta-" + nome
    dados = _docx(texto) if formato == "docx" else texto.encode("utf-8-sig")
    if destino == "baixar":
        return {"nome": f"{nome}.{formato}", "mime": _MIME[formato],
                "base64": base64.b64encode(dados).decode("ascii")}
    if not pasta:
        raise ValueError("Escolha uma pasta de trabalho primeiro.")
    pasta = Path(pasta)
    if not pasta.is_dir():
        raise ValueError("A pasta escolhida não está disponível.")
    for n in range(1, 1001):
        sufixo = "" if n == 1 else f" ({n})"
        arquivo = pasta / f"{nome}{sufixo}.{formato}"
        try:
            with arquivo.open("xb") as saida:
                saida.write(dados)
        except FileExistsError:
            continue
        except OSError as erro:
            raise ValueError("Não foi possível gravar o arquivo nessa pasta.") from erro
        return {"nome": arquivo.name, "caminho": str(arquivo)}
    raise ValueError("Há muitos arquivos com esse nome.")
