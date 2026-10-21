// ---------- Matching songs to YouTube ----------
const pending = new Map();
var skipped = new WeakMap();   // song -> videos passed over just for now (their audio failed)
function resolve(t, reject) {
  if (!t || t.video || t.err) return Promise.resolve(t);
  if (pending.has(t)) return pending.get(t);
  const skip = skipped.get(t);
  const p = api(`/api/search?title=${encodeURIComponent(t.title)}&artist=${encodeURIComponent(t.artist)}&ms=${t.durationMs || 0}` +
      (reject ? `&reject=${reject}` : '') + (skip ? `&skip=${skip.join(',')}` : ''))
    .then(v => { t.video = v; save(); return t; })
    .catch(() => { t.err = true; save(); setTimeout(() => delete t.err, 10 * 60e3); return t; })  // allow a retry later
    .finally(() => { pending.delete(t); renderQueue(); });
  pending.set(t, p);
  return p;
}
// In audio mode, get the next song's stream ready so it starts the moment this one ends.
function prefetchAudio() {
  if (videoMode || xf) return;
  const want = queue[idx + 1];
  resolve(want).then(n => {
    if (videoMode || !n?.video || queue[idx + 1] !== want) return;
    // Look up the stream first (a couple of seconds), then let the spare player buffer it.
    fetch('/api/prep?v=' + n.video.videoId).then(r => {
      if (!r.ok || videoMode || queue[idx + 1] !== want) return;
      bufferNext(n.video.videoId);
      if (crossfadeSec) { beats.want(queue[idx]?.video?.videoId); beats.want(n.video.videoId); }
    }).catch(() => {});
  });
}

// ---------- Playback ----------
// ---------- Listening history (for Your Wrapped) ----------
// Counts how long each song actually plays and saves one record per song to a file on this PC.
const listen = { t: null, secs: 0, at: 0 };
function listenStart(t) { listen.t = t; listen.secs = 0; listen.at = Date.now(); }
function listenEnd(finished) {
  const { t, secs, at } = listen;
  listen.t = null;
  if (!t || secs < 3) return;
  const body = JSON.stringify({ title: t.title, artist: t.artist, album: t.album || '', image: artOf(t), secs: Math.round(secs),
    duration: Math.round((t.durationMs || 0) / 1000), finished: !!finished, ts: Math.round(at / 1000) });
  navigator.sendBeacon('/api/listen', new Blob([body], { type: 'application/json' }));
  hubAt = 0;   // the home hub's data is now out of date
}
let lastListenTick = performance.now();
setInterval(() => {
  const now = performance.now(), dt = (now - lastListenTick) / 1000;
  lastListenTick = now;
  if (!playing || stale || !queue[idx]) return;
  if (listen.t !== queue[idx]) { listenEnd(false); listenStart(queue[idx]); }   // e.g. resumed after a reload
  listen.secs += Math.min(dt, 2);
}, 1000);
addEventListener('pagehide', () => listenEnd(false));
// Called whenever a song starts (normally or via crossfade).
// ---------- Radio ----------
// When the queue is about to run out, add similar songs from YouTube's mixes of what you've been playing.
let radioOn = store.get('radio', true), radioBusy = false;
const radioAvoid = new Set();
function maybeRadio() {
  if (radioOn && !radioBusy && idx >= 0 && queue.length && queue.length - idx - 1 <= 2) fillRadio();
}
async function fillRadio() {
  if (radioBusy) return;
  radioBusy = true; renderQueue();
  // Seed from your own recent songs (not earlier radio picks), so radio doesn't drift away from your taste.
  const played = queue.slice(0, Math.max(idx, 0) + 1).reverse();
  let seeds = played.filter(t => !t.radio && t.video).slice(0, 3);
  if (!seeds.length) seeds = played.filter(t => t.video).slice(0, 3);
  try {
    const r = await api('/api/radio', {
      seeds: seeds.map(t => t.video.videoId),
      exclude: queue.map(t => t.video?.videoId).filter(Boolean),
      recentArtists: played.slice(0, 6).map(t => firstArtist(t.artist)),
      avoidArtists: [...radioAvoid], count: 10,
    });
    radioBusy = false;
    if (r.tracks.length) { enqueue(r.tracks, false, true); toast(`Radio added ${songs(r.tracks.length)} like these`); }
  } catch (e) { radioBusy = false; toast('Radio: ' + e.message, true); }
  renderQueue();
}
$('list').addEventListener('click', e => {
  if (!e.target.closest('[data-act="radio"]')) return;
  radioOn = !radioOn; store.set('radio', radioOn);
  toast(radioOn ? 'Radio on: similar songs keep playing after the queue' : 'Radio off');
  renderQueue(); maybeRadio();
}, true);

