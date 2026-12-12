@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Creating Python virtual environment...
    python -m venv .venv
    if errorlevel 1 (
        echo Failed to create .venv. Please check Python installation.
        pause
        exit /b 1
    )
    echo Installing dependencies...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo Failed to install dependencies.
        pause
        exit /b 1
    )
)

set PORT=8080
if not "%WORKBENCH_PORT%"=="" set PORT=%WORKBENCH_PORT%

echo Starting PPTXPDF_TO_MP4_WITHDIA Workbench on http://127.0.0.1:%PORT%
start "" "http://127.0.0.1:%PORT%"
".venv\Scripts\python.exe" -m uvicorn src.main:app --host 127.0.0.1 --port %PORT%
endlocal
