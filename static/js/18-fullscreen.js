// ---------- Full-screen Now Playing ----------
// Big cover, title, visualizer and song-coloured background; great on a second monitor or TV.
var fsOpen = false;
let fsIdleTimer;
function fsWake() {
  $('fs').classList.remove('idle');
  clearTimeout(fsIdleTimer);
  fsIdleTimer = setTimeout(() => $('fs').classList.add('idle'), 3000);
}
function renderFs() {
  const t = queue[idx]; if (!t) return;
  const art = artOf(t);
  setBigArt($('fsArt'), art);
  $('fsBg').style.backgroundImage = cssUrl(art);
  $('fsTitle').textContent = t.title;
  $('fsArtist').textContent = t.artist;
  $('fsAlbum').textContent = t.album || '';
  $('fsEyebrow').textContent = `Now playing · ${(idx + 1).toLocaleString()} of ${queue.length.toLocaleString()}`;
  const n = queue[idx + 1];
  $('fsNext').innerHTML = n ? `Up next · <b>${esc(n.title)}</b> · ${esc(n.artist)}` : '';
}
// With Video on, full screen is the video itself; with audio only it's the cover view. Switching between the two (V, or a
// song whose video can't be shown) keeps you in full screen. The video isn't moved in the page: that would restart it.
function renderFsKind() {
  const vid = fsOpen && videoMode;
  document.body.classList.toggle('vfs', vid);
  $('fs').hidden = !fsOpen || vid;
}
function openFs() {
  if (!queue[idx]) return toast('Play something first');
  fsOpen = true; renderFsKind();
  renderFs(); renderPlayIcon(); fsWake(); viz.update();
  $('fsLyric').innerHTML = ''; lyricsLoop(); lyricsTick(true);
  document.documentElement.requestFullscreen?.().catch(() => {});   // real full screen; the view also works without it
}
function closeFs() {
  if (!fsOpen) return;
  fsOpen = false; renderFsKind();
  clearTimeout(fsIdleTimer);
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  viz.update(); lyricsLoop();
}
document.addEventListener('fullscreenchange', () => { if (!document.fullscreenElement) closeFs(); });   // Esc in real full screen
$('fs').addEventListener('mousemove', fsWake);
$('fs').addEventListener('click', fsWake);
$('fsBtn').onclick = openFs;
$('fsClose').onclick = $('vfsClose').onclick = closeFs;
$('heroArt').addEventListener('click', openFs);
$('fsPrev').onclick = prev;
$('fsShuffle').onclick = cycleShuffle;
$('fsRepeat').onclick = cycleRepeat;
$('fsPlay').onclick = togglePlay;
$('fsNextBtn').onclick = next;
$('volume3').addEventListener('input', e => { setVolume(+e.target.value); fsVolTip(); });
$('volume3').addEventListener('mousemove', e => {
  const r = $('volume3').getBoundingClientRect(), f = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
  fsVolTip(e.buttons ? volume : Math.round(f * maxVolume()), e.clientX - $('volume3').parentNode.getBoundingClientRect().left);
});
$('volume3').addEventListener('wheel', e => { e.preventDefault(); setVolume(volume + (e.deltaY < 0 ? 5 : -5)); fsVolTip(); }, { passive: false });
$('volume3').addEventListener('mouseleave', () => $('fsVolTip').classList.remove('show'));
function fsVolTip(value = volume, x) {
  const t = $('fsVolTip'), r = $('volume3');
  t.textContent = value + '%';
  t.style.left = (x ?? r.offsetLeft + volume / maxVolume() * r.offsetWidth) + 'px';
  t.classList.add('show');
}
$('fsMute').onclick = () => toggleMute();
// Time where you point on the full-screen progress bar
$('fsTrack').addEventListener('mousemove', e => {
  const r = $('fsTrack').getBoundingClientRect(), f = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
  $('fsTip').textContent = fmt(eng.duration() * f);
  $('fsTip').style.left = (f * r.width) + 'px';
  $('fsTip').classList.add('show');
});
$('fsTrack').addEventListener('mouseleave', () => $('fsTip').classList.remove('show'));
$('fsTrack').addEventListener('click', e => {
  const r = $('fsTrack').getBoundingClientRect();
  eng.seek(eng.duration() * Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)));
});

