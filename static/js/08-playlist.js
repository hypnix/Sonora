// ---------- Playlist page ----------
// Clicking a playlist (or opening a link) shows its cover and name with Play / Shuffle. Nothing
// changes in your queue until you press one; once a song starts, the view switches to Now playing.
const savedPl = store.get('plState', null);   // the playlist panel that was open before a refresh
let plOpen = null, plCardMode = false, plMin = false;   // { kind: 'saved' | 'spotify' | 'link', key, name, images, meta, eyebrow, data?, keep? }
function resetPlFind() { plQ = ''; $('plFind').value = ''; $('plFindClear').hidden = true; }
function openPl(kind, key) {
  plShown = 200; plSongsFor = null; plMin = false; resetPlFind();
  if (kind === 'saved') {
    const p = saved.find(x => x.id === key); if (!p) return;
    plOpen = { kind, key, name: p.name, images: p.images, meta: `${songs(p.count)} · ${fmtLong(p.durationMs / 1000)}`, eyebrow: 'Your playlist' };
  } else {
    const p = spotifyEntry(key); if (!p) return;
    const extra = lib.extras[extrasKey(key)] || 0;
    plOpen = { kind, key, name: p.name, images: [p.image], keep: isYouTube(key), eyebrow: isYouTube(key) ? 'YouTube playlist' : 'Spotify playlist',
      meta: songs(p.count) + (extra ? ` + ${extra} added` : '') + (p.owner ? ' · ' + esc(p.owner) : '') };
  }
  searchOpen = false; homeOpen = false; renderNowPlaying();
  if (!plOpen.images?.[0]) plFetch(plOpen).then(d => { if (plOpen?.key === key && d.tracks[0]) { plOpen.images = [artOf(d.tracks[0])]; renderNowPlaying(); } }).catch(() => {});
}
async function openLink(url) {
  plShown = 200; plSongsFor = null; plMin = false; resetPlFind();
  plOpen = { kind: 'link', key: url, name: 'Loading…', images: [], meta: '<span class="spin"></span>', eyebrow: isYouTube(url) ? 'YouTube' : 'Spotify', loading: true };
  searchOpen = false; homeOpen = false; renderNowPlaying();
  try {
    const d = await fetchSource(url);
    if (plOpen?.key !== url) return;
    const one = d.tracks.length === 1;
    plOpen = { kind: 'link', key: url, data: d, name: one ? d.tracks[0].title : d.name, images: [d.image || artOf(d.tracks[0])], keep: isYouTube(url),
      eyebrow: one ? 'Song' : isYouTube(url) ? 'YouTube playlist' : 'Spotify playlist',
      meta: one ? esc(d.tracks[0].artist) : `${songs(d.tracks.length)}${d.owner ? ' · ' + esc(d.owner) : ''}` };
  } catch (e) { plOpen = null; toast(e.message, true); }
  renderNowPlaying();
}
async function plFetch(pl) {
  if (!pl.data) pl.data = pl.kind === 'saved' ? await api('/api/playlists/' + pl.key) : await fetchSource(pl.key);
  return pl.data;
}
function renderPl() {
  const p = plOpen, imgs = (p.images || []).filter(Boolean);
  $('plCover').innerHTML = imgs.length >= 4 ? `<div class="mosaic">${imgs.slice(0, 4).map(u => `<img src="${esc(u)}" alt="">`).join('')}</div>`
    : imgs[0] ? '<img alt="">' : `<div class="ph">${icon('music')}</div>`;
  if (imgs.length && imgs.length < 4) $('plCover').querySelector('img').src = imgs[0];
  $('plMini').innerHTML = `${cover(imgs)}
    <div class="pl-mini-text"><div class="pl-eyebrow">${esc(p.eyebrow)}</div><div class="pl-mini-name">${esc(p.name)}</div><div class="pl-mini-meta">${p.meta}</div></div>
    <div class="pl-mini-acts">${p.loading ? '' : `<button class="mini-play" data-pact="play" title="${plPlayTitle()}" aria-label="Play or pause">${plPlayIcon()}</button>` +
      (p.data?.tracks?.length === 1 ? '' : `<button class="icon-btn" data-pact="shuffle" title="Shuffle play" aria-label="Shuffle">${icon('shuffle')}</button>`)}</div>`;
  $('plKind').textContent = p.eyebrow;
  $('plName').textContent = p.name;
  $('plMeta').innerHTML = p.meta;
  const one = p.data?.tracks?.length === 1, mine = isMine(p.kind, p.key);
  const b = (act, ic, title) => `<button class="icon-btn" data-pact="${act}"${act === 'addto' ? ' data-act="addto"' : ''} title="${title}" aria-label="${title}">${icon(ic)}</button>`;
  $('plActions').innerHTML = p.loading ? '' :
    `<button class="play-big" data-pact="play" title="${plPlayTitle()}" aria-label="Play or pause">${plPlayIcon()}</button>` +
    (one ? '' : b('shuffle', 'shuffle', 'Shuffle play')) +
    b('queue', 'listPlus', 'Add to queue') +
    b('addto', 'plus', 'Add to a playlist') +
    (mine ? b('edit', 'pencil', 'Edit playlist') : '') +
    b('download', 'download', 'Download');
  renderPlSongs();
}
// The playlist's songs: click one to play the playlist from that song
let plShown = 200, plSongsFor = null, plSort = store.get('plSort', 'order'), plQ = '';
$('plFind').addEventListener('input', e => {
  plQ = e.target.value; plShown = 200; $('plFindClear').hidden = !plQ;
  renderPlSongs(); $('plSongs').scrollTop = 0;
});
$('plFind').addEventListener('keydown', e => { if (e.key === 'Escape' && plQ) { e.stopPropagation(); $('plFindClear').click(); } });
$('plFindClear').onclick = () => { $('plFind').value = ''; plQ = ''; $('plFindClear').hidden = true; renderPlSongs(); $('plFind').focus(); };
// The playlist's songs in the order picked in the panel's sort menu
// (remembered until the songs or the order change: sorting thousands of songs on every redraw was slow. Don't modify it.)
const plCollator = new Intl.Collator(undefined, { sensitivity: 'base', numeric: true });
function plList(d) {
  if (d.sorted?.by !== plSort || d.sorted.from !== d.tracks) d.sorted = { by: plSort, from: d.tracks, list: sortPl(d) };
  return d.sorted.list;
}
function sortPl(d) {
  const t = [...d.tracks], by = f => (a, b) => plCollator.compare(f(a), f(b));
  if (plSort === 'added') return t.sort((a, b) => (b.addedAt || '').localeCompare(a.addedAt || ''));
  if (plSort === 'added-old') return t.sort((a, b) => (a.addedAt || '\uffff').localeCompare(b.addedAt || '\uffff'));
  if (plSort === 'title') return t.sort(by(x => x.title || ''));
  if (plSort === 'artist') return t.sort(by(x => x.artist || ''));
  if (plSort === 'album') return t.sort(by(x => x.album || ''));
  if (plSort === 'length') return t.sort((a, b) => (a.durationMs || 0) - (b.durationMs || 0));
  if (plSort === 'length-desc') return t.sort((a, b) => (b.durationMs || 0) - (a.durationMs || 0));
  return t;
}
$('plSort').value = plSort;
$('plSort').addEventListener('change', () => { plSort = $('plSort').value; store.set('plSort', plSort); plSongsFor = null; renderPlSongs(); $('plSongs').scrollTop = 0; });
const songId = t => t ? (t.id || `${t.title}|${t.artist}`).toLowerCase() : '';
function renderPlSongs() {
  const p = plOpen, d = p.data;
  if (!d) {
    if (plSongsFor !== 'loading:' + p.key) {
      plSongsFor = 'loading:' + p.key;
      $('plSongs').innerHTML = '<li class="loading"><span class="spin"></span> Loading songs…</li>';
      if (!p.loading) plFetch(p).then(() => { if (plOpen === p) { if (!p.images?.[0] && p.data.tracks[0]) p.images = [artOf(p.data.tracks[0])]; renderPl(); } })
        .catch(e => { $('plSongs').innerHTML = `<li class="loading">${esc(e.message)}</li>`; });
    }
    return;
  }
  const key = p.key + ':' + plShown + ':' + plSort + ':' + plQ;
  const list = plList(d);
  // with a search, show only matching songs, but keep their place in the full list (for "play from here")
  const q = plQ.trim().toLowerCase();
  const rows = list.map((t, i) => [t, i]).filter(([t]) => !q || `${t.title} ${t.artist || ''} ${t.album || ''}`.toLowerCase().includes(q));
  $('plCount').textContent = q ? `${rows.length.toLocaleString()} of ${songs(list.length)}` : songs(list.length);
  if (plSongsFor !== key) {
    plSongsFor = key;
    $('plSongs').innerHTML = (q && !rows.length ? `<li class="loading">No songs match “${esc(plQ.trim())}”.</li>` : '') +
      rows.slice(0, plShown).map(([t, i]) => `
      <li data-i="${i}" tabindex="-1" title="Play from here"><span class="n">${i + 1}</span>
        ${artOf(t) ? `<img src="${esc(thumb(artOf(t)))}" alt="" loading="lazy">` : '<div class="ph"></div>'}
        <div class="info"><div class="ti">${esc(t.title)}</div><div class="ar">${esc(t.artist || '')}</div></div>
        <span class="dur">${t.durationMs ? fmt(t.durationMs / 1000) : ''}</span>
        <div class="acts">
          <button class="icon-btn" data-sact="next" title="Play next" aria-label="Play next">${icon('playNext')}</button>
          <button class="icon-btn" data-sact="queue" title="Add to queue" aria-label="Add to queue">${icon('listPlus')}</button>
          <button class="icon-btn" data-sact="addto" data-act="addto" title="Add to a playlist" aria-label="Add to a playlist">${icon('plus')}</button>
        </div></li>`).join('') +
      (rows.length > plShown ? `<li class="loading"><button class="btn small more" data-more>Show ${Math.min(500, rows.length - plShown).toLocaleString()} more</button></li>` : '');
  }
  keepOneTabStop($('plSongs'), 'li[data-i]');
  const now = songId(queue[idx]);   // the song playing now, if it's in this playlist
  $('plSongs').querySelectorAll('li[data-i]').forEach(li => li.classList.toggle('playing', songId(list[+li.dataset.i]) === now));
}
$('plSongs').addEventListener('click', async e => {
  if (e.target.closest('[data-more]')) { plShown += 500; return renderPlSongs(); }
  const li = e.target.closest('li[data-i]'); if (!li || !plOpen?.data) return;
  const p = plOpen, d = p.data, i = +li.dataset.i, list = plList(d);
  const sact = e.target.closest('[data-sact]')?.dataset.sact;
  if (sact) {   // one song: play next, add to the end of the queue, or add to a playlist
    const t = list[i];
    if (sact === 'addto') return openMenu(e.target.closest('[data-sact]'), t);
    if (!queue[idx] || queueEnded) { enqueue([t], false, true); return toast(`Playing “${t.title}”`); }
    if (sact === 'next') { queue.splice(idx + 1, 0, { ...t, seq: ++seqN }); resolve(queue[idx + 1]); }
    else queue.push({ ...t, seq: ++seqN });
    handMade = true; animateQueue(); save(); renderQueue(); upNextChanged();
    return toast(sact === 'next' ? `“${t.title}” plays next` : `Added “${t.title}” to the queue`);
  }
  // Play the playlist in the panel's order, starting at this song (the panel stays open)
  // With shuffle on, that song plays first and the rest of the playlist follows shuffled.
  const arrange = await shuffler(), all = list.map(t => ({ ...t, seq: ++seqN }));
  keepUndo('Replaced your queue');
  queue = arrange ? [all[i], ...arrange(all.filter((_, k) => k !== i), all[i])] : all;
  idx = -1; showCount = 100; source = null;
  plStarted(p, d);
  save(); render(); playIndex(arrange ? 0 : i);
  toast(`Playing “${p.name}” from “${list[i].title}”`);
});
$('plMin').onclick = e => { e.stopPropagation(); plMin = true; renderNowPlaying(); };
$('plMini').addEventListener('click', e => {
  const b = e.target.closest('[data-pact], [data-mact]');
  if (b?.dataset.pact) return plAction(b.dataset.pact, b);
  plMin = false; searchOpen = false; renderNowPlaying();   // click the header to open the panel again
});
// After a playlist changes (songs added or edited), reload it if it's the one open in the panel
async function refreshOpenPl(key) {
  const p = plOpen;
  if (!p || !(p.key === key || (p.kind !== 'saved' && extrasKey(p.key) && extrasKey(p.key) === extrasKey(key)))) return;
  p.data = null; plSongsFor = null;
  try { await plFetch(p); } catch { return; }
  if (plOpen !== p) return;
  const n = p.data.tracks.length, extra = p.data.extras || 0;
  p.meta = p.kind === 'saved' ? `${songs(n)} · ${fmtLong(p.data.tracks.reduce((s, t) => s + (t.durationMs || 0), 0) / 1000)}`
    : songs(n - extra) + (extra ? ` + ${extra} added` : '') + (p.meta.includes(' · ') ? ' · ' + p.meta.split(' · ').slice(1).join(' · ') : '');
  renderNowPlaying();
}
function plStarted(p, d) {
  queueFrom = p.key; store.set('queueFrom', queueFrom);
  if (p.kind === 'saved') { source = { id: p.key, name: d.name }; save(); renderQueue(); }
  else {
    if (d.tracks.length > 1) remember(d);
    if (d.refreshing) watchPlaylistChanges(p.key);
  }
}
async function plAction(act, btn) {
  const p = plOpen; if (!p) return;
  if (act === 'play' && plIsPlaying(p)) return togglePlay();   // already playing this playlist: pause / resume
  if (act === 'edit') return openEdit(p.kind, p.key);
  if (act === 'download' && p.kind !== 'link') return libAction(p.kind, p.key, 'download');
  btn.disabled = true;
  let d;
  try { d = await plFetch(p); } catch (e) { btn.disabled = false; return toast(e.message, true); }
  btn.disabled = false;
  const sorted = plSort !== 'order', tracks = plList(d);
  if (!tracks.length) return toast('That playlist is empty');
  if (act === 'download') return startDownload(d.name, tracks);
  if (act === 'addto') return openMenu(btn, tracks);
  if (act === 'queue') { enqueue(tracks, false, p.keep || sorted); return toast(`Added ${songs(tracks.length)} to the queue`); }
  if (act === 'shuffle' && shuffleMode === 'off') { shuffleMode = 'smart'; store.set('shuffle', 'smart'); renderShuffle(); }
  plMin = true;   // collapse to the cover so the new song is in view
  await playList(tracks, p.keep || sorted);
  plStarted(p, d);
  renderNowPlaying();
  toast(`${shuffleMode !== 'off' ? 'Shuffling' : 'Playing'} “${p.name}”` + (tracks.length > 1 ? ` (${songs(tracks.length)})` : ''));
}
$('plActions').addEventListener('click', e => { const btn = e.target.closest('[data-pact]'); if (btn) plAction(btn.dataset.pact, btn); });
// Paste a Spotify / YouTube link anywhere (outside a text box) to open it
document.addEventListener('paste', e => {
  if (e.target.closest?.('input, textarea, [contenteditable]')) return;
  const text = (e.clipboardData?.getData('text') || '').trim();
  if (isLink(text)) { e.preventDefault(); openLink(text); }
});

