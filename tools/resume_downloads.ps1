#Requires -Version 5.1
<#
.SYNOPSIS
    Resume the interrupted large downloads (Whisper model + CUDA wheels) and install them.

.DESCRIPTION
    Every file is downloaded with `curl -C -`, so an interrupted transfer continues
    from the last byte instead of starting over. Safe to run as many times as needed.

    Model and wheel sizes and SHA-256 digests are checked before installation.
    Failed transfers keep their partial files for the next attempt.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\resume_downloads.ps1
    powershell -ExecutionPolicy Bypass -File tools\resume_downloads.ps1 -ModelOnly
#>
param(
    [switch]$ModelOnly,
    [switch]$WheelsOnly,
    [switch]$NoInstall,
    [ValidateRange(1, 200)]
    [int]$MaxAttempts = 20,
    [string[]]$CurlResolve = @()
)

$ErrorActionPreference = 'Stop'
if ($ModelOnly -and $WheelsOnly) { throw 'Choose either -ModelOnly or -WheelsOnly.' }

$root     = Split-Path -Parent $PSScriptRoot
$modelDir = Join-Path $root 'model-cache\faster-whisper-large-v3'
$wheelDir = Join-Path $env:TEMP 'opencode\wheels'
$venvDir  = Join-Path $root 'server\.venv'

$hfBase = 'https://huggingface.co/Systran/faster-whisper-large-v3/resolve/edaa852ec7e145841d8ffdb056a99866b5f0a478'
$pyBase = 'https://files.pythonhosted.org/packages'

# file name -> url. Small model files are cheap; they may already be complete.
$modelFiles = @(
    @{ name = 'config.json';               url = "$hfBase/config.json"; size = 2394 },
    @{ name = 'preprocessor_config.json';  url = "$hfBase/preprocessor_config.json"; size = 340 },
    @{ name = 'tokenizer.json';            url = "$hfBase/tokenizer.json"; size = 2480617 },
    @{ name = 'vocabulary.json';           url = "$hfBase/vocabulary.json"; size = 1068114 },
    @{ name = 'model.bin';                 url = "$hfBase/model.bin"; size = 3087284237; sha256 = '69f74147e3334731bc3a76048724833325d2ec74642fb52620eda87352e3d4f1' }
)

$wheelFiles = @(
    @{ name = 'nvidia_cudnn_cu12-9.29.0.40-py3-none-win_amd64.whl';      url = "$pyBase/3e/fe/ed733d2337cdde5af83f6520778c90d5fe6bd5e5cbca16e368e8392ae5f8/nvidia_cudnn_cu12-9.29.0.40-py3-none-win_amd64.whl"; size = 698319054; sha256 = '69e3b98a4307d9981cdb9503e252a9c7d1d760ded838b5728db98b714ba97088' },
    @{ name = 'nvidia_cublas_cu12-12.9.2.10-py3-none-win_amd64.whl';     url = "$pyBase/20/e2/fc9a0e985249d873150276d5afb02e39a66817fedbf1a385724393e505ed/nvidia_cublas_cu12-12.9.2.10-py3-none-win_amd64.whl"; size = 553162896; sha256 = '623f43027d40d44ceadf0043f002bd25cf353e8f13ce90b9a87057019f560661' },
    @{ name = 'nvidia_cuda_nvrtc_cu12-12.9.86-py3-none-win_amd64.whl';   url = "$pyBase/52/de/823919be3b9d0ccbf1f784035423c5f18f4267fb0123558d58b813c6ec86/nvidia_cuda_nvrtc_cu12-12.9.86-py3-none-win_amd64.whl"; size = 76408187; sha256 = '72972ebdcf504d69462d3bcd67e7b81edd25d0fb85a2c46d3ea3517666636349' }
)

function Get-FileSize([string]$Path) {
    if (Test-Path $Path) { return (Get-Item $Path).Length } else { return 0 }
}

