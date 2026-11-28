@echo off
rem Claude Listener launcher (Windows). Called from the start_*.bat files.
rem Usage: run_windows.bat [listener.py options]
setlocal
cd /d "%~dp0.."

rem --- 1. Python environment (first run only) ---
if not exist ".venv\Scripts\python.exe" (
  echo [setup] First run: creating the Python environment. This takes a few minutes...
  py -3 -m venv .venv
  if errorlevel 1 (
    echo.
    echo [error] Python was not found. Install Python 3.12 from python.org
    echo         and check "Add python.exe to PATH" during installation.
    pause
    exit /b 1
  )
)

rem --- 2. Install / update libraries when requirements.txt changed ---
fc /b requirements.txt ".venv\installed-requirements.txt" >nul 2>&1
if errorlevel 1 (
  echo [setup] Installing libraries...
  ".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo.
    echo [error] Library installation failed. Check the messages above.
    pause
    exit /b 1
  )
  copy /y requirements.txt ".venv\installed-requirements.txt" >nul
)

rem --- 3. API key ---
if "%ANTHROPIC_API_KEY%"=="" (
  echo.
  echo [error] ANTHROPIC_API_KEY is not set.
  echo         Open PowerShell once and run:
  echo           setx ANTHROPIC_API_KEY "sk-ant-..."
  echo         Then double-click this file again.
  pause
  exit /b 1
)

rem --- 4. Start ---
".venv\Scripts\python.exe" listener.py %*
echo.
pause
