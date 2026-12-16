$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
function Check-Exit { if ($LASTEXITCODE -ne 0) { throw "Command failed: $LASTEXITCODE" } }
py -3 -m venv .venv
Check-Exit
$Python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
& $Python -m pip install --upgrade pip
Check-Exit
& $Python -m pip install -r requirements.txt
Check-Exit
& $Python -m unittest discover -s tests -v
Check-Exit
& $Python scripts/yt.py --help
Check-Exit
Write-Host 'Open the repository in Gemini CLI or Antigravity; read README.md.'
