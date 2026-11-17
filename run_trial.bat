@echo off
rem ---- Run one measurement trial (about 10 min). Add --quick for ~4 min. ----
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Run setup_windows.bat first.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m starlink_bench run %*
pause
