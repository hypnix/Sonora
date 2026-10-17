@echo off
cd /d "%~dp0"
rem Keep the audio-only tools current (YouTube changes often; updates usually fix playback problems)
python -m pip install -q -U -r requirements.txt --disable-pip-version-check
python "%~dp0server.py"
