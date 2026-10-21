// ---------- Playback engine ----------
// Two ways to play a song: the YouTube player (video on), or a plain <audio> element fed by the
// local server (video off: audio only, no ads, keeps playing with the screen off).
// Two <audio> elements: one plays while the other quietly buffers the next song, then they swap,
// so there's no gap between songs.
let audioEl = $('audio'), spareEl = $('audio2');
let loadedKey = null, audioStartAt = 0, pendingCue = null;
// Video mode shows the song's music video when there is one: song matches are mostly label audio
// uploads, which YouTube won't show outside youtube.com.
const vidOf = t => (videoMode && t.mv) || t.video.videoId;
const keyOf = t => (videoMode ? 'v:' : 'a:') + vidOf(t);
var mvLookups = new WeakMap();
function musicVideo(t) {
  if (!t?.video || t.mv !== undefined) return Promise.resolve(t);
  if (!mvLookups.has(t)) mvLookups.set(t, api(`/api/musicvideo?title=${encodeURIComponent(t.title)}&artist=${encodeURIComponent(t.artist)}&ms=${t.durationMs || 0}`)
    .then(v => { t.mv = v.videoId; }, () => { t.mv = null; })
    .then(() => { mvLookups.delete(t); return t; }));
  return mvLookups.get(t);
}
const audioUrl = id => sonoraUrl('/api/audio/' + id);   // (with Sonora's key: see connect.js)
function clearAudio(el) { el.pause(); el.removeAttribute('src'); el.load(); }
// Each player's volume = your volume × its fade level (1 normally; changes during a crossfade).
let baseVolume = 0.8;
const fadeLevel = new Map();
function applyElVolume(el) { el.volume = Math.max(0, Math.min(1, baseVolume * (fadeLevel.get(el) ?? 1))); }
function stopAudio() { clearAudio(audioEl); clearAudio(spareEl); }
function bufferNext(id) {
  if (xf) return;   // the spare player is busy fading out the previous song
  if (spareEl.getAttribute('src') === audioUrl(id) || audioEl.getAttribute('src') === audioUrl(id)) return;
  spareEl.src = audioUrl(id);
  spareEl.load();
}
const eng = {
  load(t, startAt = 0, autoplay = true) {
    finishCrossfade();
    if (videoMode && t.mv === undefined) {   // look up the music video first (about a second)
      stopAudio();
      return musicVideo(t).then(() => { if (queue[idx] === t && videoMode) this.load(t, startAt, autoplay); });
    }
    loadedKey = keyOf(t);
    if (videoMode) {
      stopAudio();
      const opts = { videoId: vidOf(t), startSeconds: startAt };
      if (!playerReady) { pendingCue = { opts, autoplay }; return; }
      autoplay ? player.loadVideoById(opts) : player.cueVideoById(opts);
    } else {
      if (playerReady) player.stopVideo();
      const url = audioUrl(t.video.videoId);
      if (spareEl.getAttribute('src') === url) {   // already buffered: swap players
        clearAudio(audioEl);
        [audioEl, spareEl] = [spareEl, audioEl];
        audioEl.muted = spareEl.muted; applyElVolume(audioEl);
        if (startAt) audioEl.currentTime = startAt;
      } else if (audioEl.getAttribute('src') !== url) {
        audioStartAt = startAt;
        audioEl.src = url;
      } else audioEl.currentTime = startAt;
      fx.resume();
      if (autoplay) audioEl.play().catch(() => {});
    }
  },
  cue(t, startAt = 0) {
    // Show the current song without starting it. Audio is fetched lazily on Play.
    if (videoMode) this.load(t, startAt, false);
    else { loadedKey = null; audioStartAt = startAt; }
  },
  play() {
    const t = queue[idx];
    if (t?.video && loadedKey !== keyOf(t)) return this.load(t, audioStartAt);
    if (!videoMode) fx.resume();
    videoMode ? playerReady && player.playVideo() : audioEl.play().catch(() => {});
  },
  pause() { finishCrossfade(); videoMode ? playerReady && player.pauseVideo() : audioEl.pause(); },
  seek(s) {
    finishCrossfade();
    if (loadedKey !== (queue[idx]?.video && keyOf(queue[idx]))) { audioStartAt = s; return; }
    videoMode ? playerReady && player.seekTo(s, true) : (audioEl.currentTime = s);
  },
  time() { return (videoMode ? (playerReady ? player.getCurrentTime?.() : 0) : audioEl.currentTime) || 0; },
  duration() {
    const d = videoMode ? (playerReady ? player.getDuration?.() : 0) : audioEl.duration;
    return isFinite(d) && d > 0 ? d : (queue[idx]?.durationMs || 0) / 1000;
  },
  volume(v) {
    // Up to 100% is the players' own volume; above that (audio-only) an extra gain stage boosts it.
    baseVolume = Math.min(v, 100) / 100;
    for (const el of [audioEl, spareEl]) { applyElVolume(el); el.muted = v == 0; }
    fx.boost = !videoMode && v > 100 ? v / 100 : 1;
    fx.apply();
    if (playerReady) { player.setVolume(Math.min(v, 100)); v == 0 ? player.mute() : player.unMute(); }
  },
};

