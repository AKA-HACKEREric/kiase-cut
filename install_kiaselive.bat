@echo off
rem Build KiaseLive and put it into OBS, in one go:    install_kiaselive.bat
rem Take it out of OBS again:                          install_kiaselive.bat remove
rem It finds the installed OBS, fetches the headers of that version of OBS's source (once, into .cache\obs-src), then runs
rem kiaselive\plugin\build.bat and install-to-obs.bat. OBS_DIR: an OBS in another folder (a portable one, say).
setlocal
cd /d "%~dp0"
set "RC=1"

if defined KIASELIVE_TO goto :closed
tasklist /nh /fi "imagename eq obs64.exe" 2>nul | find /i "obs64.exe" >nul
if not errorlevel 1 (echo OBS is open. Close it, then run this again. & goto :end)
:closed
if /i "%~1"=="remove" goto :remove

if not exist ".venv\Scripts\python.exe" (echo Start KiaseCut once first: start_kiasecut.bat & goto :end)

if not defined OBS_DIR for /f "usebackq delims=" %%i in (`powershell -NoProfile -Command "(Get-ItemProperty 'HKLM:\SOFTWARE\OBS Studio' -ErrorAction SilentlyContinue).'(default)'"`) do set "OBS_DIR=%%i"
if not defined OBS_DIR set "OBS_DIR=%ProgramFiles%\obs-studio"
if not exist "%OBS_DIR%\bin\64bit\obs64.exe" (echo OBS was not found in "%OBS_DIR%". Install it, or set OBS_DIR to its folder. & goto :end)
set "OBS_VER="
for /f "usebackq delims=" %%i in (`powershell -NoProfile -Command "(Get-Item -LiteralPath ($env:OBS_DIR + '\bin\64bit\obs64.exe')).VersionInfo.ProductVersion"`) do set "OBS_VER=%%i"
if not defined OBS_VER (echo Could not read the version of OBS in "%OBS_DIR%". & goto :end)
echo OBS %OBS_VER%: "%OBS_DIR%"

if not exist "%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" goto :novs

set "SRC=%~dp0.cache\obs-src\%OBS_VER%"
if exist "%SRC%\libobs\obs-module.h" if exist "%SRC%\frontend\api\obs-frontend-api.h" goto :build
where git >nul 2>nul
if errorlevel 1 (echo git not found. Install Git for Windows from git-scm.com. & goto :end)
echo Fetching the headers of OBS %OBS_VER% (first time only)...
rem into a folder of this script's own first: a download that stops half way is not taken for the whole
set "PART=%SRC%.part"
if exist "%PART%" rmdir /s /q "%PART%"
git -c advice.detachedHead=false clone --quiet --depth 1 --filter=blob:none --sparse -b %OBS_VER% https://github.com/obsproject/obs-studio.git "%PART%"
if errorlevel 1 (echo Fetching OBS's source failed. Check the internet connection and run this again. & goto :end)
git -C "%PART%" sparse-checkout set libobs frontend/api
if errorlevel 1 (echo Fetching OBS's headers failed. & goto :end)
if exist "%SRC%" rmdir /s /q "%SRC%"
move "%PART%" "%SRC%" >nul || goto :end
if not exist "%SRC%\frontend\api\obs-frontend-api.h" (echo OBS %OBS_VER% is too old for KiaseLive: update OBS. & goto :end)

:build
echo Building the plugin...
call kiaselive\plugin\build.bat "%SRC%" "%OBS_DIR%" "%~dp0out\kiaselive"
if errorlevel 1 (echo Building failed, see above. & goto :end)
call kiaselive\plugin\install-to-obs.bat
if errorlevel 1 goto :end
echo Now open OBS and add the KiaseLive source.
set "RC=0"
goto :end

:remove
call kiaselive\plugin\install-to-obs.bat remove
if not errorlevel 1 set "RC=0"
goto :end

:novs
echo Visual Studio 2022 with C++ is needed to build the plugin. Its Build Tools are enough:
echo   winget install --id Microsoft.VisualStudio.2022.BuildTools -e --override "--add Microsoft.VisualStudio.Workload.VCTools --includeRecommended --passive"

:end
pause
exit /b %RC%
