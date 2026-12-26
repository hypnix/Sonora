// ---------- State ----------
// The queue is saved to a file by the local server (browser storage is too small for 10k-song
// playlists); small settings stay in localStorage.
let queue = [];                          // [{title, artist, album, image, durationMs, video?, err?}]
let idx = -1;
let source = null;                       // saved playlist the queue was loaded from: {id, name}
// Repeat: 'off' | 'all' (loop the queue) | 'one' (loop the current song). Older versions saved true/false.
let repeat = (r => r === true ? 'all' : ['all', 'one'].includes(r) ? r : 'off')(store.get('repeat', 'off'));
// Shuffle: 'off' (the list's own order) | 'on' (plain random) | 'smart' (see 14-shuffle.js)
let shuffleMode = (m => ['on', 'smart'].includes(m) ? m : 'off')(store.get('shuffle', 'off'));
let recent = store.get('library', []);   // recently loaded Spotify links: [{url, name, image, owner, count}]
let saved = [];                          // saved playlists (summaries from the server)
let profile = { playlists: [] };         // the user's Spotify playlists
let lib = { pins: [], extras: {} };      // pinned playlists, and how many songs you added to each Spotify playlist
let videoMode = store.get('videoMode', false);
let volume = store.get('volume', 80);
let player, playerReady = false, playing = false, filterText = '';
let showCount = 100;                     // how many upcoming songs the queue list draws
const PLAYED_SHOWN = 20, FILTER_LIMIT = 200;

// Saves carry the version (rev) they're based on; the server rejects saves from a tab whose copy
// is out of date, so two open tabs can't silently overwrite each other's queue.
let saveTimer, rev = 0, dirty = false, saving = false, stale = false;
// The queue can be thousands of songs, so when only the position changed, just send the position.
// What the server already has: the songs in order (each song's seq) and each song's YouTube match.
// Most saves are "the position moved" or "a song just got its YouTube match": those send only that, not the
// whole queue (a 6,000-song queue is ~1.5 MB). Adding, removing or reordering songs sends the whole queue.
let serverCopy = null, unsavedCopy = null;
const snapshot = () => ({ seqs: queue.map(t => t.seq).join(','), vids: new Map(queue.map(t => [t.seq, t.video?.videoId || ''])) });
// How far into the song you are, so reopening Sonora carries on from there. (Barely started or nearly over: from the top.)
let savedPos = 0;
function playPos() {
  const t = queue[idx]; if (!t?.video || queueEnded || (loadedKey !== null && loadedKey !== keyOf(t))) return 0;
  if (loadedKey === null) return audioStartAt < 10 ? 0 : Math.round(audioStartAt);   // not started since opening: the same spot as before
  const p = eng.time(), d = eng.duration();
  return p < 10 || (d && d - p < 15) ? 0 : Math.round(p);
}
// (Only counts once it has really moved, so a second window just sitting there never saves over the one that's playing)
const posMoved = () => !stale && !!queue[idx] && Math.abs(playPos() - savedPos) > 5;
const stateBody = () => {
  unsavedCopy = snapshot();
  const pos = unsavedCopy.pos = playPos();
  if (serverCopy && unsavedCopy.seqs === serverCopy.seqs) {
    const matches = {}; let n = 0;
    for (const t of queue) {
      if ((t.video?.videoId || '') !== serverCopy.vids.get(t.seq)) { matches[t.seq] = t.video || null; n++; }
    }
    if (n <= 200) return JSON.stringify({ patch: true, idx, source, rev, pos, ...(n ? { matches } : {}) });
  }
  return JSON.stringify({ queue, idx, source, rev, pos });
};
function save() {
  store.set('repeat', repeat);
  if (stale) return;
  dirty = true;
  clearTimeout(saveTimer);
  saveTimer = setTimeout(flushSave, 1500);
}
async function flushSave() {
  clearTimeout(saveTimer);
  if (stale || saving || !dirty) return;
  saving = true; dirty = false;
  try {
    const r = await fetch('/api/state', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: stateBody() });
    if (r.status === 409) return goStale();
    if (r.ok) { rev = (await r.json()).rev; serverCopy = unsavedCopy; savedPos = serverCopy.pos; }
    else dirty = true;
  } catch { dirty = true; }
  finally { saving = false; }
  if (dirty) saveTimer = setTimeout(flushSave, 1500);
}
function goStale() {
  stale = true;
  eng.pause();
  $('staleBanner').hidden = false;
}
addEventListener('pagehide', () => {
  if ((dirty || posMoved()) && !stale && !saving) navigator.sendBeacon('/api/state', new Blob([stateBody()], { type: 'application/json' }));
});
// Minimized or hidden: save now rather than in a moment, in case the window is closed next
const savePos = () => { if (posMoved()) { dirty = true; flushSave(); } };   // (also when you pause: see setPlaying)
document.addEventListener('visibilitychange', () => { if (document.hidden) { savePos(); if (dirty) flushSave(); } });
setInterval(() => { if (playing) savePos(); }, 60000);
// Called by the desktop app just before its window closes. Saves synchronously, so everything is on
// disk before the app shuts its server down (a normal page close can't guarantee that).
window.sonoraFlush = () => {
  const post = (url, body) => {
    try { const x = new XMLHttpRequest(); x.open('POST', url, false); x.setRequestHeader('Content-Type', 'application/json'); x.send(body); return x; }
    catch { return null; }
  };
  try { listenEnd(false); } catch {}   // the song in progress counts towards Wrapped
  if (!stale && (dirty || saving || posMoved())) {
    clearTimeout(saveTimer);
    // a save may still be on its way; this window has the newest queue either way, so don't let a
    // version mismatch with that save stop this one
    const body = JSON.parse(stateBody());
    if (saving) delete body.rev;
    if (body.patch && saving) { delete body.patch; delete body.matches; body.queue = queue; }
    const x = post('/api/state', JSON.stringify(body));
    if (x?.status === 200) { dirty = false; serverCopy = unsavedCopy; }
  }
  if (settingsTimer) { clearTimeout(settingsTimer); settingsTimer = null; post('/api/settings', settingsSnapshot()); }
  return true;
};

async function loadState() {
  let st = {};
  try { st = await (await fetch('/api/state')).json(); } catch {}
  const legacy = store.get('queue', null);  // older versions kept the queue in localStorage
  rev = st.rev || 0;
  if (!st.queue?.length && legacy?.length) { st = { queue: legacy, idx: store.get('idx', 0) }; dirty = true; flushSave(); }
  try { localStorage.removeItem('queue'); localStorage.removeItem('idx'); } catch {}
  queue = st.queue || [];
  queue.forEach((t, i) => { delete t.err; delete t.skip; if (t.seq === undefined) t.seq = i + 1; });
  seqN = queue.reduce((m, t) => Math.max(m, t.seq || 0), 0);
  idx = Math.min(st.idx ?? -1, queue.length - 1);
  source = st.source || null;
  serverCopy = snapshot();   // what the server already has
  render();
  const t = queue[idx], pos = savedPos = Math.max(0, +st.pos || 0);
  if (t && !t.video) resolve(t).then(() => { if (queue[idx] === t && t.video && loadedKey === null && !playing) eng.cue(t, pos); renderNowPlaying(); });
  else if (t) eng.cue(t, pos);
}

