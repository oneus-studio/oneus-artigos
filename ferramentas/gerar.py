#!/usr/bin/env python3
"""Gera o site estático e o PDF a partir do Markdown da main do repositório de origem.

    .venv/bin/python ferramentas/gerar.py --origem <checkout do repositório de origem> \
        [--autor "Nome"] [--data "AAAA-MM-DD"]

Lê o artigo e a figura com `git show <ref>:<caminho>` (nunca a árvore de trabalho) e
registra o hash do commit de origem em docs/ORIGEM.txt e no rodapé das páginas.
Sem --autor e --data, os marcadores {AUTOR} e {DATA} ficam no texto: serve só para
pré-visualização, e a verificação de publicação recusa o resultado.
Sem rede, sem JavaScript, sem fontes, imagens ou scripts de terceiros.
"""
import argparse
import html
import re
import shutil
import subprocess  # nosec B404 - only git show / rev-parse, fixed arguments
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
SAIDA = RAIZ / "docs"
FERRAMENTAS = RAIZ / "ferramentas"
REF = "main"
ARTIGO = "docs/publicacao/artigo-fase3b-externo.md"
FIGURA = "docs/publicacao/figura-arena.svg"
PASTA = "fase3b"
PDF = "artigo-fase3b.pdf"
REPOSITORIO_PUBLICO = "https://github.com/oneus-studio/oneus-artigos"
# Em <meta>, frame-ancestors é ignorado pelos navegadores; o GitHub Pages não permite cabeçalhos próprios.
CSP = "default-src 'none'; style-src 'self'; img-src 'self'; base-uri 'none'; form-action 'none'"


def git_show(origem: Path, caminho: str) -> bytes:
    return subprocess.run(["git", "-C", str(origem), "show", "%s:%s" % (REF, caminho)],  # nosec B603 B607
                          check=True, capture_output=True).stdout


def commit_de_origem(origem: Path) -> str:
    return subprocess.run(["git", "-C", str(origem), "rev-parse", REF],  # nosec B603 B607
                          check=True, capture_output=True, text=True).stdout.strip()


def preencher(texto: str, autor: str, data: str) -> str:
    if autor:
        texto = texto.replace("{AUTOR}", autor)
    if data:
        texto = texto.replace("{DATA}", data)
    return texto


def markdown_para_html(texto: str) -> str:
    from markdown_it import MarkdownIt

    corpo = MarkdownIt("commonmark", {"html": False}).enable("table").render(texto)
    # Legenda: um parágrafo só em itálico que começa com "Figura".
    corpo = re.sub(r"<p><em>(Figura \d+\..*?)</em></p>", r'<p class="legenda"><em>\1</em></p>', corpo)
    corpo = corpo.replace("<table>", '<div class="tabela"><table>').replace("</table>", "</table></div>")
    # Links externos: sem referer, sem acesso à janela de origem.
    corpo = re.sub(r'<a href="(https?://[^"]+)">', r'<a href="\1" rel="noopener noreferrer">', corpo)
    return corpo


def titulo(texto: str) -> str:
    return re.search(r"^# (.+)$", texto, re.M).group(1).strip()


def pagina(titulo_pagina: str, corpo: str, raiz: str, rodape: str) -> str:
    return """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{csp}">
<meta name="referrer" content="no-referrer">
<title>{titulo}</title>
<link rel="stylesheet" href="{raiz}estilo.css">
</head>
<body>
<header class="topo"><a href="{raiz}index.html">OneUS Studio · artigos</a></header>
<main>
{corpo}
</main>
<footer>{rodape}</footer>
</body>
</html>
""".format(csp=CSP, titulo=html.escape(titulo_pagina), raiz=raiz, corpo=corpo, rodape=rodape)


