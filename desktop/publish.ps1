param([ValidateSet('win-x64', 'win-arm64')][string]$Runtime = 'win-x64')
$ErrorActionPreference = 'Stop'
$voiceRepository = Split-Path $PSScriptRoot -Parent
$voiceProject = Join-Path $PSScriptRoot 'Tahlilgaran.Voice\Tahlilgaran.Voice.csproj'
$voiceOutput = Join-Path $voiceRepository "dist\TahlilgaranVoice-$Runtime"
& dotnet publish $voiceProject -c Release -r $Runtime --self-contained true '-p:PublishSingleFile=true' '-p:IncludeNativeLibrariesForSelfExtract=true' '-p:DebugType=None' '-p:DebugSymbols=false' -o $voiceOutput --nologo
if ($LASTEXITCODE -ne 0) { throw 'Windows publish failed.' }
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'README.fa.md') -Destination (Join-Path $voiceOutput 'README.fa.md')
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'THIRD-PARTY-NOTICES.txt') -Destination (Join-Path $voiceOutput 'THIRD-PARTY-NOTICES.txt')
$voiceArchive = Join-Path $voiceRepository "dist\TahlilgaranVoice-$Runtime.zip"
Compress-Archive -Path (Join-Path $voiceOutput '*') -DestinationPath $voiceArchive -Force
Get-FileHash -LiteralPath (Join-Path $voiceOutput 'TahlilgaranVoice.exe'), $voiceArchive -Algorithm SHA256 | Select-Object Path,Hash
