@echo off
rem ---- One-time setup: creates .venv and installs packages ----
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  set PY=py -3
) else (
  set PY=python
)
%PY% --version
if errorlevel 1 (
  echo.
  echo [ERROR] Python not found. Install Python 3.12 from https://www.python.org/downloads/
  echo         and tick "Add python.exe to PATH" during installation.
  pause
  exit /b 1
)
if not exist .venv (
  echo Creating virtual environment .venv ...
  %PY% -m venv .venv
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo [ERROR] pip install failed. Check the internet connection and try again.
  pause
  exit /b 1
)
echo.
echo Setup finished. Next: check.bat  (environment check)
pause
