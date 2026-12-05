$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root
# Data do cenário da demonstração. Outra data pode ser definida em LEXGRAPH_DATE antes de iniciar.
if (-not $env:LEXGRAPH_DATE) { $env:LEXGRAPH_DATE = '2026-12-05' }
$python = Join-Path $root '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao criar o ambiente Python.' }
    & $python -m pip install -r backend/requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao instalar dependências Python.' }
}
& $python -c "import importlib.util, sys; sys.exit(any(importlib.util.find_spec(m) is None for m in ('duckdb', 'pypdf')))"
if ($LASTEXITCODE -ne 0) {
    & $python -m pip install -r backend/requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao instalar dependências Python.' }
}
if (-not (Test-Path -LiteralPath 'frontend/node_modules/.bin/vite.cmd')) {
    npm ci --prefix frontend
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao instalar dependências do frontend.' }
}
$backend = Start-Process -FilePath $python -ArgumentList '-m','uvicorn','backend.app.main:app','--host','127.0.0.1','--port','8000' -WorkingDirectory $root -WindowStyle Hidden -PassThru
try {
    Write-Host 'Frontend em http://127.0.0.1:5173 e Swagger em http://127.0.0.1:8000/docs'
    npm run dev --prefix frontend
} finally {
    if (-not $backend.HasExited) { Stop-Process -Id $backend.Id }
}

