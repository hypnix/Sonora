// ---------- Look: song colours + visualizer settings ----------
// colours: song (from the cover) | mine (your own) | plain (Sonora's). Older versions only had song on/off (lookTint).
const look = { colours: store.get('lookColours', store.get('lookTint', true) ? 'song' : 'plain'), viz: store.get('lookViz', 'bars') };  // viz: bars | wave | off

// ---------- Audio adjuster (equalizer + volume leveling) ----------
// Runs the audio-only players through the Web Audio API. YouTube's video player can't be processed
// (it's in a locked-down frame), so this only applies with Video off. The audio is only routed
// through here once you change something, so default playback stays as simple as possible.
const EQ_BANDS = [
  { f: 60, type: 'lowshelf', label: '60' }, { f: 170, type: 'peaking', label: '170' },
  { f: 500, type: 'peaking', label: '500' }, { f: 1400, type: 'peaking', label: '1.4k' },
  { f: 4000, type: 'peaking', label: '4k' }, { f: 12000, type: 'highshelf', label: '12k' },
];
const EQ_Q = 1.0;   // width of the middle bands
const EQ_PRESETS = {
  'Flat': [0, 0, 0, 0, 0, 0],
  'Bass boost': [6, 4, 0, 0, 0, 0],
  'Hip-hop': [5, 3, -1, 0, 1, 2],
  'R&B': [4, 3, 0, -1, 1, 2],
  'Pop': [-1, 1, 3, 2, 0, -1],
  'Rock': [4, 2, -1, 1, 3, 4],
  'Electronic': [5, 2, 0, -1, 2, 4],
  'Vocals': [-2, -1, 2, 4, 3, 0],
  'Treble boost': [0, 0, 0, 1, 4, 6],
  'Warm': [3, 2, 1, 0, -1, -3],
  'Small speakers': [-3, 4, 1, 1, 2, 1],
};
const fx = {
  gains: store.get('eqGains', EQ_PRESETS['Flat']),
  on: store.get('eqOn', true),   // master on/off, to compare with and without
  level: store.get('eqLevel', false),
  boost: 1,          // volume above 100% (audio-only)
  ctx: null, filters: [], pre: null, boostNode: null, elGain: new Map(), meter: null, comp: null, post: null,
  eqActive() { return this.level || this.boost > 1 || (this.on && this.gains.some(g => g)); },
  remote: false,     // a remote (the Stream Deck) is showing the visualizer
  active() { return this.eqActive() || look.viz !== 'off' || this.remote; },   // the visualizers also listen here
  setup() {
    // Created on first use; needs a click/tap first (browsers block audio before that).
    if (this.ctx || !this.active()) return;
    const AC = window.AudioContext || window.webkitAudioContext; if (!AC) return;
    const ctx = this.ctx = new AC();
    this.pre = ctx.createGain();
    this.filters = EQ_BANDS.map(b => { const f = ctx.createBiquadFilter(); f.type = b.type; f.frequency.value = b.f; f.Q.value = EQ_Q; return f; });
    this.boostNode = ctx.createGain();
    this.comp = ctx.createDynamicsCompressor();
    this.post = ctx.createGain();
    [this.pre, ...this.filters, this.boostNode, this.comp, this.post, ctx.destination].reduce((a, b) => (a.connect(b), b));
    this.meter = ctx.createAnalyser();   // measures the song's loudness (before your volume boost, so leveling never undoes it)
    this.meter.fftSize = 4096;
    this.filters[this.filters.length - 1].connect(this.meter);
    setInterval(() => leveler.tick(), 100);
    this.analyser = ctx.createAnalyser();   // taps what you hear, for the visualizer
    this.analyser.fftSize = 2048; this.analyser.smoothingTimeConstant = 0.78;
    this.post.connect(this.analyser);
    // Volume leveling: each player has its own level, so in a crossfade the ending song keeps its own
    for (const el of [$('audio'), $('audio2')]) {
      const g = ctx.createGain(); this.elGain.set(el, g);
      ctx.createMediaElementSource(el).connect(g); g.connect(this.pre);
    }
    this.apply();
  },
  apply() {
    if (!this.ctx) return;
    const t = this.ctx.currentTime;
    const gains = this.on ? this.gains : this.gains.map(() => 0);
    gains.forEach((g, i) => this.filters[i].gain.setTargetAtTime(g, t, 0.05));
    // Boosting can push loud moments past the maximum (distortion). Instead of turning the whole song
    // down to make room (which made boosts sound quieter overall), leave a little headroom and let
    // a limiter catch just the peaks.
    const eqBoost = Math.max(0, ...gains);
    this.pre.gain.setTargetAtTime(Math.pow(10, -eqBoost * 0.25 / 20), t, 0.05);
    this.boostNode.gain.setTargetAtTime(this.boost, t, 0.05);
    const c = this.comp;
    if (!this.level) this.elGain.forEach(g => g.gain.setTargetAtTime(1, t, 0.1));
    if (this.level || this.boost > 1 || eqBoost > 0) {   // a limiter, so boosted or turned-up songs don't distort
      c.threshold.value = -2; c.knee.value = 0; c.ratio.value = 20; c.attack.value = 0.003; c.release.value = 0.25;
      this.post.gain.setTargetAtTime(1, t, 0.1);
    } else {
      c.threshold.value = 0; c.knee.value = 0; c.ratio.value = 1;
      this.post.gain.setTargetAtTime(1, t, 0.1);
    }
  },
  resume() { this.setup(); if (this.ctx?.state === 'suspended') this.ctx.resume(); },
  save() { store.set('eqGains', this.gains); store.set('eqLevel', this.level); store.set('eqOn', this.on); },
};

