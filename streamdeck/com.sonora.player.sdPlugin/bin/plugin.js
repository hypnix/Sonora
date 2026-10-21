// Sonora for Stream Deck: keys and dials that control the Sonora music app on this PC.
// Talks to the Stream Deck software over its local WebSocket, and to Sonora at http://127.0.0.1:8765
// (POST /api/control, GET /api/nowplaying). Uses only Node's built-in modules, so there's nothing to install.
'use strict';
const net = require('net');
const crypto = require('crypto');
const http = require('http');
const https = require('https');
const fs = require('fs');
const path = require('path');
const { exec } = require('child_process');

const SONORA = { host: '127.0.0.1', port: +process.env.SONORA_PORT || 8765 };   // (SONORA_PORT: for testing)
const ROOT = path.resolve(__dirname, '..');
const UUID = 'com.sonora.player';
const LOG = path.join(ROOT, 'logs', 'sonora.log');

function log(...parts) {
  try {
    fs.mkdirSync(path.dirname(LOG), { recursive: true });
    if (fs.existsSync(LOG) && fs.statSync(LOG).size > 512 * 1024) fs.renameSync(LOG, LOG + '.old');
    fs.appendFileSync(LOG, `${new Date().toISOString()} ${parts.join(' ')}\n`);
  } catch { /* logging must never break the plugin */ }
}
process.on('uncaughtException', e => log('error:', e.stack || e));
process.on('unhandledRejection', e => log('unhandled:', e && (e.stack || e)));

// ---------- Stream Deck connection (a small WebSocket client) ----------
const args = {};
for (let i = 2; i < process.argv.length - 1; i += 2) args[process.argv[i].replace(/^-+/, '')] = process.argv[i + 1];

class Socket {
  constructor(port, onOpen, onMessage) {
    this.sock = net.connect(+port, '127.0.0.1');
    const key = crypto.randomBytes(16).toString('base64');
    this.sock.on('connect', () => this.sock.write(
      `GET / HTTP/1.1\r\nHost: 127.0.0.1:${port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n` +
      `Sec-WebSocket-Key: ${key}\r\nSec-WebSocket-Version: 13\r\n\r\n`));
    let buf = Buffer.alloc(0), open = false, parts = [];
    this.sock.on('data', chunk => {
      buf = Buffer.concat([buf, chunk]);
      if (!open) {
        const end = buf.indexOf('\r\n\r\n');
        if (end < 0) return;
        buf = buf.subarray(end + 4); open = true; onOpen();
      }
      while (buf.length >= 2) {
        const fin = buf[0] & 0x80, op = buf[0] & 0x0f;
        let len = buf[1] & 0x7f, at = 2;
        if (len === 126) { if (buf.length < 4) return; len = buf.readUInt16BE(2); at = 4; }
        else if (len === 127) { if (buf.length < 10) return; len = Number(buf.readBigUInt64BE(2)); at = 10; }
        if (buf.length < at + len) return;
        const data = buf.subarray(at, at + len);
        buf = buf.subarray(at + len);
        if (op === 0x8) { log('Stream Deck closed the connection'); process.exit(0); }
        if (op === 0x9) { this.frame(0xA, data); continue; }           // ping -> pong
        if (op === 0x1 || op === 0x0) {
          parts.push(data);
          if (fin) { const text = Buffer.concat(parts).toString('utf8'); parts = []; try { onMessage(JSON.parse(text)); } catch (e) { log('bad message', e); } }
        }
      }
    });
    this.sock.on('close', () => { log('lost Stream Deck'); process.exit(0); });
    this.sock.on('error', e => log('socket error', e.message));
  }
  frame(op, data) {
    const len = data.length;
    let head;
    if (len < 126) head = Buffer.from([0x80 | op, 0x80 | len]);
    else if (len < 65536) { head = Buffer.alloc(4); head[0] = 0x80 | op; head[1] = 0x80 | 126; head.writeUInt16BE(len, 2); }
    else { head = Buffer.alloc(10); head[0] = 0x80 | op; head[1] = 0x80 | 127; head.writeBigUInt64BE(BigInt(len), 2); }
    const mask = crypto.randomBytes(4), out = Buffer.alloc(len);
    for (let i = 0; i < len; i++) out[i] = data[i] ^ mask[i & 3];
    this.sock.write(Buffer.concat([head, mask, out]));
  }
  send(obj) { this.frame(0x1, Buffer.from(JSON.stringify(obj))); }
}

