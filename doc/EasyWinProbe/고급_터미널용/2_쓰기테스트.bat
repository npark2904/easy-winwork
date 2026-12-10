@echo off
chcp 65001 >nul
title EasyWinProbe v4 write test (terminal)
cd /d "%~dp0.."
"%~dp0..\python\python.exe" "%~dp0..\writetest.py"
