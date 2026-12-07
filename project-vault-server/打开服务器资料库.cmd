@echo off
chcp 65001 >nul
pwsh -NoProfile -File "%~dp0launchers\Connect-Memory.ps1" %*
if errorlevel 1 pause
