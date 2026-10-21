@echo off
rem Removes Sonora from this PC: closes it, deletes the shortcuts, and (only if you say yes to each) your data,
rem your downloaded songs and the Python packages it installed. Nothing is deleted without asking except the shortcuts.
setlocal
cd /d "%~dp0"
set "SONORA_DIR=%~dp0"

echo This removes Sonora from this PC.
choice /c YN /n /m "Continue? [Y/N] "
if errorlevel 2 exit /b 0

echo.
echo Closing Sonora if it's open...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$d = $env:SONORA_DIR.TrimEnd('\');" ^
  "$p = @(Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^pythonw?\.exe$' -and $_.CommandLine -and $_.CommandLine.Contains($d) });" ^
  "foreach ($x in $p) { $g = Get-Process -Id $x.ProcessId -ErrorAction SilentlyContinue; if ($g) { [void]$g.CloseMainWindow() } }" ^
  "if ($p.Count) { Start-Sleep -Seconds 3 }" ^
  "foreach ($x in $p) { Stop-Process -Id $x.ProcessId -Force -ErrorAction SilentlyContinue }"

echo Removing the shortcuts...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "foreach ($dir in @([Environment]::GetFolderPath('Desktop'), (Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'))) {" ^
  "  $f = Join-Path $dir 'Sonora.lnk'; if (Test-Path -LiteralPath $f) { Remove-Item -LiteralPath $f -Force; Write-Host ('  removed ' + $f) } }"

echo.
echo Your playlists, queue, listening history (Wrapped) and settings are in:
echo   %LOCALAPPDATA%\Sonora
echo Keep them if you might reinstall later: Sonora picks them up again.
choice /c YN /n /m "Delete your Sonora data? [Y/N] "
if errorlevel 2 goto keepdata
if exist "%LOCALAPPDATA%\Sonora\" rd /s /q "%LOCALAPPDATA%\Sonora"
if exist "%LOCALAPPDATA%\Playlist Queue\" rd /s /q "%LOCALAPPDATA%\Playlist Queue"
echo   deleted
:keepdata

if not exist "%USERPROFILE%\Music\Sonora\" goto nodownloads
echo.
echo Songs you downloaded are in:
echo   %USERPROFILE%\Music\Sonora
choice /c YN /n /m "Delete your downloaded songs? [Y/N] "
if errorlevel 2 goto nodownloads
rd /s /q "%USERPROFILE%\Music\Sonora"
echo   deleted
:nodownloads

echo.
if not exist "%LOCALAPPDATA%\Sonora-env\" goto oldpackages
rd /s /q "%LOCALAPPDATA%\Sonora-env"
echo Removed Sonora's own copy of its packages (%LOCALAPPDATA%\Sonora-env).
echo (Python itself stays: remove it from Settings, Apps, Installed apps if you want it gone too.)
goto keeppackages
:oldpackages
echo Older versions of Sonora installed these Python packages into Python itself: yt-dlp, deno, mutagen,
echo pywebview. Say N if other programs on this PC might use them. (Python itself stays: remove it from
echo Settings, Apps, Installed apps if you want it gone too.)
choice /c YN /n /m "Uninstall them? [Y/N] "
if errorlevel 2 goto keeppackages
call :findpython
if not defined PY (
  echo   Python wasn't found, so there's nothing to uninstall.
  goto keeppackages
)
"%PY%" -m pip uninstall -y -q yt-dlp deno mutagen pywebview --disable-pip-version-check
echo   uninstalled
:keeppackages

echo.
echo Done. To finish, delete this folder:
echo   %~dp0
echo If you added the Stream Deck plugin, remove it in the Stream Deck app.
pause
exit /b 0

rem Sets PY to a Python 3.10+ python.exe: the one on PATH, or one installed for this Windows account. Empty if none.
:findpython
set "PY="
for /f "delims=" %%P in ('python -c "import sys; print(sys.executable) if sys.version_info >= (3, 10) else sys.exit(1)" 2^>nul') do set "PY=%%P"
if defined PY exit /b 0
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
  if exist "%%D\python.exe" "%%D\python.exe" -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=%%D\python.exe"
)
exit /b 0