// ---------- Edit a playlist: rename, reorder (drag), remove songs ----------
// Saved playlists: everything is editable. Spotify playlists: Spotify's own songs stay in sync with
// Spotify (we can't change them there), so you edit the songs you added here.
let editing = null;   // { kind, key, name, tracks }
async function openEdit(kind, key) {
  const sp = kind === 'spotify' ? spotifyEntry(key) : null;
  const sv = kind === 'saved' ? saved.find(p => p.id === key) : null;
  if (!sp && !sv) return;
  toast('Opening playlist…');
  try {
    const full = sv ? await api('/api/playlists/' + key) : await fetchSource(key);
    const tracks = sv ? full.tracks : full.tracks.filter(t => t.extra);
    editing = { kind, key, name: (sv || sp).name, tracks: tracks.map((t, i) => ({ ...t, _i: i })) };
  } catch (e) { return toast(e.message, true); }
  $('toast').className = 'toast';
  $('editTitle').textContent = sv ? 'Edit playlist' : `Edit “${sp.name}”`;
  $('editText').innerHTML = sv ? 'Drag songs to reorder them, or remove the ones you don’t want.'
    : `Spotify’s songs stay in sync with Spotify. These are the songs you added here, played after Spotify’s. Add more with ${icon('plus')} on any song or search result.`;
  $('editName').hidden = !sv; $('editName').value = editing.name;
  $('editFilter').value = ''; $('editFilter').parentElement.hidden = editing.tracks.length < 15;
  $('editDelete').textContent = sv ? 'Delete playlist' : 'Hide from list';
  $('editDelete').hidden = !sv && !isMine(kind, key);
  renderEditList();
  $('editDlg').showModal();
}
function renderEditList() {
  const q = $('editFilter').value.trim().toLowerCase();
  const list = editing.tracks.filter(t => !q || `${t.title} ${t.artist}`.toLowerCase().includes(q));
  $('editList').innerHTML = list.length ? list.map(t => `
    <li draggable="${q ? 'false' : 'true'}" data-i="${t._i}">
      <span class="grip" title="Drag to reorder"${q ? ' style="visibility:hidden"' : ''}>${icon('grip')}</span>
      ${artOf(t) ? `<img src="${esc(thumb(artOf(t)))}" alt="" loading="lazy">` : '<div class="ph"></div>'}
      <div class="info"><div class="ti">${esc(t.title)}</div><div class="ar">${esc(t.artist || '')}</div></div>
      <button class="icon-btn" type="button" data-rm title="Remove from playlist" aria-label="Remove">${icon('x')}</button>
    </li>`).join('')
    : `<li class="edit-empty">${editing.tracks.length ? 'No songs match.' : editing.kind === 'saved' ? 'This playlist is empty.' : 'You haven’t added any songs to this playlist yet.'}</li>`;
  $('editCount').textContent = songs(editing.tracks.length);
}
$('editFilter').addEventListener('input', renderEditList);
$('editFilter').addEventListener('keydown', e => { if (e.key === 'Enter') e.preventDefault(); });
$('editList').addEventListener('click', e => {
  const li = e.target.closest('[data-rm]')?.closest('li'); if (!li) return;
  editing.tracks = editing.tracks.filter(t => t._i !== +li.dataset.i);
  li.remove(); $('editCount').textContent = songs(editing.tracks.length);
  if (!editing.tracks.length) renderEditList();
});
let dragLi = null;
$('editList').addEventListener('dragstart', e => { dragLi = e.target.closest('li'); dragLi?.classList.add('dragging'); e.dataTransfer.effectAllowed = 'move'; });
$('editList').addEventListener('dragover', e => {
  const over = e.target.closest('li'); if (!dragLi || !over || over === dragLi) return;
  e.preventDefault();
  const r = over.getBoundingClientRect();
  over.parentNode.insertBefore(dragLi, e.clientY > r.top + r.height / 2 ? over.nextSibling : over);
});
$('editList').addEventListener('dragend', () => {
  if (!dragLi) return;
  dragLi.classList.remove('dragging'); dragLi = null;
  const byI = new Map(editing.tracks.map(t => [t._i, t]));
  editing.tracks = [...$('editList').children].map(li => byI.get(+li.dataset.i)).filter(Boolean);
});
$('editDelete').onclick = async () => {
  const ed = editing; $('editDlg').close('cancel');
  if (ed.kind === 'saved') {
    const r = await ask({ title: `Delete “${ed.name}”?`, text: `This removes the saved playlist (${songs(ed.tracks.length)}). Your queue isn't affected.`, ok: 'Delete', noInput: true });
    if (!r) return;
    try { await api('/api/playlists/' + ed.key, undefined, 'DELETE'); } catch (e) { return toast(e.message, true); }
    if (source?.id === ed.key) { source = null; save(); renderQueue(); }
    toast('Playlist deleted'); return loadLibrary();
  }
  const url = (profile.playlists || []).find(p => sameList(p.url, ed.key))?.url || ed.key;   // the link your profile has
  try { profile = await api('/api/profile', { hide: url }); renderLibrary(); toast(`Hid “${ed.name}”. Paste its link in Sync to bring it back`); }
  catch (e) { toast(e.message, true); }
};
$('editName').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); $('editDlg').close('save'); } });
$('editDlg').addEventListener('close', async () => {
  if ($('editDlg').returnValue !== 'save' || !editing) return;
  const ed = editing, tracks = ed.tracks.map(({ _i, extra, ...t }) => t);
  try {
    if (ed.kind === 'saved') {
      const name = $('editName').value.trim() || ed.name;
      await api('/api/playlists/' + ed.key, { name, tracks });
      if (source?.id === ed.key) { source.name = name; save(); renderQueue(); }
    } else {
      lib = await api('/api/library', { playlist: ed.key, tracks });
    }
    toast('Playlist saved'); loadLibrary(); refreshOpenPl(ed.key);
  } catch (e) { toast(e.message, true); }
});

