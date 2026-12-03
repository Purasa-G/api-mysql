$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$python = Join-Path (Get-Location) '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Run scripts/setup.ps1 first.' }
& $python -m scripts.local_mysql start
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $python -m scripts.serve
exit $LASTEXITCODE
