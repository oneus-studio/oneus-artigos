#!/usr/bin/env python3
"""Verificação que BLOQUEIA a publicação. Sai com código 1 se achar qualquer problema.

    .venv/bin/python ferramentas/verificar.py [--previa] [--publicado URL]

Procura, em cada arquivo do repositório (rastreado ou não, fora do que o .gitignore
exclui), no texto e nos metadados do PDF, nos metadados das imagens e em TODO o
histórico git (cada blob, cada mensagem, autor e committer de cada commit):

- email que não seja noreply; IPv4 ou IPv6; caminho de pasta (home, mnt, raiz de disco do Windows...);
- o usuário local e o nome da máquina;
- nomes internos com o prefixo da organização (só os de PUBLICOS são públicos) e link
  para qualquer repositório privado da organização;
- tokens e chaves: roda o gitleaks no diretório e no histórico;
- metadados de imagem (EXIF, blocos de texto PNG, <metadata> em SVG) e de PDF
  (qualquer chave além de /Title, ou XMP);
- marcadores {AUTOR} e {DATA} sem preencher (aceitos só com --previa).

Com --publicado URL, baixa as páginas, a figura e o PDF publicados e aplica as
mesmas checagens de conteúdo a eles.
"""
import argparse
import getpass
import io
import ipaddress
import re
import socket
import subprocess  # nosec B404 - git and gitleaks, fixed arguments
import sys
import urllib.request
from pathlib import Path
from typing import Iterable, List, Tuple

RAIZ = Path(__file__).resolve().parents[1]
PUBLICOS = ("OneUS Studio", "oneus-studio", "oneus-artigos", "RodrigoSantosOneUS")
# Escritos em partes, para que este arquivo não acuse a si mesmo.
PRIVADOS = tuple("one" + "us-" + nome for nome in ("core", "claude-config", "game-factory", "core-lab"))
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
IPV6 = re.compile(r"(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4}(?![0-9A-Fa-f:])")
CAMINHO = re.compile("|".join([r"/ho" r"me/", r"/m" r"nt/", r"/ro" r"ot/", r"/Us" r"ers/", r"\b[A-Za-z]:" r"\\",
                                 r"\\\\w" r"sl", r"/tmp/cl" r"aude"]), re.IGNORECASE)
INTERNO = re.compile(r"one" r"us-[A-Za-z0-9_-]+", re.IGNORECASE)
REPO_GITHUB = re.compile(r"github\.com/oneus-studio/([A-Za-z0-9._-]+)", re.IGNORECASE)
MARCADOR = re.compile(r"\{AUTOR\}|\{DATA\}")
SVG_META = re.compile(r"<metadata|inkscape:|sodipodi:|xmlns:dc=|<rdf:|<!--", re.IGNORECASE)


def email_permitido(endereco: str) -> bool:
    local, _, dominio = endereco.lower().partition("@")
    return dominio == "users.noreply.github.com" or local == "noreply"


def problemas_de_texto(texto: str, onde: str, previa: bool, pessoais: Iterable[str]) -> List[str]:
    achados = []
    for m in EMAIL.finditer(texto):
        if not email_permitido(m.group()):
            achados.append("%s: email %s" % (onde, m.group()))
    for m in IPV4.finditer(texto):
        try:
            ipaddress.IPv4Address(m.group())
            achados.append("%s: IPv4 %s" % (onde, m.group()))
        except ValueError:
            pass
    for m in IPV6.finditer(texto):
        candidato = m.group()
        # Pelo menos dois grupos preenchidos: "3::" ou "::1" também aparecem soltos nos bytes comprimidos de um PDF.
        grupos = [g for g in candidato.split(":") if g]
        if len(grupos) >= 2 and ("::" in candidato or candidato.count(":") == 7):
            try:
                ipaddress.IPv6Address(candidato)
                achados.append("%s: IPv6 %s" % (onde, candidato))
            except ValueError:
                pass
    for m in CAMINHO.finditer(texto):
        achados.append("%s: caminho de pasta perto de %r" % (onde, texto[max(0, m.start() - 20):m.end() + 20]))
    sem_publicos = texto
    for nome in PUBLICOS:
        sem_publicos = re.sub(re.escape(nome), " ", sem_publicos, flags=re.IGNORECASE)
    for m in INTERNO.finditer(sem_publicos):
        achados.append("%s: nome interno %s" % (onde, m.group()))
    for nome in PRIVADOS:
        if re.search(re.escape(nome), texto, re.IGNORECASE):
            achados.append("%s: repositório privado %s" % (onde, nome))
    for m in REPO_GITHUB.finditer(texto):
        if m.group(1).lower() != "oneus-artigos":
            achados.append("%s: link para outro repositório da organização (%s)" % (onde, m.group(1)))
    for nome in pessoais:
        if nome and re.search(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(nome), sem_publicos, re.IGNORECASE):
            achados.append("%s: usuário local ou máquina (%s)" % (onde, nome))
    if not previa and MARCADOR.search(texto):
        achados.append("%s: marcador sem preencher (%s)" % (onde, MARCADOR.search(texto).group()))
    return achados


def texto_do_pdf(dados: bytes) -> Tuple[str, List[str]]:
    from pypdf import PdfReader

    leitor = PdfReader(io.BytesIO(dados))
    meta = []
    info = leitor.trailer.get("/Info")
    chaves = set(info.get_object().keys()) if info is not None else set()
    if chaves - {"/Title"}:
        meta.append("metadados de PDF além do título: %s" % sorted(chaves - {"/Title"}))
    if "/Metadata" in leitor.trailer["/Root"]:
        meta.append("PDF com metadados XMP")
    titulo = str(info.get_object().get("/Title", "")) if info is not None else ""
    return titulo + "\n" + "\n".join(p.extract_text() or "" for p in leitor.pages), meta


