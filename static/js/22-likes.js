// ---------- Liked songs ----------
// The heart (H) keeps songs in "Liked songs", a normal saved playlist, so it plays, shuffles and downloads like any other.
// A song counts as the same by its title and main artist, whichever playlist or search it came from.
var liked = new Set();
// The main artist, without features (the same rule as sonora/names.py)
function leadArtist(artist) {
  const first = firstArtist(artist), low = first.toLowerCase();
  if (COMMA_NAMES.includes(low)) return low;
  if (low === 'lil nas x' || low.startsWith('lil nas x ')) return 'lil nas x';
  return first.split(/\s*(?:&|\bft\.?|\bfeat\.?|\bfeaturing\b|\bwith\b)\s*|\s+x\s+(?=\w)/i)[0].trim().toLowerCase();
}
const likeKey = t => `${(t?.title || '').toLowerCase().trim()}|${leadArtist(t?.artist)}`;
function isLiked(t) { return !!t && liked.has(likeKey(t)); }
const setLiked = r => { liked = new Set(r.songs.map(([title, artist]) => `${title}|${artist}`)); renderLike(); reportNowPlaying(); };
async function loadLikes() { try { setLiked(await api('/api/like')); } catch {} }
function renderLike() {
  const t = queue[idx], on = isLiked(t);
  for (const id of ['likeBtn', 'fsLike']) {
    const b = $(id);
    b.hidden = !t; b.classList.toggle('on', on); b.setAttribute('aria-pressed', on);
    b.title = b.ariaLabel = (on ? 'Remove from Liked songs' : 'Add to Liked songs') + ' (H)';
  }
}
let liking = false;
async function toggleLike() {
  const t = queue[idx]; if (!t || liking) return;
  const on = !isLiked(t);
  liking = true;
  try {
    setLiked(await api('/api/like', { track: trackOf(t), on }));
    toast(on ? `Added “${t.title}” to Liked songs` : `Removed “${t.title}” from Liked songs`);
    refreshOpenPl('liked'); loadLibrary();
  } catch (e) { toast(e.message, true); }
  liking = false;
}
$('likeBtn').onclick = $('fsLike').onclick = toggleLike;
