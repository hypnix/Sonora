// ---------- Loading songs ----------
let queueEnded = false;
// ---------- Sorting (like Spotify's playlist sort) ----------
// Every song gets a sequence number when it's added, so "Custom order" can always restore the original order.
const SORTS = {
  custom: 'Custom order', added_desc: 'Date added (newest first)', added_asc: 'Date added (oldest first)',
  title: 'Title', artist: 'Artist', album: 'Album', duration: 'Duration (shortest)', duration_desc: 'Duration (longest)',
};
let sortMode = store.get('playlistSort', 'custom');
if (!SORTS[sortMode]) sortMode = 'custom';
let seqN = 0;
const queueCollator = new Intl.Collator(undefined, { sensitivity: 'base' });
function sortTracks(list, mode) {
  const text = k => (a, b) => (!a[k]) - (!b[k]) || queueCollator.compare(a[k] || '', b[k] || '');
  const cmp = {
    custom: () => 0,
    added_desc: (a, b) => (!a.addedAt) - (!b.addedAt) || (b.addedAt || '').localeCompare(a.addedAt || ''),
    added_asc: (a, b) => (!a.addedAt) - (!b.addedAt) || (a.addedAt || '').localeCompare(b.addedAt || ''),
    title: text('title'), artist: text('artist'), album: text('album'),
    duration: (a, b) => (a.durationMs || 0) - (b.durationMs || 0),
    duration_desc: (a, b) => (b.durationMs || 0) - (a.durationMs || 0),
  }[mode];
  return list.slice().sort((a, b) => cmp(a, b) || (a.seq || 0) - (b.seq || 0));
}
function setSort(mode) {
  keepUndo('Sorted the queue');
  sortMode = mode; store.set('playlistSort', mode);
  if (shuffleMode !== 'off') { shuffleMode = 'off'; store.set('shuffle', 'off'); renderShuffle(); }   // a chosen order replaces shuffle
  queue = queue.slice(0, idx + 1).concat(sortTracks(queue.slice(idx + 1), mode));   // keeps the current song where it is
  animateQueue(); save(); renderQueue(); renderSortBtn();
  queue.slice(idx + 1, idx + 3).forEach(t => resolve(t)); prefetchAudio();
  toast(mode === 'custom' ? 'Back to the playlist’s own order' : `Sorted by ${SORTS[mode].toLowerCase()}`);
}
function renderSortBtn() {
  $('sortBtn').classList.toggle('on', sortMode !== 'custom');
  $('sortBtn').title = `Sort upcoming songs (now: ${SORTS[sortMode]})`;
}
$('sortBtn').onclick = e => {
  e.stopPropagation();
  const m = $('sortMenu');
  if (!m.hidden) return (m.hidden = true);
  m.innerHTML = '<div class="lbl">Sort upcoming songs by</div>' + Object.entries(SORTS).map(([k, label]) =>
    `<button data-sort="${k}"><span class="chk">${k === sortMode ? icon('check') : ''}</span>${label}</button>`).join('') +
    '<div class="sep"></div><button data-dj title="Arranges the next 40 songs so the tempo flows smoothly, like a DJ set"><span class="chk"></span>DJ order (tempo flow)</button>';
  m.hidden = false;
  const r = $('sortBtn').getBoundingClientRect();
  m.style.left = Math.max(8, Math.min(r.right - m.offsetWidth, innerWidth - m.offsetWidth - 8)) + 'px';
  m.style.top = (r.bottom + 4) + 'px';
};
$('sortMenu').addEventListener('click', e => {
  if (e.target.closest('[data-dj]')) { $('sortMenu').hidden = true; return djOrder(); }
  const k = e.target.closest('[data-sort]')?.dataset.sort; if (!k) return;
  $('sortMenu').hidden = true; setSort(k);
});
document.addEventListener('click', e => { if (!e.composedPath().some(n => n.id === 'sortMenu' || n.id === 'sortBtn')) $('sortMenu').hidden = true; });

// arrange: the shuffle to apply (see shuffler); songs are still numbered in their own order, so shuffle can be turned off
function enqueue(tracks, replace, keepOrder, arrange) {
  if (replace) { keepUndo('Replaced your queue'); queue = []; idx = -1; showCount = 100; source = null; queueFrom = null; store.set('queueFrom', null); }
  const startAt = queue.length;
  const idle = idx < 0 || idx >= queue.length || queueEnded;
  // New songs get sequence numbers in their original order, then follow your chosen sort.
  const fresh = tracks.map(t => ({ ...t, seq: ++seqN }));
  const ordered = keepOrder ? fresh : sortTracks(fresh, sortMode);
  queue.push(...(arrange ? arrange(ordered, null) : ordered));
  save(); render();
  if (!replace && !tracks[0]?.radio) handMade = true;
  if (idle) playIndex(startAt);
  else upNextChanged();
}