// ---- Volume leveling ----
// Measures how loud each song is while it plays and turns it up or down to the same loudness (like Spotify's
// "normalize volume"), up to ±9 dB. What it learns is remembered per song, so a song you've heard before
// starts at the right level. Quiet passages (intros, fade-outs) don't count, so they aren't pumped up.
const LEVEL_TARGET = -15;   // dB (RMS) every song is brought to
const leveler = {
  id: null, ms: 0, n: 0, buf: null,
  map: store.get('levelMap', {}),   // videoId -> learned loudness (mean square)
  song(t) {
    if (this.id && this.n >= 50) {   // keep what we learned about the song that just ended
      this.map[this.id] = +this.ms.toPrecision(4);
      const keys = Object.keys(this.map);
      if (keys.length > 600) keys.slice(0, keys.length - 600).forEach(k => delete this.map[k]);
      store.set('levelMap', this.map);
    }
    this.id = t?.video?.videoId || null;
    const known = this.id && this.map[this.id];
    this.ms = known || 0; this.n = known ? 60 : 0;
    this.apply(0);   // (it's only just starting, so this can't be heard)
  },
  tick() {
    if (!fx.level || !fx.meter || fx.ctx.state !== 'running' || !playing || videoMode) return;
    const buf = this.buf || (this.buf = new Float32Array(fx.meter.fftSize));
    fx.meter.getFloatTimeDomainData(buf);
    // The players' own volume (your volume slider) is applied before this point: undo it, so the leveler
    // measures the song itself and never fights your volume. Two songs mixing (a crossfade) don't count.
    // So is this player's own level.
    const vol = audioEl.muted ? 0 : audioEl.volume, lvl = fx.elGain.get(audioEl).gain.value;
    if (vol < 0.02 || xf) return;
    let sum = 0; for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
    const ms = sum / buf.length / (vol * vol * lvl * lvl);
    if (ms < 1e-5) return;   // below -50 dB: silence or a quiet bit, don't learn from it
    this.n++;
    this.ms += (ms - this.ms) * (this.n < 120 ? 1 / this.n : 1 / 200);   // average the first ~12 s, then follow slowly
    this.apply(this.n < 30 ? 0.6 : 2.5);
  },
  apply(smooth) {
    const g = fx.elGain.get(audioEl)?.gain, now = fx.ctx?.currentTime;
    if (!fx.level || !g) return;
    const db = !this.ms ? 0 : Math.max(-9, Math.min(9, LEVEL_TARGET - 10 * Math.log10(this.ms)));
    if (smooth) return g.setTargetAtTime(Math.pow(10, db / 20), now, smooth);
    g.cancelScheduledValues(0); g.setValueAtTime(Math.pow(10, db / 20), now);
  },
};

