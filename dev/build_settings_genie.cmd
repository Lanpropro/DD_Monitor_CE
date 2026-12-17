@echo off
setlocal
for /f "usebackq tokens=*" %%i in (`"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do call "%%i\VC\Auxiliary\Build\vcvars64.bat" >nul
where cl >nul 2>nul
if errorlevel 1 exit /b 1
set "out=%~1"
if not defined out set "out=%~dp0..\work\settings-genie"
if not exist "%out%" mkdir "%out%"
cl /nologo /LD /MT /EHsc /std:c++20 /O2 /I"%WindowsSdkDir%Include\%WindowsSDKVersion%cppwinrt" "%~dp0..\tools\settings_genie\genie.cpp" /Fe"%out%\DDMonitorGenie.dll" /Fo"%out%\genie.obj" /link /INCREMENTAL:NO d3d11.lib dxgi.lib windowsapp.lib user32.lib dwmapi.lib CoreMessaging.lib
exit /b %errorlevel%
