@echo off
chcp 65001 >nul
pwsh -NoProfile -File "%~dp0launchers\Backup-Memory.ps1"
pause
