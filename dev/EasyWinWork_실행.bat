@echo off
chcp 65001 >nul
title EasyWinWork
cd /d "%~dp0.."
call scripts\env.bat || (pause & exit /b 1)
"%PY%" -m easywinwork gui %*
if errorlevel 1 pause
