@echo off
rem ---- LiDAR sky scan BEFORE the speed trial (LiDAR on the dish centre) ----
rem Usage: lidar_scan.bat   (asks the site ID, 60 s scan -> results\lidar_scans\<date>_<site>)
rem Then remove the LiDAR without moving the dish and run run_trial.bat with the same site ID.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Run setup_windows.bat first.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m starlink_bench lidar check
.venv\Scripts\python.exe -m starlink_bench lidar scan %*
pause
