# Publica data/leis.duckdb como anexo da release "acervo" do GitHub. É de lá que deploy/ec2/deploy.sh baixa o acervo na EC2.
# Rode uma vez, na máquina que tem o banco gerado (scripts/importar-leis), e de novo só quando o acervo for reconstruído.
#
#   powershell -ExecutionPolicy Bypass -File .\deploy\ec2\publicar-acervo.ps1
#
# Requer o GitHub CLI (gh) autenticado com permissão de escrita no repositório.
param(
    [string]$Repositorio = 'LucasAlexSant/hacka-direito',
    [string]$Banco = 'data\leis.duckdb'
)
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..\..')

if (-not (Test-Path $Banco)) { throw "Banco não encontrado em $Banco. Gere-o com scripts\importar-leis.ps1." }
if (-not (Get-Command gh -ErrorAction SilentlyContinue)) { throw 'Instale o GitHub CLI (winget install GitHub.cli) e rode gh auth login.' }
if (Test-Path "$Banco.wal") { throw "Há um $Banco.wal pendente: pare o backend (ele fecha o banco) e rode de novo." }

$pacote = Join-Path $env:TEMP 'leis.duckdb.tar.gz'
$tamanho = [math]::Round((Get-Item $Banco).Length / 1MB)
Write-Host "Compactando $Banco ($tamanho MB)..."
& "$env:SystemRoot\System32\tar.exe" -czf $pacote -C (Split-Path $Banco) (Split-Path $Banco -Leaf)
if ($LASTEXITCODE -ne 0) { throw 'Falha ao compactar o banco.' }

gh release view acervo --repo $Repositorio *> $null
if ($LASTEXITCODE -ne 0) {
    gh release create acervo --repo $Repositorio --latest=false --title 'Acervo normativo (DuckDB)' `
        --notes 'Banco data/leis.duckdb gerado de ctresb/leis. Baixado por deploy/ec2/deploy.sh.'
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao criar a release acervo.' }
}
$enviado = [math]::Round((Get-Item $pacote).Length / 1MB)
Write-Host "Enviando $enviado MB para a release acervo de $Repositorio..."
gh release upload acervo $pacote --repo $Repositorio --clobber
if ($LASTEXITCODE -ne 0) { throw 'Falha no envio.' }
Remove-Item $pacote
Write-Host "Pronto: https://github.com/$Repositorio/releases/download/acervo/leis.duckdb.tar.gz"
