param(
    [string]$Python = "python",
    [switch]$BuildUI
)
$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $projectRoot
try {
    if ($BuildUI) {
        Push-Location -LiteralPath (Join-Path $projectRoot "web")
        try {
            & npm.cmd run build
            if ($LASTEXITCODE -ne 0) { throw "Web UI build failed" }
        } finally { Pop-Location }
    }
    if (-not (Test-Path -LiteralPath (Join-Path $projectRoot "web\dist\client\index.html"))) {
        throw "Build the Web UI first: cd web, npm install, npm run build"
    }
    & $Python -m app.server
    if ($LASTEXITCODE -ne 0) { throw "Server exited with code $LASTEXITCODE" }
} finally { Pop-Location }

