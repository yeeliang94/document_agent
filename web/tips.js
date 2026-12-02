// Hover hints in the app's own style. Any element's `title` still holds the words; the first time the pointer
// rests on it, they move to `data-tip` so the browser's own grey box never shows, and this one shows instead.

const DELAY = 400; // ms the pointer rests before the hint shows
let box = null;
let timer = 0;
let shownFor = null;
let pressedAt = null; // where the last click landed: a button redrawn under a still pointer shows no hint over its menu

function hide() {
  clearTimeout(timer);
  shownFor = null;
  box?.classList.remove('visible');
}

function show(el) {
  box ||= Object.assign(document.createElement('div'), { id: 'tip', role: 'tooltip' });
  if (!box.isConnected) document.body.append(box);
  // Over an open dialog the hint must join the top layer too, or the dialog would cover it.
  const dialog = el.closest('dialog[open]');
  if (dialog && box.parentNode !== dialog) dialog.append(box);
  if (!dialog && box.parentNode !== document.body) document.body.append(box);
  box.textContent = el.dataset.tip;
  box.classList.add('visible');
  const at = el.getBoundingClientRect();
  const size = box.getBoundingClientRect();
  const gap = 8;
  let top = at.bottom + gap;
  if (top + size.height > innerHeight - gap) top = at.top - size.height - gap; // no room below: above instead
  const left = Math.min(Math.max(gap, at.left + at.width / 2 - size.width / 2), innerWidth - size.width - gap);
  box.style.top = `${Math.max(gap, top)}px`;
  box.style.left = `${left}px`;
  shownFor = el;
}

// Move an element's `title` into `data-tip`, so the browser's own box never shows. The words stay with screen
// readers: as the name of an icon-only element, else as its description. False when there are no words.
function adopt(el) {
  if (!el.hasAttribute('title')) return true;
  const words = el.getAttribute('title');
  el.removeAttribute('title');
  if (!words) return false;
  el.dataset.tip = words;
  if (!el.textContent.trim()) {
    if (!el.hasAttribute('aria-label')) el.setAttribute('aria-label', words);
  } else if (!el.hasAttribute('aria-description')) el.setAttribute('aria-description', words);
  return true;
}

document.addEventListener('pointerover', (e) => {
  const el = e.target.closest?.('[title], [data-tip]');
  if (!el || el === shownFor) return;
  const still = pressedAt && Math.hypot(e.clientX - pressedAt.x, e.clientY - pressedAt.y) < 8;
  if (!adopt(el)) return;
  hide();
  if (still) return;
  timer = setTimeout(() => el.isConnected && show(el), DELAY);
});
document.addEventListener('pointerout', (e) => {
  const el = e.target.closest?.('[data-tip]');
  if (el && !el.contains(e.relatedTarget)) hide();
});
addEventListener('pointerdown', (e) => (pressedAt = { x: e.clientX, y: e.clientY }), true);
addEventListener('pointermove', (e) => {
  if (pressedAt && Math.hypot(e.clientX - pressedAt.x, e.clientY - pressedAt.y) >= 8) pressedAt = null;
});
for (const type of ['pointerdown', 'scroll', 'blur']) addEventListener(type, hide, true);
// A key hides the hint, except Tab, which moves focus to what may show the next one.
addEventListener('keydown', (e) => e.key !== 'Tab' && hide(), true);
// Keyboard focus shows the hint too, so a status icon's words can be read without a mouse.
document.addEventListener('focusin', (e) => {
  const el = e.target.closest?.('[title], [data-tip]');
  if (!el || !el.matches(':focus-visible') || !adopt(el)) return;
  hide();
  show(el);
});
document.addEventListener('focusout', hide);
