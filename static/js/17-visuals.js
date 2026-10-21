// ---------- Song colours ----------
// Reads the cover art's pixels (Spotify and YouTube images allow this), picks its most vivid colour
// as the accent and a second colour for the background glow, then nudges them so text stays readable.
const themeCache = new Map();
function rgbToHsl(r, g, b) {
  r /= 255; g /= 255; b /= 255;
  const max = Math.max(r, g, b), min = Math.min(r, g, b), l = (max + min) / 2;
  if (max === min) return [0, 0, l];
  const d = max - min, sat = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  const h = max === r ? (g - b) / d + (g < b ? 6 : 0) : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [h * 60, sat, l];
}
const hsl = (h, s, l) => `hsl(${Math.round(h)} ${Math.round(s * 100)}% ${Math.round(l * 100)}%)`;
function extractTheme(url) {
  if (themeCache.has(url)) return themeCache.get(url);
  const p = new Promise((res, rej) => {
    const img = new Image(); img.crossOrigin = 'anonymous';
    img.onload = () => {
      try {
        const c = document.createElement('canvas'); c.width = c.height = 48;
        const g = c.getContext('2d', { willReadFrequently: true }); g.drawImage(img, 0, 0, 48, 48);
        const px = g.getImageData(0, 0, 48, 48).data, buckets = new Map();
        for (let i = 0; i < px.length; i += 4) {
          const [h, sat, l] = rgbToHsl(px[i], px[i + 1], px[i + 2]);
          if (l < 0.08 || l > 0.95) continue;
          const key = Math.round(h / 15) % 24, b = buckets.get(key) || { n: 0, h: 0, s: 0, l: 0, score: 0 };
          b.n++; b.h += h; b.s += sat; b.l += l;
          b.score += 0.15 + sat * (1 - Math.abs(l - 0.5));   // favour vivid, mid-bright pixels
          buckets.set(key, b);
        }
        const ranked = [...buckets.values()].map(b => ({ h: b.h / b.n, s: b.s / b.n, l: b.l / b.n, score: b.score }))
          .sort((a, b) => b.score - a.score);
        const main = ranked[0];
        if (!main || main.s < 0.12) return res({ accent: '#d9dde6', tint: '#20232b', tint2: '#2a2e38', grey: true });
        const hueGap = (a, b) => Math.min(Math.abs(a - b), 360 - Math.abs(a - b));
        const second = ranked.find(b => b !== main && b.s > 0.12 && hueGap(b.h, main.h) > 35) || main;
        res({
          accent: hsl(main.h, Math.min(0.9, Math.max(0.55, main.s)), 0.62),   // bright enough on dark panels
          tint: hsl(main.h, Math.min(0.55, main.s), 0.2),
          tint2: hsl(second.h, Math.min(0.65, second.s), 0.32),
        });
      } catch (e) { rej(e); }
    };
    img.onerror = rej;
    img.src = url;
  });
  themeCache.set(url, p);
  p.catch(() => themeCache.delete(url));
  return p;
}
let themeFor = null;
async function applyTheme(art) {
  const root = document.documentElement.style;
  const reset = () => { ['--tint', '--tint2', '--accent', '--accent-ink'].forEach(v => root.removeProperty(v)); document.body.classList.remove('tinted'); $('swatches').innerHTML = ''; };
  themeFor = art;
  if (!look.tint || !art) return reset();
  try {
    const t = await extractTheme(art);
    if (themeFor !== art || !look.tint) return;
    root.setProperty('--tint', t.tint); root.setProperty('--tint2', t.tint2);
    root.setProperty('--accent', t.accent); root.setProperty('--accent-ink', '#0b0c10');
    document.body.classList.add('tinted');
    $('swatches').innerHTML = [t.accent, t.tint2, t.tint].map(c => `<span style="background:${c}"></span>`).join('');
  } catch { reset(); }
}