function songStarted(t) {
  setTimeout(maybeRadio, 0);
  leveler.song(t);
  if ('mediaSession' in navigator) {
    navigator.mediaSession.metadata = new MediaMetadata({ title: t.title, artist: t.artist, album: t.album || '',
      artwork: [{ src: bigArt(artOf(t)), sizes: '640x640' }] });
  }
  document.title = `${t.title} · ${t.artist}`;
  listenStart(t);
}
// Called when the current song stops being the current song (finished = it played to the end).
function songFinished(finished) {
  // Skipping a radio song within 30 seconds steers the next radio picks away from that artist.
  if (!finished && listen.t?.radio && listen.secs < 30) radioAvoid.add(firstArtist(listen.t.artist));
  listenEnd(finished);
}

async function playIndex(i, reject) {
  if (i < 0 || i >= queue.length) return;
  homeOpen = false;   // (stay on Search if that's where the song was picked)
  songFinished(false);
  idx = i; queueEnded = false; animateQueue(); save(); render();
  const t = queue[i];
  await resolve(t, reject);
  if (idx !== i) return;                 // skipped while searching
  renderNowPlaying();
  if (t.err) { toast(`Couldn't find “${t.title}”, skipping`, true); return next(); }
  endVideoFallback();
  eng.load(t);
  songStarted(t);
  queue.slice(i + 1, i + 3).forEach(x => resolve(x).then(x => videoMode && musicVideo(x)));  // pre-match the next two
  prefetchAudio();
}

function next() {
  if (idx + 1 < queue.length) playIndex(idx + 1);
  else if (repeat !== 'off' && queue.length) playIndex(0);   // 'one' also loops if you skip past the end
  else { setPlaying(false); queueEnded = true; render(); if (radioOn) fillRadio(); }
}
function prev() {
  if (eng.time() > 3) return eng.seek(0);
  if (idx > 0) playIndex(idx - 1);
}
function togglePlay() {
  if ((idx < 0 || !queue[idx]) && queue.length) return playIndex(0);
  const t = queue[idx]; if (!t) return;
  if (!t.video) return playIndex(idx);
  if (playing) return eng.pause();
  eng.play();
  prefetchAudio();
}
// You said the match is wrong: remember that and play the next best one.
// auto = it just failed to play right now; try another match without marking this one as wrong.
function wrongVideo(auto) {
  const t = queue[idx]; if (!t?.video) return;
  if (!auto && videoMode && t.mv) {   // the music video is wrong: show the song's own match instead
    t.mv = null; loadedKey = null; toast('Trying another match…');
    return eng.load(t);
  }
  const bad = t.video.videoId;
  delete t.video; delete t.err; delete t.mv;
  if (auto) skipped.set(t, [...(skipped.get(t) || []), bad]);
  else toast('Trying another match…');
  playIndex(idx, auto ? undefined : bad);
}
// YouTube won't show some videos outside youtube.com (mostly label uploads). Rather than skip the song,
// play its audio and go back to video for the next one.
var videoFallback = false;   // (var: the now-playing bar reads it before this line runs)
function videoFailed() {
  const t = queue[idx]; if (!t?.video || !videoMode) return;
  toast('No video for this one, playing the audio', true);
  videoFallback = true;
  videoMode = false; loadedKey = null;
  if (playerReady) player.stopVideo();
  renderNowPlaying();
  eng.load(t);
}
function endVideoFallback() {
  if (!videoFallback) return;
  videoFallback = false;
  stopAudio(); videoMode = true; loadedKey = null;
  renderNowPlaying();
}

$('nextBtn').onclick = next;
$('prevBtn').onclick = prev;
$('playBtn').onclick = togglePlay;
$('match').addEventListener('click', e => { if (e.target.id === 'wrongBtn') wrongVideo(); if (e.target.id === 'songRadioBtn') songRadio(queue[idx]); });
$('repeatBtn').onclick = cycleRepeat;
renderSortBtn();
renderRepeat();
renderPlayIcon();
// ---------- Song radio ----------
// Radio from one song: the song itself, then 15 similar songs. If it's the song playing now,
// it keeps playing and radio replaces what's coming up next.
async function songRadio(t) {
  if (!t) return;
  toast(`Starting radio from “${t.title}”…`);
  await resolve(t);
  if (!t.video) return toast(`Couldn't find “${t.title}” on YouTube`, true);
  try {
    const r = await api('/api/radio', { seeds: [t.video.videoId], exclude: [t.video.videoId], recentArtists: [t.artist], count: 15 });
    const picks = r.tracks.filter(x => x.title.toLowerCase() !== t.title.toLowerCase());
    if (t === queue[idx]) {
      queue = queue.slice(0, idx + 1).concat(picks.map(x => ({ ...x, seq: ++seqN })));
      animateQueue(); save(); renderQueue(); prefetchAudio();
    } else {
      enqueue([trackOf(t), ...picks], true, true);
    }
    toast(`Song radio: ${songs(picks.length)} like “${t.title}”`);
  } catch (e) { toast(e.message, true); }
}

