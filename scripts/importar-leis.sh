#!/usr/bin/env sh
# Clona o acervo ctresb/leis (só os Markdown das normas) em data/leis e gera data/leis.duckdb.
# Uso: sh scripts/importar-leis.sh [--sem-clone]
set -eu
cd "$(dirname "$0")/.."
[ -x .venv/bin/python ] || { echo 'Rode scripts/start.sh uma vez para criar o ambiente Python.'; exit 1; }
leis=data/leis
set -- "${1:-}"
if [ "$1" != "--sem-clone" ] && [ ! -d "$leis/.git" ]; then
    git clone --filter=blob:none --no-checkout --depth 1 https://github.com/ctresb/leis.git "$leis"
    git -C "$leis" sparse-checkout init --no-cone
    cat > "$leis/.git/info/sparse-checkout" <<'EOF'
/constituicao.md
/federal/**/*.md
/estaduais/**/*.md
/municipais/**/*.md
/reguladores/**/*.md
/jurisprudencia/**/*.md
/tratados/**/*.md
!**/_*/**
EOF
    echo 'Baixando o conteúdo das normas (alguns GB)...'
    git -C "$leis" backfill --sparse --min-batch-size=50000
    # O backfill pode deixar blobs para trás; busca o restante num único pedido.
    git -C "$leis" ls-tree -r HEAD -- ':(glob)constituicao.md' ':(glob)*/**/*.md' ':(exclude,glob)**/_*/**' \
        | awk '{print $3}' \
        | GIT_NO_LAZY_FETCH=1 git -C "$leis" cat-file --batch-check='%(objectname) %(objecttype)' \
        | awk '$2 == "missing" {print $1}' > "$leis/.git/faltantes.txt"
    if [ -s "$leis/.git/faltantes.txt" ]; then
        git -C "$leis" -c fetch.negotiationAlgorithm=noop fetch origin --no-tags --no-write-fetch-head \
            --filter=blob:none --stdin < "$leis/.git/faltantes.txt"
    fi
    echo 'Gravando os arquivos em data/leis...'
    git -C "$leis" checkout HEAD -- ':(glob)constituicao.md' ':(glob)federal/**/*.md' ':(glob)estaduais/**/*.md' \
        ':(glob)municipais/**/*.md' ':(glob)reguladores/**/*.md' ':(glob)jurisprudencia/**/*.md' \
        ':(glob)tratados/**/*.md' ':(exclude,glob)**/_*/**'
fi
.venv/bin/python -m backend.app.corpus_build --source "$leis"
