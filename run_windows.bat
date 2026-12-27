@echo off
setlocal
set "PROJECT_ROOT=%~dp0"
set "PYTHON=%PROJECT_ROOT%.venv\Scripts\python.exe"

if not exist "%PYTHON%" (
  echo Project virtual environment is missing.
  echo Create it with: py -3.11 -m venv .venv
  echo Then install dependencies with: .venv\Scripts\python.exe -m pip install -r requirements.txt
  pause
  exit /b 1
)

"%PYTHON%" "%PROJECT_ROOT%scripts\run_local.py"
if errorlevel 1 pause
endlocal