// ---------- Sonora ----------
// Sonora only answers requests that carry its key, which it keeps in its data folder (only your Windows account can
// read it). Read again whenever Sonora says no, in case it was just created.
const TOKEN_FILE = path.join(process.env.SONORA_DATA || path.join(process.env.LOCALAPPDATA || '', 'Sonora'), 'api_token');
let token = null;
function sonoraKey(fresh = false) {
  if (token === null || fresh) { try { token = fs.readFileSync(TOKEN_FILE, 'utf8').trim(); } catch { token = ''; } }
  return token;
}

function sonora(method, route, body, retried = false) {
  return new Promise((resolve, reject) => {
    const data = body ? JSON.stringify(body) : null;
    const headers = { 'X-Sonora-Token': sonoraKey() };
    if (data) Object.assign(headers, { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(data) });
    const req = http.request({ ...SONORA, path: route, method, timeout: 3000, headers }, res => {
      if (res.statusCode === 401 && !retried) {   // the key changed (or didn't exist yet): read it again, once
        res.resume(); sonoraKey(true);
        return sonora(method, route, body, true).then(resolve, reject);
      }
      let text = '';
      res.on('data', c => text += c);
      res.on('end', () => {
        try { const j = JSON.parse(text || '{}'); res.statusCode < 400 ? resolve(j) : reject(new Error(j.error || `HTTP ${res.statusCode}`)); }
        catch (e) { reject(e); }
      });
    });
    req.on('timeout', () => req.destroy(new Error('timeout')));
    req.on('error', reject);
    if (data) req.write(data);
    req.end();
  });
}

// Pressing a key while Sonora is closed opens it (through its normal shortcut)
let lastLaunch = 0;
// (on purpose = the Open Sonora key: opens it, or brings it to the front if it's already open)
function openSonora(onPurpose = false) {
  if (process.env.SONORA_PORT) return;   // testing against a test copy: never launch the real app
  if (Date.now() - lastLaunch < (onPurpose ? 1500 : 15000)) return;
  const candidates = [
    path.join(process.env.APPDATA || '', 'Microsoft', 'Windows', 'Start Menu', 'Programs', 'Sonora.lnk'),
    path.join(process.env.USERPROFILE || '', 'OneDrive', 'Desktop', 'Sonora.lnk'),
    path.join(process.env.USERPROFILE || '', 'Desktop', 'Sonora.lnk'),
  ];
  const lnk = candidates.find(p => fs.existsSync(p));
  if (!lnk) return log('no Sonora shortcut found');
  lastLaunch = Date.now();
  log('opening Sonora:', lnk);
  exec(`start "" "${lnk}"`, { windowsHide: true });
}

function command(action, value) {
  return sonora('POST', '/api/control', value === undefined ? { action } : { action, value })
    .then(() => setTimeout(poll, 200))
    .catch(e => { log(`command ${action} failed: ${e.message}`); openSonora(); });
}

