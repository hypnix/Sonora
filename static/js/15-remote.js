// ---------- Remote control (Stream Deck plugin, etc.) ----------
// Commands arrive from the local server; this window reports what it's playing so a remote can show it.
var CLIENT_ID = Math.random().toString(36).slice(2, 10);   // var: may be read before this line runs
const REMOTE = {
  playpause: () => togglePlay(), play: () => eng.play(), pause: () => eng.pause(),
  next: () => next(), prev: () => prev(),
  prevtrack: () => { if (idx > 0) playIndex(idx - 1); else eng.seek(0); },   // always the previous song (dials)
  volume: v => setVolume(+v), volup: v => setVolume(volume + (+v || 5)), voldown: v => setVolume(volume - (+v || 5)),
  mute: () => toggleMute(),
  seek: v => eng.seek(Math.max(0, Math.min(eng.duration() - 1, eng.time() + (+v || 0)))),
  seekto: v => eng.seek(+v || 0),
  shuffle: v => ['off', 'on', 'smart'].includes(v) ? setShuffle(v) : cycleShuffle(), repeat: () => cycleRepeat(),
  radio: () => { radioOn = !radioOn; store.set('radio', radioOn); renderQueue(); maybeRadio(); toast(radioOn ? 'Radio on' : 'Radio off'); },
  video: () => setVideoMode(!(videoMode || videoFallback)), fullscreen: () => fsOpen ? closeFs() : openFs(),
  vizon: () => remoteViz.start(), vizoff: () => remoteViz.stop(),
  savesong: v => saveCurrentSong(v), like: () => toggleLike(),
};
// Add the song playing now to a playlist ("saved:<id>" or "spotify:<url>"), once: never twice in the same playlist.
// The result goes back to the remote in the next now-playing report.
let lastSave = null;
async function saveCurrentSong(target) {
  const t = queue[idx]; if (!t || !target) return;
  const [kind, ...rest] = String(target).split(':'), key = rest.join(':');
  let result = 'added', name = '';
  try {
    const pl = kind === 'saved' ? await api('/api/playlists/' + key) : await api('/api/playlist?url=' + encodeURIComponent(key));
    name = pl.name;
    if (pl.tracks.some(x => songId(x) === songId(t) || likeKey(x) === likeKey(t))) result = 'already';
    else if (kind === 'saved') await api('/api/playlists/' + key, { append: [trackOf(t)] });
    else lib = await api('/api/library', { playlist: key, append: [trackOf(t)] });
    toast(result === 'added' ? `Added “${t.title}” to “${name}”` : `“${t.title}” is already in “${name}”`);
    refreshOpenPl(key); loadLibrary();
  } catch (e) { result = 'error'; toast(e.message, true); }
  lastSave = { target, result, name, at: Date.now() };
  reportNowPlaying();
}
// Visualizer levels for a remote (the Stream Deck): 32 bands, ~12 times a second, only while it's showing them
// and only from the window that's playing. Needs the audio-only mode (YouTube's video player can't be listened to).
const remoteViz = {
  timer: 0, freq: null,
  start() {
    fx.remote = true;
    // The audio chain can only start after you've clicked in Sonora; otherwise it starts with your next click or Play.
    if (!fx.ctx && playing && !videoMode && navigator.userActivation?.hasBeenActive) fx.resume();
    if (!this.timer) this.timer = setInterval(() => this.tick(), 80);
  },
  stop() { fx.remote = false; clearInterval(this.timer); this.timer = 0; },
  tick() {
    const an = fx.analyser;
    if (!an || !playing || videoMode || fx.ctx?.state !== 'running') return;
    const freq = this.freq || (this.freq = new Uint8Array(an.frequencyBinCount));
    an.getByteFrequencyData(freq);
    const n = 32, hzPerBin = fx.ctx.sampleRate / an.fftSize, out = [];
    for (let i = 0; i < n; i++) {   // log-spaced bands from 40 Hz to 16 kHz, like the on-screen bars
      const lo = Math.floor(40 * Math.pow(400, i / n) / hzPerBin), hi = Math.max(lo + 1, Math.floor(40 * Math.pow(400, (i + 1) / n) / hzPerBin));
      let v = 0; for (let k = lo; k < hi && k < freq.length; k++) v = Math.max(v, freq[k]);
      out.push(Math.round(Math.pow(v / 255, 1.6) * 100));
    }
    fetch('/api/viz', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ b: out }), keepalive: true }).catch(() => {});
  },
};
(function listenForRemote() {
  if (!('EventSource' in window)) return;
  const es = new EventSource('/api/control/events?id=' + CLIENT_ID);
  es.onmessage = e => {
    try { const { action, value } = JSON.parse(e.data); REMOTE[action]?.(value); reportNowPlaying(); }
    catch (err) { logError(`remote: ${err}`); }
  };
  es.onerror = () => { es.close(); setTimeout(listenForRemote, 3000); };   // e.g. the server restarted
})();
var npTimer = null;   // var: reportNowPlaying can be called (e.g. by the volume setup) before this line runs
function reportNowPlaying() {
  clearTimeout(npTimer);
  npTimer = setTimeout(() => {
    const t = queue[idx];
    const np = {
      client: CLIENT_ID || '', title: t?.title || '', artist: t?.artist || '', album: t?.album || '', image: artOf(t) || '',
      playing: !!playing && !!t, volume, volumeMax: maxVolume(), muted: volume === 0, position: Math.round(eng.time() || 0), duration: Math.round(eng.duration() || 0),
      repeat, shuffle: shuffleMode, radio: radioOn, video: videoMode, index: idx + 1, total: queue.length, lastSave, liked: isLiked(t),
    };
    fetch('/api/nowplaying', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(np) }).catch(() => {});
  }, 150);
}
setInterval(reportNowPlaying, 10000);   // keeps the position honest (the server moves it on in between)

