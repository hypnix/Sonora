// ---------- Library: saved playlists, your Spotify, recent links ----------
async function loadLibrary() {
  try { [saved, profile, lib] = await Promise.all([api('/api/playlists'), api('/api/profile'), api('/api/library')]); }
  catch (e) { toast(e.message, true); logError(`loadLibrary: ${e.stack || e}`); }
  if (lib.recent?.length) { recent = lib.recent; saveRecent(); }
  else if (recent.length) saveRecent();   // first time: move this window's recent links to the server
  renderLibrary(); loadLikes();
  if (!$('home').hidden) renderHome();
}
bc && (bc.onmessage = e => { if (e.data?.type === 'profile') { loadLibrary(); toast('Your Spotify playlists are synced'); } });

function cover(images) {
  if (images?.length >= 4) return `<div class="mosaic">${images.slice(0, 4).map(u => `<img src="${esc(thumb(u))}" alt="" loading="lazy">`).join('')}</div>`;
  if (images?.[0]) return `<img src="${esc(thumb(images[0]))}" alt="" loading="lazy">`;
  return `<div class="ph">${icon('music')}</div>`;
}
function libItem(kind, key, images, name, sub) {
  if (lib.pins.includes(key)) sub = icon('pin') + ' ' + sub;
  return `<div class="lib-item" data-kind="${kind}" data-key="${esc(key)}" tabindex="-1" title="Open ${esc(name)}">
    ${cover(images)}
    <div class="info"><div class="nm">${esc(name)}</div><div class="sub">${sub}</div></div>
    <div class="acts">
      <button class="icon-btn" data-act="add" title="Add to end of queue" aria-label="Add to queue">${icon('listPlus')}</button>
      <button class="icon-btn" data-act="more" title="More: pin, edit, download" aria-label="More">${icon('dots')}</button>
    </div>
  </div>`;
}
// The ⋯ menu on a playlist
function openLibMenu(btn, item) {
  const { kind, key } = item.dataset, pinned = lib.pins.includes(key);
  const mine = isMine(kind, key);
  const opt = (act, ic, label) => `<button data-lact="${act}">${icon(ic)} ${label}</button>`;
  const m = $('libMenu');
  m.innerHTML = opt('pin', 'pin', pinned ? 'Unpin' : 'Pin to the top') +
    (mine ? opt('edit', 'pencil', 'Edit playlist') : '') +
    opt('download', 'download', 'Download') +
    (!mine ? opt('forget', 'x', 'Remove from list') : '');
  m.dataset.kind = kind; m.dataset.key = key;
  document.querySelectorAll('.lib-item.menu-open').forEach(x => x.classList.remove('menu-open'));
  item.classList.add('menu-open');
  m.hidden = false;
  const r = btn.getBoundingClientRect();
  m.style.left = Math.max(8, Math.min(r.left, innerWidth - m.offsetWidth - 8)) + 'px';
  m.style.top = (r.bottom + m.offsetHeight + 8 > innerHeight ? r.top - m.offsetHeight - 4 : r.bottom + 4) + 'px';
}
async function newEmptyPlaylist() {
  const r = await ask({ title: 'New playlist', value: '', ok: 'Create' });
  if (!r?.value) return;
  try { const p = await api('/api/playlists', { name: r.value, tracks: [] }); await loadLibrary(); openPl('saved', p.id); toast(`Created “${p.name}”. Add songs with ${'+'} on any song`); }
  catch (e) { toast(e.message, true); }
}
function closeLibMenu() { $('libMenu').hidden = true; document.querySelectorAll('.lib-item.menu-open').forEach(x => x.classList.remove('menu-open')); }
document.addEventListener('click', e => { if (!e.target.closest('#libMenu') && !e.target.closest('[data-act="more"]')) closeLibMenu(); });
$('library').addEventListener('scroll', closeLibMenu);
$('libMenu').addEventListener('click', e => {
  const act = e.target.closest('[data-lact]')?.dataset.lact; if (!act) return;
  const { kind, key } = $('libMenu').dataset;
  closeLibMenu();
  if (act === 'paste') return $('pasteBtn').click();
  if (act === 'new-empty') return newEmptyPlaylist();
  libAction(kind, key, act);
});

