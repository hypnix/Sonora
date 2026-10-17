@echo off
rem Sets Sonora up on this PC: installs the Python packages it needs, then makes "Sonora" shortcuts on the
rem Desktop and in the Start menu that open the desktop app (no console window). Safe to run again.
cd /d "%~dp0"

where python >nul 2>&1
if errorlevel 1 (
  echo Python isn't installed. Get Python 3.10 or newer from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" during setup, then run this again.
  pause
  exit /b 1
)

echo Installing the packages Sonora needs...
python -m pip install -q -U -r requirements.txt --disable-pip-version-check
if errorlevel 1 (
  echo The packages didn't install. Check your internet connection and try again.
  pause
  exit /b 1
)

echo Making the Sonora shortcuts...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$py = Join-Path (Split-Path (Get-Command python).Source) 'pythonw.exe';" ^
  "$app = Join-Path (Get-Location) 'app.py'; $ws = New-Object -ComObject WScript.Shell;" ^
  "foreach ($dir in @([Environment]::GetFolderPath('Desktop'), (Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'))) {" ^
  "  $s = $ws.CreateShortcut((Join-Path $dir 'Sonora.lnk')); $s.TargetPath = $py; $s.Arguments = '\"' + $app + '\"';" ^
  "  $s.WorkingDirectory = (Get-Location).Path; $s.IconLocation = (Join-Path (Get-Location) 'sonora.ico') + ',0';" ^
  "  $s.Description = 'Sonora music player'; $s.Save(); Write-Host ('  ' + $s.FullName) }"

echo.
echo Done. Open Sonora from the Desktop or the Start menu (you can pin it to the taskbar from there).
pause
