@echo off
chcp 65001 >nul
title EasyWinWork API key
cd /d "%~dp0.."
call scripts\env.bat || (pause & exit /b 1)
"%PY%" -m easywinwork set-key %1
pause