// Songs you added to a Spotify playlist here: "playlist-<id>" -> count
const extrasKey = url => { const m = (url || '').match(/(playlist|album)[/:]([A-Za-z0-9]{22})/); return m ? `${m[1]}-${m[2]}` : ''; };
// The same Spotify playlist, however the link was written (a shared link carries extras like ?si=...)
const sameList = (a, b) => a === b || (!!extrasKey(a) && extrasKey(a) === extrasKey(b));
const spotifyEntry = key => (profile.playlists || []).find(p => sameList(p.url, key)) || recent.find(p => sameList(p.url, key));
// Yours to edit: a saved playlist, or one of the Spotify playlists on your profile
const isMine = (kind, key) => kind === 'saved' || (profile.playlists || []).some(p => sameList(p.url, key));
let libFilter = store.get('libFilter', 'all'), libQ = '';
function renderLibrary() {
  const q = libQ.trim().toLowerCase(), hit = x => !q || x.name.toLowerCase().includes(q);
  const mine = new Set((profile.playlists || []).map(p => p.url));
  const all = [
    ...saved.map(p => ({ key: p.id, group: 'saved', name: p.name,
      html: () => libItem('saved', p.id, p.images, p.name, `${songs(p.count)} · ${fmtLong(p.durationMs / 1000)}`) })),
    ...(profile.playlists || []).map(p => { const extra = lib.extras[extrasKey(p.url)] || 0;
      return { key: p.url, group: 'spotify', name: p.name, html: () => libItem('spotify', p.url, [p.image], p.name, songs(p.count) + (extra ? ` + ${extra} added` : '')) }; }),
    ...recent.filter(p => !mine.has(p.url)).map(p => ({ key: p.url, group: 'recent', name: p.name,
      html: () => libItem('spotify', p.url, [p.image], p.name, `${songs(p.count)}${p.owner ? ' · ' + esc(p.owner) : ''}`) })),
  ];
  const byKey = new Map(all.map(x => [x.key, x]));
  const pinned = lib.pins.map(k => byKey.get(k)).filter(Boolean), isPinned = x => lib.pins.includes(x.key);
  const groups = { pinned, saved: all.filter(x => x.group === 'saved'), spotify: all.filter(x => x.group === 'spotify'), recent: all.filter(x => x.group === 'recent') };
  const chips = [['all', 'All'], ['pinned', 'Pinned'], ['saved', 'Saved'], ['spotify', 'Spotify'], ['recent', 'Recent']].filter(([k]) => k === 'all' || groups[k].length);
  if (!chips.some(([k]) => k === libFilter)) libFilter = 'all';
  requestAnimationFrame(updateChipArrows);
  $('libChips').innerHTML = chips.length > 2 ? chips.map(([k, l]) => `<button type="button" data-f="${k}" class="${k === libFilter ? 'on' : ''}">${l}</button>`).join('') : '';

  const user = profile.user ? `<a href="${esc(profile.user)}" target="_blank" rel="noopener" title="Open your Spotify profile">Your Spotify ${icon('external')}</a>` : 'Your Spotify';
  const heads = { pinned: 'Pinned', saved: 'Saved playlists', recent: 'Recent links',
    spotify: `${user}</span><button class="btn small" id="syncBtn" title="Update from your Spotify profile">${icon('refresh')} Sync</button><span>` };
  const hints = { saved: `<div class="hint">Build a queue, then hit <b>Save</b> above the queue. Or use ${icon('plus')} above to make one.</div>`,
    spotify: '<div class="hint">Click Sync to bring in the playlists from your Spotify profile.</div>' };
  const section = (g, list, alwaysHead) => {
    const shown = list.filter(hit);
    if (!shown.length && (q || !hints[g] || groups[g].length)) return '';
    return (alwaysHead ? `<div class="lib-head"><span class="section-title">${heads[g]}</span></div>` : '') + (shown.length ? shown.map(x => x.html()).join('') : hints[g]);
  };
  let html = '';
  if (libFilter === 'all') {
    html += section('pinned', pinned, true);
    for (const g of ['saved', 'spotify', 'recent']) html += section(g, groups[g].filter(x => !isPinned(x)), true);
  } else html += section(libFilter, groups[libFilter], libFilter === 'spotify');
  if (q && !html) html = `<div class="hint">No playlists match “${esc(libQ.trim())}”.</div>`;
  $('library').innerHTML = html;
  keepOneTabStop($('library'), '.lib-item');
  if (plOpen && !$('plView').hidden) document.querySelectorAll('.lib-item').forEach(el => el.classList.toggle('open', el.dataset.key === plOpen.key));
}
$('libChips').addEventListener('click', e => {
  const f = e.target.closest('[data-f]')?.dataset.f; if (!f) return;
  libFilter = f; store.set('libFilter', f); renderLibrary(); $('library').scrollTop = 0;
});
// Arrows show when the filters don't all fit
function updateChipArrows() {
  const c = $('libChips');
  $('libChipsPrev').hidden = c.scrollLeft < 4;
  $('libChipsNext').hidden = c.scrollLeft + c.clientWidth >= c.scrollWidth - 4;
}
$('libChips').addEventListener('scroll', updateChipArrows);
addEventListener('resize', updateChipArrows);
$('libChipsNext').onclick = () => $('libChips').scrollBy({ left: 140 });
$('libChipsPrev').onclick = () => $('libChips').scrollBy({ left: -140 });
$('libFindBtn').onclick = () => {
  const box = $('libFind'); box.hidden = !box.hidden;
  if (box.hidden) { box.value = ''; libQ = ''; renderLibrary(); } else box.focus();
};
$('libFind').addEventListener('input', e => { libQ = e.target.value; renderLibrary(); });
$('libFind').addEventListener('keydown', e => { if (e.key === 'Escape') { e.stopPropagation(); $('libFindBtn').click(); } });
$('libNewBtn').onclick = () => {
  const m = $('libMenu'), btn = $('libNewBtn');
  if (!m.hidden && m.dataset.kind === 'new') return closeLibMenu();
  m.innerHTML = `<button data-lact="new-empty">${icon('plus')} New empty playlist</button><button data-lact="paste">${icon('listPlus')} Paste a list of songs</button>`;
  m.dataset.kind = 'new'; m.dataset.key = '';
  m.hidden = false;
  const r = btn.getBoundingClientRect();
  m.style.left = Math.max(8, Math.min(r.left, innerWidth - m.offsetWidth - 8)) + 'px';
  m.style.top = (r.bottom + 4) + 'px';
};