async function playSaved(id, replace) {
  try {
    const p = await api('/api/playlists/' + id);
    if (!p.tracks.length) return toast('That playlist is empty');
    enqueue(p.tracks, replace, false, replace ? await shuffler() : null);
    if (replace) { source = { id: p.id, name: p.name }; save(); renderQueue(); }
    toast(`${replace ? 'Playing' : 'Added'} “${p.name}” (${songs(p.tracks.length)})`);
  } catch (e) { toast(e.message, true); }
}

// Name prompt shared by save / rename / new playlist / delete confirm
function ask({ title, text, value = '', ok = 'OK', alt, noInput }) {
  const d = $('askDlg');
  $('askTitle').textContent = title;
  $('askText').hidden = !text; $('askText').textContent = text || '';
  $('askInput').hidden = !!noInput; $('askInput').value = value; $('askInput').required = !noInput;
  $('askOk').textContent = ok;
  $('askAlt').hidden = !alt; $('askAlt').textContent = alt || '';
  d.returnValue = '';
  d.showModal();
  if (!noInput) { $('askInput').focus(); $('askInput').select(); }
  return new Promise(res => d.addEventListener('close', () => {
    const v = d.returnValue;
    res(v === 'ok' || v === 'alt' ? { action: v, value: $('askInput').value.trim() } : null);
  }, { once: true }));
}

