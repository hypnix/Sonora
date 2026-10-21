// Sonora's server only answers its own windows: every request to /api/ carries Sonora's key. A window gets the key
// when Sonora opens it (in the part of the address after "#", which is never sent anywhere) and keeps it in this
// browser's storage, so it stays connected. A tab without it shows a "Connect" button instead of a broken player.
(() => {
  const KEY = 'sonoraToken';
  const m = location.hash.match(/(?:^#|&)token=([\w-]+)/);
  if (m) {
    try { localStorage.setItem(KEY, m[1]); } catch {}
    history.replaceState(null, '', location.pathname + location.search);   // don't leave the key in the address bar
  }
  let token = '';
  try { token = localStorage.getItem(KEY) || ''; } catch {}

  const isApi = u => {
    try { const x = new URL(u, location.href); return x.origin === location.origin && x.pathname.startsWith('/api/'); }
    catch { return false; }
  };
  const withKey = u => {
    if (!isApi(u)) return u;
    const x = new URL(u, location.href);
    x.searchParams.set('t', token);
    return x.pathname + x.search;
  };
  window.sonoraUrl = withKey;   // for addresses the page hands to the browser itself, like an <audio> source

  const realFetch = window.fetch.bind(window);
  window.fetch = (input, init) => realFetch(typeof input === 'string' ? withKey(input) : input, init).then(r => {
    if (r.status === 401 && typeof input === 'string' && isApi(input)) showConnect();   // the key changed meanwhile
    return r;
  });
  const realOpen = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url, ...rest) { return realOpen.call(this, method, withKey(url), ...rest); };
  if (navigator.sendBeacon) {
    const realBeacon = navigator.sendBeacon.bind(navigator);
    navigator.sendBeacon = (url, data) => realBeacon(withKey(url), data);
  }
  if (window.EventSource) {
    const RealES = window.EventSource;
    window.EventSource = function (url, opts) { return new RealES(withKey(url), opts); };
    window.EventSource.prototype = RealES.prototype;
  }

  // Connected? (A quick check before the player starts, so it never runs half-working.)
  let ok = false;
  try {
    const x = new XMLHttpRequest();
    x.open('GET', '/api/ping', false);
    x.send();
    ok = x.status === 200;
  } catch {}
  window.SONORA_CONNECTED = ok;

  function showConnect() {   // (also when the key stops working while this tab is open, e.g. the data folder was reset)
    if (document.getElementById('sonoraConnect')) return;
    if (!document.body) return addEventListener('DOMContentLoaded', showConnect);
    const d = document.createElement('div');
    d.id = 'sonoraConnect';
    d.style.cssText = 'position:fixed;inset:0;z-index:2147483647;display:flex;flex-direction:column;align-items:center;' +
      'justify-content:center;gap:14px;background:#090A0D;color:#F4F1F7;font:15px "Segoe UI",system-ui,sans-serif;text-align:center;padding:24px';
    d.innerHTML = '<div style="font-size:20px;font-weight:600">This window isn’t connected to Sonora</div>' +
      '<div style="color:#A9A3B5;max-width:420px;line-height:1.45">For your privacy, Sonora only answers its own windows. ' +
      'Connect this browser once and it stays connected.</div>' +
      '<button style="margin-top:6px;padding:10px 22px;border:0;border-radius:999px;background:#FF5E7E;color:#0b0c10;' +
      'font:600 15px inherit;cursor:pointer">Connect</button><div id="sonoraConnectMsg" style="color:#A9A3B5;min-height:20px"></div>';
    document.body.appendChild(d);
    d.querySelector('button').onclick = () => {
      realFetch('/api/pair', { method: 'POST', body: '{}' })
        .then(() => { d.querySelector('#sonoraConnectMsg').textContent = 'Sonora opened in a new tab. This one will reload once it’s connected.'; })
        .catch(() => { d.querySelector('#sonoraConnectMsg').textContent = 'Sonora isn’t running. Open it from its shortcut.'; });
    };
  }
  addEventListener('storage', e => { if (e.key === KEY && e.newValue && e.newValue !== token) location.reload(); });   // a new tab connected
  if (!ok) showConnect();
})();
