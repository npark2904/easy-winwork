@echo off
chcp 65001 >nul
title EasyWinWork demo
cd /d "%~dp0.."
call scripts\env.bat || (pause & exit /b 1)
"%PY%" scripts\menu.py demo
pause