// Enter means the main action (otherwise the browser picks the first button in the form)
$('askInput').addEventListener('keydown', e => {
  if (e.key === 'Enter') { e.preventDefault(); if ($('askInput').value.trim()) $('askDlg').close('ok'); }
});

$('saveBtn').onclick = async () => {
  if (!queue.length) return toast('The queue is empty');
  const r = await ask({
    title: 'Save queue as a playlist',
    text: `Saves all ${songs(queue.length)}, including the YouTube matches you picked.`,
    value: source?.name || '', ok: 'Save as new', alt: source ? `Update “${source.name}”` : null,
  });
  if (!r) return;
  try {
    if (r.action === 'alt' && source) {
      await api('/api/playlists/' + source.id, { tracks: queue });
      toast(`Updated “${source.name}”`);
    } else {
      const p = await api('/api/playlists', { name: r.value || 'My playlist', tracks: queue });
      source = { id: p.id, name: p.name }; save(); renderQueue();
      toast(`Saved “${p.name}”`);
    }
    loadLibrary();
  } catch (e) { toast(e.message, true); }
};

// "Add to playlist" menu on queue rows
let menuTracks = [];
function openMenu(btn, track) {
  menuTracks = Array.isArray(track) ? track : [track];
  const m = $('menu'), sp = profile.playlists || [];
  // Spotify playlists opened by link (e.g. Discover Weekly) can take added songs too; YouTube ones can't
  const mineIds = new Set(sp.map(p => extrasKey(p.url)));
  const recentSp = recent.filter(p => /spotify/i.test(p.url) && extrasKey(p.url) && !mineIds.has(extrasKey(p.url)));
  const byPin = list => [...list].sort((a, b) => lib.pins.includes(b.key) - lib.pins.includes(a.key));
  m.innerHTML = `<div class="lbl">Add ${menuTracks.length > 1 ? songs(menuTracks.length) + ' ' : ''}to playlist</div>` +
    `<button data-id="new">${icon('plus')} New playlist…</button>` +
    byPin(saved.map(p => ({ ...p, key: p.id }))).map(p => `<button data-id="${p.id}">${esc(p.name)}</button>`).join('') +
    (sp.length ? `<div class="lbl">Your Spotify</div>` + byPin(sp.map(p => ({ ...p, key: p.url }))).map(p => `<button data-sp="${esc(p.url)}" title="Kept here and played after the Spotify songs">${esc(p.name)}</button>`).join('') : '') +
    (recentSp.length ? `<div class="lbl">Recent links</div>` + byPin(recentSp.map(p => ({ ...p, key: p.url }))).map(p => `<button data-sp="${esc(p.url)}" title="Kept here and played after the Spotify songs">${esc(p.name)}</button>`).join('') : '');
  m.hidden = false;
  const r = btn.getBoundingClientRect();
  m.style.left = Math.max(8, Math.min(r.right - m.offsetWidth, innerWidth - m.offsetWidth - 8)) + 'px';
  m.style.top = (r.bottom + m.offsetHeight + 8 > innerHeight ? r.top - m.offsetHeight - 4 : r.bottom + 4) + 'px';
}
document.addEventListener('click', e => { if (!e.target.closest('#menu') && !e.target.closest('[data-act="addto"]')) $('menu').hidden = true; });
$('menu').addEventListener('click', async e => {
  const b = e.target.closest('button'), id = b?.dataset.id, spUrl = b?.dataset.sp; if (!id && !spUrl) return;
  $('menu').hidden = true;
  const list = menuTracks, what = list.length === 1 ? `“${list[0].title}”` : songs(list.length);
  try {
    if (spUrl) {
      lib = await api('/api/library', { playlist: spUrl, append: list });
      toast(`Added ${what} to “${spotifyEntry(spUrl)?.name || 'playlist'}”`);
      refreshOpenPl(spUrl);
    } else if (id === 'new') {
      const r = await ask({ title: 'New playlist', value: '', ok: 'Create' });
      if (!r?.value) return;
      await api('/api/playlists', { name: r.value, tracks: list });
      toast(`Created “${r.value}” with ${what}`);
    } else {
      const have = list.length === 1 ? await api('/api/playlists/' + id) : null;
      const add = async () => {
        const p = await api('/api/playlists/' + id, { append: list });
        toast(`Added ${what} to “${p.name}”`);
        refreshOpenPl(id); loadLibrary();
      };
      if (have?.tracks.some(x => likeKey(x) === likeKey(list[0]))) {
        return showNotice(`${what} is already in “${have.name}”`, 'Add anyway', () => add().catch(err => toast(err.message, true)));
      }
      await add();
    }
    loadLibrary();
  } catch (err) { toast(err.message, true); }
});

