// ---------- Home: your personal hub ----------
// Shown when nothing is playing, or when you click the logo. Built from your own listening:
// resume, smart shuffle of everything, songs to rediscover, and your top artists (click = artist radio).
let homeOpen = false, hub = null, hubAt = 0, hubLoading = false, hubFailedAt = 0;
function greeting() { const h = new Date().getHours(); return h < 5 ? 'Good night' : h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'; }
const trackOf = x => ({ title: x.title, artist: x.artist, album: x.album || '', image: x.image || '', durationMs: x.durationMs || 0,
  ...(x.id ? { id: x.id } : {}), ...(x.video ? { video: x.video } : {}) });
function renderHome() {
  if (!hub || Date.now() - hubAt > 30000) {
    const failedLately = Date.now() - hubFailedAt < 10000;   // after a failure, wait before asking again (never a tight loop)
    if (!hubLoading && !failedLately) {
      hubLoading = true;
      api('/api/home').then(d => { hub = d; hubAt = Date.now(); hubFailedAt = 0; })
        .catch(() => { hubFailedAt = Date.now(); setTimeout(() => { if (!$('home').hidden) renderHome(); }, 10000); })
        .finally(() => { hubLoading = false; if (!$('home').hidden) renderHome(); });
    }
    if (!hub) {
      $('home').innerHTML = `<div class="home-top"><h2>${greeting()}</h2></div><div class="wr-empty">` +
        (failedLately ? 'Couldn’t load your Home right now. Trying again in a moment…' : '<span class="spin"></span>') + '</div>';
      return;
    }
  }
  const cur = queue[idx], last = hub.last;
  const resumeT = cur || last;
  const resume = resumeT ? `<div class="hub-resume" data-act="resume" tabindex="0" title="${cur ? 'Back to Now playing' : 'Play it again'}">
      ${artOf(resumeT) ? `<img src="${esc(artOf(resumeT))}" alt="">` : `<div class="ph">${icon('music')}</div>`}
      <div class="info"><div class="eyebrow">${cur ? (playing ? 'Now playing' : 'Paused') : 'Pick up where you left off'}</div>
        <div class="nm">${esc(resumeT.title)}</div><div class="sub">${esc(resumeT.artist)}</div></div>
      <button class="play-fab" aria-label="${cur ? 'Back to Now playing' : 'Play'}">${icon(cur ? 'back' : 'play')}</button></div>`
    : `<div class="hub-resume" style="cursor:default"><div class="info"><div class="nm">Welcome</div><div class="sub">Play something and it'll show up here</div></div></div>`;
  const shuffleAll = hub.librarySize ? `<button class="hub-shuffle" data-act="shuffle-all"><span class="ic">${SHUFFLE_ICON}</span>
      <div><div class="nm">Smart shuffle everything</div><div class="sub">${hub.librarySize.toLocaleString()} songs from all your playlists · fresh picks first</div></div></button>` : '';
  const red = hub.rediscover.map((x, i) => `<div class="card" data-act="rediscover" data-i="${i}" tabindex="0" title="Play ${esc(x.title)}">
      <div class="cover">${x.image ? `<img src="${esc(x.image)}" alt="" loading="lazy">` : `<div class="ph">${icon('music')}</div>`}
        <button class="play-fab" aria-label="Play">${icon('play')}</button></div>
      <div class="nm">${esc(x.title)}</div><div class="sub" title="${esc(x.why)}">${esc(x.artist)}</div></div>`).join('');
  const artists = hub.artists.map((a, i) => `<div class="bubble" data-act="artist" data-i="${i}" tabindex="0" title="Start ${esc(a.name)} radio">
      <div class="pic">${a.image ? `<img src="${esc(a.image)}" alt="" loading="lazy">` : ''}<span class="over">${icon('radio')}</span></div>
      <div class="nm">${esc(a.name)}</div><div class="sub">${fmtMins(a.minutes)}</div></div>`).join('');
  $('home').innerHTML = `
    <div class="home-top"><div><h2>${greeting()}</h2><div class="hub-sub">Here's your music</div></div></div>
    <div class="hub-hero">${resume}${shuffleAll}</div>
    ${red ? `<div class="hub-section"><h3>Rediscover</h3><div class="hub-sub">Songs you haven't played in a while</div><div class="hub-row">${red}</div></div>` : ''}
    ${artists ? `<div class="hub-section"><h3>Your artists ${esc(hub.artistsRange)}</h3><div class="hub-sub">Click one to start a radio of their music</div><div class="hub-row artists">${artists}</div></div>` : ''}`;
}
// Play one song now: right after the current song, or as a fresh queue if nothing is playing (radio carries on).
function playOne(t) {
  homeOpen = false;
  const track = trackOf(t);
  if (!queue[idx] || queueEnded) return enqueue([track], true, true);
  queue.splice(idx + 1, 0, { ...track, seq: ++seqN }); handMade = true;
  animateQueue(); save(); playIndex(idx + 1);
}
async function shuffleEverything(btn) {
  btn.querySelector('.nm').innerHTML = '<span class="spin"></span> Gathering your music…';
  const lists = await Promise.all([
    ...saved.map(p => api('/api/playlists/' + p.id).then(r => r.tracks).catch(() => [])),
    ...(profile.playlists || []).map(p => api('/api/playlist?url=' + encodeURIComponent(p.url)).then(r => r.tracks).catch(() => [])),
  ]);
  const seen = new Set(), all = [];
  for (const t of lists.flat()) {
    const k = (t.id || `${t.title}|${t.artist}`).toLowerCase();
    if (t.title && !seen.has(k)) { seen.add(k); all.push(trackOf(t)); }
  }
  shuffleMode = 'smart'; store.set('shuffle', 'smart'); renderShuffle();
  homeOpen = false;
  await playList(all, true);
  toast(`Smart shuffle: ${songs(all.length)} from all your playlists, fresh picks first`);
}
async function artistRadio(a) {
  toast(`Starting ${a.name} radio…`);
  try {
    const r = await api('/api/radio', { seedSongs: a.songs, count: 15, focusArtist: a.name, exclude: [] });
    const first = trackOf(a.songs[0]), firstKey = first.title.toLowerCase();
    homeOpen = false;
    enqueue([first, ...r.tracks.filter(t => t.title.toLowerCase() !== firstKey)], true, true);
    toast(`${a.name} radio: ${songs(r.tracks.length + 1)}`);
  } catch (e) { toast(e.message, true); }
}
$('home').addEventListener('click', e => {
  const el = e.target.closest('[data-act]'); if (!el) return;
  const act = el.dataset.act;
  if (act === 'resume') {
    if (queue[idx]) { homeOpen = false; return renderNowPlaying(); }
    if (hub?.last) playOne(hub.last);
  }
  if (act === 'shuffle-all') shuffleEverything(el);
  if (act === 'rediscover') playOne(hub.rediscover[+el.dataset.i]);
  if (act === 'artist') artistRadio(hub.artists[+el.dataset.i]);
});
for (const id of ['navHome', 'homeLink']) $(id).addEventListener('click', () => {
  const onHome = !$('home').hidden;
  searchOpen = false;
  if (plOpen) plMin = true;   // Home (or the logo) tucks the playlist away instead of closing it
  homeOpen = queue[idx] ? !onHome : true;   // clicking Home again goes back to Now playing
  renderNowPlaying();
});

function renderNowPlaying() {
  const t = queue[idx];
  const songKey = t ? (t.id || t.title + '|' + t.artist) : null, songChanged = songKey !== shownSong;
  shownSong = songKey;
  const showSearch = searchOpen;
  plCardMode = !!plOpen;                              // a playlist is open (as the panel, or the header above the queue)
  const showHome = !showSearch && (!t || homeOpen);
  const panelShown = plCardMode && !plMin && !showSearch;
  $('plView').hidden = !panelShown;
  $('plMini').hidden = !(plCardMode && (plMin || showSearch));
  $('main').querySelector('.main-inner').classList.toggle('card-open', panelShown);
  $('main').classList.toggle('pl-shown', panelShown);
  store.set('plState', plOpen ? { kind: plOpen.kind, key: plOpen.key, min: plMin } : null);
  $('main').classList.toggle('page-mode', showHome || showSearch);
  document.querySelectorAll('.lib-item').forEach(el => el.classList.toggle('open', plCardMode && el.dataset.key === plOpen.key));
  if (plCardMode) renderPl();
  const plArt = plCardMode && !t ? (plOpen.images || []).find(Boolean) || '' : '';   // nothing playing: colours from the playlist
  $('home').hidden = !showHome;
  $('searchView').hidden = !showSearch;
  viz.update();   // (it rests while Home or Search covers it)
  $('navHome').classList.toggle('on', showHome);
  $('navSearch').classList.toggle('on', showSearch);
  $('main').querySelector('.main-inner').classList.toggle('home-mode', showHome || showSearch);
  if (showHome) renderHome();
  $('hero').hidden = showHome || showSearch;
  $('videoCard').hidden = showHome || showSearch || !videoMode;
  $('main').classList.toggle('audio-mode', !videoMode);
  $('videoSwitch').classList.toggle('on', videoMode || videoFallback);
  $('videoSwitch').setAttribute('aria-checked', videoMode || videoFallback);
  $('videoSwitch').title = videoMode ? 'Showing video. Click for audio only: no ads, keeps playing in the background (V)'
    : 'Audio only: no ads. Click to show the YouTube video (V)';
  if (!t) { renderLike(); $('barTitle').textContent = '–'; $('barArtist').textContent = ''; $('backdrop').style.backgroundImage = cssUrl(plArt); $('barArt').hidden = true; $('barArtPh').hidden = false; if (plArt) applyTheme(plArt); return; }
  const art = artOf(t);
  setBigArt($('heroArt'), art);
  $('heroTitle').textContent = t.title;
  $('heroArtist').textContent = t.artist;
  $('heroAlbum').textContent = t.album || '';
  $('heroEyebrow').textContent = `Now playing · ${(idx + 1).toLocaleString()} of ${queue.length.toLocaleString()}`;
  $('barTitle').textContent = t.title; $('barArtist').textContent = t.artist;
  $('barArt').hidden = !art; $('barArtPh').hidden = !!art; if (art) $('barArt').src = art;
  const bg = art;
  $('backdrop').style.backgroundImage = cssUrl(bg);
  applyTheme(bg);
  viz.update();
  $('match').innerHTML = t.err ? '<span style="color:var(--danger)">Not found on YouTube</span>'
    : t.video ? `<span class="${videoMode ? 'yt-badge' : 'mode-badge'}">${videoMode ? 'YT' : 'AUDIO ONLY'}</span><span>${esc(t.video.title)} · ${esc(t.video.channel)}</span>
       <button class="link" id="wrongBtn" title="Not the right song? Swap to the next-best match. Remembered for next time.">Wrong song?</button>
       <button class="link" id="songRadioBtn" title="Keep this song playing and fill what's next with similar songs">Song radio</button>`
    : '<span class="spin"></span><span>Finding on YouTube…</span>';
  renderStats();
  if (fsOpen) { renderFsKind(); renderFs(); }
  if (songChanged) animateSongChange();
  renderLike();
  if (songChanged) reportNowPlaying();
  if (songChanged && lyr && (lyr.open || (fsOpen && fsLyricsOn))) { lyricsLoop(); if (lyr.open) renderLyrics(); }
}

function render() { renderQueue(); renderNowPlaying(); }

$('filter').addEventListener('input', e => { filterText = e.target.value; renderQueue(); });

function move(from, to) {
  if (from === to || to < 0 || to >= queue.length) return;
  animateQueue();
  const [t] = queue.splice(from, 1); queue.splice(to, 0, t);
  if (idx === from) idx = to;
  else if (from < idx && to >= idx) idx--;
  else if (from > idx && to <= idx) idx++;
}

$('list').addEventListener('click', e => {
  if (e.target.dataset.act === 'more') { showCount += 200; return renderQueue(); }
  const li = e.target.closest('.row'); if (!li) return;
  let i = +li.dataset.i;
  const btn = e.target.closest('[data-act]'), act = btn?.dataset.act;
  if (!act) {
    // Clicking an upcoming song plays it now without skipping the ones before it: it moves up to
    // right after the current song, so those stay in "Next up". Played songs are jumped back to.
    if (i > idx + 1) { move(i, idx + 1); i = idx + 1; }
    return playIndex(i);
  }
  if (act === 'addto') return openMenu(btn, queue[i]);
  if (act === 'songradio') return songRadio(queue[i]);
  if (act === 'download') return startDownload('Songs', [queue[i]], true);
  if (act === 'next') { move(i, i < idx ? idx : idx + 1); handMade = true; toast('Playing next'); }
  if (act === 'rm') {
    keepUndo(`Removed “${queue[i].title}”`, true);
    animateQueue();
    queue.splice(i, 1);
    if (i < idx) idx--;
    else if (i === idx) { idx--; save(); return next(); }
  }
  save(); renderQueue(); renderStats(); upNextChanged();
});

// Drag and drop reordering
let dragFrom = null;
const lowerHalf = (e, li) => { const r = li.getBoundingClientRect(); return e.clientY > r.top + r.height / 2; };   // drop above or below this row
$('list').addEventListener('dragstart', e => { const li = e.target.closest('.row'); if (!li) return; dragFrom = +li.dataset.i; li.classList.add('dragging'); e.dataTransfer.effectAllowed = 'move'; });
$('list').addEventListener('dragend', () => { dragFrom = null; document.querySelectorAll('.row.dragging, .row.drag-over').forEach(r => r.classList.remove('dragging', 'drag-over', 'drag-below')); });
$('list').addEventListener('dragover', e => {
  const li = e.target.closest('.row'); if (!li || dragFrom === null) return;
  e.preventDefault();
  document.querySelectorAll('.row.drag-over').forEach(r => r.classList.remove('drag-over', 'drag-below'));
  li.classList.add('drag-over'); li.classList.toggle('drag-below', lowerHalf(e, li));
});
$('list').addEventListener('drop', e => {
  const li = e.target.closest('.row'); if (!li || dragFrom === null) return;
  e.preventDefault();
  let to = +li.dataset.i + (lowerHalf(e, li) ? 1 : 0); if (dragFrom < to) to--;
  move(dragFrom, Math.max(0, to)); handMade = true; save(); renderQueue(); upNextChanged();
});

