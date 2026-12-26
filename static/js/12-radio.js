// ---------- Matching songs to YouTube ----------
const pending = new Map();
var skipped = new WeakMap();   // song -> videos passed over just for now (their audio failed)
var unreachable = new WeakMap();   // song -> why YouTube couldn't be asked about it just now
let redrawing = 0;   // several matches arriving together redraw the queue once
const redrawQueue = () => { redrawing = redrawing || requestAnimationFrame(() => { redrawing = 0; renderQueue(); }); };
function resolve(t, reject) {
  if (!t || t.video || t.err) return Promise.resolve(t);
  if (pending.has(t)) return pending.get(t);
  const skip = skipped.get(t);
  const p = api(`/api/search?title=${encodeURIComponent(t.title)}&artist=${encodeURIComponent(t.artist)}&ms=${t.durationMs || 0}` +
      (reject ? `&reject=${reject}` : '') + (skip ? `&skip=${skip.join(',')}` : ''))
    .then(v => { t.video = v; save(); return t; })
    .catch(e => {
      // Really not on YouTube (allow a retry later), or just no connection right now (see playIndex)
      if (/No (more )?YouTube (matches|results)/.test(e.message)) { t.err = true; save(); setTimeout(() => delete t.err, 10 * 60e3); }
      else unreachable.set(t, e.message);
      return t;
    })
    .finally(() => { pending.delete(t); redrawQueue(); });
  pending.set(t, p);
  return p;
}
// The song that plays after this one (the first again when repeating the queue), or -1
const nextIndex = () => idx + 1 < queue.length ? idx + 1 : repeat === 'all' && queue.length > 1 ? 0 : -1;
// In audio mode, get the next song's stream ready so it starts the moment this one ends.
function prefetchAudio() {
  if (videoMode || xf) return;
  const want = queue[nextIndex()], still = () => !videoMode && queue[nextIndex()] === want;
  resolve(want).then(n => {
    if (!n?.video || !still()) return;
    // Look up the stream first (a couple of seconds), then let the spare player buffer it.
    fetch('/api/prep?v=' + n.video.videoId).then(r => {
      if (!r.ok || !still()) return;
      bufferNext(n.video.videoId);
      if (crossfadeSec) { beats.want(queue[idx]?.video?.videoId); beats.want(n.video.videoId); }
      // and look up the one after it, so skipping twice doesn't wait either
      resolve(queue[nextIndex() + 1]).then(x => { if (x?.video && still()) fetch('/api/prep?v=' + x.video.videoId).catch(() => {}); });
    }).catch(() => {});
  });
}
// What's up next changed (added, removed, moved, repeat): get the new next song ready. Waits a moment, so quick edits count once.
let upNextTimer = 0;
function upNextChanged() {
  clearTimeout(upNextTimer);
  upNextTimer = setTimeout(() => { queue.slice(idx + 1, idx + 3).forEach(t => resolve(t)); prefetchAudio(); }, 300);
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
  if (radioOn && repeat === 'off' && !radioBusy && idx >= 0 && queue.length && queue.length - idx - 1 <= 2) fillRadio();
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
    if (!queue.includes(seeds[0])) { renderQueue(); return maybeRadio(); }   // you started something else meanwhile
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

let playToken = 0;   // goes up with every "play this": an older one that's still being found then gives up
let misses = 0;      // songs in a row that couldn't be found
function stopPlayback() {
  playToken++;
  eng.pause();
  if (!videoMode) clearAudio(audioEl);
  loadedKey = null; audioStartAt = 0; eng.videoStart = 0;
  setPlaying(false);
}
async function playIndex(i, reject) {
  if (i < 0 || i >= queue.length) return;
  homeOpen = false;   // (stay on Search if that's where the song was picked)
  songFinished(false);
  const t = queue[i];
  if (!t.video) stopPlayback();   // it has to be found first: the old song must not play on under the new title
  const token = ++playToken;
  clearTimeout(retry.timer);
  idx = i; queueEnded = false; audioStartAt = 0; animateQueue(); save(); render();
  await resolve(t, reject);
  if (token !== playToken || queue[idx] !== t) return;   // skipped, or something else was played, while searching
  renderNowPlaying();
  if (!t.video && !t.err) return waitAndRetry(t, 0, (unreachable.get(t) || 'Couldn’t reach YouTube').split('.')[0] + '.');
  if (t.err) {
    if (++misses >= Math.min(queue.length, 10)) {
      misses = 0; queueEnded = true; render();
      return toast('Couldn’t find these songs on YouTube', true);
    }
    toast(`Couldn't find “${t.title}”, skipping`, true);
    await new Promise(r => setTimeout(r, 300));   // (a whole list of them must never freeze the window)
    if (token === playToken) next();
    return;
  }
  endVideoFallback();
  eng.load(t);
  songStarted(t);
  queue.slice(idx + 1, idx + 3).forEach(x => resolve(x).then(x => videoMode && musicVideo(x)));  // pre-match the next two
  prefetchAudio();
}

function next() {
  if (idx + 1 < queue.length) playIndex(idx + 1);
  else if (repeat !== 'off' && queue.length) playIndex(0);   // 'one' also loops if you skip past the end
  else { stopPlayback(); queueEnded = true; render(); if (radioOn && queue.length) fillRadio(); }
}
function prev() {
  if (eng.time() > 3) return eng.seek(0);
  if (idx > 0) playIndex(idx - 1);
}
function togglePlay() {
  if ((idx < 0 || !queue[idx]) && queue.length) return playIndex(0);
  const t = queue[idx]; if (!t) return;
  if (!t.video) return pending.has(t) ? undefined : playIndex(idx);   // still being found: it plays as soon as it is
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
  const live = t === queue[idx];
  toast(`Starting radio from “${t.title}”…`);
  await resolve(t);
  if (!t.video) return toast(`Couldn't find “${t.title}” on YouTube`, true);
  try {
    const r = await api('/api/radio', { seeds: [t.video.videoId], exclude: [t.video.videoId], recentArtists: [t.artist], count: 15 });
    const picks = r.tracks.filter(x => x.title.toLowerCase() !== t.title.toLowerCase());
    if (live) {
      if (!queue.includes(t)) return;   // you started something else meanwhile
      keepUndo('Replaced what was up next');
      queue = queue.slice(0, idx + 1).concat(picks.map(x => ({ ...x, seq: ++seqN })));
      animateQueue(); save(); renderQueue(); prefetchAudio();
    } else {
      enqueue([trackOf(t), ...picks], true, true);
    }
    toast(`Song radio: ${songs(picks.length)} like “${t.title}”`);
  } catch (e) { toast(e.message, true); }
}

