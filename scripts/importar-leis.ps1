# Clona o acervo ctresb/leis (só os Markdown das normas) em data/leis e gera data/leis.duckdb.
# Uso: powershell -ExecutionPolicy Bypass -File .\scripts\importar-leis.ps1 [-SemClone]
param([switch]$SemClone)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root
$python = Join-Path $root '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Rode scripts/start.ps1 uma vez para criar o ambiente Python.' }
$leis = Join-Path $root 'data/leis'
$tops = 'federal', 'estaduais', 'municipais', 'reguladores', 'jurisprudencia', 'tratados'
# O acervo tem um arquivo com aspas no nome, inválido no Windows; ele fica fora do checkout.
$pathspec = @(':(glob)constituicao.md') + ($tops | ForEach-Object { ":(glob)$_/**/*.md" }) +
    @(':(exclude,glob)**/_*/**', ':(exclude,glob)estaduais/ES/leis-ordinarias/1985/lei-3737-1985-idES-245.?.md')

function Invoke-Git { git -c core.longpaths=true -C $leis @args; if ($LASTEXITCODE -ne 0) { throw "git $args falhou." } }

if (-not $SemClone -and -not (Test-Path -LiteralPath (Join-Path $leis '.git'))) {
    git -c core.longpaths=true clone --filter=blob:none --no-checkout --depth 1 https://github.com/ctresb/leis.git $leis
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao clonar ctresb/leis.' }
    Invoke-Git config core.longpaths true
    Invoke-Git sparse-checkout init --no-cone
    $patterns = @('/constituicao.md') + ($tops | ForEach-Object { "/$_/**/*.md" }) + @('!**/_*/**')
    Set-Content -LiteralPath (Join-Path $leis '.git/info/sparse-checkout') -Value $patterns -Encoding ascii
    Write-Host 'Baixando o conteúdo das normas (alguns GB)...'
    Invoke-Git backfill --sparse --min-batch-size=50000
    # O backfill pode deixar blobs para trás; busca o restante num único pedido.
    $env:GIT_NO_LAZY_FETCH = '1'
    $blobs = git -C $leis ls-tree -r HEAD -- @pathspec | ForEach-Object { ($_ -split '\s+')[2] }
    $missing = $blobs | git -C $leis cat-file --batch-check='%(objectname) %(objecttype)' |
        Where-Object { $_ -like '* missing' } | ForEach-Object { ($_ -split ' ')[0] }
    Remove-Item Env:GIT_NO_LAZY_FETCH
    if ($missing) {
        $missing | git -C $leis -c fetch.negotiationAlgorithm=noop fetch origin --no-tags --no-write-fetch-head --filter=blob:none --stdin
        if ($LASTEXITCODE -ne 0) { throw 'Falha ao baixar o conteúdo restante.' }
    }
    Write-Host 'Gravando os arquivos em data/leis (pode levar dezenas de minutos)...'
    Invoke-Git checkout HEAD -- @pathspec
}
& $python -m backend.app.corpus_build --source $leis
if ($LASTEXITCODE -ne 0) { throw 'Falha ao gerar data/leis.duckdb.' }