// Sync dialog
const bookmarklet = `javascript:(()=>{const m=new Map();document.querySelectorAll('a[href*="/playlist/"]').forEach(a=>{const u=a.href.split('?')[0];if(!m.has(u))m.set(u,a.textContent.trim())});if(!m.size){alert('Open your Spotify profile, click Public playlists > Show all, then click this bookmark again.');return}window.open('${location.origin}/#import='+encodeURIComponent(JSON.stringify({user:location.href.split('?')[0].replace(/\\/playlists$/,''),playlists:[...m].map(([url,name])=>({url,name}))})))})()`;
$('bookmarklet').href = bookmarklet;
$('bookmarklet').onclick = e => { e.preventDefault(); toast('Drag this button to your bookmarks bar instead of clicking it'); };
function openSync() {
  $('profileLink').href = profile.user ? profile.user + '/playlists' : 'https://open.spotify.com/';
  $('syncLinks').value = '';
  $('syncDlg').showModal();
}
$('syncDlg').addEventListener('close', async () => {
  if ($('syncDlg').returnValue !== 'paste') return;
  const links = $('syncLinks').value.match(/https?:\/\/open\.spotify\.com\/(?:[\w-]+\/)?(?:playlist|album)\/[A-Za-z0-9]{22}/g) || [];
  if (!links.length) return toast('No Spotify playlist links found in what you pasted', true);
  toast('Adding playlists…');
  try {
    profile = await api('/api/profile', { user: profile.user, pasted: true, playlists: [...(profile.playlists || []), ...links.map(url => ({ url }))] });
    renderLibrary(); toast(`Your Spotify now has ${profile.playlists.length} playlists`);
  } catch (e) { toast(e.message, true); }
});

