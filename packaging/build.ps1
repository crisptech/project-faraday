# Builds the Windows release into dist (or the folder given with -Dist):
#
#   Faraday\                        Faraday.exe (the app) and faraday-cli.exe (the command line)
#   Faraday-<version>-portable.zip  the same, keeping its settings next to the exe
#   Faraday-<version>-Setup.exe     per-user installer (needs Inno Setup 6.3 or newer; skipped without it)
#
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1

param([string]$Dist = "dist", [string]$Work = "build")
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Push-Location $Root
try {
    python packaging\make_icon.py
    if ($LASTEXITCODE -ne 0) { throw "Icon generation failed" }
    python -m PyInstaller packaging\faraday.spec --noconfirm --clean --distpath $Dist --workpath $Work
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
    $Dist = (Resolve-Path $Dist).Path
    $App = Join-Path $Dist "Faraday"
    $Version = (python -c "import faraday; print(faraday.__version__)").Trim()

    $Zip = Join-Path $Dist "Faraday-$Version-portable.zip"
    python packaging\make_portable.py $App $Zip
    if ($LASTEXITCODE -ne 0) { throw "Portable zip failed" }
    Write-Host "Built: $Zip"

    $Iscc = @("$env:LOCALAPPDATA\Programs", $env:ProgramFiles, ${env:ProgramFiles(x86)}) |
        ForEach-Object { Get-ChildItem "$_\Inno Setup *\ISCC.exe" -ErrorAction SilentlyContinue } |
        Sort-Object FullName -Descending | Select-Object -First 1
    if ($Iscc) {
        & $Iscc.FullName /Q "/DAppVersion=$Version" "/DSourceDir=$App" "/DOutputDir=$Dist" packaging\faraday.iss
        if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
        Write-Host "Built: $Dist\Faraday-$Version-Setup.exe"
    } else {
        Write-Warning "Inno Setup is not installed, so no Setup.exe was built. Get it from https://jrsoftware.org/isdl.php"
    }
} finally {
    Pop-Location
}
