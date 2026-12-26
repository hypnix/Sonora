// ---------- Your Wrapped ----------
const WR_RANGES = [[7, 'Last 7 days'], [30, 'Last 30 days'], [365, 'This year'], [0, 'All time']];
let wrDays = store.get('wrDays', 30);
const niceMax = v => { if (v <= 0) return 10; const p = Math.pow(10, Math.floor(Math.log10(v))); return [1, 2, 2.5, 5, 10].map(m => m * p).find(m => m >= v); };
const fmtMins = m => m >= 120 ? `${Math.round(m / 6) / 10} hr` : `${m} min`;

// Column chart: one series (minutes), thin columns with rounded tops, hover tooltip on each column.
function columnChart(points, { labelEvery = 1, label, tip }) {
  const W = 480, H = 170, L = 34, B = 22, T = 6, n = points.length;
  const max = niceMax(Math.max(...points.map(p => p.v)));
  const band = (W - L) / n, bw = Math.max(2, Math.min(24, band - 2));
  const y = v => T + (H - T - B) * (1 - v / max);
  let svg = `<svg viewBox="0 0 ${W} ${H}" role="img">`;
  for (const f of [0, 0.5, 1]) {
    const yy = y(max * f);
    svg += `<line class="grid" x1="${L}" x2="${W}" y1="${yy}" y2="${yy}"/><text x="${L - 6}" y="${yy + 4}" text-anchor="end">${Math.round(max * f).toLocaleString()}</text>`;
  }
  points.forEach((p, i) => {
    const x = L + band * i + (band - bw) / 2, top = y(p.v), h = H - B - top, r = Math.min(4, bw / 2, h);
    svg += `<rect class="hit" x="${L + band * i}" y="${T}" width="${band}" height="${H - B - T}" fill="transparent" data-tip="${esc(tip(p))}"/>`;
    svg += h > 0.5 ? `<path class="bar" d="M${x},${H - B} V${top + r} Q${x},${top} ${x + r},${top} H${x + bw - r} Q${x + bw},${top} ${x + bw},${top + r} V${H - B} Z"/>`
      : `<path class="bar" d="M${x},${H - B} h${bw}"/>`;
    if (i % labelEvery === 0) svg += `<text x="${L + band * i + band / 2}" y="${H - 6}" text-anchor="middle">${esc(label(p, i))}</text>`;
  });
  return svg + '</svg>';
}
function tableOf(rows, head) {
  return `<details class="wr-table"><summary>Show as table</summary><table><tr>${head.map(h => `<th>${h}</th>`).join('')}</tr>` +
    rows.map(r => `<tr>${r.map(c => `<td>${esc(c)}</td>`).join('')}</tr>`).join('') + '</table></details>';
}
function listItem(rank, img, name, meta, num, frac) {
  return `<li><span class="rk">${rank}</span>${img ? `<img src="${esc(thumb(img))}" alt="" loading="lazy">` : `<div class="ph">${icon('music')}</div>`}
    <div class="info"><div class="nm">${esc(name)}</div><div class="meta">${esc(meta)}</div>
    ${frac !== undefined ? `<div class="meter"><i style="width:${Math.max(3, frac * 100)}%"></i></div>` : ''}</div>
    <span class="num">${esc(num)}</span></li>`;
}

