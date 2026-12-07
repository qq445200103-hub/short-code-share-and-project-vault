@echo off
chcp 65001 >nul
pwsh -NoProfile -File "%~dp0launchers\Stop-Server.ps1"
pause
