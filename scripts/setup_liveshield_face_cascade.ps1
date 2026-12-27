$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$targetDirectory = Join-Path $projectRoot "ai_engine\models\liveshield"
$targetPath = Join-Path $targetDirectory "haarcascade_frontalface_default.xml"
$sourceUrl = "https://raw.githubusercontent.com/opencv/opencv_contrib/5.x/modules/xobjdetect/data/haarcascades/haarcascade_frontalface_default.xml"

function Test-OpenCvFaceCascade([string]$path) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { return $false }
    $length = (Get-Item -LiteralPath $path).Length
    if ($length -lt 100000 -or $length -gt 2000000) { return $false }

    try {
        [xml]$document = [System.IO.File]::ReadAllText($path)
        if ($document.DocumentElement.LocalName -ne "opencv_storage") { return $false }
        $cascade = $document.SelectSingleNode("/opencv_storage/cascade")
        if (-not $cascade) { return $false }
        $stageCount = $cascade.SelectSingleNode("stageNum")
        $featureType = $cascade.SelectSingleNode("featureType")
        if (-not $stageCount -or -not $featureType) { return $false }
        $stageTotal = 0
        if (-not [int]::TryParse($stageCount.InnerText, [ref]$stageTotal)) { return $false }
        return ($stageTotal -gt 0 -and $featureType.InnerText.Trim() -ieq "HAAR")
    }
    catch {
        return $false
    }
}

New-Item -ItemType Directory -Path $targetDirectory -Force | Out-Null
if (Test-Path -LiteralPath $targetPath) {
    if (Test-OpenCvFaceCascade $targetPath) {
        Write-Output "LiveShield face cascade is already installed: $targetPath"
        exit 0
    }
    throw "A file already exists at $targetPath but does not look like a valid OpenCV frontal-face cascade. Move it aside before retrying."
}

$bundledCascadeCandidates = @(
    (Join-Path $projectRoot ".venv\Lib\site-packages\cv2\data\haarcascade_frontalface_default.xml"),
    (Join-Path $projectRoot "venv\Lib\site-packages\cv2\data\haarcascade_frontalface_default.xml"),
    (Join-Path $projectRoot "backend\.venv\Lib\site-packages\cv2\data\haarcascade_frontalface_default.xml"),
    (Join-Path $projectRoot "backend\venv\Lib\site-packages\cv2\data\haarcascade_frontalface_default.xml")
)
foreach ($candidate in $bundledCascadeCandidates) {
    if (Test-OpenCvFaceCascade $candidate) {
        Copy-Item -LiteralPath $candidate -Destination $targetPath
        if (Test-OpenCvFaceCascade $targetPath) {
            Write-Output "Installed the OpenCV face cascade bundled with the local Python environment: $targetPath"
            Write-Output "Restart the DeepGuard backend, then retry LiveShield video capture."
            exit 0
        }
        Remove-Item -LiteralPath $targetPath -Force
    }
}

$temporaryPath = Join-Path $targetDirectory ("haarcascade.download." + [Guid]::NewGuid().ToString("N") + ".tmp")
try {
    Invoke-WebRequest -Uri $sourceUrl -OutFile $temporaryPath -UseBasicParsing
    $length = (Get-Item -LiteralPath $temporaryPath).Length
    if (-not (Test-OpenCvFaceCascade $temporaryPath)) {
        throw "The downloaded response is not a valid OpenCV HAAR face cascade ($length bytes). Check network access or the source URL, then retry."
    }
    Move-Item -LiteralPath $temporaryPath -Destination $targetPath
    Write-Output "Installed OpenCV face cascade: $targetPath"
    Write-Output "Restart the DeepGuard backend, then retry LiveShield video capture."
}
finally {
    if (Test-Path -LiteralPath $temporaryPath) {
        Remove-Item -LiteralPath $temporaryPath -Force
    }
}
