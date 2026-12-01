@echo off
rem Windows (PowerShell or cmd): .\run.cmd  -> creates .venv on first run, installs deps, serves http://127.0.0.1:8000
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  python -m venv .venv || exit /b 1
)
.venv\Scripts\python.exe -m pip install -q -r requirements.txt || exit /b 1
if "%PORT%"=="" set PORT=8000
echo Renewal Radar on http://127.0.0.1:%PORT%
.venv\Scripts\python.exe -m uvicorn radar.app:app --host 127.0.0.1 --port %PORT%
