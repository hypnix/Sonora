// ---------- Search (YouTube) -> play, queue, or start a radio from anything ----------
var searchOpen = false;
let searchResults = [], searchQuery = '';
const SEARCH_IDEAS = ['2000s throwback', 'late night vibes', 'gym hype', 'rainy day r&b', 'summer 2016'];
function renderSearchIdeas() {
  const recentQ = store.get('recentSearches', []);
  const chip = q => `<button type="button" data-q="${esc(q)}">${esc(q)}</button>`;
  $('searchIdeas').innerHTML =
    (recentQ.length ? `<span class="lbl">Recent</span>${recentQ.map(chip).join('')}<button type="button" class="clear-recent" data-clear-recent>Clear</button>` : '') +
    `<span class="lbl">${recentQ.length ? '· Try' : 'Try'}</span>` + SEARCH_IDEAS.filter(x => !recentQ.includes(x)).map(chip).join('');
}
function clearSearch() {
  searchQuery = ''; searchResults = [];
  $('searchInput').value = ''; $('searchResults').innerHTML = ''; $('searchClear').hidden = true;
  $('searchInput').focus();
}
$('searchClear').onclick = clearSearch;
$('searchInput').addEventListener('input', () => { $('searchClear').hidden = !$('searchInput').value; });
$('searchInput').addEventListener('keydown', e => { if (e.key === 'Escape' && $('searchInput').value) { e.preventDefault(); e.stopPropagation(); clearSearch(); } });
function openSearch() {
  searchOpen = true; homeOpen = false;
  if (plOpen) plMin = true;
  renderSearchIdeas(); renderNowPlaying();
  setTimeout(() => $('searchInput').focus(), 0);
}
async function runSearch(q) {
  q = q.trim(); if (!q) return;
  searchQuery = q; $('searchInput').value = q; $('searchClear').hidden = false;
  store.set('recentSearches', [q, ...store.get('recentSearches', []).filter(x => x !== q)].slice(0, 5));
  renderSearchIdeas();
  $('searchResults').innerHTML = '<div class="wr-empty"><span class="spin"></span> Searching YouTube…</div>';
  try { searchResults = (await api('/api/ytsearch?q=' + encodeURIComponent(q))).tracks; }
  catch (e) { if (q === searchQuery) $('searchResults').innerHTML = `<div class="wr-empty">${esc(e.message)}</div>`; return; }
  if (q !== searchQuery) return;   // a newer search was started
  if (!searchResults.length) { $('searchResults').innerHTML = `<div class="wr-empty">Nothing found for “${esc(q)}”.</div>`; return; }
  $('searchResults').innerHTML = `
    <div class="search-head"><h3>${songs(searchResults.length)} for “${esc(q)}”</h3>
      <button class="btn primary" data-sact="radio">${icon('radio')} Start radio</button>
      <button class="btn" data-sact="queueall">${icon('listPlus')} Add all to queue</button></div>
    <ol class="q-list results">${searchResults.map((t, i) => `
      <li class="row" data-i="${i}">
        <img src="${esc(t.image)}" alt="" loading="lazy">
        <div class="info"><div class="ti">${esc(t.title)}</div><div class="ar">${esc(t.artist)}</div></div>
        <span class="dur">${t.durationMs ? fmt(t.durationMs / 1000) : ''}</span>
        <div class="acts">
          <button class="icon-btn" data-sact="play" title="Play now">${icon('play')}</button>
          <button class="icon-btn" data-sact="queue" title="Add to queue">${icon('listPlus')}</button>
          <button class="icon-btn" data-act="addto" title="Add to a saved playlist">${icon('plus')}</button>
          <button class="icon-btn" data-sact="songradio" title="Song radio">${icon('radio')}</button>
        </div>
      </li>`).join('')}</ol>`;
}
// Search radio: the best matches first (spread across artists), then similar songs from their mixes.
async function searchRadio() {
  const top = spaceArtists(searchResults.slice(0, 8), null);
  toast(`Starting a radio for “${searchQuery}”…`);
  try {
    const r = await api('/api/radio', { seeds: top.slice(0, 3).map(t => t.video.videoId), exclude: searchResults.map(t => t.video.videoId), count: 15 });
    enqueue([...top, ...r.tracks], true, true);
    toast(`Radio for “${searchQuery}”: ${songs(top.length + r.tracks.length)}`);
  } catch (e) { toast(e.message, true); }
}
$('searchForm').addEventListener('submit', e => {
  e.preventDefault();
  const q = $('searchInput').value.trim();
  if (isLink(q)) { $('searchInput').value = ''; $('searchClear').hidden = true; return openLink(q); }
  runSearch(q);
});
$('searchIdeas').addEventListener('click', e => {
  if (e.target.closest('[data-clear-recent]')) { store.set('recentSearches', []); return renderSearchIdeas(); }
  const q = e.target.closest('[data-q]')?.dataset.q; if (q) runSearch(q);
});
$('searchResults').addEventListener('click', e => {
  const btn = e.target.closest('[data-sact], [data-act]'); if (!btn) return;
  const i = +e.target.closest('.row')?.dataset.i, t = searchResults[i];
  const act = btn.dataset.sact || btn.dataset.act;
  if (act === 'radio') return searchRadio();
  if (act === 'queueall') { enqueue(searchResults, false, true); return toast(`Added ${songs(searchResults.length)} to the queue`); }
  if (!t) return;
  if (act === 'play') playOne(t);
  if (act === 'queue') { enqueue([t], false, true); toast(`Added “${t.title}” to the queue`); }
  if (act === 'addto') openMenu(btn, t);
  if (act === 'songradio') songRadio(t);
});
$('navSearch').addEventListener('click', () => searchOpen ? (searchOpen = false, renderNowPlaying()) : openSearch());
// Esc on the playlist page goes back to what was showing
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && plOpen && !plMin && !document.querySelector('dialog[open]') && !fsOpen && !e.target.closest?.('input, textarea')) {
    if (lyricsInFront()) return toggleLyrics(false);   // lyrics are covering the playlist: close those first
    plMin = true; renderNowPlaying(); }
});

