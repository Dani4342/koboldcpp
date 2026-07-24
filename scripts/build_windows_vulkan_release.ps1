param(
    [int]$Jobs = 4,
    [string]$ArtifactName = "koboldcpp-mtp-multiworker-v1.117.1-vulkan.exe"
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Tools = Join-Path $Root ".build-tools"
$Venv = Join-Path $Tools "pyinstaller-venv"
$Artifacts = Join-Path $Root "release\artifacts"

Push-Location $Root
try {
    $env:CC = "gcc"
    $env:CXX = "g++"
    & mingw32-make.exe "LLAMA_VULKAN=1" "LLAMA_PORTABLE=1" "-j$Jobs"
    if ($LASTEXITCODE -ne 0) {
        throw "Vulkan library build failed with exit code $LASTEXITCODE"
    }

    if (-not (Test-Path (Join-Path $Venv "Scripts\python.exe"))) {
        New-Item -ItemType Directory -Force -Path $Tools | Out-Null
        & py -3.11 -m venv $Venv
    }
    $Python = Join-Path $Venv "Scripts\python.exe"
    & $Python -m pip install --disable-pip-version-check `
        customtkinter==5.2.0 pyinstaller==5.12.0 psutil==5.9.5 jinja2==3.1.6
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller dependency installation failed"
    }

    $env:Path = (Join-Path $Venv "Scripts") + ";" + $env:Path
    $PackageScript = Join-Path $Root "make_pyinstaller.bat"
    & cmd.exe /d /c "`"$PackageScript`""
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller packaging failed with exit code $LASTEXITCODE"
    }

    New-Item -ItemType Directory -Force -Path $Artifacts | Out-Null
    $Source = Join-Path $Root "dist\koboldcpp-nocuda.exe"
    $Destination = Join-Path $Artifacts $ArtifactName
    Copy-Item -LiteralPath $Source -Destination $Destination -Force
    $Hash = Get-FileHash -Algorithm SHA256 -LiteralPath $Destination
    "$($Hash.Hash.ToLowerInvariant())  $ArtifactName" |
        Set-Content -LiteralPath (Join-Path $Artifacts "$ArtifactName.sha256") -Encoding ascii
    Get-Item -LiteralPath $Destination
    $Hash
}
finally {
    Pop-Location
}