function Get-Sha256([string]$Path) {
    $stream = [System.IO.File]::OpenRead($Path)
    $algorithm = [System.Security.Cryptography.SHA256]::Create()
    try {
        return [System.BitConverter]::ToString($algorithm.ComputeHash($stream)).Replace('-', '').ToLowerInvariant()
    }
    finally {
        $algorithm.Dispose()
        $stream.Dispose()
    }
}

function Save-File($Item, [string]$Dir) {
    New-Item -ItemType Directory -Force -Path $Dir | Out-Null
    $path   = Join-Path $Dir $Item.name
    $remote = [int64]$Item.size
    $local  = Get-FileSize $path
    $resolveArgs = @()
    foreach ($entry in $CurlResolve) { $resolveArgs += @('--resolve', $entry) }

    if ($local -gt $remote) {
        throw "File exceeds the expected size; preserve it and investigate: $path"
    }

    for ($attempt = 1; $local -lt $remote -and $attempt -le $MaxAttempts; $attempt++) {
        Write-Host ("[get ] {0}  {1:N0} / {2:N0} bytes (attempt {3}/{4})" -f $Item.name, $local, $remote, $attempt, $MaxAttempts)
        # Invoke curl again after a failure so -C - uses the NEW file size.
        & curl.exe --fail --location --continue-at - --retry 0 `
            --connect-timeout 20 --max-time 1800 --speed-limit 1024 --speed-time 60 `
            --silent --show-error @resolveArgs --output $path $Item.url
        $downloadExit = $LASTEXITCODE
        $local = Get-FileSize $path
        if ($local -gt $remote) { throw "Downloaded file exceeds expected size: $path" }
        if ($downloadExit -eq 0 -and $local -lt $remote) {
            throw "Server returned an incomplete file: $($Item.name). Partial file preserved."
        }
    }
    if ($local -ne $remote) {
        throw "Download incomplete: $($Item.name) ($local/$remote bytes). Re-run to resume."
    }

    if ($Item.sha256) {
        $actual = Get-Sha256 $path
        if ($actual -ne $Item.sha256) {
            throw "SHA-256 mismatch: $($Item.name). Preserve the file for investigation; resuming a full-size corrupt file will not repair it."
        }
    }
    Write-Host ("[ok  ] {0}  {1:N0} bytes (verified)" -f $Item.name, $local)
    return $path
}

# Dot-sourcing loads the downloader functions without starting network work.
if ($MyInvocation.InvocationName -eq '.') { return }

if (-not $WheelsOnly) {
    Write-Host '=== Whisper model: large-v3 ===' -ForegroundColor Cyan
    foreach ($f in $modelFiles) {
        Save-File $f $modelDir | Out-Null
    }
    Write-Host '[ok  ] model.bin SHA-256 matches Hugging Face LFS digest' -ForegroundColor Green
}

if (-not $ModelOnly) {
    Write-Host '=== CUDA runtime wheels (cuDNN 9 / cuBLAS 12 / NVRTC) ===' -ForegroundColor Cyan
    foreach ($f in $wheelFiles) { Save-File $f $wheelDir | Out-Null }

    if (-not $NoInstall) {
        if (-not (Test-Path $venvDir)) { throw "venv not found: $venvDir (create it first)" }
        Write-Host 'installing wheels into server\.venv (offline)...'
        $wheelPaths = @($wheelFiles | ForEach-Object { Join-Path $wheelDir $_.name })
        & uv pip install --python (Join-Path $venvDir 'Scripts\python.exe') --no-index @wheelPaths
        if ($LASTEXITCODE -ne 0) { throw "uv install failed (exit $LASTEXITCODE)" }
        Write-Host '[ok  ] CUDA wheels installed' -ForegroundColor Green
    }
}

Write-Host ''
Write-Host 'done. next:' -ForegroundColor Green
Write-Host '  server> .venv\Scripts\python.exe -m pytest -q'
Write-Host '  server> .venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000'
