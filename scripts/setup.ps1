$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
if (-not (Test-Path -LiteralPath '.venv/Scripts/python.exe')) {
    uv venv --python 3.12 .venv
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
uv pip sync --python '.venv/Scripts/python.exe' requirements.lock
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& '.venv/Scripts/python.exe' -m scripts.local_mysql provision
exit $LASTEXITCODE
