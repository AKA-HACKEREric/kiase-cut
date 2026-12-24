@echo off
rem Build kiaselive.dll (Windows, Visual Studio 2022 with C++). Linux: build.sh.
rem   build.bat OBS_SOURCE OBS_PROGRAM OUT
rem OBS_SOURCE: OBS Studio's source of the version installed (its libobs headers), OBS_PROGRAM: the installed OBS's folder (its obs.dll
rem is what the plugin links to), OUT: the folder everything is made in.
setlocal
if "%~3"=="" (echo build.bat OBS_SOURCE OBS_PROGRAM OUT & exit /b 2)
for /f "usebackq delims=" %%i in (`"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VS=%%i"
if not defined VS (echo Visual Studio 2022 with C++ is needed & exit /b 1)
call "%VS%\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
if not exist "%~3" mkdir "%~3"
rem (OBS's own build makes this header; nothing in it matters to a plugin)
echo #pragma once> "%~3\obsconfig.h"
for %%d in (obs obs-frontend-api) do call :import "%~2" "%~3" %%d || exit /b 1
cl /nologo /std:c11 /utf-8 /O2 /W3 /MD /LD /DUNICODE /D_UNICODE /D_CRT_SECURE_NO_WARNINGS /I "%~3" /I "%~1\libobs" /I "%~1\frontend\api" ^
  /Fo"%~3\\" /Fe"%~3\kiaselive.dll" "%~dp0kiaselive.c" "%~dp0feeds.c" "%~3\obs.lib" "%~3\obs-frontend-api.lib" || exit /b 1
exit /b 0
:import
echo LIBRARY %3> "%~2\%3.def"
echo EXPORTS>> "%~2\%3.def"
for /f "skip=19 tokens=4" %%a in ('dumpbin /nologo /exports "%~1\bin\64bit\%3.dll"') do echo %%a>> "%~2\%3.def"
lib /nologo /def:"%~2\%3.def" /machine:x64 /out:"%~2\%3.lib" >nul