let loadingSpotify = false;
async function loadSpotify(url, replace) {
  if (loadingSpotify) return false;
  loadingSpotify = true;
  toast(isYouTube(url) ? 'Loading from YouTube…' : 'Loading playlist…');
  try {
    const pl = await fetchSource(url);
    enqueue(pl.tracks, replace, isYouTube(url), replace ? await shuffler() : null);   // YouTube playlists keep their own order
    if (pl.tracks.length > 1) remember(pl);        // single songs don't go in "Recent links"
    if (pl.refreshing) watchPlaylistChanges(url);   // saved copy shown; Spotify is being checked in the background
    toast(`${replace ? 'Playing' : 'Added'} ${songs(pl.tracks.length)} from “${pl.name}”` + (pl.partial && pl.tracks.length >= 100 ? ' (only the first 100 could load)' : ''));
    return true;
  } catch (e) { toast(e.message, true); return false; }
  finally { loadingSpotify = false; }
}

// Spotify links -> Spotify importer; YouTube / YouTube Music links -> YouTube importer
const isYouTube = u => /(^|\/\/|\.)(youtube\.com|youtu\.be)\//i.test(u);
const fetchSource = url => api((isYouTube(url) ? '/api/youtube?url=' : '/api/playlist?url=') + encodeURIComponent(url));
const isLink = text => /spotify/i.test(text) || isYouTube(text);
// "Paste a list of songs": many lines of "Artist - Song" -> a new saved playlist
function parseSongList(text) {
  return text.split(/\r?\n/)
    .map(l => l.trim()
      .replace(/^(\d+[.)]|[-*•·])\s*/, '')                  // "1." / "2)" / bullets
      .replace(/\s*\(?\b\d{1,2}:\d{2}\)?\s*$/, ''))           // trailing durations like 3:45
    .filter(Boolean)
    .map(l => {
      let m = l.match(/^(.+?)\s+[-–—]\s+(.+)$/);
      if (m) return { artist: m[1], title: m[2] };
      m = l.match(/^(.+?)\s+by\s+(.+)$/i);
      if (m) return { title: m[1], artist: m[2] };
      return { title: l, artist: '' };
    })
    .map(x => ({ title: x.title.replace(/^["“']|["”']$/g, '').trim(), artist: x.artist.replace(/^["“']|["”']$/g, '').trim(), durationMs: 0 }))
    .filter(x => x.title);
}
function updatePastePreview() {
  const list = parseSongList($('pasteText').value);
  $('pastePreview').textContent = list.length
    ? `${songs(list.length)} found: ` + list.slice(0, 3).map(x => x.artist ? `${x.title} (${x.artist})` : x.title).join(' · ') + (list.length > 3 ? ' …' : '')
    : '';
}
$('pasteText').addEventListener('input', updatePastePreview);
$('pasteTarget').addEventListener('change', () => { $('pasteName').hidden = $('pasteTarget').value !== 'new'; });
$('pasteBtn').onclick = () => {
  $('pasteTarget').innerHTML = '<option value="new">Save to: a new playlist</option>' +
    saved.map(p => `<option value="${p.id}">Add to: ${esc(p.name)} (${songs(p.count)})</option>`).join('');
  $('pasteName').hidden = false;
  $('pasteName').value = `Pasted list ${new Date().toLocaleDateString([], { month: 'short', day: 'numeric' })}`;
  $('pasteText').value = ''; updatePastePreview();
  $('pasteDlg').showModal(); $('pasteText').focus();
};
$('pasteDlg').addEventListener('close', async () => {
  const how = $('pasteDlg').returnValue; if (how !== 'save' && how !== 'play') return;
  const list = parseSongList($('pasteText').value);
  if (!list.length) return toast('No songs found in what you pasted', true);
  try {
    const target = $('pasteTarget').value;
    const pl = target === 'new'
      ? await api('/api/playlists', { name: $('pasteName').value.trim() || 'Pasted list', tracks: list })
      : await api('/api/playlists/' + target, { append: list });
    await loadLibrary();
    toast(target === 'new' ? `Saved “${pl.name}” (${songs(pl.count)})` : `Added ${songs(list.length)} to “${pl.name}”`);
    if (how === 'play') playSaved(pl.id, true);
  } catch (e) { toast(e.message, true); }
});


$('clearBtn').onclick = () => { if (queue.length < 2) return; keepUndo('Queue cleared', true); queue = queue.slice(Math.max(idx, 0), idx + 1); idx = queue.length ? 0 : -1; source = null; save(); render(); };

