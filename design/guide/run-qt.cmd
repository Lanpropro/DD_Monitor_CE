@echo off
setlocal
set "ROOT=%~dp0..\.."
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
if exist "%ROOT%\work\deps\PySide6\QtCore.pyd" set "PYTHONPATH=%ROOT%\work\deps;%PYTHONPATH%"
set "PY=%ROOT%\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%ROOT%\..\DD_Monitor-venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
if /i "%~1"=="--check" (
    "%PY%" "%~dp0test_qt_guide.py"
    exit /b
)
if exist "%PY:python.exe=pythonw.exe%" (
    start "" "%PY:python.exe=pythonw.exe%" "%~dp0qt_guide.py"
    exit /b
)
"%PY%" "%~dp0qt_guide.py"
if errorlevel 1 pause
