// ---------- Undo for the queue (Ctrl+Z, or the button in the message) ----------
// Remembers the queue from just before it was cleared, replaced, sorted, or lost a song. The music isn't interrupted.
var undoPoint = null;
var handMade = false;   // you added to or rearranged this queue yourself, so replacing it loses something
function keepUndo(what, always) {
  if (stale || !queue.length) return;
  undoPoint = { queue: queue.slice(), idx, source, queueFrom, handMade };
  if (always || (handMade && what === 'Replaced your queue')) showNotice(what, 'Undo', undoQueue, 8000);
  if (what === 'Replaced your queue') handMade = false;
}
function undoQueue() {
  const u = undoPoint; if (!u || stale) return toast('Nothing to undo');
  undoPoint = null; hideNotice();
  const now = queue[idx];   // keeps playing
  queue = u.queue; idx = u.idx;
  if (now) {
    const at = queue.indexOf(now);
    if (at >= 0) idx = at;
    else { idx = Math.max(0, u.idx); queue.splice(idx, 0, now); }   // then the song you were on comes next
  }
  source = u.source; queueFrom = u.queueFrom; store.set('queueFrom', queueFrom); handMade = u.handMade;
  animateQueue(); save(); render(); upNextChanged();
  toast('Put your queue back');
}
