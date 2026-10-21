if (!window.SONORA_CONNECTED) throw new Error('Not connected to Sonora yet: the Connect screen is showing');   // see connect.js
const $ = id => document.getElementById(id);
// Settings (volume, EQ, colours, sort orders...) are shared by the browser version and the desktop app:
// the server keeps the master copy. Each window loads it before anything reads a setting, and sends back
// only the settings it changed (so two open windows never undo each other's changes).
const settingsChanged = new Set(), settingsRemoved = new Set();
(function loadSharedSettings() {
  try {
    const x = new XMLHttpRequest();
    x.open('GET', '/api/settings', false);   // must finish before the rest of the page reads settings
    x.send();
    if (x.status !== 200) return;
    const saved = JSON.parse(x.responseText || '{}');
    // Removed features' old settings, the old queue copy, and things that were never Sonora's settings
    // (other programs that once ran at this address, or this window's connection key)
    for (const k of ['karaoke', 'govee', 'queue', 'idx', 'shopifySelectors', 'sonoraToken']) {
      if (k in saved) settingsRemoved.add(k);
      delete saved[k];
      if (k !== 'sonoraToken') localStorage.removeItem(k);
    }
    for (const [k, v] of Object.entries(saved)) if (localStorage.getItem(k) !== v) localStorage.setItem(k, v);
    if (settingsRemoved.size) setTimeout(() => pushSettings(), 2000);
  } catch {}
})();
const settingsSnapshot = () => {   // what changed since the last send
  const set = {};
  for (const k of settingsChanged) { const v = localStorage.getItem(k); if (v !== null) set[k] = v; else settingsRemoved.add(k); }
  return JSON.stringify({ set, remove: [...settingsRemoved] });
};
let settingsTimer = null;
function pushSettings() {
  clearTimeout(settingsTimer); settingsTimer = null;
  const changed = [...settingsChanged], removed = [...settingsRemoved];
  if (!changed.length && !removed.length) return;
  const body = settingsSnapshot();
  settingsChanged.clear(); settingsRemoved.clear();
  fetch('/api/settings', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body })
    .then(r => { if (!r.ok) throw new Error(r.status); })
    .catch(() => { changed.forEach(k => settingsChanged.add(k)); removed.forEach(k => settingsRemoved.add(k)); });   // send again with the next change
}
addEventListener('pagehide', () => { if (settingsTimer) { clearTimeout(settingsTimer); navigator.sendBeacon('/api/settings', settingsSnapshot()); } });
const store = {
  get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
  set(k, v) {
    try {
      const val = JSON.stringify(v);
      if (localStorage.getItem(k) === val) return;
      localStorage.setItem(k, val);
      settingsChanged.add(k);
      clearTimeout(settingsTimer); settingsTimer = setTimeout(pushSettings, 800);
    } catch {}
  },
};
// The desktop app opens the page with ?app
const IN_APP = new URLSearchParams(location.search).has('app');
// Page errors go to the server's log (sonora.log in the desktop app), since the app has no visible console
const logError = msg => { try { navigator.sendBeacon('/api/log', String(msg).slice(0, 4000)); } catch {} };
addEventListener('error', e => logError(`${e.message} @ ${e.filename}:${e.lineno}`));
addEventListener('unhandledrejection', e => logError(`unhandled: ${e.reason?.stack || e.reason}`));
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
// The first artist of "A, B" (Spotify's list of artists), keeping names that contain a comma whole ("Tyler, The Creator")
const COMMA_NAMES = ['tyler, the creator', 'earth, wind & fire', 'crosby, stills, nash & young', 'crosby, stills & nash',
  'emerson, lake & palmer', 'peter, paul and mary', 'blood, sweat & tears'];
