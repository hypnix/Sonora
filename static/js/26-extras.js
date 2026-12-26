// ---------- DJ order ----------
// Rearranges the next 40 songs so the tempo flows from song to song like a DJ set (no jumping from 80 to
// 140 BPM), starting from the song playing now. Half and double time count as a match. Each song's tempo is
// worked out once (the same analysis as Match the beat) and remembered. Songs without a steady beat go last.
let djBusy = false;
const tempoGap = (a, b) => Math.min(...[1, 2, 0.5].map(k => Math.abs(Math.log(a * k / b))));
async function djOrder() {
  if (djBusy) return toast('DJ order is already working on it…');
  const N = 40, block = queue.slice(idx + 1, idx + 1 + N);
  if (block.length < 3) return toast('Add a few more songs to the queue first');
  djBusy = true;
  const known = () => block.filter(t => t.video && beats.get(t.video.videoId)).length;
  try {
    toast(`DJ order: finding the tempo of ${block.length} songs…`);
    for (let i = 0; i < block.length; i += 4) await Promise.all(block.slice(i, i + 4).map(t => resolve(t)));
    [queue[idx], ...block].forEach(t => t?.video && beats.want(t.video.videoId, true));
    const t0 = Date.now(); let shown = 0;
    while (Date.now() - t0 < 240000 && block.some(t => t.video && !beats.get(t.video.videoId) && !beats.failed.has(t.video.videoId))) {
      await new Promise(r => setTimeout(r, 700));
      const k = known();
      if (k - shown >= 8) { shown = k; toast(`DJ order: ${k} of ${block.length} songs ready…`); }
    }
    const bpmOf = t => { const b = t?.video && beats.get(t.video.videoId); return b?.bpm && b.conf >= 1.3 ? b.bpm : 0; };
    const withTempo = block.filter(bpmOf), without = block.filter(t => !bpmOf(t));
    // Greedy path: always the closest tempo next, starting from the song playing now...
    let at = bpmOf(queue[idx]) || (withTempo.length ? withTempo.map(bpmOf).sort((a, b) => a - b)[withTempo.length >> 1] : 0);
    const left = withTempo.slice(), path = [];
    while (left.length) {
      let bi = 0; left.forEach((t, i) => { if (tempoGap(at, bpmOf(t)) < tempoGap(at, bpmOf(left[bi]))) bi = i; });
      const [t] = left.splice(bi, 1); path.push(t); at = bpmOf(t);
    }
    // ...then untangle: reverse any stretch that makes the total tempo change smaller (2-opt)
    const start = bpmOf(queue[idx]) || (path[0] ? bpmOf(path[0]) : 0);
    const gapAt = (i, j) => tempoGap(i < 0 ? start : bpmOf(path[i]), bpmOf(path[j]));
    for (let pass = 0, better = true; better && pass < 20; pass++) {
      better = false;
      for (let i = 0; i < path.length - 1; i++) for (let j = i + 1; j < path.length; j++) {
        const before = gapAt(i - 1, i) + (j + 1 < path.length ? gapAt(j, j + 1) : 0);
        const after = tempoGap(i - 1 < 0 ? start : bpmOf(path[i - 1]), bpmOf(path[j])) + (j + 1 < path.length ? tempoGap(bpmOf(path[i]), bpmOf(path[j + 1])) : 0);
        if (after < before - 1e-9) { path.splice(i, j - i + 1, ...path.slice(i, j + 1).reverse()); better = true; }
      }
    }
    keepUndo('DJ order');
    queue = queue.slice(0, idx + 1).concat(path, without, queue.slice(idx + 1 + N));
    animateQueue(); save(); renderQueue();
    queue.slice(idx + 1, idx + 3).forEach(t => resolve(t)); prefetchAudio();
    const tempos = path.map(bpmOf).map(Math.round);
    toast(path.length ? `DJ order: ${path.length} songs flowing ${tempos[0]} → ${tempos[tempos.length - 1]} BPM` + (without.length ? ` (${without.length} without a steady beat at the end)` : '')
      : 'Couldn’t find a steady beat in these songs', !path.length);
  } catch (e) { toast('DJ order: ' + e.message, true); }
  djBusy = false;
}

// ---------- Mini player ----------
// A small always-on-top window (mini.html) with the cover and controls. In the desktop app it's its own
// window; in a browser it uses picture-in-picture where the browser has it, else a popup.
async function openMini() {
  if (IN_APP) return api('/api/mini', { open: 'toggle' }).catch(e => toast(e.message, true));
  if (window.documentPictureInPicture) {
    if (documentPictureInPicture.window) return documentPictureInPicture.window.close();
    try {
      const pip = await documentPictureInPicture.requestWindow({ width: 380, height: 104 });
      pip.document.body.style.cssText = 'margin:0;background:#0d0e12;overflow:hidden';
      const f = pip.document.createElement('iframe');
      f.src = '/mini.html?pip'; f.style.cssText = 'border:0;width:100vw;height:100vh;display:block';
      pip.document.body.appendChild(f);
      return;
    } catch {}
  }
  window.open('/mini.html', 'sonoraMini', 'popup,width=380,height=104');
}
$('miniBtn').onclick = openMini;

