# OneUS Studio · artigos

Artigos técnicos da OneUS Studio, em português, publicados com o GitHub Pages a partir de `docs/`.

- Licença dos artigos e das figuras: CC BY 4.0 (veja `LICENSE.md`).
- Correções: abra uma issue neste repositório.
- O site é estático: sem JavaScript, sem fontes, scripts ou imagens de terceiros, sem cookies,
  analytics ou formulários.

## Como é gerado

`ferramentas/gerar.py` lê o Markdown e a figura do repositório de origem (`git show main:...`),
gera o HTML e o PDF e grava o commit de origem em `docs/ORIGEM.txt`. `ferramentas/verificar.py`
bloqueia a publicação se achar dados pessoais, nomes internos, caminhos, IPs, tokens ou
metadados no site, no PDF ou no histórico.

Dependências, instaladas só com os hashes de `ferramentas/requirements.txt`:

    python3 -m venv .venv
    .venv/bin/python -m pip install --require-hashes -r ferramentas/requirements.txt