// ---- Equalizer curve ----
const EQ_F0 = 20, EQ_F1 = 20000, EQ_RANGE = 12;
const eqX = (f, w) => Math.log(f / EQ_F0) / Math.log(EQ_F1 / EQ_F0) * w;
const eqY = (db, h) => 10 + (1 - (db + EQ_RANGE) / (2 * EQ_RANGE)) * (h - 20);
const eqDbAt = (y, h) => Math.max(-EQ_RANGE, Math.min(EQ_RANGE, Math.round((1 - (y - 10) / (h - 20)) * 2 * EQ_RANGE - EQ_RANGE)));
const fmtDb = g => (g > 0 ? '+' : '') + g;
// The curve is the real combined response of the six filters, computed by the browser.
let respCtx, respFilters, respFreqs;
function eqResponse(gains, n) {
  if (!respCtx) {
    respCtx = new OfflineAudioContext(1, 128, 44100);
    respFilters = EQ_BANDS.map(b => { const f = respCtx.createBiquadFilter(); f.type = b.type; f.frequency.value = b.f; f.Q.value = EQ_Q; return f; });
  }
  if (!respFreqs || respFreqs.length !== n) respFreqs = Float32Array.from({ length: n }, (_, i) => EQ_F0 * Math.pow(EQ_F1 / EQ_F0, i / (n - 1)));
  const total = new Float32Array(n).fill(1), mag = new Float32Array(n), phase = new Float32Array(n);
  respFilters.forEach((f, i) => {
    f.gain.value = gains[i]; f.getFrequencyResponse(respFreqs, mag, phase);
    for (let k = 0; k < n; k++) total[k] *= mag[k];
  });
  return Array.from(total, m => 20 * Math.log10(m));
}
let eqSpectrum;
function drawEq() {
  const c = $('eqCanvas'), dpr = Math.min(2, devicePixelRatio || 1), w = c.clientWidth, h = c.clientHeight;
  if (!w) return;
  if (c.width !== Math.round(w * dpr)) { c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); }
  const g = c.getContext('2d'); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
  const css = getComputedStyle(document.documentElement);
  const rgb = name => {   // '#8d93a3' or 'rgb(141, 147, 163)' -> '141,147,163'
    g.fillStyle = '#808080'; g.fillStyle = css.getPropertyValue(name).trim();
    const c = g.fillStyle;
    return (c[0] === '#' ? [1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16)) : c.match(/[\d.]+/g).slice(0, 3)).join(',');
  };
  const accent = rgb('--accent'), muted = rgb('--muted');
  // Grid: 0 dB line and ±6 / ±12 dB
  for (const db of [-12, -6, 0, 6, 12]) {
    g.strokeStyle = `rgba(${muted},${db === 0 ? 0.35 : 0.12})`; g.lineWidth = 1;
    g.beginPath(); g.moveTo(0, Math.round(eqY(db, h)) + 0.5); g.lineTo(w, Math.round(eqY(db, h)) + 0.5); g.stroke();
  }
  g.fillStyle = `rgba(${muted},0.7)`; g.font = '10px system-ui'; g.fillText('+12 dB', 4, eqY(12, h) + 11); g.fillText('-12 dB', 4, eqY(-12, h) - 3);
  // Live spectrum of what's playing (faint)
  const an = fx.analyser;
  if (an && playing && !videoMode) {
    eqSpectrum = eqSpectrum && eqSpectrum.length === an.frequencyBinCount ? eqSpectrum : new Float32Array(an.frequencyBinCount);
    an.getFloatFrequencyData(eqSpectrum);
    const hz = fx.ctx.sampleRate / an.fftSize;
    g.beginPath(); g.moveTo(0, h);
    for (let x = 0; x <= w; x += 2) {
      const f = EQ_F0 * Math.pow(EQ_F1 / EQ_F0, x / w), v = eqSpectrum[Math.min(eqSpectrum.length - 1, Math.round(f / hz))];
      g.lineTo(x, h - Math.max(0, Math.min(1, (v + 100) / 75)) * h);
    }
    g.lineTo(w, h); g.closePath(); g.fillStyle = `rgba(${muted},0.16)`; g.fill();
  }
  // The EQ curve
  const n = Math.max(2, Math.round(w / 2)), resp = eqResponse(fx.on ? fx.gains : fx.gains.map(() => 0), n), y0 = eqY(0, h);
  const col = fx.on ? accent : muted;
  g.beginPath(); g.moveTo(0, y0);
  resp.forEach((db, i) => g.lineTo(i / (n - 1) * w, eqY(Math.max(-EQ_RANGE, Math.min(EQ_RANGE, db)), h)));
  g.lineTo(w, y0); g.closePath(); g.fillStyle = `rgba(${col},0.14)`; g.fill();
  g.beginPath();
  resp.forEach((db, i) => { const x = i / (n - 1) * w, y = eqY(Math.max(-EQ_RANGE, Math.min(EQ_RANGE, db)), h); i ? g.lineTo(x, y) : g.moveTo(x, y); });
  g.strokeStyle = `rgba(${col},1)`; g.lineWidth = 2; g.lineJoin = 'round'; g.stroke();
  // Dots and labels follow the band settings
  document.querySelectorAll('.eq-dot').forEach((d, i) => {
    d.style.left = eqX(EQ_BANDS[i].f, w) + 'px'; d.style.top = eqY(fx.gains[i], h) + 'px';
    d.setAttribute('aria-valuenow', fx.gains[i]); d.title = `${EQ_BANDS[i].label} Hz: ${fmtDb(fx.gains[i])} dB`;
  });
  document.querySelectorAll('.eq-labels span').forEach((l, i) => {
    l.style.left = eqX(EQ_BANDS[i].f, w) + 'px';
    l.innerHTML = `<b>${fmtDb(fx.gains[i])}</b>${EQ_BANDS[i].label}`;
  });
}
// Redraw while the panel is open (about 30 times a second, for the live spectrum)
let eqRaf = 0, eqLast = 0;
function eqLoop(t) {
  if ($('eqPanel').hidden) { eqRaf = 0; return; }
  if (t - eqLast > 33) { eqLast = t; drawEq(); }
  eqRaf = requestAnimationFrame(eqLoop);
}
function renderEq() {
  const preset = Object.keys(EQ_PRESETS).find(k => EQ_PRESETS[k].every((g, i) => g === fx.gains[i]));
  $('eqPresets').innerHTML = Object.keys(EQ_PRESETS).map(k => `<button data-preset="${esc(k)}" class="${fx.on && k === preset ? 'on' : ''}">${esc(k)}</button>`).join('');
  if (!$('eqDots').children.length) {
    $('eqDots').innerHTML = EQ_BANDS.map((b, i) => `<button class="eq-dot" data-band="${i}" role="slider" aria-label="${b.label} Hz" aria-valuemin="-12" aria-valuemax="12"></button>`).join('');
    $('eqLabels').innerHTML = EQ_BANDS.map(() => '<span></span>').join('');
  }
  $('eqCurve').classList.toggle('eq-off', !fx.on);
  $('eqOnSwitch').classList.toggle('on', fx.on);
  $('levelSwitch').classList.toggle('on', fx.level);
  $('eqBtn').classList.toggle('on', fx.eqActive());
  $('eqPanel').classList.toggle('off', videoMode);
  $('eqNote').className = 'eq-note' + (videoMode ? ' warn' : '');
  $('eqNote').textContent = videoMode ? 'Turn Video off to use this. YouTube’s video player can’t be adjusted.'
    : 'Applies to audio-only playback.';
  drawEq();
  if (!eqRaf) eqRaf = requestAnimationFrame(eqLoop);
}
function eqChanged() { fx.save(); fx.resume(); fx.apply(); $('eqBtn').classList.toggle('on', fx.eqActive()); }
function setBand(i, db) {
  if (fx.gains[i] === db && fx.on) return;
  fx.gains = fx.gains.slice(); fx.gains[i] = db; fx.on = true;
  renderEq(); eqChanged();
}
// Drag a dot up/down to set that band
let eqDrag = null;
$('eqDots').addEventListener('pointerdown', e => {
  const d = e.target.closest('.eq-dot'); if (!d) return;
  e.preventDefault(); d.setPointerCapture(e.pointerId); d.classList.add('drag'); d.focus();
  eqDrag = { i: +d.dataset.band, el: d };
});
$('eqDots').addEventListener('pointermove', e => {
  if (!eqDrag) return;
  const r = $('eqCurve').getBoundingClientRect();
  setBand(eqDrag.i, eqDbAt(e.clientY - r.top, r.height));
});
const endDrag = () => { if (eqDrag) { eqDrag.el.classList.remove('drag'); eqDrag = null; } };
$('eqDots').addEventListener('pointerup', endDrag);
$('eqDots').addEventListener('pointercancel', endDrag);
$('eqDots').addEventListener('dblclick', e => { const d = e.target.closest('.eq-dot'); if (d) setBand(+d.dataset.band, 0); });
// Keyboard: focus a dot, then arrow up/down (doesn't change the volume while a dot is focused)
$('eqDots').addEventListener('keydown', e => {
  const d = e.target.closest('.eq-dot'); if (!d || !['ArrowUp', 'ArrowDown'].includes(e.key)) return;
  e.preventDefault(); e.stopPropagation();
  const i = +d.dataset.band;
  setBand(i, Math.max(-EQ_RANGE, Math.min(EQ_RANGE, fx.gains[i] + (e.key === 'ArrowUp' ? 1 : -1))));
});
$('eqOnSwitch').onclick = () => {
  fx.on = !fx.on; renderEq(); eqChanged();
  toast(fx.on ? 'Equalizer on' : 'Equalizer off: hearing the original sound');
};
$('eqPresets').addEventListener('click', e => {
  const k = e.target.closest('[data-preset]')?.dataset.preset; if (!k) return;
  fx.gains = EQ_PRESETS[k].slice(); fx.on = true; renderEq(); eqChanged();
});
$('levelSwitch').onclick = () => { fx.level = !fx.level; renderEq(); eqChanged(); };
$('eqReset').onclick = () => { fx.gains = EQ_PRESETS['Flat'].slice(); fx.level = false; fx.on = true; renderEq(); eqChanged(); };
$('eqBtn').onclick = e => { e.stopPropagation(); $('lookPanel').hidden = true; $('eqPanel').hidden = !$('eqPanel').hidden; if (!$('eqPanel').hidden) { renderEq(); renderCrossfade(); } };
// composedPath() is captured when the click happens, so it still works when the clicked preset
// button has since been redrawn (and is no longer inside the panel).
document.addEventListener('click', e => {
  if (!e.composedPath().some(n => n.id === 'eqPanel' || n.id === 'eqBtn')) $('eqPanel').hidden = true;
});
$('eqBtn').classList.toggle('on', fx.eqActive());

