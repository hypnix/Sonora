// ---------- Lyrics ----------
// (var, so the now-playing view can check it before this part of the script has run)
// Time-synced lyrics (from LRCLIB, through the server). The line being sung lights up and stays centred;
// click a line to jump there. Full screen shows the current and next line under the title.
var lyr = { open: false, key: null, data: null, lines: [], active: -1, userScroll: 0, timer: 0 };
function parseLrc(text) {
  const out = [];
  for (const raw of text.split(/\r?\n/)) {
    const times = [...raw.matchAll(/\[(\d+):(\d\d(?:[.:]\d+)?)\]/g)];
    if (!times.length) continue;
    const words = raw.replace(/\[[^\]]*\]/g, '').trim();
    for (const m of times) out.push({ t: +m[1] * 60 + parseFloat(m[2].replace(':', '.')), text: words || '♪' });
  }
  return out.sort((a, b) => a.t - b.t);
}
async function loadLyrics(t) {
  if (!t) return;
  const key = t.title + '|' + t.artist;
  if (lyr.key === key) return;
  Object.assign(lyr, { key, data: null, lines: [], active: -1 });
  renderLyrics();
  try {
    const d = await api(`/api/lyrics?title=${encodeURIComponent(t.title)}&artist=${encodeURIComponent(t.artist)}&album=${encodeURIComponent(t.album || '')}&dur=${(t.durationMs || 0) / 1000}`);
    if (lyr.key !== key) return;
    lyr.data = d; lyr.lines = d.synced ? parseLrc(d.synced) : [];
  } catch (e) { if (lyr.key === key) lyr.data = { error: e.message }; }
  renderLyrics(); lyricsTick(true);
}
function renderLyrics() {
  const t = queue[idx];
  $('lyArt').src = t ? artOf(t) || '' : ''; $('lyTitle').textContent = t?.title || ''; $('lyArtist').textContent = t?.artist || '';
  const body = $('lyBody'), d = lyr.data;
  body.classList.toggle('plain', !!(d && !lyr.lines.length && d.plain));
  const msg = m => `<p class="ly-msg">${m}</p>`;
  body.innerHTML = !t ? msg('Play a song to see its lyrics')
    : !d ? msg('<span class="spin"></span> Finding lyrics…')
    : d.error ? msg('Couldn’t load lyrics right now. Try again in a bit.')
    : lyr.lines.length ? lyr.lines.map((l, i) => `<p data-i="${i}">${esc(l.text)}</p>`).join('')
    : d.plain ? d.plain.split(/\r?\n/).map(l => `<p>${esc(l) || '&nbsp;'}</p>`).join('')
    : d.instrumental ? msg('♪ Instrumental, no lyrics')
    : msg('No lyrics found for this song');
  $('lyFoot').textContent = d && (lyr.lines.length || d.plain)
    ? (lyr.lines.length ? '' : 'These lyrics aren’t time-synced. ') + 'Lyrics from LRCLIB' + (videoMode && queue[idx]?.mv && lyr.lines.length ? ' · With a music video the timing can be a little off' : '')
    : '';
  lyr.active = -1;
}
// Which line is being sung: a little early, so it lights up as the words start
function lyricsTick(force) {
  const t = queue[idx];
  if (!lyr.lines.length || !t) { if (fsOpen) $('fsLyric').innerHTML = ''; return; }
  const now = eng.time() + 0.25;
  let i = -1, lo = 0, hi = lyr.lines.length - 1;
  while (lo <= hi) { const m = (lo + hi) >> 1; if (lyr.lines[m].t <= now) { i = m; lo = m + 1; } else hi = m - 1; }
  if (i === lyr.active && !force) return;
  lyr.active = i;
  if (lyr.open) {
    const ps = $('lyBody').children;
    for (let k = 0; k < ps.length; k++) { ps[k].classList.toggle('on', k === i); ps[k].classList.toggle('past', k < i); }
    const b = $('lyBody'), p = ps[i];
    if (p && Date.now() - lyr.userScroll > 3000) b.scrollTo({ top: p.offsetTop - b.clientHeight * 0.4 + p.offsetHeight / 2, behavior: force ? 'instant' : 'smooth' });
  }
  if (fsOpen && fsLyricsOn) {
    const cur = lyr.lines[i], nxt = lyr.lines[i + 1];
    $('fsLyric').innerHTML = (cur ? `<div class="cur">${esc(cur.text)}</div>` : '') + (nxt ? `<div class="nxt">${esc(nxt.text)}</div>` : '');
  }
}
var fsLyricsOn = store.get('fsLyrics', true);   // lyrics under the title in full screen (an option)
function renderFsLyricsBtn() {
  $('fsLyricsBtn').classList.toggle('on', fsLyricsOn);
  $('fsLyricsBtn').title = fsLyricsOn ? 'Hide lyrics (L)' : 'Show lyrics (L)';
  $('fsLyric').hidden = !fsLyricsOn;
}
function toggleFsLyrics() {
  fsLyricsOn = !fsLyricsOn; store.set('fsLyrics', fsLyricsOn);
  renderFsLyricsBtn(); lyricsLoop(); if (fsLyricsOn) lyricsTick(true);
  toast(fsLyricsOn ? 'Lyrics on in full screen' : 'Lyrics off in full screen');
}
function lyricsLoop() {
  const want = (lyr.open || (fsOpen && fsLyricsOn)) && !!queue[idx];
  if (want && !lyr.timer) lyr.timer = setInterval(() => lyricsTick(), 100);
  if (!want && lyr.timer) { clearInterval(lyr.timer); lyr.timer = 0; }
  if (want) loadLyrics(queue[idx]);
}
// With a playlist open, lyrics sit beside it, or in front of it (the button at the top of the lyrics; remembered).
// Where there isn't room for both, they're always in front.
var lyricsSide = store.get('lyricsSide', true);
function renderLyricsPlace() {
  $('lyricsView').classList.toggle('beside', lyricsSide);
  $('lySide').title = $('lySide').ariaLabel = lyricsSide ? 'Show lyrics in front of the playlist' : 'Show lyrics beside the playlist';
  $('lySide').classList.toggle('on', lyricsSide);
}
$('lySide').onclick = () => {
  lyricsSide = !lyricsSide; store.set('lyricsSide', lyricsSide); renderLyricsPlace();
  setTimeout(() => lyricsTick(true), 50);   // the lines wrap differently: centre the current one again
};
renderLyricsPlace();
const lyricsInFront = () => lyr.open && getComputedStyle($('lyricsView')).zIndex === '7';   // (see .lyrics-view in sonora.css)
function toggleLyrics(on = !lyr.open) {
  lyr.open = on; $('lyricsView').hidden = !on; $('lyricsBtn').classList.toggle('on', on);
  if (on) renderLyrics();
  lyricsLoop(); viz.update();
  if (on) setTimeout(() => lyricsTick(true), 50);
}
$('lyricsBtn').onclick = () => toggleLyrics();
$('fsLyricsBtn').onclick = toggleFsLyrics;
renderFsLyricsBtn();
$('lyClose').onclick = () => toggleLyrics(false);
$('lyBody').addEventListener('click', e => {
  const p = e.target.closest('p[data-i]'); if (!p) return;
  eng.seek(lyr.lines[+p.dataset.i].t); if (!playing) eng.play();
  lyr.userScroll = 0; setTimeout(() => lyricsTick(true), 150);
});
$('lyBody').addEventListener('wheel', () => { lyr.userScroll = Date.now(); }, { passive: true });

