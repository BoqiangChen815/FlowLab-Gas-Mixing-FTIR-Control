$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    py -3.13 -m venv .venv
    if ($LASTEXITCODE) { throw 'Unable to create venv' }
}
& $python -m pip install -r requirements.txt pyinstaller==6.22.3
if ($LASTEXITCODE) { throw 'Installation failed' }
& $python -m unittest discover -s tests
if ($LASTEXITCODE) { throw 'Tests failed' }
& $python -m PyInstaller --noconfirm --windowed --onefile --name FlowLab-EN --icon ui\flowlab.ico --add-data 'ui;ui' --exclude-module PIL --noupx app.py
if ($LASTEXITCODE) { throw 'Build failed' }
$exe = Join-Path $PSScriptRoot 'dist\FlowLab-EN.exe'
$run = Start-Process -FilePath $exe -ArgumentList '--check' -PassThru -WindowStyle Hidden
if (-not $run.WaitForExit(60000)) { throw 'Startup check timed out' }
if ($run.ExitCode -ne 0) { throw "Startup check failed with $($run.ExitCode)" }
Write-Output "Verified $exe"

