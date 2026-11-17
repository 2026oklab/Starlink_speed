@echo off
rem ---- Rebuild all reports, results\summary.csv and results\README.md ----
cd /d "%~dp0"
.venv\Scripts\python.exe -m starlink_bench analyze %*
pause