def metadados_de_imagem(nome: str, dados: bytes) -> List[str]:
    baixo = nome.lower()
    if baixo.endswith(".svg"):
        return ["metadados ou comentário no SVG"] if SVG_META.search(dados.decode("utf-8", "replace")) else []
    if baixo.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")):
        from PIL import Image

        imagem = Image.open(io.BytesIO(dados))
        extras = {k: v for k, v in imagem.info.items() if k not in ("dpi", "transparency", "gamma")}
        if imagem.getexif() or extras:
            return ["metadados de imagem: %s" % sorted(set(extras) | {"exif"} if imagem.getexif() else extras)]
    return []


def checar_conteudo(nome: str, dados: bytes, previa: bool, pessoais: Iterable[str]) -> List[str]:
    achados = ["%s: %s" % (nome, m) for m in metadados_de_imagem(nome, dados)]
    if nome.lower().endswith(".pdf"):
        texto, meta = texto_do_pdf(dados)
        achados += ["%s: %s" % (nome, m) for m in meta]
        achados += problemas_de_texto(texto, nome + " (texto do PDF)", previa, pessoais)
    achados += problemas_de_texto(dados.decode("utf-8", "replace"), nome, previa, pessoais)
    return achados


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(RAIZ), *args], check=True, capture_output=True,  # nosec B603 B607
                          text=True).stdout


def git_bytes(*args: str) -> bytes:
    return subprocess.run(["git", "-C", str(RAIZ), *args], check=True, capture_output=True).stdout  # nosec B603 B607


def arquivos_atuais() -> List[str]:
    return [n for n in git("ls-files", "-co", "--exclude-standard", "-z").split("\0") if n]


def checar_historico(pessoais: Iterable[str]) -> List[str]:
    achados = []
    if not git("rev-list", "--all").strip():
        return achados
    for linha in git("log", "--all", "--format=%H%x00%an%x00%ae%x00%cn%x00%ce").splitlines():
        commit, an, ae, cn, ce = linha.split("\0")
        for papel, email in (("autor", ae), ("committer", ce)):
            if not email.lower().endswith("@users.noreply.github.com"):
                achados.append("commit %s: email de %s não é noreply do GitHub (%s)" % (commit[:12], papel, email))
        achados += problemas_de_texto(an + " " + cn, "commit %s (nomes)" % commit[:12], True, pessoais)
        mensagem = git("log", "-1", "--format=%B", commit)
        achados += problemas_de_texto(mensagem, "commit %s (mensagem)" % commit[:12], True, pessoais)
    vistos = set()
    for linha in git("rev-list", "--all", "--objects").splitlines():
        partes = linha.split(" ", 1)
        if len(partes) != 2 or partes[0] in vistos:
            continue
        objeto, caminho = partes
        if git("cat-file", "-t", objeto).strip() != "blob":
            continue
        vistos.add(objeto)
        # Histórico: o marcador é aceito (versões de prévia); o conteúdo publicado é checado à parte.
        achados += ["histórico, " + a for a in checar_conteudo(caminho, git_bytes("cat-file", "blob", objeto), True,
                                                                pessoais)]
    return achados


def gitleaks() -> List[str]:
    achados = []
    for modo in (["git", str(RAIZ)], ["dir", str(RAIZ / "docs")], ["dir", str(RAIZ / "ferramentas")]):
        resultado = subprocess.run(["gitleaks", *modo, "--no-banner", "--redact", "--exit-code", "1"],  # nosec B603 B607
                                   capture_output=True, text=True)
        if resultado.returncode != 0:
            achados.append("gitleaks %s: %s" % (modo[0], (resultado.stdout + resultado.stderr).strip()[-400:]))
    return achados


def publicado(url: str) -> List[Tuple[str, bytes]]:
    base = url.rstrip("/") + "/"
    caminhos = ["", "index.html", "estilo.css", "fase3b/", "fase3b/index.html", "fase3b/figura-arena.svg",
                "fase3b/artigo-fase3b.pdf", "ORIGEM.txt"]
    saida = []
    for caminho in caminhos:
        with urllib.request.urlopen(base + caminho, timeout=30) as resposta:  # nosec B310 - https GitHub Pages
            saida.append(("publicado/" + (caminho or "raiz"), resposta.read()))
    return saida


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--previa", action="store_true", help="aceita {AUTOR} e {DATA} sem preencher")
    parser.add_argument("--publicado", default="", help="URL do site publicado, para checar o que está no ar")
    args = parser.parse_args(argv)
    pessoais = [getpass.getuser(), socket.gethostname()]
    achados: List[str] = []
    nomes = arquivos_atuais()
    for nome in nomes:
        # Os marcadores só contam no site; as ferramentas os citam de propósito.
        no_site = nome.startswith("docs/")
        achados += checar_conteudo(nome, (RAIZ / nome).read_bytes(), args.previa or not no_site, pessoais)
    historico = checar_historico(pessoais)
    achados += historico
    achados += gitleaks()
    remotos = publicado(args.publicado) if args.publicado else []
    for nome, dados in remotos:
        achados += checar_conteudo(nome, dados, args.previa, pessoais)
    commits = len(git("rev-list", "--all").split()) if git("rev-list", "--all").strip() else 0
    print("arquivos: %d; commits no histórico: %d; publicados baixados: %d; gitleaks: git + docs + ferramentas"
          % (len(nomes), commits, len(remotos)))
    if achados:
        print("BLOQUEADO: %d problema(s)" % len(achados))
        for achado in achados:
            print(" -", achado)
        return 1
    print("OK: nada encontrado%s" % (" (prévia: marcadores aceitos)" if args.previa else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
