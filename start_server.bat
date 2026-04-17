@echo off
REM FastAPI server on http://127.0.0.1:5084  (same as run.py)
REM Venv is one folder above this project: ..\venv
cd /d "%~dp0"

if not exist "..\venv\Scripts\python.exe" (
    echo ERROR: venv not found at: %~dp0..\venv\Scripts\python.exe
    echo Create venv in parent folder or fix path inside this .bat file.
    pause
    exit /b 1
)

REM If you get error 10048 / "address already in use": stop the old server, or uncomment the line below to use another port.
REM set API_PORT=5085
echo Starting server...  (tries ports 5084, 5085, 5086, 8000 if busy — check terminal for exact URL)
echo First run may take 1-3 minutes while OCR models load — do not close the window.
echo Press Ctrl+C to stop.
set PYTHONIOENCODING=utf-8
set PYTHONUNBUFFERED=1
set DISABLE_MODEL_SOURCE_CHECK=True
REM -u = unbuffered prints (so you see progress instead of a blank terminal)
"..\venv\Scripts\python.exe" -u run.py
pause
