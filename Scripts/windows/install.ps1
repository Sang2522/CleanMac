# Cai CleanMac cho Windows: copy vao %LOCALAPPDATA%\Programs\CleanMac,
# tao shortcut Start Menu + Desktop, cau hinh kenh cap nhat roi mo app.
$ErrorActionPreference = 'Stop'

$src = Split-Path -Parent $MyInvocation.MyCommand.Path
$dst = Join-Path $env:LOCALAPPDATA 'Programs\CleanMac'
$support = Join-Path $env:LOCALAPPDATA 'CleanMac'
$updateDir = Join-Path $support 'update'

Write-Host '-> Dung CleanMac dang chay (neu co)...'
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
  Where-Object { $_.Name -match '^(python|pythonw|py|CleanMac)\.exe$' -and $_.CommandLine -like '*CleanMac*' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Milliseconds 400

Write-Host "-> Cai vao $dst"
New-Item -ItemType Directory -Force -Path $dst, $updateDir | Out-Null
foreach ($name in 'CleanMac.py', 'CleanMac.bat', 'CleanMac.exe') {
  $file = Join-Path $src $name
  if (Test-Path -LiteralPath $file) { Copy-Item -LiteralPath $file -Destination $dst -Force }
}

$feedSrc = Join-Path $src 'update'
if (Test-Path -LiteralPath (Join-Path $feedSrc 'latest.json')) {
  Copy-Item -Path (Join-Path $feedSrc '*') -Destination $updateDir -Force
}

$channel = [ordered]@{
  feeds      = @((Join-Path $updateDir 'latest.json'))
  auto_check = $true
  auto_apply = $true
} | ConvertTo-Json
# UTF-8 khong BOM de Python doc duoc
[IO.File]::WriteAllText((Join-Path $support 'channel.json'), $channel, (New-Object Text.UTF8Encoding $false))

$exe = Join-Path $dst 'CleanMac.exe'
$target = if (Test-Path -LiteralPath $exe) { $exe } else { Join-Path $dst 'CleanMac.bat' }

$shell = New-Object -ComObject WScript.Shell
$links = @(
  (Join-Path ([Environment]::GetFolderPath('Programs')) 'CleanMac.lnk'),
  (Join-Path ([Environment]::GetFolderPath('Desktop')) 'CleanMac.lnk')
)
foreach ($lnk in $links) {
  $s = $shell.CreateShortcut($lnk)
  $s.TargetPath = $target
  $s.WorkingDirectory = $dst
  $s.IconLocation = if ($target -eq $exe) { "$exe,0" } else { "$env:SystemRoot\System32\cleanmgr.exe,0" }
  $s.Description = 'CleanMac - don rac, cache va ban cap nhat Windows'
  $s.Save()
}

Write-Host "OK Da cai CleanMac. Mo tu Start Menu hoac Desktop."
Start-Process -FilePath $target -WorkingDirectory $dst
