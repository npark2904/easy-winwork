@echo off
rem EasyWinProbe v4 GUI: pick a window, then read check + write test run automatically.
cd /d "%~dp0"
start "" "%~dp0python\pythonw.exe" "%~dp0probe_gui.py"