$('library').addEventListener('click', e => {
  if (e.target.closest('#syncBtn')) return openSync();
  const item = e.target.closest('.lib-item'); if (!item) return;
  const btn = e.target.closest('[data-act]');
  if (btn?.dataset.act === 'more') return $('libMenu').hidden || $('libMenu').dataset.key !== item.dataset.key ? openLibMenu(btn, item) : closeLibMenu();
  libAction(item.dataset.kind, item.dataset.key, btn?.dataset.act);
});
async function libAction(kind, key, act) {
  if (act === 'download') {
    if (kind === 'spotify') {
      try { const pl = await fetchSource(key); return startDownload(pl.name, pl.tracks); }
      catch (err) { return toast(err.message, true); }
    }
    const sp = saved.find(x => x.id === key); if (!sp) return;
    try { const full = await api('/api/playlists/' + sp.id); return startDownload(full.name, full.tracks); }
    catch (err) { return toast(err.message, true); }
  }
  if (act === 'pin') {
    const on = !lib.pins.includes(key);
    try { lib = await api('/api/library', { pin: key, on }); renderLibrary(); toast(on ? 'Pinned to the top' : 'Unpinned'); }
    catch (err) { toast(err.message, true); }
    return;
  }
  if (act === 'edit') return openEdit(kind, key);
  if (kind === 'spotify') {
    if (act === 'forget') { recent = recent.filter(p => p.url !== key); saveRecent(); return renderLibrary(); }
    if (act === 'add') return loadSpotify(key, false);
    return openPl(kind, key);
  }
  const p = saved.find(x => x.id === key); if (!p) return;
  if (act === 'add') return playSaved(p.id, false);
  openPl(kind, key);
}