for (const el of [$('audio'), $('audio2')]) {
  const active = () => el === audioEl && !videoMode;   // ignore events from the buffering player
  el.addEventListener('loadedmetadata', () => { if (active() && audioStartAt) { el.currentTime = audioStartAt; audioStartAt = 0; } });
  el.addEventListener('playing', () => { if (active()) setPlaying(true); });
  el.addEventListener('pause', () => { if (active()) setPlaying(false); });
  el.addEventListener('ended', () => { if (active()) songEnded(); });
  el.addEventListener('timeupdate', () => {
    if (!active()) return;
    const id = queue[idx]?.video?.videoId;   // playing fine again for a while: it may be retried again if it fails later
    if (audioRetried.size && el.currentTime > audioRetried.get(id) + 10) audioRetried.delete(id);
    maybeCrossfade();
  });
  el.addEventListener('error', () => {
    if (active() && el.getAttribute('src')) audioFailed();
    else if (el === spareEl) clearAudio(el);           // a failed pre-buffer just gets retried on play
  });
}

// Trouble that passes by itself (no internet, YouTube busy): wait and try the same song again, keeping its match.
const TEMPORARY = /reach (YouTube|Sonora)|slow down|just now|getaddrinfo|timed out|urlopen|connection|HTTP Error (429|5)|YouTube changed how/i;
var retry = { t: null, n: 0, timer: 0 };
function waitAndRetry(t, pos, why) {
  if (retry.t !== t) { retry.t = t; retry.n = 0; }
  const secs = [5, 15, 30, 60][retry.n++];
  stopPlayback(); audioStartAt = pos;   // (Play tries again right away, from the same spot)
  if (!secs) { retry.t = null; return toast(`${why} Press Play to try again.`, true); }
  toast(`${why} Trying again in ${secs} seconds…`, true);
  retry.timer = setTimeout(() => { if (queue[idx] === t) t.video ? eng.load(t, pos) : playIndex(idx); }, secs * 1000);
}
const audioRetried = new Map();   // video -> where it failed: each gets one quiet retry
async function audioFailed() {
  const t = queue[idx]; if (!t?.video) return;
  const id = t.video.videoId, pos = audioEl.currentTime || audioStartAt || 0;
  // The player only says "error": ask for the first bytes to find out why
  let why = await fetch(audioUrl(id), { headers: { Range: 'bytes=0-1' } })
    .then(async r => r.ok ? (r.body?.cancel(), '') : (await r.json()).error || 'error', () => 'Can’t reach Sonora’s server.');
  if (queue[idx] !== t || t.video?.videoId !== id || videoMode || !audioEl.error) return;   // you've moved on meanwhile
  if (!why && !audioRetried.has(id)) { audioRetried.set(id, pos); return eng.load(t, pos); }  // a hiccup: retry once
  if (/needs yt-dlp/.test(why)) {   // (YouTube's own errors mention yt-dlp's help page too)
    toast('Audio-only mode needs yt-dlp installed, so switching to video', true);
    return setVideoMode(true);
  }
  if (TEMPORARY.test(why)) return waitAndRetry(t, pos, /^(Couldn't|YouTube|Can’t)/.test(why) ? why.replace(/;.*|\.?$/, '.') : 'The connection to YouTube dropped.');
  toast('Couldn’t get audio for that video, trying another match…', true);
  wrongVideo(true);
}

function setVideoMode(on) {
  if (videoFallback) {   // this song is playing as audio because its video can't be shown
    videoFallback = false;
    if (!on) { store.set('videoMode', false); renderNowPlaying(); return toast('Video off: audio only, no ads'); }
  }
  if (on === videoMode) return;
  const t = queue[idx], pos = eng.time(), wasPlaying = playing;
  eng.pause();
  if (on) stopAudio(); else if (playerReady) player.stopVideo();
  videoMode = on; store.set('videoMode', on);
  if (on) loadYouTube();
  if (!$('lookPanel').hidden) renderLook();
  applyVolume();
  if (!$('eqPanel').hidden) renderEq();
  finishCrossfade();
  loadedKey = null; setPlaying(false);
  renderNowPlaying();
  if (t?.video) wasPlaying ? eng.load(t, pos) : eng.cue(t, pos);
  if (!on) prefetchAudio();
  toast(on ? 'Video on' : 'Video off: audio only, no ads');
}
$('videoSwitch').onclick = () => setVideoMode(!(videoMode || videoFallback));

