@echo off
chcp 65001 >nul
title MockApp
cd /d "%~dp0.."
call scripts\env.bat || (pause & exit /b 1)
"%PY%" scripts\menu.py mockapp
if errorlevel 1 pause
