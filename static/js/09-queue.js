// ---------- Queue ----------
function renderQueue() {
  const list = $('list');
  const remaining = queue.slice(Math.max(idx, 0));
  const totalSec = remaining.reduce((s, t) => s + (t.durationMs || 0) / 1000, 0);
  renderStats();
  $('qSource').hidden = !source; $('qSource').textContent = source ? `From your saved playlist “${source.name}”` : '';
  if (!queue.length) { list.innerHTML = '<div class="hint" style="padding:20px">Your queue is empty.</div>'; return; }

  const f = filterText.toLowerCase();
  const match = t => !f || (t.title + ' ' + t.artist + ' ' + (t.album || '')).toLowerCase().includes(f);
  const row = (t, i) => `
    <li data-uid="${rowId(t)}" tabindex="-1" class="row ${i === idx ? 'current' : ''} ${i < idx ? 'played' : ''} ${t.err ? 'err' : ''}" data-i="${i}" draggable="true">
      <span class="n">${i === idx ? `<span class="eq ${playing ? '' : 'paused'}"><i></i><i></i><i></i></span>` : i + 1}</span>
      ${artOf(t) ? `<img src="${esc(thumb(artOf(t)))}" alt="" loading="lazy">` : '<div class="ph"></div>'}
      <div class="info"><div class="ti">${esc(t.title)}</div><div class="ar">${t.radio && !t.err ? `<span class="radio-tag" title="Added by Radio">${icon('radio')}</span>` : ''}${esc(t.err ? 'Not found on YouTube' : t.artist)}</div></div>
      <span class="dur">${t.durationMs ? fmt(t.durationMs / 1000) : ''}</span>
      <div class="acts">
        <button class="icon-btn" data-act="addto" title="Add to a saved playlist" aria-label="Add to playlist">${icon('plus')}</button>
        <button class="icon-btn" data-act="download" title="Download this song" aria-label="Download">${icon('download')}</button>
        <button class="icon-btn" data-act="next" title="Play next" aria-label="Play next">${icon('playNext')}</button>
        <button class="icon-btn" data-act="songradio" title="Song radio: this song, then similar ones" aria-label="Song radio">${icon('radio')}</button>
        <button class="icon-btn" data-act="rm" title="Remove from queue" aria-label="Remove">${icon('x')}</button>
      </div>
    </li>`;

  // Only draw a window of the queue so 10,000-song playlists stay snappy.
  let html = '';
  const cur = queue[idx];
  if (f) {
    const hits = [];
    for (let i = 0; i < queue.length && hits.length < FILTER_LIMIT; i++) if (match(queue[i])) hits.push(i);
    html = hits.length ? `<div class="q-label">Matches${hits.length === FILTER_LIMIT ? ` (first ${FILTER_LIMIT})` : ''}</div>` + hits.map(i => row(queue[i], i)).join('') : '';
  } else {
    if (cur) html += `<div class="q-label">Now playing</div>` + row(cur, idx);
    const end = Math.min(queue.length, idx + 1 + showCount);
    let up = '';
    for (let i = idx + 1; i < end; i++) up += row(queue[i], i);
    if (up) html += `<div class="q-label">Next up</div>` + up;
    if (end < queue.length) html += `<button class="btn more" data-act="more">Show more (${(queue.length - end).toLocaleString()} more)</button>`;
    else html += `<div class="radio-row"><span class="ic">${icon('radio')}</span>
      <div><div class="t">Radio</div><div class="d">${radioBusy ? '<span class="spin"></span> Finding songs like these…'
        : radioOn ? 'When the queue ends, similar songs keep playing' : 'Off: the music stops when the queue ends'}</div></div>
      <button class="vswitch ${radioOn ? 'on' : ''}" data-act="radio" title="Radio on/off" aria-label="Radio on or off"><span class="track"></span></button></div>`;
    let played = '';
    for (let i = idx - 1; i >= Math.max(0, idx - PLAYED_SHOWN); i--) played += row(queue[i], i);
    if (played) html += `<div class="q-label">Recently played</div>` + played;
  }
  const flip = animateQueueNext && !reduceMotion.matches;
  animateQueueNext = false;
  const before = flip ? new Map([...list.querySelectorAll('.row')].map(r => [r.dataset.uid, r.getBoundingClientRect().top])) : null;
  const focused = list.contains(document.activeElement) ? document.activeElement.closest('.row')?.dataset.uid : null;
  list.innerHTML = html || '<div class="hint" style="padding:20px">No songs match.</div>';
  if (focused) list.querySelector(`.row[data-uid="${focused}"]`)?.focus({ preventScroll: true });   // redrawing keeps your place
  keepOneTabStop(list, '.row');
  if (flip) {
    const maxMove = list.clientHeight, view = list.getBoundingClientRect();
    for (const r of list.querySelectorAll('.row')) {
      const top = r.getBoundingClientRect().top;
      if (top > view.bottom || top < view.top - 80) continue;   // off-screen rows don't need animating
      const old = before.get(r.dataset.uid);
      if (old === undefined) { r.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 220 }); continue; }   // newly shown
      const dy = old - top;
      if (dy && Math.abs(dy) < maxMove) r.animate([{ transform: `translateY(${dy}px)` }, { transform: 'none' }], { duration: 280, easing: EASE });
    }
  }
}

