// ---------- Beat matching (for crossfades) ----------
// When "Match the beat" is on, each song is analysed once while it's coming up next: its tempo (BPM) and
// where its beats fall. The crossfade then starts on a beat of the ending song, starts the next song on
// its first beat so the two beat in step, and briefly nudges the new song's speed to the old one's
// tempo (pitch stays the same), easing back to normal speed once the old song is gone.
let beatMatch = store.get('beatMatch', false);
const beats = {
  map: Object.fromEntries(Object.entries(store.get('beatMap', {})).filter(([, b]) => !b.bpm || 'a0' in b)),   // videoId -> { bpm, a0/a1 (s: beats near start/end), first, conf }
  busy: new Set(), queue: [], failed: new Set(),   // two songs analysed at a time
  get(id) { return this.map[id]; },
  want(id, force) {
    if ((!beatMatch && !force) || !id || this.map[id] || this.failed.has(id) || this.busy.has(id) || this.queue.includes(id)) return;
    this.queue.push(id); this.next();
  },
  async next() {
    if (this.busy.size >= 2 || !this.queue.length) return;
    const id = this.queue.shift();
    this.busy.add(id); this.next();
    try {
      // In 1 MB pieces: YouTube slows a whole-file download to real-time speed, but serves pieces quickly
      const parts = [];
      let got = 0, size = Infinity;
      while (got < size) {
        const r = await fetch(audioUrl(id), { headers: { Range: `bytes=${got}-${got + 1048575}` } });
        if (!r.ok) throw new Error('HTTP ' + r.status);
        const buf = await r.arrayBuffer();
        if (!buf.byteLength) break;
        parts.push(new Uint8Array(buf)); got += buf.byteLength;
        const total = /\/(\d+)/.exec(r.headers.get('Content-Range') || '');
        size = r.status === 206 && total ? +total[1] : got;   // no range support: that was the whole file
        if (got > 40e6) throw new Error('too big');
      }
      const data = new Uint8Array(got); let at = 0;
      for (const part of parts) { data.set(part, at); at += part.length; }
      const ctx = new OfflineAudioContext(1, 1, 22050);
      const audio = await ctx.decodeAudioData(data.buffer);
      this.map[id] = analyseBeats(audio) || { conf: 0 };   // conf 0: no steady beat (ambient, live...), plain crossfade
      const keys = Object.keys(this.map);
      if (keys.length > 500) keys.slice(0, keys.length - 500).forEach(k => delete this.map[k]);
      store.set('beatMap', this.map);
    } catch (e) { this.failed.add(id); logError(`beat analysis ${id}: ${e.message || e}`); }
    this.busy.delete(id); this.next();
  },
};
// Tempo and beat positions from the decoded song: an onset curve (how sharply the sound gets louder,
// bass weighted), its autocorrelation for the tempo (70-180 BPM, leaning to ~120 to avoid half/double
// mistakes), then the beat offset that lines up best with the onsets.
function analyseBeats(audio) {
  const sr = audio.sampleRate, ch = audio.numberOfChannels, len = audio.length;
  const hop = Math.round(sr * 0.01), fps = sr / hop, frames = Math.floor(len / hop);   // ~10 ms frames
  if (frames < 30 * fps) return null;   // under 30 s
  const chans = Array.from({ length: ch }, (_, c) => audio.getChannelData(c));
  const env = new Float32Array(frames), loud = new Float32Array(frames);
  let lp = 0, prev = 0;
  const a = 1 - Math.exp(-2 * Math.PI * 150 / sr);   // one-pole low-pass at 150 Hz: kick drums and bass
  for (let f = 0; f < frames; f++) {
    let eAll = 0, eLow = 0;
    for (let i = f * hop, end = i + hop; i < end; i++) {
      let x = 0; for (let c = 0; c < ch; c++) x += chans[c][i]; x /= ch;
      lp += a * (x - lp);
      eAll += x * x; eLow += lp * lp;
    }
    const e = Math.log1p(1000 * (eAll + 3 * eLow) / hop);
    env[f] = Math.max(0, e - prev); prev = e;
    loud[f] = eAll / hop;
  }
  // Tempo from the middle of the song (intros and outros are often beatless)
  const from = Math.floor(frames * 0.2), to = Math.min(frames, from + Math.round(60 * fps));   // up to 60 s
  let mean = 0; for (let f = from; f < to; f++) mean += env[f]; mean /= (to - from);
  const minLag = Math.round(60 * fps / 180), maxLag = Math.round(60 * fps / 70);   // in frames
  const score = new Float32Array(maxLag + 2);
  let best = 0, bestLag = 0, total = 0;
  for (let lag = minLag; lag <= maxLag + 1; lag++) {
    let acc = 0;
    for (let f = from; f + lag < to; f++) acc += (env[f] - mean) * (env[f + lag] - mean);
    acc /= (to - from - lag);
    score[lag] = acc;
    if (lag > maxLag) continue;
    const bpm = 60 * fps / lag, w = Math.exp(-0.5 * Math.pow(Math.log2(bpm / 120) / 0.9, 2));   // prefer ~120 BPM
    total += Math.max(0, acc);
    if (acc * w > best) { best = acc * w; bestLag = lag; }
  }
  if (!bestLag || best <= 0) return null;
  // Sub-frame precision: fit a parabola through the peak
  const y0 = score[bestLag - 1] || 0, y1 = score[bestLag], y2 = score[bestLag + 1] || 0;
  const shift = (y0 - 2 * y1 + y2) ? 0.5 * (y0 - y2) / (y0 - 2 * y1 + y2) : 0;
  let period = bestLag + Math.max(-0.5, Math.min(0.5, shift));   // frames per beat
  // Sharper: the gap across 4 and then 8 beats is measured just as finely, so it's 4-8x more precise
  const ac = lag => { let acc = 0; for (let f = from; f + lag < to; f++) acc += (env[f] - mean) * (env[f + lag] - mean); return acc; };
  for (const m of [4, 8]) {
    const c = Math.round(m * period);
    let bl = c, bv = -Infinity;
    for (let L = c - m; L <= c + m; L++) { const v = ac(L); if (v > bv) { bv = v; bl = L; } }
    const v0 = ac(bl - 1), v2 = ac(bl + 1), den = v0 - 2 * bv + v2;
    const refined = (bl + (den ? Math.max(-0.5, Math.min(0.5, 0.5 * (v0 - v2) / den)) : 0)) / m;
    if (Math.abs(refined / period - 1) < 0.02) period = refined;
  }
  const conf = Math.max(0, score[bestLag]) / (total / (maxLag - minLag + 1) || 1);   // how much the beat stands out
  // Where the beats fall, measured near the start and near the end of the song (where crossfades happen),
  // so a tiny tempo error can't add up over a whole song. Each: the offset whose comb of beats catches
  // the most onset energy.
  const comb = (lo, hi, period) => {
    lo = Math.max(0, Math.floor(lo)); hi = Math.min(frames, Math.floor(hi));
    let bestPh = 0, bestSum = -1;
    for (let ph = 0; ph < Math.ceil(period); ph += 0.25) {   // quarter-frame steps
      let sum = 0;
      for (let t = lo + ph; t < hi; t += period) { const i = Math.round(t); sum += env[i] + 0.5 * ((env[i - 1] || 0) + (env[i + 1] || 0)); }
      if (sum > bestSum) { bestSum = sum; bestPh = ph; }
    }
    return lo + bestPh;
  };
  let peak = 0; for (let f = from; f < to; f++) peak = Math.max(peak, loud[f]);
  let startF = 0; while (startF < frames && loud[startF] < peak * 0.05) startF++;   // skip silence and quiet intros
  let endF = frames - 1; while (endF > startF && loud[endF] < peak * 0.05) endF--;
  // The two anchors pin the tempo down precisely (when the song keeps a steady tempo): measure, refine the
  // tempo from how many beats lie between them, and measure again with the better tempo.
  let p = period, a0 = 0, a1 = 0;
  for (let pass = 0; pass < 3; pass++) {
    a0 = comb(startF, startF + 20 * fps, p); a1 = comb(Math.max(startF, endF - 25 * fps), endF, p);
    const n = Math.round((a1 - a0) / p), refined = n > 16 ? (a1 - a0) / n : p;
    if (Math.abs(refined / period - 1) > 0.01) break;   // the tempo changes during the song: keep the first estimate
    p = refined;
  }
  return { bpm: +(60 * fps / p).toFixed(3), a0: +(a0 / fps).toFixed(3), a1: +(a1 / fps).toFixed(3),
           first: +(a0 / fps).toFixed(3), conf: +conf.toFixed(2) };
}
// The next beat at or after song time t (seconds), counted from whichever measured beat is closer
const beatAfter = (b, t) => {
  const p = 60 / b.bpm, a = Math.abs(t - b.a0) < Math.abs(t - b.a1) ? b.a0 : b.a1;
  return a + Math.ceil((t - a) / p - 1e-6) * p;
};

