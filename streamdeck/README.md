# Sonora for Stream Deck

An **optional** Stream Deck plugin that controls **Sonora**. It's completely separate from Sonora: install it,
update it or remove it without touching the app, and Sonora works fine without it. Made for the Stream Deck+, and
the keys work on any Stream Deck. Needs the Stream Deck app 6.5 or newer.

## Install / update / remove
- **Easiest:** download **[`Sonora.streamDeckPlugin`](Sonora.streamDeckPlugin)** (open it on GitHub and click the
  download button) and double-click it. The Stream Deck app installs it.
- **Or, from this folder:** double-click `Install.bat`. It closes Stream Deck, copies the plugin in, and starts
  Stream Deck again. Run it again to update.
- **Remove:** double-click `Uninstall.bat`, or right-click any Sonora action in the Stream Deck app › Uninstall.

Then in the Stream Deck app, find **Sonora** in the actions list on the right and drag what you want onto your deck.

## What it does

| Action | Where | What it does |
|---|---|---|
| Open Sonora | key | The Sonora logo. Press: open Sonora, or bring it to the front if it's already open |
| Now Playing | key | Shows the song's cover (dimmed with a ▶ when paused). Press: play / pause |
| Play / Pause | key | Shows ▶ or ❚❚. Press: play / pause |
| Next / Previous | keys | Next song / previous song (Previous restarts the song if it's a few seconds in) |
| Smart Shuffle | key | Shuffles what's coming up, songs you haven't heard lately first |
| Repeat | key | Off → whole queue → this song (the icon shows which) |
| Volume | dial | Turn: Sonora's volume (3% per click). Press or tap: mute / unmute. Strip: the % |
| Seek | dial | Turn: slowly rewind / fast-forward (2 s per click; spin it fast for 5 s per click). Press or tap: play / pause. Strip: cover, title, time and a progress bar |
| Visualizer | dial | Live bars on the touch strip. Put it on 2–4 dials and the bars spread across them (bass on the left). Turn: volume (shows the %). Press: mute / unmute. Tap: play / pause |
| Visualizer Key | key | Live bars on a key. Press: play / pause |
| Save to Playlist | dial | Strip: the song's cover and "Add to: <playlist>". Turn: choose the playlist (pinned ones first). Press or tap: add the song playing now (never twice) |
| Add to Playlist | key | The song's cover with a + badge (a ✓ right after adding). Press: add the song to the playlist chosen on the Save to Playlist dial |
| Track | dial | Turn: next / previous song. Press or tap: play / pause. Strip: cover, title, artist, position |

If Sonora isn't open, pressing any Sonora key or dial opens it.

The visualizer needs Sonora's audio-only mode (YouTube's video player can't be listened in on), and Sonora only
sends the levels while a Visualizer is on your deck. If the bars stay flat right after opening Sonora, click Play in
Sonora once (browsers only allow sound analysis after a click).

## How it works
The plugin talks to Sonora over `http://127.0.0.1:8765` (this PC only):
- `POST /api/control` with `{"action": "next"}`: actions are `playpause`, `play`, `pause`, `next`, `prev`, `prevtrack`,
  `volume` (value 0–150), `volup`, `voldown`, `mute`, `seek` (value: seconds, + or −), `seekto`, `shuffle`, `repeat`,
  `radio`, `video`, `fullscreen`, `savesong` (value: `saved:<id>` or `spotify:<link>`).
- `GET /api/nowplaying`: title, artist, album, cover, playing, volume, position, duration, repeat, index, total.
- `GET /api/viz/stream`: live visualizer levels (32 bands, 0–100) as Server-Sent Events, about 12 a second.

It's plain Node.js with no dependencies (Stream Deck runs it with its own Node 20).
Log: `%APPDATA%\Elgato\StreamDeck\Plugins\com.sonora.player.sdPlugin\logs\sonora.log`.

## Files
- `Sonora.streamDeckPlugin`: the one-file installer (rebuild it with `python tools/build_plugin.py`).
- `com.sonora.player.sdPlugin/manifest.json`: the actions, icons and dial layouts.
- `com.sonora.player.sdPlugin/bin/plugin.js`: the plugin.
- `com.sonora.player.sdPlugin/layouts/*.json`: the touch-strip layouts (Track, Seek, Volume, Visualizer, Save).
- `tools/make_icons.py`: redraws the icons (`python tools/make_icons.py`).
- `Install.bat`, `Uninstall.bat`: install from this folder, or remove.
