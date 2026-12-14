param(
    [string]$BindAddress = '192.168.89.20',
    [int]$Port = 8000,
    [switch]$AllowRunningService,
    [string]$OutFile = ''
)
$ErrorActionPreference = 'Stop'
$voiceProjectRoot = Split-Path $PSScriptRoot -Parent
$voicePython = Join-Path $voiceProjectRoot 'server\.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $voicePython)) { throw 'Install the server Python environment first (see docs/06-deployment-ops.md).' }

# A running API on the same host would contaminate timings on a shared CPU.
$listener = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue |
    Where-Object { $_.LocalAddress -eq $BindAddress -or $_.LocalAddress -eq '0.0.0.0' }
if ($listener -and -not $AllowRunningService) {
    throw "API is listening on $BindAddress`:$Port. Stop it first for a clean benchmark, or pass -AllowRunningService."
}

if (-not $OutFile) { $OutFile = Join-Path $voiceProjectRoot 'benchmark-results\xeon-phase2.json' }

Push-Location $voiceProjectRoot
try {
    Write-Host '== manage.py status (preflight; loads no model) =='
    & $voicePython server\manage.py status
    $statusExit = $LASTEXITCODE
    if ($statusExit -ne 0) {
        Write-Warning "status reported configuration errors (exit $statusExit). The focused matrix uses explicit cpu configs and records GPU as skipped when CUDA is unusable."
    }

    Write-Host '== Phase 2 focused matrix (screening -> finalists -> sensitivity -> concurrency) =='
    & $voicePython tools\benchmark.py --matrix focused --out $OutFile
    if ($LASTEXITCODE -ne 0) { throw "benchmark.py failed with exit code $LASTEXITCODE" }

    Write-Host ''
    Write-Host "Done. Results:"
    Write-Host "  $OutFile"
    Write-Host '  benchmark-results\xeon-phase2.csv'
    Write-Host '  benchmark-results\xeon-phase2.md'
    Write-Host 'Restart the API afterwards, e.g.:'
    Write-Host "  powershell -ExecutionPolicy Bypass -File tools\start_network_api.ps1 -BindAddress $BindAddress -Port $Port"
}
finally {
    Pop-Location
}
