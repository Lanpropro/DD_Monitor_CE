@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "DDM_QTQUICK_DANMAKU=1"
set "DDM_MATCH_QUICK_DANMAKU=1"
set "DDM_MATCH_MONITOR=0"
set "DEPOT=%CD%"
for /f "delims=" %%G in ('git rev-parse --path-format^=absolute --git-common-dir') do for %%D in ("%%G\..") do set "DEPOT=%%~fD"
set "PATH=%DEPOT%;%PATH%"
if exist "%DEPOT%\work\deps\PySide6\QtCore.pyd" set "PYTHONPATH=%DEPOT%\work\deps"
set "PY=%DEPOT%\.venv\Scripts"
if not exist "%PY%\python.exe" set "PY=%DEPOT%\..\DD_Monitor-venv\Scripts"
if not exist "%PY%\python.exe" (
    echo Missing Python environment. See design/guide/README.md
    pause
    exit /b 1
)
if /i "%~1"=="--check" (
    "%PY%\python.exe" -m design.guide.test_accept
    if errorlevel 1 exit /b 1
    exit /b 0
)
start "" "%PY%\pythonw.exe" "%CD%\main.py" --guide-accept
