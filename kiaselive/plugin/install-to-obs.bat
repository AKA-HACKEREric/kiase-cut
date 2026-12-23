@echo off
rem Put KiaseLive into OBS (close OBS first):  install-to-obs.bat            remove it again:  install-to-obs.bat remove
rem It goes to OBS's folder for added plugins, not into OBS's own. build.bat makes the DLL, in out\kiaselive.
setlocal
for %%i in ("%~dp0..\..") do set "KIASE_HOME=%%~fi"
if not defined KIASELIVE_TO set "KIASELIVE_TO=%ProgramData%\obs-studio\plugins\kiaselive"
if /i "%~1"=="remove" goto :remove
set "DLL=%KIASE_HOME%\out\kiaselive\kiaselive.dll"
if not exist "%DLL%" (echo Not built yet: %DLL% & exit /b 1)
if not exist "%KIASE_HOME%\.venv\Scripts\python.exe" (echo Start KiaseCut once first: start_kiasecut.bat & exit /b 1)
if not exist "%KIASELIVE_TO%\bin\64bit" mkdir "%KIASELIVE_TO%\bin\64bit" || exit /b 1
if not exist "%KIASELIVE_TO%\data\locale" mkdir "%KIASELIVE_TO%\data\locale" || exit /b 1
copy /y "%DLL%" "%KIASELIVE_TO%\bin\64bit\" >nul || (echo Could not write the plugin: is OBS still open? & exit /b 1)
copy /y "%~dp0locale\*.ini" "%KIASELIVE_TO%\data\locale\" >nul || exit /b 1
rem (UTF-8, whatever the console's code page is)
powershell -NoProfile -Command "[IO.File]::WriteAllText($env:KIASELIVE_TO + '\data\home.txt', $env:KIASE_HOME)" || exit /b 1
echo KiaseLive is in OBS now: %KIASELIVE_TO%
exit /b 0
:remove
if not exist "%KIASELIVE_TO%\bin\64bit\kiaselive.dll" (echo KiaseLive is not there: %KIASELIVE_TO% & exit /b 0)
del "%KIASELIVE_TO%\bin\64bit\kiaselive.dll" || exit /b 1
del /q "%KIASELIVE_TO%\data\home.txt" "%KIASELIVE_TO%\data\locale\en-US.ini" "%KIASELIVE_TO%\data\locale\zh-TW.ini" 2>nul
for %%d in ("data\locale" "data" "bin\64bit" "bin") do rd "%KIASELIVE_TO%\%%~d" 2>nul
rd "%KIASELIVE_TO%" 2>nul
echo KiaseLive is removed from OBS.
exit /b 0