const firstArtist = a => {
  a = String(a || '').trim();
  const low = a.toLowerCase(), hit = COMMA_NAMES.find(n => low.startsWith(n) && ['', ',', ' '].includes(low.charAt(n.length)));
  return hit ? a.slice(0, hit.length) : a.split(',')[0].trim();
};
const fmt = sec => { sec = Math.max(0, Math.round(sec || 0)); const m = Math.floor(sec / 60), s = sec % 60; return m >= 60 ? `${Math.floor(m / 60)}:${String(m % 60).padStart(2, '0')}:${String(s).padStart(2, '0')}` : `${m}:${String(s).padStart(2, '0')}`; };
const fmtLong = sec => { const h = Math.floor(sec / 3600), m = Math.round((sec % 3600) / 60); return h ? `${h}h ${m}m` : `${m}m`; };
const artOf = t => t?.image || (t?.video ? `https://i.ytimg.com/vi/${t.video.videoId}/mqdefault.jpg` : '');
// Spotify's 64 px album cover (~2 KB) for small list thumbnails, instead of the 300 px one (~26 KB).
const thumb = url => url ? url.replace('ab67616d00001e02', 'ab67616d00004851') : url;
// The big covers (now playing, full screen) use Spotify's 640 px art and YouTube's full-size thumbnail.
const bigArt = url => url ? url.replace('ab67616d00001e02', 'ab67616d0000b273').replace(/\/(mq|hq|sd)default\.jpg$/, '/maxresdefault.jpg') : url;
function setBigArt(img, art) {
  const big = bigArt(art);
  img.onerror = () => { if (img.src !== art) img.src = art; };   // not every YouTube video has a full-size thumbnail
  if (img.getAttribute('src') !== big) img.src = big || '';
  img.style.visibility = art ? 'visible' : 'hidden';
}
const ICONS = {
  plus: '<path d="M5 12h14M12 5v14"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  pencil: '<path d="M21.17 6.81a1 1 0 0 0-3.99-3.99L3.84 16.17a2 2 0 0 0-.5.83l-1.32 4.35a.5.5 0 0 0 .62.62l4.35-1.32a2 2 0 0 0 .83-.5z"/><path d="m15 5 4 4"/>',
  trash: '<path d="M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
  eyeOff: '<path d="M10.73 5.08A10.4 10.4 0 0 1 12 5c7 0 10 7 10 7a13.2 13.2 0 0 1-1.67 2.68M6.61 6.61A13.5 13.5 0 0 0 2 12s3 7 10 7a9.7 9.7 0 0 0 5.39-1.61M2 2l20 20M14.12 14.12a3 3 0 1 1-4.24-4.24"/>',
  refresh: '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8M21 3v5h-5M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16M8 16H3v5"/>',
  external: '<path d="M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
  listPlus: '<path d="M11 12H3M16 6H3M16 18H3M18 9v6M21 12h-6"/>',
  playNext: '<path d="M16 12H3M16 18H3M10 6H3M21 18V8a2 2 0 0 0-2-2h-5M16 8l-2-2 2-2"/>',
  music: '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
  download: '<path d="M12 15V3M7 10l5 5 5-5M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  radio: '<path d="M4.9 19.1C1 15.2 1 8.8 4.9 4.9M7.8 16.2c-2.3-2.3-2.3-6.1 0-8.5M16.2 7.8c2.3 2.3 2.3 6.1 0 8.5M19.1 4.9C23 8.8 23 15.1 19.1 19"/><circle cx="12" cy="12" r="2"/>',
  play: '<path class="solid" d="m7 4 13 8-13 8z"/>',
  shuffle: '<path d="M2 18h1.4c1.3 0 2.5-.6 3.3-1.7l6.1-8.6c.7-1.1 2-1.7 3.3-1.7H22"/><path d="m18 2 4 4-4 4"/><path d="M2 6h1.9c1.5 0 2.9.9 3.6 2.2"/><path d="M22 18h-5.9c-1.3 0-2.6-.7-3.3-1.8l-.5-.8"/><path d="m18 14 4 4-4 4"/>',
  back: '<path d="m15 18-6-6 6-6"/>',
  search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
  pin: '<path d="M12 17v5"/><path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"/>',
  dots: '<circle cx="5" cy="12" r="1.2"/><circle cx="12" cy="12" r="1.2"/><circle cx="19" cy="12" r="1.2"/>',
  grip: '<circle cx="9" cy="6" r="1"/><circle cx="9" cy="12" r="1"/><circle cx="9" cy="18" r="1"/><circle cx="15" cy="6" r="1"/><circle cx="15" cy="12" r="1"/><circle cx="15" cy="18" r="1"/>',
};
const icon = name => `<svg class="ico" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name]}</svg>`;
const songs = n => `${Number(n || 0).toLocaleString()} song${n === 1 ? '' : 's'}`;
const cssUrl = u => u ? `url("${String(u).replace(/["\\\n\r()]/g, c => '%' + c.charCodeAt(0).toString(16).padStart(2, '0'))}")` : '';

async function api(path, body, method) {
  const opts = body === undefined ? { method: method || 'GET' }
    : { method: method || 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
  let r;
  try { r = await fetch(path, opts); }
  catch { throw new Error("Can't reach Sonora's server, so this wasn't saved. Close Sonora and open it again."); }
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || 'Request failed');
  return j;
}

let toastTimer;
function toast(msg, err) {
  const t = $('toast'); t.textContent = msg; t.className = 'toast show' + (err ? ' error' : '');
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.className = 'toast' + (err ? ' error' : ''), err ? 4500 : 2500);
}

// ---------- Profile sync arriving from the bookmark button ----------
// The bookmark opens this page with the playlist links in the URL hash; save them, tell the main
// tab, and close, so we never end up with two copies of the player open.
const bc = 'BroadcastChannel' in window ? new BroadcastChannel('playlist-queue') : null;
if (location.hash.startsWith('#import=')) {
  document.body.innerHTML = '<div class="import-screen"><div><h2>Syncing your Spotify playlists…</h2><div id="importMsg"><span class="spin"></span></div></div></div>';
  (async () => {
    try {
      const data = JSON.parse(decodeURIComponent(location.hash.slice(8)));
      history.replaceState(null, '', location.pathname);
      // The Sync bookmark always opens this from a Spotify page. Arriving from anywhere else (say, a link on
      // some website), ask first, so another site can't swap out your playlist list.
      if (!/^https:\/\/open\.spotify\.com\//.test(document.referrer)) {
        const n = Array.isArray(data.playlists) ? data.playlists.length : 0;
        document.querySelector('h2').textContent = `Sync ${n} Spotify playlist${n === 1 ? '' : 's'}?`;
        $('importMsg').innerHTML = '<p>This replaces the playlists in “Your Spotify”. Only continue if you just clicked your Sync bookmark.</p><button class="btn primary" id="importGo">Sync</button>';
        await new Promise(res => $('importGo').onclick = res);
        document.querySelector('h2').textContent = 'Syncing your Spotify playlists…';
        $('importMsg').innerHTML = '<span class="spin"></span>';
      }
      const p = await api('/api/profile', data);
      bc?.postMessage({ type: 'profile' });
      document.querySelector('h2').textContent = `Synced ${p.playlists.length} playlists ✓`;
      $('importMsg').textContent = 'You can close this tab.';
      setTimeout(() => window.close(), 1200);
    } catch (e) {
      document.querySelector('h2').textContent = 'Sync failed';
      $('importMsg').textContent = e.message;
    }
  })();
  throw new Error('import-only page');  // stop: don't start a second player
}