// Message with a button, e.g. "chill has 2 new songs · Add to queue"
let noticeTimer;
function showNotice(text, actionLabel, action, ms = 15000) {
  $('noticeText').textContent = text;
  $('noticeAct').textContent = actionLabel;
  $('noticeAct').onclick = () => { hideNotice(); action(); };
  $('notice').hidden = false;
  clearTimeout(noticeTimer); noticeTimer = setTimeout(hideNotice, ms);
}
function hideNotice() { $('notice').hidden = true; clearTimeout(noticeTimer); }
$('noticeClose').onclick = hideNotice;

// When a playlist opened from the saved copy, the server re-checks Spotify in the background.
// Wait for that check and offer any songs that were added on Spotify since.
const playlistId = u => (u.match(/(playlist|album)[/:]([A-Za-z0-9]{22})/) || [])[2];
async function watchPlaylistChanges(url) {
  let ch;
  try { ch = await api('/api/playlist/changes?url=' + encodeURIComponent(url)); } catch { return; }
  if (!ch.changed) return;
  const id = playlistId(url);
  recent = recent.map(p => playlistId(p.url) === id ? { ...p, count: ch.count } : p);
  saveRecent();
  loadLibrary();   // sidebar song counts
  const have = new Set(queue.map(t => t.id).filter(Boolean));
  const fresh = (ch.added || []).filter(t => !have.has(t.id));
  if (fresh.length) {
    showNotice(`“${ch.name}” has ${fresh.length} new ${fresh.length === 1 ? 'song' : 'songs'} on Spotify`, 'Add to queue', () => {
      enqueue(fresh, false); toast(`Added ${songs(fresh.length)} to the queue`);
    });
  } else toast(`“${ch.name}” is up to date with Spotify`);
}

function saveRecent() {
  store.set('library', recent);
  api('/api/library', { recent }).then(r => { lib = r; }).catch(e => toast(e.message, true));
}
function remember(pl) {
  recent = recent.filter(p => p.url !== pl.url);
  recent.unshift({ url: pl.url, name: pl.name, image: pl.image, owner: pl.owner, count: pl.tracks.length });
  recent = recent.slice(0, 30);
  saveRecent(); renderLibrary();
}

