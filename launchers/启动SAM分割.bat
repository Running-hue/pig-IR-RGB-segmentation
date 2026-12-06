@echo off
setlocal
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
cd /d "%~dp0.."
set "task_python=%CD%\.venv\Scripts\python.exe"
if not exist "%task_python%" (
    echo Please create .venv and install config/requirements-sam.txt first. See docs/DEPLOYMENT.md.
    pause
    exit /b 1
)
"%task_python%" -m scripts.launch_workbench --port 8768 --open
if errorlevel 1 pause
