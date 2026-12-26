// ---------- Sleep timer (in the Audio adjuster) ----------
// Stops the music after a while (fading out over the last seconds), or when the song playing now ends.
// Goes by the clock, so the PC going to sleep doesn't put it off. Closing Sonora forgets it.
var sleep = { at: 0, afterSong: false };
const SLEEP_FADE = 8;   // seconds
const SLEEP_CHOICES = [[0, 'Off'], [15, '15 min'], [30, '30 min'], [45, '45 min'], [60, '1 hour'], ['song', 'After this song']];
function setSleep(choice) {
  sleep.afterSong = choice === 'song';
  sleep.at = choice > 0 ? Date.now() + choice * 60000 : 0;
  if (sleep.afterSong) cancelBeatPlan();
  fadeForSleep(1); renderSleep(choice);
  toast(sleep.afterSong ? 'Music stops after this song' : sleep.at ? `Music stops in ${choice} minutes` : 'Sleep timer off');
}
function renderSleep(choice = sleep.afterSong ? 'song' : sleep.at ? undefined : 0) {
  if (choice !== undefined) $('sleepChips').innerHTML = SLEEP_CHOICES.map(([k, label]) => `<button data-sleep="${k}" class="${k === choice ? 'on' : ''}">${label}</button>`).join('');
  const left = Math.max(0, sleep.at - Date.now());
  const text = sleep.afterSong ? 'The music stops after this song' : sleep.at ? `The music stops in ${left > 60000 ? Math.ceil(left / 60000) + ' min' : 'less than a minute'}` : '';
  $('sleepNote').textContent = text || 'Fades the music out and pauses it';
  $('sleepBtn').hidden = !text; $('sleepBtn').title = $('sleepBtn').ariaLabel = `Sleep timer: ${text.charAt(0).toLowerCase() + text.slice(1)}. Click to change`;
}
function fadeForSleep(level) {
  if (sleepLevel === level) return;
  sleepLevel = level; applyVolume();
}
setInterval(() => {
  if (!sleep.at) return;
  const left = (sleep.at - Date.now()) / 1000;
  if (left <= 0) {
    sleep.at = 0;
    if (playing) eng.pause();
    setTimeout(() => fadeForSleep(1), 300);   // (after the pause, so the music doesn't jump back up)
    return renderSleep(0);
  }
  if (left < SLEEP_FADE && playing) fadeForSleep(Math.max(0, left / SLEEP_FADE));
  if (!document.hidden) renderSleep();
}, 250);
// The song ended with "After this song" on: stop here, with the next song ready for when you press Play.
function sleepAfterSong() {
  sleep.afterSong = false; renderSleep(0);
  const n = nextIndex();
  stopPlayback();
  if (n < 0) { queueEnded = true; return render(); }
  idx = n; save(); render();
  if (queue[idx].video) eng.cue(queue[idx]); else resolve(queue[idx]).then(renderNowPlaying);
}
$('sleepChips').addEventListener('click', e => { const k = e.target.dataset.sleep; if (k) setSleep(k === 'song' ? k : +k); });
$('sleepBtn').onclick = e => { e.stopPropagation(); $('lookPanel').hidden = true; if ($('eqPanel').hidden) $('eqBtn').click(); $('sleepChips').scrollIntoView({ block: 'nearest' }); };
renderSleep();
