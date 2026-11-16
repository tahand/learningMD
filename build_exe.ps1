# Builds LearningMD.exe with PyInstaller and copies it to the run folder.
# Runs automatically after each commit (see .githooks/post-commit).
# Manual run:  powershell -ExecutionPolicy Bypass -File build_exe.ps1
param(
    [string]$Dest = "$env:USERPROFILE\OneDrive\Documents\learningMD"
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$py = ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    python -m venv .venv
    & $py -m pip install -r requirements.txt
}
& $py -m pip install --quiet -r requirements.txt "pyinstaller>=6.16"
if ($LASTEXITCODE) { throw "pip install failed" }

& $py -m PyInstaller --noconfirm --clean --onefile --windowed `
    --name LearningMD `
    --collect-all pypandoc `
    --collect-all pymupdf4llm `
    --collect-all pymupdf `
    --collect-all onnxruntime `
    --collect-all mobi `
    --distpath build\dist --workpath build\work --specpath build `
    launcher.py
if ($LASTEXITCODE) { throw "PyInstaller failed" }

New-Item -ItemType Directory -Force $Dest | Out-Null
$target = Join-Path $Dest "LearningMD.exe"
$old = "$target.old"
Remove-Item $old -Force -ErrorAction SilentlyContinue
# A running exe can't be overwritten but can be renamed, so move it aside first.
if (Test-Path $target) { Rename-Item $target "LearningMD.exe.old" }
Copy-Item "build\dist\LearningMD.exe" $target
Remove-Item $old -Force -ErrorAction SilentlyContinue
Write-Host "Copied LearningMD.exe to $Dest"
