@echo off
chcp 65001 >nul
rem 32bit 워커/MockApp용 환경(.venv32)을 만든다. 32bit Python 3.12는 uv가 관리한다.
cd /d "%~dp0.."
set "UV="
for /f "delims=" %%i in ('where uv 2^>nul') do if not defined UV set "UV=%%i"
if not defined UV for /d %%d in ("%LOCALAPPDATA%\Microsoft\WinGet\Packages\astral-sh.uv_*") do if exist "%%d\uv.exe" set "UV=%%d\uv.exe"
if not defined UV (
  echo [오류] uv를 찾지 못했습니다.
  pause
  exit /b 1
)
"%UV%" python install cpython-3.12-windows-x86-none
"%UV%" venv --python cpython-3.12-windows-x86-none .venv32
"%UV%" pip install --python .venv32\Scripts\python.exe -e .
if exist .venv32\Scripts\python.exe (echo 32bit 환경 준비 완료.) else (echo [오류] 32bit 환경을 만들지 못했습니다.)
if "%~1"=="" pause
