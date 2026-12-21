# Tuy chon: dong goi CleanMac.exe (khong can cai Python tren may dung).
# Chay tren Windows trong thu muc giai nen CleanMac-Windows.zip:
#   powershell -ExecutionPolicy Bypass -File .\build-exe.ps1
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $MyInvocation.MyCommand.Path)

if (Get-Command py -ErrorAction SilentlyContinue) { $exe = 'py'; $pre = @('-3') } else { $exe = 'python'; $pre = @() }
& $exe @pre -m pip install --upgrade pyinstaller
& $exe @pre -m PyInstaller --onefile --console --clean --name CleanMac CleanMac.py
Copy-Item -LiteralPath 'dist\CleanMac.exe' -Destination '.\CleanMac.exe' -Force
Remove-Item -Recurse -Force build, dist, CleanMac.spec -ErrorAction SilentlyContinue
Write-Host 'OK CleanMac.exe - chay "Cai dat CleanMac.bat" de cai ban exe.'
