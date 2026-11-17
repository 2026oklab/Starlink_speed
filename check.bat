@echo off
rem ---- Environment check (run while connected to Starlink Wi-Fi) ----
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Run setup_windows.bat first.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m starlink_bench check %*
pause
