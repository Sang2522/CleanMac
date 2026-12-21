@echo off
setlocal EnableExtensions
title CleanMac
cd /d "%~dp0"

if exist "%~dp0CleanMac.exe" (
  start "" "%~dp0CleanMac.exe"
  exit /b 0
)

call :find_python
if not defined PY (
  echo Chua co Python 3.9+ - dang cai bang winget...
  winget install -e --id Python.Python.3.12 --scope user --accept-source-agreements --accept-package-agreements
  call :find_python
)
if not defined PY (
  echo.
  echo Khong tim thay Python. Cai tu https://www.python.org/downloads/ roi mo lai CleanMac.
  pause
  exit /b 1
)

%PY% "%~dp0CleanMac.py"
if errorlevel 1 pause
exit /b %errorlevel%

:find_python
set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>nul && set "PY=py -3" && goto :eof
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>nul && set "PY=python" && goto :eof
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
  if exist "%%~fD\python.exe" set "PY="%%~fD\python.exe""
)
goto :eof
