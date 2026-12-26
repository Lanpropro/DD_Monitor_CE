@echo off
setlocal
set "sdk=%DDM_QT_SDK%"
if not defined sdk set "sdk=%~dp0..\work\qtbase-6.11.2"
if not exist "%sdk%\lib\Qt6Core.lib" (
    echo Set DDM_QT_SDK to the Qt 6.11.2 MSVC2022 x64 SDK root. 1>&2
    exit /b 1
)
for /f "usebackq tokens=*" %%i in (`"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do call "%%i\VC\Auxiliary\Build\vcvars64.bat" >nul
set "out=%~1"
if not defined out set "out=%~dp0..\work\danmaku-composition"
if not exist "%out%" mkdir "%out%"
cl /nologo /utf-8 /LD /MD /EHsc /std:c++17 /Zc:__cplusplus /permissive- /O2 /DQT_NO_DEBUG /DQT_CORE_LIB /I"%sdk%\include" /I"%sdk%\include\QtCore" "%~dp0..\tools\danmaku_composition\pacing.cpp" /Fe"%out%\DDMonitorPacing.dll" /Fo"%out%\pacing.obj" /link /INCREMENTAL:NO "%sdk%\lib\Qt6Core.lib"
exit /b %errorlevel%
