$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$python = Join-Path (Get-Location) '.venv/Scripts/python.exe'
& $python -m scripts.local_mysql start
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $python -m scripts.backup dump
exit $LASTEXITCODE
