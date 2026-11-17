@echo off
rem ---- Sky openness from a fisheye photo ----
rem Usage: drag and drop a photo onto this file, or
rem        sky_photo.bat photo.jpg --trial results\trials\<trial_id>
cd /d "%~dp0"
if "%~1"=="" (
  echo Drag and drop a fisheye photo onto sky_photo.bat
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m starlink_bench sky %*
pause
