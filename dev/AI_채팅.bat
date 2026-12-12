@echo off
chcp 65001 >nul
title EasyWinWork AI chat
cd /d "%~dp0.."
call scripts\env.bat || (pause & exit /b 1)
"%PY%" scripts\menu.py chat
pause
