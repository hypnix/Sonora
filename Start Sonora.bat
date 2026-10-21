@echo off
setlocal
cd /d "%~dp0"
set "ENV=%LOCALAPPDATA%\Sonora-env"
set "PY=%ENV%\Scripts\python.exe"
if not exist "%PY%" goto nocopy
"%ENV%\Scripts\python.exe" -c "import sys" >nul 2>&1
if not errorlevel 1 goto ready
echo Sonora's copy of its packages stopped working (Python was probably updated or removed).
echo Run Install Sonora.bat again to fix it.
pause
exit /b 1
:nocopy
call :findpython
:ready
if not defined PY (
  echo Python isn't installed. Run Install Sonora.bat first.
  pause
  exit /b 1
)
rem Keep the audio-only tools current (YouTube changes often; updates usually fix playback problems)
"%PY%" -m pip install -q -U -r requirements.txt --disable-pip-version-check
"%PY%" "%~dp0server.py"
exit /b

rem Sets PY to a Python 3.10+ python.exe: the one on PATH, or one installed for this Windows account. Empty if none.
:findpython
set "PY="
for /f "delims=" %%P in ('python -c "import sys; print(sys.executable) if sys.version_info >= (3, 10) else sys.exit(1)" 2^>nul') do set "PY=%%P"
if defined PY exit /b 0
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
  if exist "%%D\python.exe" "%%D\python.exe" -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=%%D\python.exe"
)
exit /b 0
