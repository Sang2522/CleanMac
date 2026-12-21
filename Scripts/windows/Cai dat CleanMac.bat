@echo off
title Cai dat CleanMac
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
if errorlevel 1 (
  echo.
  echo Cai dat that bai - xem loi o tren.
  pause
)
