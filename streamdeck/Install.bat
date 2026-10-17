@echo off
rem Installs (or updates) the Sonora plugin in the Stream Deck app, then restarts Stream Deck.
set "SRC=%~dp0com.sonora.player.sdPlugin"
set "DEST=%APPDATA%\Elgato\StreamDeck\Plugins\com.sonora.player.sdPlugin"
echo Closing Stream Deck...
taskkill /im StreamDeck.exe /f >nul 2>&1
timeout /t 2 /nobreak >nul
echo Installing the Sonora plugin...
robocopy "%SRC%" "%DEST%" /MIR /XD logs /NFL /NDL /NJH /NJS /NP >nul
echo Starting Stream Deck...
start "" "C:\Program Files\Elgato\StreamDeck\StreamDeck.exe"
echo.
echo Done. In the Stream Deck app, find "Sonora" in the actions list on the right and drag
echo the keys (Now Playing, Play/Pause, Next, Previous, Shuffle, Repeat) and dials (Volume, Seek, Track)
echo onto your Stream Deck+.
timeout /t 8 >nul
