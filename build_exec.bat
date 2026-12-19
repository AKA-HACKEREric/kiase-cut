@echo off
rem Build KiaseCut into an executable on Windows: app-build-exec\kiasecut\kiasecut.exe (a
rem folder with the program and its Python, Qt, numpy... beside it, and the render engine in
rem engine\; copy the whole folder). What goes in: packaging\kiasecut.spec.
rem MLT and ffmpeg are not built in: the machine running it needs Kdenlive (or Shotcut)
rem installed, as when run from source - unless built with --bundle-mlt, which copies what
rem MLT and ffmpeg need from Kdenlive into app-build-exec\kiasecut\mlt (tools\mlt_bundle.py, ~160 MB).
rem   build_exec.bat [--bundle-mlt]      (set KIASECUT_NOPAUSE=1 to skip the pauses: build_installer.bat does)
setlocal
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo Python not found. Install Python 3.11+ from python.org and tick "Add python.exe to PATH".
  pause
  exit /b 1
)
python -c "import sys; sys.exit(0 if (3,11) <= sys.version_info[:2] <= (3,13) else 1)" 2>nul
if errorlevel 1 (
  echo Your Python version is not supported: moderngl/glcontext have no prebuilt files for it.
  echo Install Python 3.12 or 3.13, make a venv with it and run this from there:
  echo   py -3.13 -m venv .venv ^&^& .venv\Scripts\activate ^&^& build_installer.bat
  pause
  exit /b 1
)
python -c "import PySide6,numpy,PIL,moderngl,pyclipper,onnxruntime,rawpy" 2>nul
if errorlevel 1 python -m pip install PySide6 numpy Pillow moderngl pyclipper onnxruntime rawpy || goto :fail
python -c "import PyInstaller" 2>nul
if errorlevel 1 python -m pip install pyinstaller || goto :fail

set OUT=app-build-exec
set WORK=.cache\pyinstaller
python tools\svg_to_ico.py icon\app-icon\kiase-cut\app-Icon.svg .cache\app-icon.ico || goto :fail
if exist "%OUT%\kiasecut" rmdir /s /q "%OUT%\kiasecut"
if exist "%OUT%\kiasecut-engine" rmdir /s /q "%OUT%\kiasecut-engine"
if exist "%WORK%" rmdir /s /q "%WORK%"
python -m PyInstaller --noconfirm --clean --distpath "%OUT%" --workpath "%WORK%" ^
    packaging\kiasecut.spec || goto :fail
move "%OUT%\kiasecut-engine" "%OUT%\kiasecut\engine" >nul || goto :fail

set KDEN=
for %%D in ("%KIASECUT_MLT%" "%ProgramFiles%\Kdenlive" "%LOCALAPPDATA%\Programs\Kdenlive" "%ProgramFiles%\Shotcut") do if not defined KDEN if exist "%%~D\bin\libmlt-7.dll" set "KDEN=%%~D"
if /i "%~1"=="--bundle-mlt" (
  if not defined KDEN (
    echo Kdenlive not found ^(Program Files or %LOCALAPPDATA%\Programs^): nothing to bundle.
    goto :fail
  )
  echo Copying what MLT and ffmpeg need from %KDEN% ...
  rem (only melt, ffmpeg, ffprobe, MLT's modules and the DLLs they load: tools\mlt_bundle.py - not Kdenlive's whole bin)
  python tools\mlt_bundle.py "%KDEN%" "%OUT%\kiasecut\mlt" || goto :fail
) else (
  if not defined KDEN echo Warning: neither Kdenlive nor Shotcut found here ^(needed to run it^)
)
echo Built: %CD%\%OUT%\kiasecut\kiasecut.exe
if not defined KIASECUT_NOPAUSE pause
exit /b 0

:fail
echo Build failed (see above).
if not defined KIASECUT_NOPAUSE pause
exit /b 1
