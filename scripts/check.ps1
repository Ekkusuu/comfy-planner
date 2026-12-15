# Runs the same checks as .github/workflows/check.yml: the Python tests, then the UI build.
# Run it before pushing:
#   scripts\check.ps1            everything
#   scripts\check.ps1 -NoUi      the tests only
#   scripts\check.ps1 -k gpu     extra arguments go to pytest
# Needs uv and Node.js 22. Nothing here uses ComfyUI, the GPU or a language model.

param(
    [switch]$NoUi,
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$PytestArgs
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    Write-Host '== Tests' -ForegroundColor Cyan
    uv run pytest -q @PytestArgs
    if ($LASTEXITCODE -ne 0) { throw 'The tests failed.' }

    if (-not $NoUi) {
        Write-Host '== UI build' -ForegroundColor Cyan
        Push-Location ui
        try {
            if (-not (Test-Path node_modules)) {
                npm ci
                if ($LASTEXITCODE -ne 0) { throw 'npm ci failed.' }
            }
            npm run build
            if ($LASTEXITCODE -ne 0) { throw 'The UI build failed.' }
        } finally { Pop-Location }
    }

    Write-Host '== All checks passed' -ForegroundColor Green
} finally { Pop-Location }
