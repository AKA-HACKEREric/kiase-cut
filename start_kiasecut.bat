@echo off
rem Start KiaseCut on Windows. KiaseCut runs on its own Python 3.13 in .venv beside this file: the first run makes it
rem (from an installed Python 3.13, or - asked first - a private copy fetched with uv into .python\, which changes
rem nothing on the system and needs no administrator) and installs the packages into it. An existing .venv that already
rem has everything is used as it is.
rem The program then runs without this window (pythonw, start_kiasecut.pyw), and KiaseCut.lnk is made beside this file:
rem started from that, no window opens at all. To keep the window and see the messages: set KIASECUT_CONSOLE=1
cd /d "%~dp0"
set "PYVER=3.13"
set "UV_VER=0.13.14"
set "UV_SHA=6590eab7ee7abf178b34ac8213e3b9ecff61c79c04a4f84cc381481cd0269113"
set "VPY=%~dp0.venv\Scripts\python.exe"
set "VPYW=%~dp0.venv\Scripts\pythonw.exe"
set "PKGS=PySide6 numpy Pillow moderngl pyclipper"

if exist "%VPY%" "%VPY%" -c "import PySide6,numpy,PIL,moderngl,pyclipper" 2>nul && goto :ready
rem an existing .venv (any version): complete it first, it is never thrown away unasked
if exist "%VPY%" (
  echo Installing the missing Python packages...
  "%VPY%" -m pip install %PKGS% && goto :ready
  "%VPY%" -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 13) else 1)" 2>nul && (
    pause
    exit /b 1
  )
  call :rebuild
  if errorlevel 1 exit /b 1
)
if not exist "%VPY%" (
  call :makevenv
  if errorlevel 1 (
    pause
    exit /b 1
  )
)
echo Installing the Python packages (first run only)...
"%VPY%" -m pip install --upgrade pip
"%VPY%" -m pip install %PKGS%
if errorlevel 1 (
  echo Installing the packages failed. Check the internet connection and run this again.
  pause
  exit /b 1
)

