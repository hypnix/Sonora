

# Sonora

<img src="static/logo.svg" alt="Sonora logo" width="120">

Sonora is a desktop music player for Windows that plays your **Spotify playlists** (and anything on **YouTube**)
through YouTube: no Spotify ads, no Spotify account needed, and an audio-only mode with no YouTube ads either.
It runs entirely on your own PC.

**Highlights:** gapless audio-only playback with crossfade and beat matching, an equalizer and volume leveling,
synced lyrics, smart shuffle, endless radio, DJ-style tempo ordering, your own "Wrapped" listening stats,
downloads with tags and cover art, a mini player, taskbar buttons, Discord status and a Stream Deck plugin.

> Sonora is a personal project. Audio-only mode and downloads use [yt-dlp](https://github.com/yt-dlp/yt-dlp) to play
> YouTube audio outside YouTube's own player, which YouTube's terms of service don't allow. Use it for your own
> listening, and respect artists' rights.

https://github.com/user-attachments/assets/d0111c4b-85ff-404f-86c4-19f752d53964

---

## Install

**You need:** Windows 10 or 11. There are two ways to install Sonora; both use the same data, so you can switch.

### Option 1: Sonora Setup.exe (easiest)
1. Get **`Sonora Setup.exe`** (from this repository's **Releases** page, or build it yourself: see *Building the
   installer* below) and double-click it.
2. Windows may say **"Windows protected your PC"** the first time, because the installer isn't signed with a paid
   certificate. Click **More info › Run anyway**.
3. That's it. It installs just for your Windows account (no admin prompt) into `%LOCALAPPDATA%\Programs\Sonora`,
   with Start menu and (if you tick it) Desktop shortcuts. Nothing else is needed: Python and everything Sonora uses
   come inside it.

### Option 2: from the source (Install Sonora.bat)
1. Download this repository (green **Code** button › **Download ZIP**, then unzip it), or `git clone` it.
2. Double-click **`Install Sonora.bat`**. In one go it:
   - installs **Python 3.13** for your Windows account if you don't already have Python 3.10 or newer (using
     Windows' built-in app installer, winget; it takes a minute or two)
   - makes Sonora its own private copy of its packages (`%LOCALAPPDATA%\Sonora-env`, so nothing else on your PC
     is affected, and OneDrive never syncs it), and installs them (`requirements.txt`: yt-dlp, deno, mutagen, pywebview), each within
     versions Sonora is tested with (yt-dlp always gets the newest, since it follows YouTube's changes)
   - puts **Sonora** shortcuts on your Desktop and in the Start menu

   On the rare PC without winget (some older Windows 10 setups), it tells you to install
   [Python](https://www.python.org/downloads/) yourself (tick **"Add python.exe to PATH"**), then run it again.
3. Open **Sonora**. Pin it to the taskbar from the Start menu if you like.

Keep the folder where it is after installing: the shortcuts point at it. (Moved it? Run the installer again.)

## Run
- **Desktop app** (the Sonora shortcut, or `pythonw app.py`): its own window with no console. Closing the window
  stops everything. It updates yt-dlp once a day in the background (YouTube changes often, and yt-dlp updates keep
  playback working); updates apply the next time it opens. The Setup.exe version downloads the new yt-dlp from
  PyPI itself and checks it against PyPI's checksum (`sonora/updates.py`). The window remembers its size.
- **Browser version** (Option 2 only): double-click `Start Sonora.bat` (or run `python server.py`) and it opens
  http://localhost:8765. The app and the browser version share your queue, playlists and settings.

Opening Sonora while it's already open just brings the window to the front.

## Uninstall
**Installed with Sonora Setup.exe:** Settings › Apps › Installed apps › **Sonora** › Uninstall. It removes the
program and its shortcuts, then asks whether to delete your data too (`%LOCALAPPDATA%\Sonora`: playlists, queue,
Wrapped history, settings). Keep it if you might come back: reinstalling picks it all up again.

**Installed with Install Sonora.bat:** double-click **`Uninstall Sonora.bat`**. It closes Sonora and removes the
Desktop and Start menu shortcuts, then asks before each of these (say N to keep it):
- **your data** in `%LOCALAPPDATA%\Sonora` (playlists, queue, Wrapped history, settings)
- **your downloaded songs** in `Music\Sonora`
- **the Python packages** that older versions of Sonora installed into Python itself (newer ones keep their own
  copy in `%LOCALAPPDATA%\Sonora-env`, which the uninstaller always removes)

Then delete the Sonora folder itself. Python itself is never removed (other programs may need it); to remove it
too, use Settings › Apps › Installed apps.

Either way, songs you downloaded stay in `Music\Sonora` until you delete them, and Sonora adds nothing that starts
with Windows. If you added the Stream Deck plugin, remove it in the Stream Deck app.

## Using Sonora

### Your music
- **Your Spotify** (left): your profile's public playlists. Click one to open it, ＋ to add it to the queue.
  - **⟳ Sync** fills and updates the list. Spotify no longer lets apps read profiles, so the first time it shows a
    **Sync** button to drag to your bookmarks bar. After that: open your Spotify profile › Public playlists ›
    Show all › click the bookmark. You can also paste playlist links there.
  - **Add YouTube (or any) songs to a Spotify playlist:** they're kept on this PC and play after Spotify's songs.
    Changes you make on Spotify still come through; your added songs stay (they don't appear in the Spotify app).
  - ✎ shows the songs you added (remove or reorder them) and has **Hide from list**.
- **Saved playlists:** your own playlists, stored on this PC. **Save** (above the queue) saves the queue as a
  playlist (or updates the one you loaded it from); ✎ **Edit** renames, reorders, removes songs or deletes it.
- **Your library** filters: **All / Pinned / Saved / Spotify / Recent**, 🔍 to find a playlist, ＋ for a new playlist
  or to paste a list of songs. Hover a playlist for ＋ (add to queue) and ⋯ (Pin, Edit, Download, Remove).
  📌 **Pinned** playlists sit at the top and come first in "Add to playlist".
- **Playlist panel:** clicking a playlist opens it in the middle with **Play**, **Shuffle**, add to queue, add
  to playlist, edit and download, plus a search box and **Sort** (playlist order, date added newest / oldest first,
  title, artist, album, duration shortest / longest). Hover a song for play next, add to queue or add to a playlist.
  ⤡ (or Esc) tucks it into a small header above the queue.
- **Search** (left): an artist, song or vibe ("lil uzi leaks", "2000s throwback") searches YouTube; play or queue
  results, add them to playlists, or **Start radio**. Paste a Spotify or YouTube / YouTube Music link (playlist,
  album or song) to open it, or press Ctrl+V anywhere with a link copied. **Have a list of songs? Paste it here**
  turns lines of `Artist - Song` into a playlist.

### Playing
- **Queue** (right): drag to reorder, hover for play next or remove, search it with `/`. **Sort** (arrows) has the same
  orders as playlists, plus **DJ order (tempo flow)**: rearranges the next 40 songs so the tempo flows smoothly from
  song to song like a DJ set (each song's tempo is worked out once, about 30 s for 40 new songs, then remembered).
- **Shuffle button** (or `S`) goes off, shuffle, smart shuffle. Shuffle is a plain random mix; off puts the songs still
  to come back in their own order. It stays on for the next playlist you play.
- **Smart shuffle** mixes the songs still to come, favouring ones you haven't heard lately and pushing back ones you
  keep skipping, never the same artist twice in a row. **Repeat** cycles off › whole queue › this song.
- **Radio** (switch at the bottom of the queue): when the queue runs out, adds similar songs from YouTube's mixes of
  what you've been playing, spread across artists. Skip one within 30 seconds and radio steers away from that artist.
  **Song radio** (radio icon on a song) plays that song and 15 like it.
- **Liked songs:** the heart next to the song (or `H`) keeps it in a **Liked songs** playlist, newest first. It's a normal
  saved playlist, so you can play, shuffle, download or edit it. The heart is in full screen and the mini player too.
- **Undo** (`Ctrl+Z`): puts the queue back after clearing, replacing or sorting it, or removing a song. The music keeps playing.
- **Carries on where you stopped:** reopening Sonora and pressing Play continues the song from the same spot.
- **Wrong song?** (under the song playing) swaps to the next-best YouTube match and remembers it.
- **Audio / video switch** (bottom right, or `V`): audio only (no YouTube ads, no gaps, keeps playing in the
  background) or the YouTube video. In video mode Sonora shows the official music video when there is one; if
  YouTube won't let a video play outside youtube.com, it plays that song's audio instead.
- **Volume:** up to **150%** with video off, to boost quiet uploads (YouTube's player stops at 100%). ↑/↓ = ±5%,
  M = mute, or scroll over it.
- **Keys** (press `?` in Sonora to see them): Space play/pause · Shift+→ / Shift+← next/previous · ↑/↓ volume · M mute · H like · R repeat · S shuffle (off / on / smart) ·
  V video · Q minimise the queue ·
  F full screen · L lyrics (in full screen: lyrics on / off) · `/` search the queue · Ctrl+Z undo · Esc close what's open.
  Tab, ↑/↓ and Enter move through the lists. Media keys work too.

### Sound (Audio adjuster, 🎚 next to the volume; video off only)
- **Equalizer:** presets (Bass boost, Vocals, Treble…) and a 6-band curve you drag.
- **Crossfade:** songs blend over 0–12 seconds.
  - **Match the beat:** the crossfade starts on a beat and the next song comes in on its first beat, in step. If the
    tempos are within 7% (or half / double time), the new song is sped up or slowed to match (pitch unchanged) and
    eases back afterwards; otherwise the overlap is kept to 2 bars. Songs without a steady beat get a plain crossfade.
- **Even out volume:** measures each song's loudness and turns it up or down (up to ±9 dB) so everything plays at
  the same level. It ignores quiet intros and your own volume, and remembers each song.
- **Sleep timer:** stops the music after 15, 30, 45 or 60 minutes (fading out first) or after this song. A moon in the
  player bar shows it's on. Works with video too.

### Looking at it
- **Full screen** (`F`, or click the cover): with Video on, the video itself fills the screen. With audio only: huge cover, title, visualizer and a song-coloured background, plus the
  current and next lyric line (switch them on or off with the lyrics button at the top, or `L`; remembered). Controls
  and the cursor hide after 3 seconds; F or Esc exits.
- **Lyrics** (`L`, or the lyrics button in the player bar): time-synced lyrics; the line being sung lights up and
  stays centred, click a line to jump there. With a playlist open they
  sit beside it, or in front of it (the button at the top of the lyrics switches). From [LRCLIB](https://lrclib.net) (free and open).
- **Minimise the queue** (`Q`, or the arrow next to its title): shrinks it to a thin strip; click the strip to bring it back.
- **Look** (🎨): **Colours** (match each cover, your own palette for background, glow, buttons and text, or Sonora's), **Visualizer** (bars, wave
  or off) and **Show on Discord**.
- **Mini player** (picture-in-picture button): a small always-on-top window with the cover, shuffle / previous /
  play-pause / next / repeat, like, add to playlist, volume (point at the speaker for a slider, click to mute) and a
  progress bar to click. Drag it by the cover or title; it remembers where you put it.
- **Taskbar:** hover Sonora's taskbar icon for Previous / Play-Pause / Next under the preview.

### Your Wrapped (chart icon next to the logo)
Hours listened, songs played, streaks, top artists and songs, when you listen and what you skip, for the last
7 days, 30 days, this year or all time. **Save as playlist** saves your 50 most played songs for that range (saving
again updates it). **Home** (click the logo) has Pick up where you left off, Smart shuffle everything, Rediscover
and your artists this week.

### Downloads
The download icons (on playlists, songs and the queue) save songs as `.m4a` files with title, artist, album and cover
art to `Music\Sonora\<playlist>`, plus a playlist file. Songs you already have are skipped, and Sonora plays them
from the file instead of YouTube. Progress is under the
download icon next to the logo.

### Discord status
Look › **Show on Discord** puts "Listening to <song>" on your Discord profile with the artist, cover and a time
bar, and clears it when you pause. It talks only to the Discord app on this PC, so Discord has to be open.
One-time setup, because Discord shows the status under an "application" you own: at
https://discord.com/developers/applications click **New Application**, name it **Sonora** (optionally upload
`branding/sonora-discord-1024.png` as its icon), copy the **Application ID**, and paste it into the box under the
switch in Look.

### Stream Deck (optional)
Got a Stream Deck? There's an optional plugin (made for the Stream Deck+): keys for play / pause, next, previous,
shuffle, repeat, now playing, add to playlist and opening Sonora, and dials for volume, seeking, tracks, a live
visualizer and saving to a playlist. It's a separate download: grab
**[`streamdeck/Sonora.streamDeckPlugin`](streamdeck/Sonora.streamDeckPlugin)** and double-click it. It isn't part
of the main **Download ZIP**, and Sonora doesn't need it. Details in [streamdeck/README.md](streamdeck/README.md).

## Privacy and security
- **Everything stays on your PC.** Sonora's server listens only on `127.0.0.1` (other devices can't reach it). It
  answers only requests addressed to `localhost` / `127.0.0.1`, and refuses requests that web pages from other sites
  send to it, so a website you visit can't read your library or control Sonora.
- **Only Sonora's own windows and tools.** Every request must carry Sonora's key, a random code kept in
  `%LOCALAPPDATA%\Sonora\api_token` (your Windows account's private folder, so other accounts on the PC can't read
  it). Sonora's windows get it when they open, and the Stream Deck plugin and taskbar buttons read it from that file.
  If you open `http://localhost:8765` in a browser that hasn't connected before, you'll see a **Connect** button:
  it opens Sonora in a new tab that has the key, and that browser stays connected from then on. (Programs running
  under your own account could still read the file, as they can read the rest of your files.)
- **What goes out:** playlist links to Spotify's public web pages (to read public playlists), song searches and
  audio to YouTube, song title / artist / album / length to LRCLIB for lyrics, and the song playing to the Discord
  app on your PC if you turn that on. No accounts, keys or tracking.
- **Your data** lives in `%LOCALAPPDATA%\Sonora` (not in this folder, and not synced by OneDrive):

| File | What it is |
|---|---|
| `queue_state.json` | your queue and position |
| `playlists.json` | your saved playlists |
| `profile.json` | your Spotify playlist list |
| `library.json` | pinned playlists, recent links, songs you added to Spotify playlists |
| `browser_settings.json` | settings shared by the app and the browser version (each window saves only what it changed) |
| `api_token` | Sonora's key (see Privacy and security) |
| `yt_cache.json` | YouTube matches and your "Wrong song?" picks |
| `listens.jsonl` | listening history for Wrapped (clear it from the Wrapped screen) |
| `downloads.json` | which downloaded file belongs to which song, so it plays from your PC |
| `lyrics_cache.json` | lyrics already looked up |
| `discord.json` | your Discord application ID |
| `cache/` | copies of Spotify playlists, so they open instantly (re-checked at most every 10 minutes) |
| `webview/`, `window.json`, `sonora.log` | the desktop app's browser storage, window size / mini player spot, error log |

Each file keeps its previous version next to it as `<name>.bak`. If a file is ever damaged, Sonora sets it aside as
`<name>.corrupt-<date>` (it never saves over it) and carries on from the `.bak`.

Delete the folder to start fresh.

## Project layout

| Path | What it is |
|---|---|
| `app.py` | the desktop app: runs the server and shows Sonora in its own window (pywebview), plus the mini player |
| `server.py` | starts the local server (`python server.py` is the browser version) |
| `sonora/` | the server, one file per part: `storage` (data files, safe saving, Sonora's key), `spotify`, `youtube` (matching, audio, search), `library` (saved playlists, pins), `history` (Wrapped, Home), `downloads`, `radio`, `lyrics`, `names` (artist-name rules), `remote` (Stream Deck / taskbar control), `net`, `web` (the web server and its `/api/` addresses), `updates` (keeps yt-dlp current in Sonora.exe) |
| `static/index.html` | the page's layout |
| `static/js/` | the player's code, one file per part (`01-core.js` ... `26-extras.js`); the server joins them, in order, into the one script the page loads (`/app.js`) |
| `static/sonora.css` | the page's look |
| `static/connect.js` | gives Sonora's key to every request the page makes |
| `static/mini.html` | the mini player |
| `taskbar.py`, `taskbar/` | the taskbar preview buttons |
| `discord_status.py` | Discord status (through the Discord app's local connection) |
| `Install Sonora.bat` | one-step setup: Python if needed, the packages, and the shortcuts |
| `installer/` | builds `Sonora Setup.exe` (see Building the installer below) |
| `Start Sonora.bat` | the browser version |
| `Uninstall Sonora.bat` | removes the shortcuts, and (if you say yes) your data, downloads and packages |
| `tests/` | automated checks (see Tests below) |
| `streamdeck/` | the optional Stream Deck plugin (not included in Download ZIP) |
| `branding/` | logos and icons |

## Building the installer
```
python installer/build_setup.py
```
Makes `dist/Sonora Setup.exe` (about 45 MB). It needs Inno Setup 6 (`winget install JRSoftware.InnoSetup`); the
script does the rest in a temp folder (a private Python environment with Sonora's packages and PyInstaller, so your
own Python isn't touched). `python installer/build_setup.py --test` makes `Sonora Test Setup.exe` instead, which
installs under a different name for trying a build without touching a real installation. The version number is
`__version__` in `sonora/__init__.py`.

## Tests
```
python -m unittest discover -s tests
```
About 20 seconds, no internet needed, and your own data is never touched (every test uses an empty temp folder).
They cover saving and recovering data files, the queue, listening history and Wrapped, downloads, how YouTube
failures are handled, title parsing, who may talk to the local server, bad requests, that the page's scripts parse,
and the Install / Start / Uninstall scripts (run against fake folders, with pip replaced by an echo).

Spotify and YouTube change their sites without warning, which is the usual reason something stops working. To check
that Sonora can still reach them (this one does use the internet):
```
python tests/live_check.py
```
It tries a Spotify playlist, a YouTube match, audio-only playback, YouTube search and lyrics, and says which work.
When one of them changes, Sonora also says so in plain words ("Spotify changed how its playlist pages work...")
instead of a cryptic error.

## Notes
- Spotify playlists have to be public. Sonora loads up to Spotify's 10,000-song maximum; a first load of a
  6,000-song playlist takes about 7 seconds, then it's instant.
- Only one window controls the queue at a time; if you open a second one, the older one asks you to reload.
- If audio stops working, close Sonora and run `Start Sonora.bat` once (it updates yt-dlp right away).
- Sonora is Windows-only (the desktop window, taskbar buttons and data folder use Windows features). The browser
  version's core may run elsewhere, but it isn't tested.
