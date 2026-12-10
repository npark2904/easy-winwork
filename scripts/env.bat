@echo off
rem 공통: 프로젝트 Python(.venv) 경로를 PY에 넣는다. 없으면 uv로 만든다.
rem 사용: call scripts\env.bat  (성공하면 errorlevel 0)
set "ROOT=%~dp0.."
set "PY=%ROOT%\.venv\Scripts\python.exe"
set "PY32=%ROOT%\.venv32\Scripts\python.exe"
set "PYTHONIOENCODING=utf-8"
if exist "%PY%" exit /b 0

set "UV="
for /f "delims=" %%i in ('where uv 2^>nul') do if not defined UV set "UV=%%i"
if not defined UV for /d %%d in ("%LOCALAPPDATA%\Microsoft\WinGet\Packages\astral-sh.uv_*") do if exist "%%d\uv.exe" set "UV=%%d\uv.exe"
if not defined UV (
  echo [오류] uv를 찾지 못했습니다. doc\TESTING.md의 "처음 준비"를 보세요.
  exit /b 1
)
echo 처음 실행: 개발 환경을 만듭니다(uv sync)...
pushd "%ROOT%"
"%UV%" sync
popd
if not exist "%PY%" (
  echo [오류] .venv를 만들지 못했습니다.
  exit /b 1
)
exit /b 0