// ---------- Look panel ----------
function renderLook() {
  $('colourChips').innerHTML = [['song', 'Match the song'], ['mine', 'My colours'], ['plain', 'Sonora']]
    .map(([k, t]) => `<button data-colours="${k}" class="${look.colours === k ? 'on' : ''}">${t}</button>`).join('');
  $('swatches').hidden = look.colours !== 'song';
  $('palette').hidden = look.colours !== 'mine';
  renderPalette();
  $('vizChips').innerHTML = [['bars', 'Bars'], ['wave', 'Wave'], ['off', 'Off']]
    .map(([k, t]) => `<button data-viz="${k}" class="${look.viz === k ? 'on' : ''}">${t}</button>`).join('');
  $('vizNote').textContent = videoMode ? 'Shows with Video off. YouTube’s player can’t be listened in on.' : '';
  $('discordSwitch').classList.toggle('on', store.get('discord', false));
  if (store.get('discord', false)) fetch('/api/discord').then(r => r.json()).then(d => {
    $('discordNote').textContent = !d.configured ? 'One-time setup: make an app named Sonora at discord.com/developers/applications and paste its Application ID'
      : d.connected ? 'On: your Discord profile shows the song you’re playing'
      : 'Waiting for Discord. Open the Discord app on this PC';
    $('discordSetup').hidden = d.configured;
  }).catch(() => {});
  else { $('discordNote').textContent = 'Your Discord profile shows the song you’re playing'; $('discordSetup').hidden = true; }
}
$('discordSetup').onsubmit = async e => {
  e.preventDefault();
  try { await api('/api/discord', { clientId: $('discordId').value.trim() }); toast('Saved. Sonora will show up on Discord in a few seconds'); renderLook(); setTimeout(renderLook, 6000); }
  catch (err) { toast(err.message, true); }
};
$('discordSwitch').onclick = () => { store.set('discord', !store.get('discord', false)); pushSettings(); renderLook(); setTimeout(renderLook, 5000); };
// Your own colours: start from a ready-made set or pick each one; the page changes as you pick, and it's saved
function renderPalette() {
  const same = p => Object.keys(p).every(k => p[k].toLowerCase() === palette[k].toLowerCase());
  $('palettePresets').innerHTML = Object.entries(PALETTES).map(([n, p]) =>
    `<button data-preset="${n}" class="${same(p) ? 'on' : ''}" title="${n}" aria-label="${n} colours" style="background:linear-gradient(135deg, ${p.bg} 0 40%, ${p.glow} 40% 68%, ${p.accent} 68%)"></button>`).join('');
  document.querySelectorAll('#palette input[data-colour]').forEach(i => { i.value = palette[i.dataset.colour]; });
  const shown = readablePalette(palette);
  $('paletteNote').hidden = !Object.keys(shown).some(k => shown[k].toLowerCase() !== palette[k].toLowerCase());
}
function setColours(mode) {
  look.colours = mode; store.set('lookColours', mode);
  applyTheme(artOf(queue[idx])); renderLook();
}
$('colourChips').addEventListener('click', e => { const k = e.target.dataset.colours; if (k) setColours(k); });
$('palettePresets').addEventListener('click', e => {
  const p = PALETTES[e.target.dataset.preset]; if (!p) return;
  palette = { ...p }; store.set('palette', palette); applyPalette(); renderPalette();
});
$('palette').addEventListener('input', e => {
  const k = e.target.dataset.colour; if (!k || !isHex(e.target.value)) return;
  palette = { ...palette, [k]: e.target.value }; store.set('palette', palette); applyPalette(); renderPalette();
});
$('vizChips').addEventListener('click', e => {
  const k = e.target.dataset.viz; if (!k) return;
  look.viz = k; store.set('lookViz', k); renderLook(); viz.update();
});
$('lookBtn').onclick = e => { e.stopPropagation(); $('eqPanel').hidden = true; $('lookPanel').hidden = !$('lookPanel').hidden; if (!$('lookPanel').hidden) renderLook(); };
document.addEventListener('click', e => {
  if (!e.composedPath().some(n => n.id === 'lookPanel' || n.id === 'lookBtn')) $('lookPanel').hidden = true;
});

renderLibrary();
render();
loadState();
loadLibrary().then(() => {   // bring back the playlist that was open before the refresh
  if (!savedPl || plOpen) return;
  if (savedPl.kind === 'link') openLink(savedPl.key); else openPl(savedPl.kind, savedPl.key);
  if (plOpen) { plMin = !!savedPl.min; renderNowPlaying(); }
});