// ---------- Images ----------
const img = rel => 'data:image/png;base64,' + fs.readFileSync(path.join(ROOT, rel)).toString('base64');
const IMG = {
  play: img('imgs/keys/play@2x.png'), pause: img('imgs/keys/pause@2x.png'), nowplaying: img('imgs/keys/nowplaying@2x.png'),
  'repeat-off': img('imgs/keys/repeat-off@2x.png'), 'repeat-all': img('imgs/keys/repeat-all@2x.png'), 'repeat-one': img('imgs/keys/repeat-one@2x.png'),
};
const covers = new Map();   // cover URL -> data URL (or a pending promise)
function fetchCover(url, hops = 0) {
  return new Promise(resolve => {
    if (!/^https?:\/\//.test(url || '')) return resolve(null);
    const lib = url.startsWith('https') ? https : http;
    const req = lib.get(url, { timeout: 6000 }, res => {
      if ([301, 302, 307, 308].includes(res.statusCode) && res.headers.location && hops < 3) { res.resume(); return resolve(fetchCover(res.headers.location, hops + 1)); }
      if (res.statusCode !== 200) { res.resume(); return resolve(null); }
      const chunks = []; let size = 0;
      res.on('data', c => { size += c.length; if (size < 3e6) chunks.push(c); });
      res.on('end', () => resolve(`data:${res.headers['content-type'] || 'image/jpeg'};base64,${Buffer.concat(chunks).toString('base64')}`));
    });
    req.on('timeout', () => req.destroy());
    req.on('error', () => resolve(null));
  });
}
async function cover(url) {
  if (!url) return null;
  if (!covers.has(url)) {
    covers.set(url, fetchCover(url));
    if (covers.size > 40) covers.delete(covers.keys().next().value);
  }
  return covers.get(url);
}
// The now-playing key: the cover, dimmed with a play sign while paused
function nowPlayingKey(data, playing) {
  if (!data) return IMG.nowplaying;
  const paused = playing ? '' :
    '<rect width="144" height="144" fill="#000" fill-opacity=".45"/><path d="M60 50v44l36-22z" fill="#fff" stroke="#fff" stroke-width="5" stroke-linejoin="round"/>';
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="144" height="144" viewBox="0 0 144 144">` +
    `<image width="144" height="144" preserveAspectRatio="xMidYMid slice" href="${data}" xlink:href="${data}"/>${paused}</svg>`;
  return 'data:image/svg+xml;charset=utf8,' + encodeURIComponent(svg);
}

// The Add to Playlist key: the song's cover with a + badge (a ✓ for a moment after adding)
function saveKeyImage(data, done) {
  const art = data ? `<image width="144" height="144" preserveAspectRatio="xMidYMid slice" href="${data}" xlink:href="${data}"/>`
    : `<image width="144" height="144" href="${IMG.nowplaying}" xlink:href="${IMG.nowplaying}"/>`;
  const sign = done ? '<path d="M100 112l10 10 18-20" fill="none" stroke="#fff" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>'
    : '<path d="M113 98v28M99 112h28" stroke="#fff" stroke-width="6" stroke-linecap="round"/>';
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="144" height="144" viewBox="0 0 144 144">` +
    `<defs><linearGradient id="b" x1="0" y1="134" x2="0" y2="90" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#B23CFF"/><stop offset=".55" stop-color="#FF5E7E"/><stop offset="1" stop-color="#FFC157"/></linearGradient></defs>` +
    `${art}<circle cx="113" cy="112" r="24" fill="#000" fill-opacity=".35"/><circle cx="113" cy="112" r="21" fill="url(#b)"/>${sign}</svg>`;
  return 'data:image/svg+xml;charset=utf8,' + encodeURIComponent(svg);
}

// ---------- Playlists (for Save to Playlist) ----------
// Pinned first, then your saved playlists, then your Spotify ones. The choice is remembered.
const STATE_FILE = path.join(ROOT, 'state.json');
let playlists = [], playlistsAt = 0, saveTarget = null;
try { saveTarget = JSON.parse(fs.readFileSync(STATE_FILE, 'utf8')).saveTarget || null; } catch { /* first run */ }
async function loadPlaylists(force) {
  if (!force && Date.now() - playlistsAt < 30000) return;
  playlistsAt = Date.now();
  try {
    const [saved, profile, lib] = await Promise.all([sonora('GET', '/api/playlists'), sonora('GET', '/api/profile'), sonora('GET', '/api/library')]);
    const pins = lib.pins || [], sid = u => ((u || '').match(/(playlist|album)[/:]([A-Za-z0-9]{22})/) || [])[2];
    const list = [
      ...saved.map(p => ({ target: 'saved:' + p.id, name: p.name, pin: pins.includes(p.id) })),
      ...(profile.playlists || []).map(p => ({ target: 'spotify:' + p.url, name: p.name, pin: pins.some(k => sid(k) && sid(k) === sid(p.url)) })),
      ...(lib.recent || []).filter(r => /spotify/.test(r.url) && sid(r.url) && !(profile.playlists || []).some(p => sid(p.url) === sid(r.url)))
        .map(r => ({ target: 'spotify:' + r.url, name: r.name, pin: pins.includes(r.url) })),
    ];
    playlists = [...list.filter(p => p.pin), ...list.filter(p => !p.pin)];
  } catch { /* Sonora closed: keep what we had */ }
}
function selectedPlaylist() {
  if (!playlists.length) return null;
  return playlists.find(p => p.target === saveTarget) || playlists[0];
}
function choosePlaylist(step) {
  if (!playlists.length) return;
  const i = Math.max(0, playlists.indexOf(selectedPlaylist()));
  saveTarget = playlists[(i + step + playlists.length) % playlists.length].target;
  try { fs.writeFileSync(STATE_FILE, JSON.stringify({ saveTarget })); } catch { /* fine */ }
}
function saveSong() {
  const pl = selectedPlaylist();
  if (!pl) return loadPlaylists(true);
  command('savesong', pl.target);
}

// ---------- Keys and dials ----------
const contexts = new Map();   // Stream Deck context -> action UUID
const shown = new Map();      // context -> last thing drawn (to avoid redrawing the same)
let np = null;                // what Sonora is playing (null: Sonora isn't running)
let sd;

const fmt = s => { s = Math.max(0, Math.round(s || 0)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };
const maxVol = () => (np && np.video ? 100 : 150);
const draw = (context, key, msg) => { if (shown.get(context) !== key) { shown.set(context, key); sd.send(msg); } };

async function render(context) {
  const action = contexts.get(context);
  if (!action || !sd) return;
  const open = !!(np && np.open && np.title);
  const kind = action.slice(UUID.length + 1);
  if (kind === 'nowplaying') {
    const data = open ? await cover(np.image) : null;
    const image = nowPlayingKey(data, open && np.playing);
    draw(context, image.length + ':' + (open && np.playing) + (np && np.image), { event: 'setImage', context, payload: { image, target: 0 } });
  } else if (kind === 'playpause') {
    const image = open && np.playing ? IMG.pause : IMG.play;
    draw(context, image === IMG.pause ? 'pause' : 'play', { event: 'setImage', context, payload: { image, target: 0 } });
  } else if (kind === 'repeat') {
    const r = (np && np.repeat) || 'off';
    draw(context, r, { event: 'setImage', context, payload: { image: IMG['repeat-' + r] || IMG['repeat-off'], target: 0 } });
  } else if (kind === 'volume') {
    const v = local.volume ?? (np ? np.volume : 0);
    const payload = open || np ? { title: 'Volume', value: v === 0 ? 'Muted' : `${v}%`, indicator: { value: Math.round(Math.min(100, v / maxVol() * 100)) } }
      : { title: 'Volume', value: 'Closed', indicator: { value: 0 } };
    draw(context, JSON.stringify(payload), { event: 'setFeedback', context, payload });
  } else if (kind === 'seek') {
    // cover, title, "1:23 / 3:05" and a progress bar
    const pos = local.seekTo ?? (np ? np.position : 0), dur = np ? np.duration : 0;
    const data = open ? await cover(np.image) : null;
    const payload = open
      ? { cover: data || 'imgs/keys/nowplaying.png', title: np.title,
          time: `${np.playing || local.seekTo !== undefined ? '' : '❚❚  '}${fmt(pos)} / ${fmt(dur)}`,
          progress: { value: dur ? Math.round(Math.min(1, pos / dur) * 100) : 0 } }
      : { cover: 'imgs/keys/nowplaying.png', title: 'Sonora', time: 'Closed', progress: { value: 0 } };
    draw(context, JSON.stringify({ ...payload, cover: (payload.cover || '').length }), { event: 'setFeedback', context, payload });
  } else if (kind === 'savedial') {
    const data = open ? await cover(np.image) : null;
    const pl = selectedPlaylist();
    const recent = np && np.lastSave && pl && np.lastSave.target === pl.target && Date.now() - np.lastSave.at < 4000 ? np.lastSave.result : null;
    const status = !open ? 'Sonora is closed' : !pl ? 'No playlists yet'
      : recent === 'added' ? '✓ Added' : recent === 'already' ? 'Already in it' : recent === 'error' ? "Couldn't add" : 'Press to add';
    const payload = { cover: data || 'imgs/keys/nowplaying.png', label: 'Add to', name: pl ? pl.name : '–', status };
    draw(context, JSON.stringify({ ...payload, cover: (payload.cover || '').length }), { event: 'setFeedback', context, payload });
  } else if (kind === 'savekey') {
    const data = open ? await cover(np.image) : null;
    const pl = selectedPlaylist();
    const done = np && np.lastSave && pl && np.lastSave.target === pl.target && Date.now() - np.lastSave.at < 2500 && np.lastSave.result !== 'error';
    const image = saveKeyImage(data, done);
    draw(context, image.length + ':' + done + (np && np.image), { event: 'setImage', context, payload: { image, target: 0 } });
  } else if (kind === 'track') {
    const data = open ? await cover(np.image) : null;
    const payload = open
      ? { cover: data || 'imgs/keys/nowplaying.png', title: np.title, artist: np.artist,
          status: `${np.playing ? '▶' : '❚❚'}  ${np.index} of ${np.total}`,
          progress: { value: np.duration ? Math.round(Math.min(1, np.position / np.duration) * 100) : 0 } }
      : { cover: 'imgs/keys/nowplaying.png', title: 'Sonora', artist: 'Closed', status: 'Press to open', progress: { value: 0 } };
    draw(context, JSON.stringify({ ...payload, cover: (payload.cover || '').length }), { event: 'setFeedback', context, payload });
  }
}
const renderAll = () => { for (const c of contexts.keys()) render(c).catch(e => log('render', e)); };

// What the dials have changed but Sonora hasn't confirmed yet (so turning feels instant)
const local = { volume: undefined, seekTo: undefined };
let volTimer = null, seekTimer = null, seekBy = 0, lastSkip = 0;

function changeVolume(ticks, context) {
  const start = local.volume ?? (np ? np.volume : 50);
  local.volume = Math.max(0, Math.min(maxVol(), start + ticks * 3));
  vizVolumeUntil.set(context, Date.now() + 1500);   // the Visualizer dial shows the % for a moment
  render(context);
  clearTimeout(volTimer);
  volTimer = setTimeout(() => command('volume', local.volume).then(() => setTimeout(() => { local.volume = undefined; }, 600)), 60);
}

function onEvent(msg) {
  const { event, action, context, payload = {} } = msg;
  if (event === 'willAppear') {
    contexts.set(context, action); coords.set(context, payload.coordinates || {}); shown.delete(context);
    render(context); vizUpdateNeeded(); return;
  }
  if (event === 'willDisappear') { contexts.delete(context); coords.delete(context); shown.delete(context); vizUpdateNeeded(); return; }
  const kind = (action || '').slice(UUID.length + 1);
  if (event === 'keyDown') {
    if (kind === 'open') openSonora(true);
    else if (kind === 'savekey') saveSong();
    else if (kind === 'nowplaying' || kind === 'playpause' || kind === 'vizkey') command('playpause');
    else if (kind === 'next') command('next');
    else if (kind === 'prev') command('prev');
    else if (kind === 'shuffle') command('shuffle').then(() => sd.send({ event: 'showOk', context }));
    else if (kind === 'repeat') command('repeat');
  } else if (event === 'dialRotate') {
    const ticks = payload.ticks || 0;
    if (kind === 'volume' || kind === 'vizdial') {
      changeVolume(ticks, context);
    } else if (kind === 'seek') {
      // slow and precise: 2 s per click; spinning it fast (several clicks at once) moves 5 s per click
      const by = ticks * (Math.abs(ticks) > 1 ? 5 : 2);
      seekBy += by;
      local.seekTo = Math.max(0, Math.min((np && np.duration) || 0, (local.seekTo ?? (np ? np.position : 0)) + by));
      render(context);
      clearTimeout(seekTimer);
      seekTimer = setTimeout(() => { const by = seekBy; seekBy = 0; command('seek', by).then(() => setTimeout(() => { local.seekTo = undefined; }, 900)); }, 150);
    } else if (kind === 'savedial') {
      choosePlaylist(ticks > 0 ? 1 : -1);   // one playlist per turn
      render(context);
      for (const [c, a] of contexts) if (a === UUID + '.savekey') render(c);
    } else if (kind === 'track') {
      if (Date.now() - lastSkip < 350) return;   // one song per turn, not one per click of the dial
      lastSkip = Date.now();
      command(ticks > 0 ? 'next' : 'prevtrack');   // turning back always goes to the previous song
    }
  } else if (event === 'dialDown') {
    if (kind === 'volume' || kind === 'vizdial') command('mute');   // press the knob: mute / unmute Sonora
    else if (kind === 'savedial') saveSong();
    else command('playpause');
  } else if (event === 'touchTap') {
    if (kind === 'volume') command('mute');
    else if (kind === 'savedial') saveSong();
    else command('playpause');
  }
}

// ---------- Visualizer (live bars from Sonora, ~12 times a second) ----------
const coords = new Map();          // context -> {column, row}, to spread the bars across several dials
const vizVolumeUntil = new Map();  // context -> time until which the Visualizer dial shows the volume
const viz = { bands: [], at: 0, req: null, retry: null, loop: null, shown: [] };
const isViz = a => a === UUID + '.vizdial' || a === UUID + '.vizkey';
const vizWanted = () => [...contexts.values()].some(isViz);

function vizUpdateNeeded() {
  if (vizWanted()) {
    vizConnect();
    if (!viz.loop) viz.loop = setInterval(vizFrame, 83);
  } else {
    clearInterval(viz.loop); viz.loop = null;
    if (viz.req) { viz.req.destroy(); viz.req = null; }   // Sonora stops sending levels when nobody's listening
  }
}
function vizConnect() {
  if (viz.req || !vizWanted()) return;
  const retry = () => {
    viz.req = null;
    if (vizWanted() && !viz.retry) viz.retry = setTimeout(() => { viz.retry = null; vizConnect(); }, 2000);
  };
  viz.req = http.get({ ...SONORA, path: '/api/viz/stream', headers: { 'X-Sonora-Token': sonoraKey(true) } }, res => {
    let buf = '';
    res.setEncoding('utf8');
    res.on('data', chunk => {
      buf += chunk;
      let end;
      while ((end = buf.indexOf('\n\n')) >= 0) {
        const line = buf.slice(0, end).split('\n').find(l => l.startsWith('data: '));
        buf = buf.slice(end + 2);
        if (line) { try { viz.bands = JSON.parse(line.slice(6)); viz.at = Date.now(); } catch { /* skip */ } }
      }
    });
    res.on('end', retry);
    res.on('error', retry);
  });
  viz.req.on('error', retry);
}

const svgData = svg => 'data:image/svg+xml;base64,' + Buffer.from(svg).toString('base64');
// bars from the bottom: the planet's colours, purple at the base to gold at the top
function barsSvg(levels, w, h, { gap = 3, pad = 6, label = '' } = {}) {
  const n = levels.length, bw = (w - pad * 2 - gap * (n - 1)) / n;
  let bars = '';
  levels.forEach((v, i) => {
    const bh = Math.max(3, v / 100 * (h - pad * 2));
    bars += `<rect x="${(pad + i * (bw + gap)).toFixed(1)}" y="${(h - pad - bh).toFixed(1)}" width="${bw.toFixed(1)}" height="${bh.toFixed(1)}" rx="${Math.min(3, bw / 2).toFixed(1)}" fill="url(#g)"/>`;
  });
  const text = label ? `<text x="${w - 10}" y="24" text-anchor="end" font-family="Segoe UI, Arial" font-size="18" font-weight="700" fill="#fff">${label}</text>` : '';
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">` +
    `<defs><linearGradient id="g" x1="0" y1="${h}" x2="0" y2="0" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#B23CFF"/><stop offset=".55" stop-color="#FF5E7E"/><stop offset="1" stop-color="#FFC157"/></linearGradient></defs>` +
    `<rect width="${w}" height="${h}" fill="#0B0B10"/>${bars}${text}</svg>`;
}
const squash = (levels, n) => Array.from({ length: n }, (_, i) =>
  Math.max(0, ...levels.slice(Math.floor(i * levels.length / n), Math.max(Math.floor(i * levels.length / n) + 1, Math.floor((i + 1) * levels.length / n)))));

function vizFrame() {
  const live = np && np.playing && Date.now() - viz.at < 400;
  const target = live ? viz.bands : [];
  const n = Math.max(target.length, viz.shown.length, 32);
  viz.shown = Array.from({ length: n }, (_, i) => Math.max(target[i] || 0, (viz.shown[i] || 0) * 0.82));   // quick rise, gentle fall
  // Dials: each Visualizer dial shows its share of the spectrum, left to right in the order they sit on the deck
  const dials = [...contexts].filter(([, a]) => a === UUID + '.vizdial').map(([c]) => c)
    .sort((a, b) => ((coords.get(a) || {}).column || 0) - ((coords.get(b) || {}).column || 0));
  dials.forEach((context, j) => {
    const slice = viz.shown.slice(Math.floor(j * n / dials.length), Math.floor((j + 1) * n / dials.length));
    const levels = dials.length === 1 ? squash(viz.shown, 20) : slice;
    const v = local.volume ?? (np ? np.volume : 0);
    const label = (vizVolumeUntil.get(context) || 0) > Date.now() ? (v ? `${v}%` : 'Muted') : '';
    const canvas = svgData(barsSvg(levels, 200, 100, { gap: dials.length === 1 ? 3 : 4, label }));
    draw(context, canvas, { event: 'setFeedback', context, payload: { canvas } });
  });
  for (const [context, a] of contexts) {
    if (a !== UUID + '.vizkey') continue;
    const image = svgData(barsSvg(squash(viz.shown, 8), 144, 144, { gap: 6, pad: 14 }));
    draw(context, image, { event: 'setImage', context, payload: { image, target: 0 } });
  }
}

// ---------- Keep up with Sonora ----------
let polling = false;
async function poll() {
  if (polling) return;
  polling = true;
  try {
    const now = await sonora('GET', '/api/nowplaying');
    np = now.open ? now : null;
  } catch { np = null; }   // Sonora isn't running
  polling = false;
  if ([...contexts.values()].some(a => a === UUID + '.savedial' || a === UUID + '.savekey')) await loadPlaylists();
  renderAll();
}

if (!args.port) { log('started without Stream Deck arguments; exiting'); process.exit(1); }
sd = new Socket(args.port, () => {
  sd.send({ event: args.registerEvent, uuid: args.pluginUUID });
  log('connected to Stream Deck');
  poll();
  setInterval(poll, 1000);
}, onEvent);
