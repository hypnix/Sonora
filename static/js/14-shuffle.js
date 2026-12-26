// ---------- Smart shuffle ----------
// Random, but leaning toward songs you haven't heard in a while (from your listening history),
// away from songs you keep skipping, and never the same artist twice in a row.
const mainArtist = t => firstArtist(t?.artist).toLowerCase();
function shuffleWeight(t, hist, now) {
  const h = hist[`${t.title}|${t.artist}`.toLowerCase()];
  if (!h) return 1.3;                                          // never played here: first in line
  let w = Math.min(1, Math.max(0.04, (now - h.last) / 86400 / 21));   // grows back to full over 3 weeks
  if (h.skips > h.plays) w *= Math.pow(0.6, Math.min(h.skips - h.plays, 4));   // mostly skipped: push back
  return w;
}
function spaceArtists(list, before) {
  for (let i = 0; i < list.length; i++) {
    const prev = i ? list[i - 1] : before;
    if (!prev || mainArtist(list[i]) !== mainArtist(prev)) continue;
    let j = i + 1;
    while (j < list.length && mainArtist(list[j]) === mainArtist(prev)) j++;
    if (j < list.length) { list.splice(i, 0, list.splice(j, 1)[0]); continue; }   // pull the next different artist forward
    // Only this artist is left from here on: tuck this song in earlier, between two other artists.
    const a = mainArtist(list[i]);
    for (let k = 1; k < i - 1; k++) {
      if (mainArtist(list[k - 1]) !== a && mainArtist(list[k]) !== a) { list.splice(k, 0, list.splice(i, 1)[0]); i--; break; }
    }
  }
  return list;
}
// Weighted random order: each song draws random^(1/weight); higher weights tend to land earlier.
function smartOrder(list, before, hist) {
  const now = Date.now() / 1000;
  return spaceArtists(list.map(t => ({ t, k: Math.pow(Math.random(), 1 / shuffleWeight(t, hist, now)) }))
    .sort((a, b) => b.k - a.k).map(x => x.t), before);
}
function plainShuffle(list) {
  for (let i = list.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [list[i], list[j]] = [list[j], list[i]]; }
  return list;
}
// How to arrange songs in the current shuffle mode: a function (list, songBefore) => list, or null when shuffle is off
async function shuffler() {
  if (shuffleMode === 'off') return null;
  if (shuffleMode === 'on') return list => plainShuffle(list.slice());
  let hist = {};
  try { hist = (await api('/api/history')).songs; } catch {}
  return (list, before) => smartOrder(list, before, hist);
}
// Play a playlist from the top, shuffled if shuffle is on
async function playList(tracks, keepOrder) { enqueue(tracks, true, keepOrder, await shuffler()); }
// The button goes off -> shuffle -> smart shuffle -> off. Only what's coming up is rearranged, never the song playing.
async function setShuffle(mode) {
  const was = shuffleMode;
  shuffleMode = mode; store.set('shuffle', mode); renderShuffle();
  const arrange = await shuffler();
  if (shuffleMode !== mode) return;   // clicked again while the history loaded
  const cur = queue[idx], rest = queue.slice(idx + 1);
  let order;
  if (arrange) {
    // Remember the order things were in (songs you dragged or set to play next included), so "off" can bring it back:
    // songs are numbered in list order, and "off" sorts by that number.
    if (was === 'off' && sortMode === 'custom' && rest.some((t, i) => t.seq <= (i ? rest[i - 1] : cur || { seq: 0 }).seq)) rest.forEach(t => { t.seq = ++seqN; });
    order = arrange(rest, cur);
  } else {   // carry on from the current song's own place; songs from before it that haven't played come at the end
    const all = sortTracks(cur ? [cur, ...rest] : rest, sortMode), at = all.indexOf(cur);
    order = all.slice(at + 1).concat(all.slice(0, Math.max(at, 0)));
  }
  queue = queue.slice(0, idx + 1).concat(order);
  animateQueue(); save(); renderQueue();
  toast({ off: 'Shuffle off: back to the original order', on: 'Shuffle on: random order',
    smart: 'Smart shuffle: songs you haven’t heard lately first, artists spread out' }[mode]);
  queue.slice(idx + 1, idx + 3).forEach(t => resolve(t));
  prefetchAudio();
}
const cycleShuffle = () => setShuffle({ off: 'on', on: 'smart', smart: 'off' }[shuffleMode]);
function renderShuffle() {
  if (typeof reportNowPlaying === 'function') reportNowPlaying();
  const label = { off: 'Shuffle: off', on: 'Shuffle: on', smart: 'Smart shuffle: on' }[shuffleMode];
  for (const id of ['shuffleBtn', 'fsShuffle']) {
    const b = $(id);
    b.classList.toggle('on', shuffleMode !== 'off'); b.classList.toggle('smart', shuffleMode === 'smart');
    b.title = label + ' (click to change, S)'; b.setAttribute('aria-label', label);
  }
}
$('shuffleBtn').onclick = cycleShuffle;
renderShuffle();

