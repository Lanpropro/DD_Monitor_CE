@echo off
setlocal
for /f "usebackq tokens=*" %%i in (`"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do call "%%i\VC\Auxiliary\Build\vcvars64.bat" >nul
where cl >nul 2>nul
if errorlevel 1 exit /b 1
set "out=%~1"
if not defined out set "out=%~dp0..\work\danmaku-composition"
if not exist "%out%" mkdir "%out%"
cl /nologo /LD /MT /EHsc /std:c++17 /O2 "%~dp0..\tools\danmaku_composition\layer.cpp" /Fe"%out%\DDMonitorDanmaku.dll" /Fo"%out%\layer.obj" /link /INCREMENTAL:NO dcomp.lib d3d11.lib dxgi.lib user32.lib
exit /b %errorlevel%