if ('mediaSession' in navigator) {
  navigator.mediaSession.setActionHandler('nexttrack', next);
  navigator.mediaSession.setActionHandler('previoustrack', prev);
  navigator.mediaSession.setActionHandler('play', () => eng.play());
  navigator.mediaSession.setActionHandler('pause', () => eng.pause());
  try { navigator.mediaSession.setActionHandler('seekto', d => eng.seek(d.seekTime)); } catch {}
}
let tabbed = false;   // whether you last moved around with Tab or with the mouse
addEventListener('keydown', e => { if (e.key === 'Tab') tabbed = true; }, true);
addEventListener('pointerdown', () => { tabbed = false; }, true);
document.addEventListener('keydown', e => {
  const el = e.target, slider = el.type === 'range';
  if (document.querySelector('dialog[open]') || (!slider && el.closest?.('input, textarea, select'))) return;
  if ((e.key === 'z' || e.key === 'Z') && (e.ctrlKey || e.metaKey) && !e.shiftKey) { e.preventDefault(); return undoQueue(); }
  if (e.ctrlKey || e.metaKey || e.altKey) return;   // Ctrl+V pastes a link, it doesn't turn Video on
  if (slider && /^(Arrow|Home|End|Page)/.test(e.key) && !e.shiftKey) return;   // sliders keep their own arrow keys
  if (slider && e.shiftKey && /^Arrow(Left|Right)/.test(e.key)) e.preventDefault();
  if (e.code === 'Space' && tabbed && el.matches?.('button')) return;   // reached with Tab: Space presses it (after a click it's play / pause)
  if (e.key === 'h' || e.key === 'H') toggleLike();
  if (e.key === '?') { e.preventDefault(); $('keysDlg').showModal(); }
  if (e.code === 'Space') { e.preventDefault(); togglePlay(); }
  if (e.key === 'ArrowRight' && e.shiftKey) next();
  if (e.key === 'ArrowLeft' && e.shiftKey) prev();
  if (e.key === '/') { e.preventDefault(); if (queueMin) setQueueMin(false); $('filter').focus(); }
  if (e.key === 'v' || e.key === 'V') setVideoMode(!(videoMode || videoFallback));
  if ((e.key === 's' || e.key === 'S')) cycleShuffle();
  if ((e.key === 'q' || e.key === 'Q')) setQueueMin(!queueMin);
  if (e.key === 'r' || e.key === 'R') cycleRepeat();
  if (e.key === 'f' || e.key === 'F') fsOpen ? closeFs() : openFs();
  if (e.key === 'l' || e.key === 'L') fsOpen ? videoMode || toggleFsLyrics() : toggleLyrics();
  if (e.key === 'Escape' && fsOpen) closeFs();
  if (e.key === 'Escape' && !$('wrapped').hidden) closeWrapped();
  if (e.key === 'ArrowUp' || e.key === 'ArrowDown') { e.preventDefault(); setVolume(volume + (e.key === 'ArrowUp' ? 5 : -5)); toast(`Volume ${volume}%`); }
  if (e.key === 'm' || e.key === 'M') { toggleMute(); toast(volume ? `Volume ${volume}%` : 'Muted'); }
});