async function renderWrapped() {
  const days = wrDays;
  $('wrRange').innerHTML = WR_RANGES.map(([d, t]) => `<button data-days="${d}" class="${d === wrDays ? 'on' : ''}">${t}</button>`).join('');
  $('wrBody').innerHTML = '<div class="wr-empty"><span class="spin"></span></div>';
  let st;
  try { st = await api('/api/stats?days=' + days); } catch (e) { if (days === wrDays) $('wrBody').innerHTML = `<div class="wr-empty">${esc(e.message)}</div>`; return; }
  if (days !== wrDays) return;   // another range was picked while this one loaded
  const rangeName = WR_RANGES.find(r => r[0] === days)[1].toLowerCase();
  if (!st.totalMinutes && !st.plays) {
    $('wrBody').innerHTML = `<div class="wr-empty">Nothing yet for ${rangeName}. Play some music and your stats will build up here.</div>`;
    return;
  }
  const hrs = st.totalMinutes / 60;
  const unit = st.overTime.unit, pts = st.overTime.points.map(p => ({ ...p, v: p.minutes, d: new Date(p.date + 'T00:00') }));
  const dateLabel = d => unit === 'month' ? d.toLocaleDateString([], { month: 'short', year: '2-digit' })
    : d.toLocaleDateString([], { month: 'short', day: 'numeric' });
  const tipDate = d => unit === 'week' ? `Week of ${dateLabel(d)}` : unit === 'month' ? d.toLocaleDateString([], { month: 'long', year: 'numeric' })
    : d.toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' });
  const hourName = h => new Date(2000, 0, 1, h).toLocaleTimeString([], { hour: 'numeric' });
  const hours = st.byHour.map((v, h) => ({ v, h }));
  const maxA = Math.max(1, ...st.topArtists.map(a => a.minutes)), maxS = Math.max(1, ...st.topSongs.map(x => x.plays));

  $('wrBody').innerHTML = `
    <div class="wr-hero"><span class="v">${hrs >= 2 ? (Math.round(hrs * 10) / 10).toLocaleString() : st.totalMinutes.toLocaleString()}</span>
      <span class="l">${hrs >= 2 ? 'hours' : 'minutes'} of music · ${rangeName}</span></div>
    <div class="wr-tiles">
      <div class="wr-tile"><div class="v">${st.plays.toLocaleString()}</div><div class="l">songs played</div></div>
      <div class="wr-tile"><div class="v">${st.artists.toLocaleString()}</div><div class="l">different artists</div></div>
      <div class="wr-tile"><div class="v">${st.streak.current} ${st.streak.current === 1 ? 'day' : 'days'}</div><div class="l">current streak</div></div>
      <div class="wr-tile"><div class="v">${st.streak.longest} ${st.streak.longest === 1 ? 'day' : 'days'}</div><div class="l">longest streak (all time)</div></div>
    </div>
    <div class="wr-grid">
      <div class="wr-card wr-chart"><h3>Minutes listened</h3><div class="sub">Per ${unit}</div>
        ${columnChart(pts, { labelEvery: Math.ceil(pts.length / 6), label: p => dateLabel(p.d), tip: p => `${tipDate(p.d)} · ${fmtMins(p.v)}` })}
        ${tableOf(pts.map(p => [tipDate(p.d), p.v]), [unit[0].toUpperCase() + unit.slice(1), 'Minutes'])}
        <div class="wr-tip"></div></div>
      <div class="wr-card wr-chart"><h3>When you listen</h3><div class="sub">Minutes by hour of the day</div>
        ${columnChart(hours, { labelEvery: 6, label: p => hourName(p.h), tip: p => `${hourName(p.h)}–${hourName((p.h + 1) % 24)} · ${fmtMins(p.v)}` })}
        ${tableOf(hours.map(p => [hourName(p.h), p.v]), ['Hour', 'Minutes'])}
        <div class="wr-tip"></div></div>
      <div class="wr-card"><h3>Top artists</h3><div class="sub">By time listened</div>
        <ul class="wr-list round">${st.topArtists.map((a, i) => listItem(i + 1, a.image, a.name, `${a.plays} plays`, fmtMins(a.minutes), a.minutes / maxA)).join('')}</ul></div>
      <div class="wr-card"><div class="wr-card-head"><div><h3>Top songs</h3><div class="sub">By plays</div></div>
          <button class="btn small" id="wrSavePl" title="Saves your 50 most played songs for ${esc(rangeName)} as a playlist. Saving again updates it.">${icon('plus')} Save as playlist</button></div>
        <ul class="wr-list">${st.topSongs.map((x, i) => listItem(i + 1, x.image, x.title, x.artist, `${x.plays} ${x.plays === 1 ? 'play' : 'plays'}`, x.plays / maxS)).join('')}</ul></div>
    </div>
    <div class="wr-card"><h3>Songs you skip</h3><div class="sub">Skipped within 30 seconds, at least twice</div>
      ${st.mostSkipped.length ? `<ul class="wr-list">${st.mostSkipped.map((x, i) => listItem(i + 1, x.image, x.title, x.artist, `${x.skips} skips`)).join('')}</ul>`
        : '<div class="sub" style="margin:4px 0 6px">Nothing you skip often. Nice.</div>'}</div>
    ${st.since ? `<div class="sub" style="color:var(--dim)">History since ${new Date(st.since * 1000).toLocaleDateString([], { month: 'long', day: 'numeric', year: 'numeric' })}</div>` : ''}`;
}
// Chart tooltips: follow the column you're pointing at.
$('wrBody').addEventListener('mousemove', e => {
  const hit = e.target.closest('.hit'), card = e.target.closest('.wr-card');
  document.querySelectorAll('.wr-tip.show').forEach(t => { if (!card || !card.contains(t)) t.classList.remove('show'); });
  if (!hit || !card) return;
  const tip = card.querySelector('.wr-tip'), cr = card.getBoundingClientRect(), hr = hit.getBoundingClientRect();
  tip.textContent = hit.dataset.tip;
  tip.style.left = (hr.left + hr.width / 2 - cr.left) + 'px';
  tip.style.top = (hr.top - cr.top + 8) + 'px';
  tip.classList.add('show');
});
$('wrBody').addEventListener('mouseleave', () => document.querySelectorAll('.wr-tip.show').forEach(t => t.classList.remove('show')));
// Your top songs for the range as a playlist (saving again updates the same one)
$('wrBody').addEventListener('click', async e => {
  if (!e.target.closest('#wrSavePl')) return;
  try {
    const pl = await api('/api/wrapped/playlist', { days: wrDays });
    await loadLibrary();
    showNotice(`Saved “${pl.name}” (${songs(pl.count)})`, 'Play it', () => { closeWrapped(); playSaved(pl.id, true); });
  } catch (err) { toast(err.message, true); }
});
$('wrRange').addEventListener('click', e => {
  const d = e.target.dataset.days; if (d === undefined) return;
  wrDays = +d; store.set('wrDays', wrDays); renderWrapped();
});
function openWrapped() { listenEnd(false); $('wrapped').hidden = false; viz.update(); renderWrapped(); }   // save the song in progress first
function closeWrapped() { $('wrapped').hidden = true; viz.update(); }
$('statsBtn').onclick = openWrapped;
$('wrClose').onclick = closeWrapped;
$('wrClear').onclick = async () => {
  const r = await ask({ title: 'Clear your listening history?', text: 'This permanently deletes every listen recorded so far. Your playlists and queue are not affected.', ok: 'Clear history', noInput: true });
  if (!r) return;
  await api('/api/listens', undefined, 'DELETE');
  toast('Listening history cleared'); renderWrapped();
};

