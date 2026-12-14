param(
    [string]$BindAddress = '192.168.89.20',
    [ValidateRange(1, 65535)][int]$Port = 8000,
    [string]$CreateKeyFor,
    [string]$CertificateFile,
    [string]$CertificateKeyFile
)
$ErrorActionPreference = 'Stop'
$voiceProjectRoot = Split-Path $PSScriptRoot -Parent
$voicePython = Join-Path $voiceProjectRoot 'server\.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $voicePython)) { throw 'Install the server Python environment first.' }
$voiceStudio = Get-NetTCPConnection -State Listen -LocalPort 8765 -ErrorAction SilentlyContinue
if ($voiceStudio) { throw 'Stop the local GPU studio on port 8765 first. Run only one GPU API process.' }
$voiceArguments = @('-X', 'utf8', (Join-Path $PSScriptRoot 'serve_network.py'), '--host', $BindAddress, '--port', "$Port")
if ($CreateKeyFor) { $voiceArguments += @('--create-key', $CreateKeyFor) }
if ($CertificateFile) { $voiceArguments += @('--certfile', $CertificateFile) }
if ($CertificateKeyFile) { $voiceArguments += @('--keyfile', $CertificateKeyFile) }
& $voicePython @voiceArguments
exit $LASTEXITCODE
