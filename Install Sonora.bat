@echo off
rem Sets Sonora up on this PC in one step: installs Python if it's missing (with Windows' app installer, winget),
rem installs the Python packages Sonora needs into its own private copy (%LOCALAPPDATA%\Sonora-env, so nothing
rem else on this PC is affected, and OneDrive never syncs it), then makes "Sonora" shortcuts on the Desktop and in the Start menu that open the desktop
rem app (no console window). Safe to run again.
setlocal
cd /d "%~dp0"

call :findpython
if defined PY goto havepython

echo Sonora needs Python 3.10 or newer, and it isn't installed yet.
where winget >nul 2>&1
if errorlevel 1 goto nowinget
echo Installing Python 3.13 for your Windows account (this takes a minute or two)...
call winget install --exact --id Python.Python.3.13 --scope user --silent --accept-package-agreements --accept-source-agreements
call :findpython
if defined PY goto havepython
echo.
echo Python didn't install. Check your internet connection and run this again, or install Python yourself:
goto manual

:nowinget
echo This PC can't install it automatically. Install it yourself, then run this again:
:manual
echo   https://www.python.org/downloads/   (tick "Add python.exe to PATH" during setup)
pause
exit /b 1

:havepython
echo Using Python: %PY%
set "ENV=%LOCALAPPDATA%\Sonora-env"
rem The copy is tied to the Python it was made from: if that Python was removed or replaced, make a new one
if not exist "%ENV%\Scripts\python.exe" goto makeenv
"%ENV%\Scripts\python.exe" -c "import sys" >nul 2>&1
if not errorlevel 1 goto haveenv
echo Sonora's copy of its packages stopped working (Python was probably updated or removed). Making a new one...
rd /s /q "%ENV%"
:makeenv
if not exist "%ENV%\Scripts\python.exe" (
  echo Making Sonora's own copy of its packages, in %ENV% ...
  "%PY%" -m venv "%ENV%"
  if errorlevel 1 (
    echo That didn't work. Try running this again, or reinstall Python.
    pause
    exit /b 1
  )
)
:haveenv
set "PY=%ENV%\Scripts\python.exe"
echo Installing the packages Sonora needs...
"%PY%" -m pip install -q -U -r requirements.txt --disable-pip-version-check
if errorlevel 1 (
  echo The packages didn't install. Check your internet connection and try again.
  pause
  exit /b 1
)

echo Making the Sonora shortcuts...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$py = Join-Path (Split-Path $env:PY) 'pythonw.exe';" ^
  "$app = Join-Path (Get-Location) 'app.py'; $ws = New-Object -ComObject WScript.Shell;" ^
  "foreach ($dir in @([Environment]::GetFolderPath('Desktop'), (Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'))) {" ^
  "  $s = $ws.CreateShortcut((Join-Path $dir 'Sonora.lnk')); $s.TargetPath = $py; $s.Arguments = '\"' + $app + '\"';" ^
  "  $s.WorkingDirectory = (Get-Location).Path; $s.IconLocation = (Join-Path (Get-Location) 'sonora.ico') + ',0';" ^
  "  $s.Description = 'Sonora music player'; $s.Save(); Write-Host ('  ' + $s.FullName);" ^
  "  & $env:PY (Join-Path (Get-Location) 'taskbar.py') --app-id $s.FullName }"

echo.
echo Done. Open Sonora from the Desktop or the Start menu (you can pin it to the taskbar from there).
pause
exit /b 0

rem Sets PY to the full path of a Python 3.10+ python.exe: the one on PATH, or one installed for this
rem Windows account (where winget puts it; a new install isn't on this window's PATH yet). Empty if none.
:findpython
set "PY="
for /f "delims=" %%P in ('python -c "import sys; print(sys.executable) if sys.version_info >= (3, 10) else sys.exit(1)" 2^>nul') do set "PY=%%P"
if defined PY exit /b 0
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
  if exist "%%D\python.exe" "%%D\python.exe" -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=%%D\python.exe"
)
exit /b 0
