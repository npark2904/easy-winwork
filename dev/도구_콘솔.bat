@echo off
chcp 65001 >nul
title EasyWinWork console
cd /d "%~dp0.."
call scripts\env.bat || (pause & exit /b 1)
"%PY%" scripts\menu.py console
pause