def rodape(commit: str) -> str:
    return ("Texto sob a licença "
            '<a href="https://creativecommons.org/licenses/by/4.0/deed.pt-br" rel="noopener noreferrer">CC BY 4.0</a>. '
            'Correções: <a href="%s/issues" rel="noopener noreferrer">issues do repositório público</a>. '
            "Gerado a partir do commit <code>%s</code> do repositório de origem." % (REPOSITORIO_PUBLICO, commit[:12]))


def gerar(origem: Path, autor: str, data: str) -> dict:
    commit = commit_de_origem(origem)
    texto = preencher(git_show(origem, ARTIGO).decode("utf-8"), autor, data)
    figura = git_show(origem, FIGURA)
    nome = titulo(texto)
    if SAIDA.exists():
        shutil.rmtree(SAIDA)
    (SAIDA / PASTA).mkdir(parents=True)
    (SAIDA / ".nojekyll").write_text("", encoding="utf-8")
    shutil.copyfile(FERRAMENTAS / "estilo.css", SAIDA / "estilo.css")
    (SAIDA / PASTA / "figura-arena.svg").write_bytes(figura)

    corpo = markdown_para_html(texto)
    botao = '<p class="acoes"><a class="botao" href="%s" download>Baixar PDF</a></p>\n' % PDF
    corpo_web = corpo.replace("</h1>\n", "</h1>\n" + botao, 1)
    (SAIDA / PASTA / "index.html").write_text(pagina(nome, corpo_web, "../", rodape(commit)), encoding="utf-8")

    autoria = html.escape(autor) if autor else "{AUTOR}"
    inicio = """<h1>OneUS Studio · artigos</h1>
<p>Artigos técnicos de {autoria} e da OneUS Studio, em português.</p>
<ul class="lista">
<li><a href="{pasta}/index.html">{nome}</a> <span class="data">{data}</span><br>
<a href="{pasta}/{pdf}" download>PDF</a></li>
</ul>
""".format(autoria=autoria, pasta=PASTA, nome=html.escape(nome), data=html.escape(data or "{DATA}"), pdf=PDF)
    (SAIDA / "index.html").write_text(pagina("OneUS Studio · artigos", inicio, "", rodape(commit)), encoding="utf-8")

    gerar_pdf(corpo, nome, SAIDA / PASTA)
    (SAIDA / "ORIGEM.txt").write_text("commit de origem: %s\nartigo: %s\nfigura: %s\n" % (commit, ARTIGO.split("/")[-1],
                                                                                      FIGURA.split("/")[-1]),
                                      encoding="utf-8")
    return {"commit": commit, "titulo": nome}


def gerar_pdf(corpo: str, nome: str, pasta: Path) -> None:
    from weasyprint import CSS, HTML

    documento = '<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><title>%s</title></head><body>%s</body></html>' % (
        html.escape(nome), corpo)
    bruto = pasta / (PDF + ".tmp")
    HTML(string=documento, base_url=str(pasta)).write_pdf(
        bruto, stylesheets=[CSS(filename=str(FERRAMENTAS / "impressao.css"))])
    limpar_metadados(bruto, pasta / PDF, nome)
    bruto.unlink()


def limpar_metadados(entrada: Path, saida: Path, nome: str) -> None:
    """Só o título fica no dicionário Info; sem XMP, Author, Creator, Producer nem datas."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import NameObject, TextStringObject, DictionaryObject

    writer = PdfWriter(clone_from=PdfReader(str(entrada)))
    info = DictionaryObject({NameObject("/Title"): TextStringObject(nome)})
    writer._info = writer._add_object(info)  # replaces the Info dictionary, Producer included
    root = writer._root_object
    if "/Metadata" in root:
        del root["/Metadata"]
    with open(saida, "wb") as handle:
        writer.write(handle)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--origem", type=Path, required=True)
    parser.add_argument("--autor", default="")
    parser.add_argument("--data", default="")
    args = parser.parse_args(argv)
    feito = gerar(args.origem, args.autor.strip(), args.data.strip())
    print("gerado a partir de %s: %s" % (feito["commit"], feito["titulo"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