:ready
rem AI 去背 runs its networks with onnxruntime (1.25 or newer: DeformConv): fetched when it is missing or older (not needed to start)
"%VPY%" -c "import onnxruntime as o, sys; sys.exit(tuple(map(int, o.__version__.split('.')[:2])) < (1, 25))" 2>nul || "%VPY%" -m pip install -q -U --retries 1 --timeout 15 "onnxruntime>=1.25"
rem RAW photos are developed with rawpy (LibRaw): fetched when it is missing (not needed to start)
"%VPY%" -c "import rawpy" 2>nul || "%VPY%" -m pip install -q --retries 1 --timeout 15 rawpy
rem ffmpeg and MLT 7 (needed for export and video previews) both come with Kdenlive
if not exist "%LOCALAPPDATA%\Programs\Kdenlive\bin\libmlt-7.dll" if not exist "C:\Program Files\Kdenlive\bin\libmlt-7.dll" if not exist "C:\Program Files\Shotcut\libmlt-7.dll" if "%KIASECUT_MLT%"=="" call :mlt
rem a standalone ffmpeg on PATH as well (some PCs cannot use Kdenlive's copy)
where ffmpeg >nul 2>nul
if errorlevel 1 call :ffmpeg
rem development: an icon exported into icon\ (Lunacy) is copied to where the program reads it (tools\sync_icons.py)
if exist tools\sync_icons.py "%VPY%" tools\sync_icons.py
rem KIASE_START: the program to start (start_kiasedesign.bat sets it: kiasedesign); everything above is the same for both
if "%KIASE_START%"=="" set "KIASE_START=kiasecut"
rem render and marks print their results here (cli.py): they stay in this window
if /i "%~1"=="render" goto :console
if /i "%~1"=="marks" goto :console
if defined KIASECUT_CONSOLE goto :console
if not exist "%VPYW%" goto :console
if "%KIASE_START%"=="kiasecut" if not exist KiaseCut.lnk call :shortcut
start "" "%VPYW%" "%~dp0start_kiasecut.pyw" %*
exit /b 0

:console
"%VPY%" -m %KIASE_START% %*
pause
exit /b 0

:shortcut
rem KiaseCut.lnk: pythonw and start_kiasecut.pyw with the program's icon (it can be copied to the desktop)
if not exist .cache\app-icon.ico "%VPY%" tools\svg_to_ico.py icon\app-icon\kiase-cut\app-Icon.svg .cache\app-icon.ico
set "KC_DIR=%~dp0"
powershell -NoProfile -Command "$d=$env:KC_DIR; $s=(New-Object -ComObject WScript.Shell).CreateShortcut($d+'KiaseCut.lnk'); $s.TargetPath=$d+'.venv\Scripts\pythonw.exe'; $s.Arguments=[char]34+$d+'start_kiasecut.pyw'+[char]34; $s.WorkingDirectory=$d; if (Test-Path -LiteralPath ($d+'.cache\app-icon.ico')) { $s.IconLocation=$d+'.cache\app-icon.ico' }; $s.Save()"
exit /b 0

:rebuild
set "ANS="
set /p ANS=The packages do not install on this .venv. Make .venv again with Python %PYVER%? [Y/n] 
if /i "%ANS%"=="n" exit /b 1
rmdir /s /q .venv
exit /b 0

:makevenv
rem a .venv folder without its python.exe is a failed earlier try: nothing in it can be used
if exist .venv if not exist "%VPY%" rmdir /s /q .venv
rem 1. a Python 3.13 already installed (the py launcher knows every python.org install). The check is what Python
rem itself prints: the new Python install manager's py answers "no runtime installed" with exit code 0.
py -%PYVER% -c "import sys; print('kc' + '%%d%%d' %% sys.version_info[:2])" 2>nul | findstr "kc313" >nul
if not errorlevel 1 (
  echo Setting up .venv with the installed Python %PYVER% ^(first run only^)...
  py -%PYVER% -m venv .venv
  if exist "%VPY%" exit /b 0
  if exist .venv rmdir /s /q .venv
)
python -c "import sys; print('kc' + '%%d%%d' %% sys.version_info[:2])" 2>nul | findstr "kc313" >nul
if not errorlevel 1 (
  echo Setting up .venv with Python %PYVER% ^(first run only^)...
  python -m venv .venv
  if exist "%VPY%" exit /b 0
  if exist .venv rmdir /s /q .venv
)
rem 2. none: a private copy for KiaseCut only, after asking
echo.
echo KiaseCut needs Python %PYVER%, and it is not installed.
echo It can get its own copy into this folder ^(.python\, about 30 MB download^).
echo Your other Python versions and the system are not changed, and no administrator is needed.
set "ANS="
set /p ANS=Download Python %PYVER% for KiaseCut now? [Y/n] 
if /i "%ANS%"=="n" (
  echo Install Python %PYVER% from python.org yourself, then run this again.
  exit /b 1
)
call :getuv
if errorlevel 1 exit /b 1
set "UV_PYTHON_INSTALL_DIR=%~dp0.python"
"%UV%" python install %PYVER%
if errorlevel 1 (
  echo Downloading Python %PYVER% failed. Check the internet connection and run this again.
  exit /b 1
)
"%UV%" venv --seed --python %PYVER% .venv
if not exist "%VPY%" (
  echo Making .venv failed.
  exit /b 1
)
exit /b 0

:getuv
rem uv (astral.sh), a fixed version whose download is checked against its SHA-256 before it is used
set "UV=%~dp0.tools\uv\uv.exe"
if exist "%UV%" exit /b 0
echo Getting uv %UV_VER% ^(the tool that downloads Python^)...
if not exist "%~dp0.tools\uv" mkdir "%~dp0.tools\uv"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $z=Join-Path $env:TEMP 'kiasecut-uv.zip'; Invoke-WebRequest -UseBasicParsing -Uri 'https://github.com/astral-sh/uv/releases/download/%UV_VER%/uv-x86_64-pc-windows-msvc.zip' -OutFile $z; if ((Get-FileHash -Algorithm SHA256 $z).Hash -ne '%UV_SHA%') { Remove-Item $z; Write-Host 'The uv download does not match its checksum: not used.'; exit 1 }; Expand-Archive -Force $z '%~dp0.tools\uv'; Remove-Item $z"
if errorlevel 1 exit /b 1
if not exist "%UV%" exit /b 1
exit /b 0

:refreshpath
rem PATH as the system has it now (what a new window would get): a program winget just installed is found at once
for /f "usebackq delims=" %%p in (`powershell -NoProfile -Command "[Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')"`) do set "PATH=%%p"
exit /b 0

:mlt
echo ffmpeg and MLT not found ^(Kdenlive includes both^).
where winget >nul 2>nul
if errorlevel 1 (
  echo Please install Kdenlive from kdenlive.org, or set KIASECUT_MLT.
  exit /b 0
)
set "ANS="
set /p ANS=Install Kdenlive now with winget? [Y/n] 
if /i "%ANS%"=="n" exit /b 0
winget install --id KDE.Kdenlive -e
call :refreshpath
exit /b 0

:ffmpeg
where winget >nul 2>nul
if errorlevel 1 (
  echo ffmpeg not on PATH. Install it from ffmpeg.org and add it to PATH.
  exit /b 0
)
echo ffmpeg not found on PATH.
set "ANS="
set /p ANS=Install ffmpeg now with winget? [Y/n] 
if /i "%ANS%"=="n" exit /b 0
winget install --id Gyan.FFmpeg -e
call :refreshpath
where ffmpeg >nul 2>nul
if errorlevel 1 echo ffmpeg was installed but is not found yet: if export fails, close this window and run start_kiasecut.bat again.
exit /b 0