const PLAY_ICON = '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path class="solid" d="m7 4 13 8-13 8z"/></svg>';
const PAUSE_ICON = '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><rect class="solid" x="6" y="4" width="4" height="16" rx="1"/><rect class="solid" x="14" y="4" width="4" height="16" rx="1"/></svg>';
const REPEAT_ICON = '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="m17 2 4 4-4 4"/><path d="M3 11v-1a4 4 0 0 1 4-4h14"/><path d="m7 22-4-4 4-4"/><path d="M21 13v1a4 4 0 0 1-4 4H3"/></svg>';
const REPEAT_ONE_ICON = '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="m17 2 4 4-4 4"/><path d="M3 11v-1a4 4 0 0 1 4-4h14"/><path d="m7 22-4-4 4-4"/><path d="M21 13v1a4 4 0 0 1-4 4H3"/><path d="M11 10h1v4"/></svg>';
// Which playlist the queue was started from, so its Play button can act as play/pause
let queueFrom = store.get('queueFrom', null);
const plIsPlaying = p => !!p && queueFrom === p.key && !!queue[idx] && !queueEnded;
const plPlayIcon = () => plIsPlaying(plOpen) && playing ? PAUSE_ICON : PLAY_ICON;
const plPlayTitle = () => plIsPlaying(plOpen) ? (playing ? 'Pause' : 'Resume') : 'Play';
function renderPlayIcon() {
  $('playBtn').innerHTML = $('fsPlay').innerHTML = playing ? PAUSE_ICON : PLAY_ICON;
  if (typeof reportNowPlaying === 'function') reportNowPlaying();
  // The playlist panel's Play buttons follow the player when that playlist is the one playing
  document.querySelectorAll('[data-pact="play"]').forEach(b => { b.innerHTML = plPlayIcon(); b.title = plPlayTitle(); });
}
function renderRepeat() {
  if (typeof reportNowPlaying === 'function') reportNowPlaying();
  const b = $('repeatBtn');
  b.innerHTML = repeat === 'one' ? REPEAT_ONE_ICON : REPEAT_ICON;
  b.classList.toggle('on', repeat !== 'off');
  b.title = { off: 'Repeat: off', all: 'Repeat: whole queue', one: 'Repeat: this song' }[repeat] + ' (click to change, R)';
  const f = $('fsRepeat');
  f.innerHTML = b.innerHTML; f.title = b.title; f.classList.toggle('on', repeat !== 'off');
}
function cycleRepeat() {
  repeat = { off: 'all', all: 'one', one: 'off' }[repeat];
  renderRepeat(); save();
  toast({ off: 'Repeat off', all: 'Repeating the queue', one: 'Repeating this song' }[repeat]);
}