// ---------- Visualizer ----------
// Draws from the audio you're hearing (audio-only mode). YouTube's video player can't be listened
// to, so with Video on the visualizer steps aside.
const viz = {
  get canvas() { return fsOpen ? $('fsViz') : $('viz'); },
  get art() { return fsOpen ? $('fsArt') : $('heroArt'); },
  raf: 0, levels: null, peak: 0,
  enabled() { return look.viz !== 'off' && !videoMode && !!queue[idx]; },
  update() {
    $('viz').hidden = !this.enabled();
    const run = this.enabled() && playing && !document.hidden;
    if (run && !this.raf) { fx.resume(); this.raf = requestAnimationFrame(t => this.frame(t)); }
    if (!run && this.raf) { cancelAnimationFrame(this.raf); this.raf = 0; $('heroArt').style.transform = $('fsArt').style.transform = ''; }
    $('fsViz').hidden = !this.enabled();
  },
  frame() {
    this.raf = requestAnimationFrame(t => this.frame(t));
    const an = fx.analyser; if (!an) return;
    const c = this.canvas, dpr = Math.min(2, devicePixelRatio || 1);
    const w = c.clientWidth, h = c.clientHeight;
    if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) { c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); }
    const g = c.getContext('2d'); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
    // Accent colour, solid at the top fading out toward the bottom (read each frame so it follows the fade between songs)
    const rgb = (getComputedStyle(document.documentElement).getPropertyValue('--accent').match(/[\d.]+/g) || [30, 215, 96]).slice(0, 3).join(',');
    const grad = g.createLinearGradient(0, h, 0, 0);
    grad.addColorStop(0, `rgba(${rgb},0.05)`); grad.addColorStop(0.6, `rgba(${rgb},0.55)`); grad.addColorStop(1, `rgba(${rgb},0.95)`);
    g.fillStyle = grad; g.strokeStyle = `rgba(${rgb},0.9)`;

    if (look.viz === 'wave') {
      const buf = this.wave || (this.wave = new Uint8Array(an.fftSize)); an.getByteTimeDomainData(buf);
      g.lineWidth = 3; g.lineJoin = 'round'; g.beginPath();
      for (let i = 0; i < buf.length; i += 4) { const x = i / (buf.length - 1) * w, y = h * 0.55 + (buf[i] - 128) / 128 * h * 0.4; i ? g.lineTo(x, y) : g.moveTo(x, y); }
      g.stroke();
    } else {
      // Bars: log-spaced bands from 40 Hz to 16 kHz so bass and treble both get room.
      const freq = this.freq || (this.freq = new Uint8Array(an.frequencyBinCount)); an.getByteFrequencyData(freq);
      const n = Math.max(24, Math.min(72, Math.floor(w / 12))), hzPerBin = fx.ctx.sampleRate / an.fftSize;
      if (!this.levels || this.levels.length !== n) this.levels = new Float32Array(n);
      const gap = 3, bw = (w - gap * (n - 1)) / n;
      for (let i = 0; i < n; i++) {
        const lo = Math.floor(40 * Math.pow(400, i / n) / hzPerBin), hi = Math.max(lo + 1, Math.floor(40 * Math.pow(400, (i + 1) / n) / hzPerBin));
        let v = 0; for (let k = lo; k < hi && k < freq.length; k++) v = Math.max(v, freq[k]);
        v = Math.pow(v / 255, 1.6);
        this.levels[i] = Math.max(v, this.levels[i] * 0.9);   // quick rise, gentle fall
        const bh = Math.max(2, this.levels[i] * h * 0.95), x = i * (bw + gap);
        g.beginPath(); g.roundRect ? g.roundRect(x, h - bh, bw, bh, [3, 3, 0, 0]) : g.rect(x, h - bh, bw, bh); g.fill();
      }
    }
    // The cover gently pulses with the bass
    const freq = this.freq || (this.freq = new Uint8Array(an.frequencyBinCount));
    if (look.viz === 'wave') an.getByteFrequencyData(freq);
    let bass = 0; for (let k = 1; k < 8; k++) bass += freq[k]; bass /= 7 * 255;
    this.peak = Math.max(bass, this.peak * 0.92);
    this.art.style.transform = `scale(${1 + this.peak * (fsOpen ? 0.02 : 0.035)})`;
  },
};
document.addEventListener('visibilitychange', () => viz.update());

