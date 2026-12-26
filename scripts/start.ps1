$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonPath = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw 'Project Python is missing. Follow docs/04-start.md to create .venv first.'
}
Push-Location -LiteralPath $projectRoot
try {
    & $pythonPath -m app
    $appExitCode = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $appExitCode
