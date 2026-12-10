@echo off
chcp 65001 >nul
title EasyWinProbe v4 write test
cd /d "%~dp0"
"%~dp0python\python.exe" "%~dp0writetest.py"
