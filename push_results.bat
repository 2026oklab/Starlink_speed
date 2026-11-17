@echo off
rem ---- Share results: pull, re-aggregate, commit and push to GitHub ----
cd /d "%~dp0"
where git >nul 2>nul
if errorlevel 1 (
  echo [ERROR] git not found. Install Git for Windows: https://git-scm.com/download/win
  pause
  exit /b 1
)
git pull --rebase --autostash
if errorlevel 1 (
  echo [WARN] git pull failed. Will still try to commit locally.
)
.venv\Scripts\python.exe -m starlink_bench analyze
git add results
git commit -m "Add Starlink measurement results"
git push
if errorlevel 1 (
  echo.
  echo [WARN] Push failed. Results are committed locally. Run push_results.bat again
  echo        when online, or ask the repository owner for write access.
) else (
  echo.
  echo Results pushed. Open results\README.md on GitHub to view them.
)
pause
