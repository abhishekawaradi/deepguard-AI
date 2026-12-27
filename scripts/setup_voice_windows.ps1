[CmdletBinding()]
param(
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$projectRoot = Split-Path -Parent $PSScriptRoot
$voiceRoot = Join-Path $projectRoot "models\whisper"
$whisperUrl = "https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-x64.zip"
$whisperSha256 = "ecca07b277d943e9b9f4712856a144b857271a6b333104e511e1988e80db582b"
$modelUrl = "https://huggingface.co/ggerganov/whisper.cpp/resolve/0b364b566045a405be7225ee1e415a073e04da77/ggml-base.bin?download=true"
$modelSha256 = "60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe"
$expectedExe = Join-Path $voiceRoot "whisper-cli.exe"
$expectedModel = Join-Path $voiceRoot "ggml-base.bin"

if (-not $Force -and ((Test-Path -LiteralPath $expectedExe) -or (Test-Path -LiteralPath $expectedModel))) {
    throw "Voice files already exist under models\whisper. Review them first; use -Force only if you want to replace them."
}

$tempParent = [System.IO.Path]::GetFullPath([System.IO.Path]::GetTempPath()).TrimEnd('\') + '\'
$tempRoot = [System.IO.Path]::GetFullPath((Join-Path $tempParent ("DeepGuardWhisper-" + [Guid]::NewGuid().ToString("N"))))
if (-not $tempRoot.StartsWith($tempParent, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "Temporary download folder resolved outside the system temp directory."
}
New-Item -ItemType Directory -Path $tempRoot -Force | Out-Null

try {
    $archivePath = Join-Path $tempRoot "whisper-bin-x64.zip"
    $modelPath = Join-Path $tempRoot "ggml-base.bin"
    $extractPath = Join-Path $tempRoot "runtime"

    Write-Host "Downloading the official whisper.cpp Windows CPU bundle..."
    Invoke-WebRequest -Uri $whisperUrl -OutFile $archivePath
    $actualWhisperHash = (Get-FileHash -LiteralPath $archivePath -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actualWhisperHash -ne $whisperSha256) {
        throw "whisper.cpp archive checksum did not match the pinned upstream SHA-256."
    }

    Write-Host "Downloading the multilingual Whisper base model..."
    Invoke-WebRequest -Uri $modelUrl -OutFile $modelPath
    $actualModelHash = (Get-FileHash -LiteralPath $modelPath -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actualModelHash -ne $modelSha256) {
        throw "Whisper model checksum did not match the pinned upstream SHA-256."
    }

    Expand-Archive -LiteralPath $archivePath -DestinationPath $extractPath
    $cli = Get-ChildItem -LiteralPath $extractPath -Filter "whisper-cli.exe" -File -Recurse | Select-Object -First 1
    if ($null -eq $cli) {
        throw "The verified archive did not contain whisper-cli.exe."
    }

    New-Item -ItemType Directory -Path $voiceRoot -Force | Out-Null
    Get-ChildItem -LiteralPath $cli.Directory.FullName -File | Copy-Item -Destination $voiceRoot -Force:$Force
    Copy-Item -LiteralPath $modelPath -Destination $expectedModel -Force:$Force

    if (-not (Test-Path -LiteralPath $expectedExe -PathType Leaf) -or -not (Test-Path -LiteralPath $expectedModel -PathType Leaf)) {
        throw "Voice runtime installation did not produce the expected executable and model files."
    }
    $version = & $expectedExe --version 2>&1 | Out-String
    if ($LASTEXITCODE -ne 0 -or $version -notmatch "whisper\.cpp") {
        throw "whisper-cli.exe was installed, but its version check failed: $version"
    }

    Write-Host "Voice input is ready. The executable and model are installed under models\whisper."
    Write-Host $version.Trim()
    Write-Host "Restart run_windows.bat, sign in, grant microphone access, and use Voice input."
}
finally {
    if (Test-Path -LiteralPath $tempRoot) {
        $resolvedTemp = [System.IO.Path]::GetFullPath($tempRoot)
        if (-not $resolvedTemp.StartsWith($tempParent, [System.StringComparison]::OrdinalIgnoreCase)) {
            throw "Refusing to remove a temporary path outside the system temp directory."
        }
        Remove-Item -LiteralPath $resolvedTemp -Recurse -Force
    }
}