// Progress + volume
const setFill = (el, pct) => el.style.setProperty('--p', pct + '%');
let seeking = false;
$('seek').addEventListener('input', e => {
  seeking = true;
  $('tCur').textContent = fmt(eng.duration() * e.target.value / 1000); setFill(e.target, e.target.value / 10);
});
$('seek').addEventListener('change', e => { eng.seek(eng.duration() * e.target.value / 1000); seeking = false; });
// Time preview where you point on the progress bar
$('seek').addEventListener('mousemove', e => {
  const r = $('seek').getBoundingClientRect(), f = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
  $('seekTip').textContent = fmt(eng.duration() * f);
  $('seekTip').style.left = (f * r.width) + 'px';
  $('seekTip').classList.add('show');
});
$('seek').addEventListener('mouseleave', () => $('seekTip').classList.remove('show'));
// How much of the song has loaded (shown as a fainter part of the bar)
function loadedFraction() {
  if (videoMode) return playerReady ? player.getVideoLoadedFraction?.() || 0 : 0;
  const b = audioEl.buffered, d = audioEl.duration;
  return b.length && isFinite(d) && d ? b.end(b.length - 1) / d : 0;
}
// Volume goes to 150% with Video off (boost for quiet uploads); YouTube's player tops out at 100%.
const maxVolume = () => videoMode ? 100 : 150;
const VOL_ICONS = {
  mute: '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M11 4.7a.7.7 0 0 0-1.2-.5L6.41 7.59A1.4 1.4 0 0 1 5.42 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.42a1.4 1.4 0 0 1 .99.41l3.39 3.39a.7.7 0 0 0 1.2-.5z"/><path d="m22 9-6 6M16 9l6 6"/></svg>',
  low: '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M11 4.7a.7.7 0 0 0-1.2-.5L6.41 7.59A1.4 1.4 0 0 1 5.42 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.42a1.4 1.4 0 0 1 .99.41l3.39 3.39a.7.7 0 0 0 1.2-.5z"/><path d="M16 9a5 5 0 0 1 0 6"/></svg>',
  high: '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M11 4.7a.7.7 0 0 0-1.2-.5L6.41 7.59A1.4 1.4 0 0 1 5.42 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.42a1.4 1.4 0 0 1 .99.41l3.39 3.39a.7.7 0 0 0 1.2-.5z"/><path d="M16 9a5 5 0 0 1 0 6"/><path d="M19.36 18.36a9 9 0 0 0 0-12.72"/></svg>',
};
function applyVolume() {
  const max = maxVolume(), shown = Math.min(volume, max);
  if (typeof reportNowPlaying === 'function') reportNowPlaying();
  const icon = VOL_ICONS[volume == 0 ? 'mute' : volume < 50 ? 'low' : 'high'];
  for (const [r, pct] of [[$('volume'), $('volPct')], [$('volume2'), $('volPct2')]]) {
    r.max = max; r.value = shown; setFill(r, shown / max * 100);
    pct.textContent = shown + '%'; pct.classList.toggle('boost', shown > 100);
  }
  $('volume3').max = max; $('volume3').value = shown; setFill($('volume3'), shown / max * 100);
  $('muteBtn').innerHTML = $('popMute').innerHTML = $('fsMute').innerHTML = icon;
  eng.volume(shown);
}
let lastVol = volume || 80;
function setVolume(v, fromUser = true) {
  volume = Math.max(0, Math.min(maxVolume(), Math.round(v)));
  if (volume) lastVol = volume;
  store.set('volume', volume);
  if (fromUser && volume > 100) fx.resume();   // a click/keypress lets the boost stage start
  applyVolume();
}
const toggleMute = () => setVolume(volume ? 0 : lastVol);
// Percentage bubble while hovering the volume slider: the level where you point, or the current
// level while dragging / scrolling.
function showVolTip(value, x) {
  const t = $('volTip');
  t.textContent = value + '%';
  if (x !== undefined) t.style.left = x + 'px';
  t.classList.add('show');
}
$('volume').addEventListener('mousemove', e => {
  const r = $('volume').getBoundingClientRect(), f = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
  showVolTip(e.buttons ? volume : Math.round(f * maxVolume()), f * r.width);
});
$('volume').addEventListener('input', () => showVolTip(volume));
$('volume').addEventListener('wheel', () => {
  const r = $('volume').getBoundingClientRect();
  showVolTip(volume, volume / maxVolume() * r.width);
});
$('volume').addEventListener('mouseleave', () => $('volTip').classList.remove('show'));
for (const id of ['volume', 'volume2']) $(id).addEventListener('input', e => setVolume(+e.target.value));
// Scroll over the volume controls to adjust
for (const id of ['volume', 'volume2', 'muteBtn', 'volPct', 'volPop']) {
  $(id).addEventListener('wheel', e => { e.preventDefault(); setVolume(volume + (e.deltaY < 0 ? 5 : -5)); }, { passive: false });
}
// On narrow screens the slider is tucked away: tapping the speaker opens it instead of muting.
const narrow = () => matchMedia('(max-width: 760px)').matches;
$('muteBtn').onclick = e => {
  if (!narrow()) return toggleMute();
  e.stopPropagation();
  $('volPop').hidden = !$('volPop').hidden;
};
$('popMute').onclick = toggleMute;
document.addEventListener('click', e => {
  if (!e.composedPath().some(n => n.id === 'volPop' || n.id === 'muteBtn')) $('volPop').hidden = true;
});
applyVolume();

let statTick = 0;
setInterval(() => {
  if (document.hidden) return;   // minimized / hidden: nothing to redraw
  const d = eng.duration(), c = eng.time();
  if (!seeking) {
    $('tCur').textContent = fmt(c); $('tDur').textContent = fmt(d);
    const pct = d ? Math.min(100, c / d * 100) : 0; $('seek').value = pct * 10; setFill($('seek'), pct);
    $('seek').style.setProperty('--b', Math.max(pct, loadedFraction() * 100) + '%');
  }
  if (++statTick % 10 === 0) renderStats();
  if (fsOpen) {
    $('fsCur').textContent = fmt(c); $('fsDur').textContent = fmt(d);
    $('fsFill').style.width = (d ? Math.min(100, c / d * 100) : 0) + '%';
    const [hm, ap] = new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }).split(' ');
    $('fsClock').innerHTML = `${hm}${ap ? `<span class="ampm">${ap}</span>` : ''}`;
  }
}, 500);

