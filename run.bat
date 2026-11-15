@echo off
rem Launch LearningMD. Creates the virtual environment on first run.
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo Setting up LearningMD for first use...
    python -m venv .venv || goto :error
    ".venv\Scripts\python" -m pip install -r requirements.txt || goto :error
)
start "" ".venv\Scripts\pythonw.exe" -m learningmd
exit /b 0
:error
echo Setup failed. Make sure Python 3.10+ is installed and on PATH.
pause
