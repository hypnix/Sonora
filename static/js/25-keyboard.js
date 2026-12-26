// ---------- Getting around with the keyboard ----------
// Tab reaches each list once; the arrow keys move between its rows, Enter opens or plays one, Tab goes on to its buttons.
const ROW_LISTS = [['list', '.row'], ['plSongs', 'li[data-i]'], ['library', '.lib-item']];
function keepOneTabStop(list, rows) {   // (called after a list is redrawn)
  if (list.querySelector(`:is(${rows})[tabindex="0"]`)) return;
  const at = document.activeElement?.matches(rows) && list.contains(document.activeElement) ? document.activeElement : list.querySelector(rows);
  if (at) at.tabIndex = 0;
}
for (const [id, rows] of ROW_LISTS) {
  $(id).addEventListener('keydown', e => {
    const row = e.target; if (!row.matches(rows) || e.ctrlKey || e.altKey || e.shiftKey) return;
    if (e.key === 'Enter') { e.preventDefault(); return row.click(); }
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key]; if (!step) return;
    e.preventDefault(); e.stopPropagation();   // (elsewhere the up and down arrows change the volume)
    const all = [...$(id).querySelectorAll(rows)], to = all[all.indexOf(row) + step]; if (!to) return;
    row.tabIndex = -1; to.tabIndex = 0; to.focus();
  });
}
$('home').addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.matches('[data-act][tabindex]')) e.target.click(); });
// Esc closes an open menu or panel first, before anything behind it
document.addEventListener('keydown', e => {
  if (e.key !== 'Escape' || document.querySelector('dialog[open]')) return;
  const open = ['menu', 'libMenu', 'sortMenu', 'lookPanel', 'eqPanel', 'dlPanel', 'volPop'].find(id => !$(id).hidden);
  if (!open) return;
  open === 'libMenu' ? closeLibMenu() : ($(open).hidden = true);
  e.stopPropagation(); e.preventDefault();
}, true);
$('keysBtn').onclick = () => { $('lookPanel').hidden = true; $('keysDlg').showModal(); };