// Queue summary in the queue header, e.g. "5,843 left · 277h 2m · ends Oct 17"
function renderStats() {
  const m = $('qMeta');
  if (!queue.length) { m.textContent = ''; m.title = ''; return; }
  const from = Math.max(idx, 0);
  const left = Math.max(0, queue.slice(from).reduce((s, x) => s + (x.durationMs || 0) / 1000, 0) - (idx >= 0 ? eng.time() : 0));
  if (idx < 0) { m.textContent = `${songs(queue.length)} · ${fmtLong(left)}`; return; }
  const ends = new Date(Date.now() + left * 1000);
  const endsText = left > 20 * 3600 ? ends.toLocaleDateString([], { month: 'short', day: 'numeric' })
    : ends.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  m.textContent = `${(queue.length - idx - 1).toLocaleString()} left · ${fmtLong(left)} · ends ${endsText}`;
  m.title = `${idx.toLocaleString()} played · ${songs(queue.length - idx - 1)} and ${fmtLong(left)} to go · queue ends ${endsText}`;
}

// ---------- Minimise the queue ----------
// Shrinks the queue to a thin strip (Q, or the arrow next to its title), giving the room to the song. Remembered.
let queueMin = store.get('queueMin', false);
function setQueueMin(on) {
  queueMin = on; store.set('queueMin', on);
  $('app').classList.toggle('queue-min', on);
  $('queueOpen').hidden = !on;
}
$('queueMinBtn').onclick = () => setQueueMin(true);
$('queueOpen').onclick = () => setQueueMin(false);
setQueueMin(queueMin);

// ---------- Motion ----------
// Skipped automatically if Windows' "show animations" setting is off.
const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)');
const EASE = 'cubic-bezier(.2, .8, .2, 1)';
let shownSong = null;
function animateSongChange() {
  if (reduceMotion.matches) return;
  if (fsOpen) {
    const a = $('fsArt'), fade = () => a.animate([{ opacity: 0, transform: 'scale(.95)' }, { opacity: 1, transform: 'scale(1)' }], { duration: 600, easing: EASE });
    a.complete ? fade() : a.addEventListener('load', fade, { once: true });
    document.querySelector('.fs-meta').animate([{ opacity: 0, transform: 'translateY(16px)' }, { opacity: 1, transform: 'none' }], { duration: 600, delay: 80, easing: EASE, fill: 'backwards' });
  }
  const art = $('heroArt');
  const fadeArt = () => art.animate([{ opacity: 0, transform: 'scale(.94)' }, { opacity: 1, transform: 'scale(1)' }], { duration: 420, easing: EASE });
  art.complete ? fadeArt() : art.addEventListener('load', fadeArt, { once: true });   // wait for the new cover
  document.querySelector('.hero .meta').animate([{ opacity: 0, transform: 'translateY(12px)' }, { opacity: 1, transform: 'none' }],
    { duration: 420, delay: 60, easing: EASE, fill: 'backwards' });
  document.querySelector('.bar .np').animate([{ opacity: 0, transform: 'translateX(-8px)' }, { opacity: 1, transform: 'none' }],
    { duration: 320, easing: EASE });
}
// Queue rows glide to their new place: remember where each song's row was, redraw, then animate
// each row from its old spot to its new one (the "FLIP" technique).
const rowIds = new WeakMap(); let rowIdN = 0;
const rowId = t => { let u = rowIds.get(t); if (!u) rowIds.set(t, u = ++rowIdN); return u; };
let animateQueueNext = false;
const animateQueue = () => { animateQueueNext = true; };

const SHUFFLE_ICON = '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M2 18h1.4c1.3 0 2.5-.6 3.3-1.7l6.1-8.6c.7-1.1 2-1.7 3.3-1.7H22"/><path d="m18 2 4 4-4 4"/><path d="M2 6h1.9c1.5 0 2.9.9 3.6 2.2"/><path d="M22 18h-5.9c-1.3 0-2.6-.7-3.3-1.8l-.5-.8"/><path d="m18 14 4 4-4 4"/></svg>';
