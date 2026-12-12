@echo off
chcp 65001 >nul
title EasyWinWork release build
cd /d "%~dp0.."
call scripts\env.bat || (pause & exit /b 1)
"%PY%" scripts\build_app_zip.py
pause
