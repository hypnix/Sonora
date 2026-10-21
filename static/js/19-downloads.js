// ---------- Downloads ----------
// Saves songs as .m4a files (with title, artist, album and cover) into Music\Sonora on this PC.
let dlInfo = { root: '', jobs: [] }, dlTimer = null;
const fmtBytes = b => b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(b / 1e6))} MB`;
async function startDownload(name, tracks, single) {
  if (!tracks?.length) return toast('Nothing to download');
  try { dlInfo = await api('/api/downloads'); } catch {}
  if (!single) {
    const secs = tracks.reduce((s, t) => s + (t.durationMs || 210000) / 1000, 0);
    const r = await ask({
      title: `Download “${name}”?`,
      text: `${songs(tracks.length)} · about ${fmtBytes(secs * 16500)} · saved to ${dlInfo.root}\\${name}. ` +
        'Songs you already downloaded are skipped. Files are .m4a with title, artist, album and cover art.',
      ok: 'Download', noInput: true,
    });
    if (!r) return;
  }
  try {
    await api('/api/downloads', { name: single ? 'Songs' : name, tracks });
    toast(single ? `Downloading “${tracks[0].title}”` : `Downloading ${songs(tracks.length)}`);
    openDownloads();
  } catch (e) { toast(e.message, true); }
}
function renderDownloads() {
  const jobs = dlInfo.jobs || [];
  $('dlRoot').textContent = dlInfo.root ? `Saved to ${dlInfo.root}` : '';
  $('dlJobs').innerHTML = jobs.length ? jobs.map(j => {
    const handled = j.done + j.skipped + j.failed, active = j.state === 'running' || j.state === 'queued';
    const frac = j.total ? (handled + (j.state === 'running' ? j.songProgress : 0)) / j.total : 0;
    const status = j.state === 'queued' ? 'Waiting…'
      : j.state === 'running' ? `${handled + 1} of ${j.total} · ${j.current} (${Math.round(j.songProgress * 100)}%)`
      : `${j.state === 'cancelled' ? 'Stopped' : 'Done'} · ${j.done} saved` + (j.skipped ? ` · ${j.skipped} already there` : '') + (j.failed ? ` · ${j.failed} failed` : '');
    return `<div class="dl-job" data-id="${j.id}">
      <div class="top"><span class="nm">${esc(j.name)}</span>
        ${active ? `<button class="icon-btn" data-act="cancel" title="Stop downloading">${icon('x')}</button>`
                 : `<button class="btn small" data-act="open">Show files</button>`}</div>
      <div class="st">${esc(status)}</div>
      <div class="meter"><i style="width:${Math.round(frac * 100)}%"></i></div>
      ${j.errors?.length ? `<div class="err">${esc(j.errors.slice(-2).join(' · '))}</div>` : ''}
    </div>`;
  }).join('') : '<div class="d" style="color:var(--muted)">Nothing downloaded yet. Use the download button on a playlist or a song.</div>';
  const busy = jobs.some(j => j.state === 'running' || j.state === 'queued');
  $('dlBtn').classList.toggle('busy', busy);
  const run = jobs.find(j => j.state === 'running');
  $('dlBtn').title = run ? `Downloading “${run.name}”: ${run.done + run.skipped + run.failed} of ${run.total}` : 'Downloads';
}
async function pollDownloads() {
  try { dlInfo = await api('/api/downloads'); } catch { return; }
  renderDownloads();
  const busy = dlInfo.jobs.some(j => j.state === 'running' || j.state === 'queued');
  clearTimeout(dlTimer);
  if (busy) dlTimer = setTimeout(pollDownloads, 1000);
}
function openDownloads() { $('dlPanel').hidden = false; pollDownloads(); }
$('dlBtn').onclick = e => { e.stopPropagation(); $('dlPanel').hidden ? openDownloads() : ($('dlPanel').hidden = true); };
document.addEventListener('click', e => { if (!e.composedPath().some(n => n.id === 'dlPanel' || n.id === 'dlBtn')) $('dlPanel').hidden = true; });
$('dlOpen').onclick = () => fetch('/api/downloads/open', { method: 'POST' });
$('dlJobs').addEventListener('click', e => {
  const act = e.target.closest('[data-act]')?.dataset.act, id = e.target.closest('.dl-job')?.dataset.id;
  if (act === 'cancel') api('/api/downloads/' + id, undefined, 'DELETE').then(pollDownloads);
  if (act === 'open') fetch('/api/downloads/open?id=' + id, { method: 'POST' });
});
$('dlQueueBtn').onclick = () => startDownload(source?.name || 'Queue', queue);
pollDownloads();   // picks up downloads still running from before a reload

