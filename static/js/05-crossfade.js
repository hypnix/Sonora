// ---------- Crossfade (audio-only) ----------
// Near the end of a song, the spare player (already buffering the next song) starts playing and the
// two fade across each other. Uses an equal-power curve so the volume doesn't dip in the middle.
let crossfadeSec = store.get('crossfade', 6);
let xf = null;   // { from, to, t0, dur, timer } while a crossfade is running
let beatPlan = null;   // { timer } while waiting for the beat a beat-matched crossfade starts on
function cancelBeatPlan() { if (beatPlan) { clearTimeout(beatPlan.timer); beatPlan = null; } }
function maybeCrossfade() {
  if (!crossfadeSec || videoMode || videoFallback || xf || beatPlan || !playing || repeat === 'one' || sleep.afterSong) return;
  const d = audioEl.duration, c = audioEl.currentTime;
  if (!isFinite(d) || d < crossfadeSec * 2 + 10) return;   // skip very short tracks
  const n = nextIndex();
  const t = queue[n], cur = queue[idx];
  const ready = () => t?.video && spareEl.getAttribute('src') === audioUrl(t.video.videoId) && spareEl.readyState >= 3;
  // Beat-matched: both songs analysed with a clear beat. Plan the start on a beat a few seconds ahead.
  const bo = beatMatch && cur?.video && beats.get(cur.video.videoId), bi = beatMatch && t?.video && beats.get(t.video.videoId);
  if (bo?.conf >= 1.3 && bi?.conf >= 1.3) {
    if (d - c > crossfadeSec + 4 || !ready()) return;
    // Tempo: match the new song to the old one when they're close (also half or double time)
    let rate = 0;
    for (const r of [bo.bpm / bi.bpm, bo.bpm / (bi.bpm * 2), (bo.bpm * 2) / bi.bpm]) if (r > 0.93 && r < 1.07) { rate = r; break; }
    // Whole bars of 4 beats. Tempos too far apart to match: start on the beat, overlap at most 2 bars so they don't clash
    const beat = 60 / bo.bpm;
    let nBeats = Math.max(4, Math.round(crossfadeSec / beat / 4) * 4);
    if (!rate) nBeats = Math.min(nBeats, 8);
    const fade = nBeats * beat;
    let start = beatAfter(bo, d - fade - 0.3);
    while (start + fade > d - 0.2) start -= 4 * beat;   // finish before the song ends
    if (start - c < 0.25) start = beatAfter(bo, c + 0.25);
    const wait = (start - c) / (audioEl.playbackRate || 1);
    beatPlan = { timer: setTimeout(() => { beatPlan = null; startCrossfade(n, { start, fade, rate: rate || 1, lock: !!rate, first: bi.first }); }, Math.max(0, wait * 1000 - 120)) };
    return;
  }
  if (d - c > crossfadeSec || !ready()) return;
  startCrossfade(n);
}
// opts (beat-matched): the old song's beat it starts on, fade length, tempo rate and the new song's first beat
function startCrossfade(n, opts) {
  const t = queue[n];
  if (xf || !playing || videoMode || !t?.video || spareEl.getAttribute('src') !== audioUrl(t.video.videoId) || spareEl.readyState < 3) return;
  const from = audioEl, to = spareEl;
  [audioEl, spareEl] = [to, from];          // the new song becomes the active player
  fadeLevel.set(to, 0); applyElVolume(to); to.muted = from.muted;
  let dur = crossfadeSec * 1000;
  to.preservesPitch = true;
  if (opts) {
    // Start the new song so its first beat lands on the old song's planned beat
    const lead = Math.max(0, opts.start - from.currentTime);
    to.playbackRate = opts.rate;
    to.currentTime = Math.max(0, opts.first - lead * opts.rate);
    dur = opts.fade * 1000;
  } else { to.playbackRate = 1; to.currentTime = 0; }
  to.play().catch(() => {});
  loadedKey = keyOf(t);
  // Timers rather than animation frames: frames pause in background tabs, timers keep running while audio plays.
  xf = { from, to, t0: performance.now(), dur, timer: setInterval(stepCrossfade, 50), beat: opts };
  songFinished(true);
  idx = n; queueEnded = false; animateQueue(); save(); render();
  songStarted(t);
  queue.slice(n + 1, n + 3).forEach(x => resolve(x));
}
function stepCrossfade() {
  if (!xf) return;
  const k = Math.min(1, (performance.now() - xf.t0) / xf.dur);
  const b = xf.beat;
  if (b?.lock && !xf.from.paused && xf.from.currentTime >= b.start) {   // nudge the speed so its beats stay on the old song's
    const want = b.first + (xf.from.currentTime - b.start) * b.rate, err = xf.to.currentTime - want;
    if (Math.abs(err) > 0.3) xf.beat = null;   // too far out (e.g. a stall): just fade
    else if (Math.abs(err) > 0.015 && k < 0.2 && (b.jumps = (b.jumps || 0) + 1) <= 3 && !xf.to.seeking) {
      xf.to.currentTime = want + 0.03;   // starting takes a moment: jump into step while it's still nearly silent
    } else xf.to.playbackRate = b.rate * Math.max(0.96, Math.min(1.04, 1 - err * 1.5));
  }
  fadeLevel.set(xf.to, Math.sin(k * Math.PI / 2)); fadeLevel.set(xf.from, Math.cos(k * Math.PI / 2));
  applyElVolume(xf.to); applyElVolume(xf.from);
  if (k >= 1) finishCrossfade();
}
// Ends a crossfade (also called early if you skip, pause or seek): stop the old song, full volume on the new one.
function finishCrossfade() {
  cancelBeatPlan();
  if (!xf) return;
  const { from, to, timer } = xf;
  clearInterval(timer); xf = null;
  clearAudio(from);
  if (to.playbackRate !== 1) {   // ease back to normal speed over ~6 s (the pitch never changes)
    const el = to, r0 = to.playbackRate, t0 = performance.now();
    const ease = setInterval(() => {
      const k = Math.min(1, (performance.now() - t0) / 6000);
      if (el !== audioEl) { el.playbackRate = 1; return clearInterval(ease); }
      el.playbackRate = r0 + (1 - r0) * k;
      if (k >= 1) clearInterval(ease);
    }, 100);
  }
  fadeLevel.set(from, 1); fadeLevel.set(to, 1); applyElVolume(from); applyElVolume(to);
  prefetchAudio();   // the spare player is free again: buffer the song after this one
}
function renderCrossfade() {
  $('xfRange').value = crossfadeSec; setFill($('xfRange'), crossfadeSec / 12 * 100);
  $('xfLabel').textContent = crossfadeSec ? `· ${crossfadeSec} s` : '· off';
  $('beatSwitch').classList.toggle('on', beatMatch);
  const b = queue[idx]?.video && beats.get(queue[idx].video.videoId);
  $('beatNote').textContent = !crossfadeSec ? 'Turn on crossfade above to use this'
    : beatMatch && b?.bpm && b.conf >= 1.3 ? `On · this song: ${Math.round(b.bpm)} BPM`
    : 'Crossfades line up on the beat and match tempo, like a DJ mix';
}
$('beatSwitch').onclick = () => {
  beatMatch = !beatMatch; store.set('beatMatch', beatMatch); renderCrossfade();
  if (beatMatch) { beats.want(queue[idx]?.video?.videoId); beats.want(queue[idx + 1]?.video?.videoId); }
};
$('xfRange').addEventListener('input', e => { crossfadeSec = +e.target.value; store.set('crossfade', crossfadeSec); renderCrossfade(); });

// A song finished on its own: replay it when repeating one song, otherwise move on.
function songEnded() {
  songFinished(true);
  if (sleep.afterSong) return sleepAfterSong();
  if (repeat === 'one' && queue[idx]) { eng.seek(0); eng.play(); songStarted(queue[idx]); return; }
  next();
}

function setPlaying(on) {
  if (on) { queueEnded = false; misses = 0; eng.videoStart = 0; }
  if (playing === on) return;
  playing = on;
  viz.update();
  renderPlayIcon();
  if (!on) savePos();
  if ('mediaSession' in navigator) navigator.mediaSession.playbackState = playing ? 'playing' : 'paused';
  renderQueue();
}

