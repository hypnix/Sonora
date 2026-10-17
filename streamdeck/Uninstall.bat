@echo off
rem Removes the Sonora plugin from the Stream Deck app. Sonora itself isn't touched.
set "DEST=%APPDATA%\Elgato\StreamDeck\Plugins\com.sonora.player.sdPlugin"
taskkill /im StreamDeck.exe /f >nul 2>&1
timeout /t 2 /nobreak >nul
if exist "%DEST%" rmdir /s /q "%DEST%"
start "" "C:\Program Files\Elgato\StreamDeck\StreamDeck.exe"
echo The Sonora plugin was removed from Stream Deck.
timeout /t 5 >nul
