@echo off
chcp 65001 >nul
title AI 화면 제어 가능 여부 검사기
cd /d "%~dp0"
"%~dp0python\python.exe" "%~dp0probe.py"
echo.
echo 창을 닫으려면 아무 키나 누르세요.
pause >nul
