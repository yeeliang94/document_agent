// The agent's notes on its files: what it could not settle, what it decided, and what only the person can fill in.
// The run's result lists them; the review screen puts each on its cell, with the file behind it beside the sheet, and
// takes the person's answers. An answer the file already holds is kept and goes nowhere. Any other waits until all are
// sent together, as one round of comments (app/notes.py), and the agent's reply shows on the note it answers.

import { $, api, baseName, blobUrl, btn, esc, fileUrl, icon, isDeliverable, jobUrl, plural, state, storedPath, toast } from './core.js';
import { canComment, rememberHtml, sentComment } from './comments.js';
import { bodyHtml, closeFile, openFile, openSpot } from './files.js';
import { closeFind, isFound, revealMarks } from './review.js';
import { linked } from './links.js';

const KINDS = { question: 'Needs your answer', decision: 'Choices the agent made', blank: 'For you to fill in' };
// A question the agent gave no answers to has only the person's own.
const ownWord = (note) => (note.kind === 'question' && !note.choices.length ? 'Write your answer' : OWN[note.kind]);
const OWN = { question: 'Another answer', decision: 'Change this', blank: 'Fill it in' };

// --- What there is -----------------------------------------------------------

// A run from before notes has none of its own, and keeps the report it ended with.
export const hasNotes = (job = state.job) => Array.isArray(job?.notes);
const notes = () => {
  const here = (state.job?.notes || []).filter((n) => !n.closed);
  return Object.keys(KINDS).flatMap((kind) => here.filter((n) => n.kind === kind)); // the order both lists show
};
const answered = (note) => note.turns.at(-1) || null;
// A note needs the person until it has an answer, and again when the agent answered back without changing the spot.
const settled = (note) => !!note.turns.length && !reply(note)?.left;
const open = () => notes().filter((n) => !settled(n));
const waiting = () => notes().filter((n) => answered(n)?.change && !answered(n).comment);
const points = () => state.job?.note_points || [];
// What the app itself found in the files: pages hard to read, copies, files it could not open.
const found = () => (state.workspace?.exceptions || []).filter((e) => e.is_open);
const noteAt = (n) => notes().find((x) => x.n === n) || null;
const made = () => (state.job?.artifacts || []).filter((a) => isDeliverable(a.name));
const onSheet = (note) => !!note?.spot?.cell;

// What became of an answer that was sent: the agent's reply, and whether the spot changed.
function reply(note) {
  const turn = answered(note);
  const sent = turn?.comment && sentComment(turn.comment);
  return sent ? { text: sent.answer, changed: sent.verdict === 'done', left: ['left', 'unverified'].includes(sent.verdict), unverified: sent.verdict === 'unverified', working: sent.open } : null;
}

const pinMark = (note) => (settled(note) ? icon('tick') : note.n);
const pinClass = (note) => `npin ${settled(note) ? 'did' : onSheet(note) ? '' : 'off'}`;

// --- On the run's page ----------------------------------------------------------

const foldRow = (key, label, html) => {
  const on = state.notesOpen.has(key);
  return `<div><button class="work-head" data-note-fold="${key}" aria-expanded="${on}"><span>${label}</span>${icon('chev')}</button>${on ? html : ''}</div>`;
};
const list = (lines) => `<ul class="small-points">${lines.map((l) => `<li>${l}</li>`).join('')}</ul>`;

// The notes as one card under the headline: what there is to look at, and the one button that opens the review.
export function notesCard(partial) {
  const all = notes();
  if (!all.length) return '';
  const left = open().length;
  const send = waiting().length;
  const title = left
    ? (left === all.length ? `${plural(left, 'note')} to review` : `${left} of ${plural(all.length, 'note')} left to review`) + (send ? `, ${plural(send, 'change')} to send` : '')
    : send ? `${plural(send, 'change')} to send` : `All ${plural(all.length, 'note')} reviewed`; // prettier-ignore
  const label = left ? (left === all.length ? 'Review notes' : 'Continue review') : send ? 'Send changes' : 'Open notes';
  const tone = (left || send) && !partial ? 'primary' : 'quiet'; // a partly done run has Continue as its one main button
  const row = (note) => {
    const said = reply(note);
    const right = said?.unverified ? 'Not verified' : said?.left ? 'Not changed' : answered(note)?.label || holds(note);
    return `<button class="nrow" data-note="${note.n}"><span class="${pinClass(note)}">${pinMark(note)}</span><span class="t">${esc(note.title)}</span><span class="r">${esc(right)}</span></button>`;
  };
  return `<div class="card notecard"><div class="top"><h2>${title}</h2><button class="btn ${tone} small" data-review>${label}</button></div><div>${all.map(row).join('')}</div></div>`;
}

// What the file holds now for a question with answers to pick from.
const holds = (note) => (note.kind === 'question' && note.choices.find((c) => c.keeps)?.label) || '';

// What is worth knowing but needs nothing from the person, folded under the result.
export function notesFolds(done) {
  return [
    points().length ? foldRow('points', `${plural(points().length, 'smaller point')}, no figure affected`, list(points().map(linked))) : '',
    found().length ? foldRow('found', `${plural(found().length, 'point')} about your files`, list(found().map((e) => foundHtml(e, 'data-open')))) : '',
    done?.length ? foldRow('done', 'What the agent did', list(done.map(linked))) : '',
  ].join('');
}

function foundHtml(e, action) {
  const path = (e.files || []).at(-1);
  const page = e.page != null ? ` data-spot="${esc(JSON.stringify({ page: e.page }))}"` : '';
  const file = path ? `<button class="file" ${action}="${esc(path)}"${page} title="${esc(path)}">${esc(baseName(path))}${e.page != null ? `, page ${esc(String(e.page))}` : ''}</button>: ` : '';
  return `${file}<span>${esc(e.reason)}</span>`;
}

// What a download leaves behind, in words: notes nobody settled, and changes the agent has not been sent.
export function notesMissing() {
  if (!hasNotes()) return '';
  const said = [open().length && `${plural(open().length, 'note')} not reviewed`, waiting().length && `${plural(waiting().length, 'change')} not sent`];
  return said.filter(Boolean).join(' and ');
}
// Something is still to do on the notes, so Download is not yet the main button.
export const notesWait = () => hasNotes() && open().length + waiting().length > 0;
export const reviewing = () => !!state.review && state.view === 'run' && !!state.job;

// --- The review screen ------------------------------------------------------------

export const REVIEW = `<div class="rv"><header class="rv-head" id="rv-head"></header><div class="rv-cols" id="rv-cols">
    <nav class="rv-rail" id="rv-rail" aria-label="Notes from the agent"></nav>
    <div class="rv-mid" id="rv-mid"><div id="rv-sheet"></div><div id="rv-callout"></div></div>
    <section class="rv-src" id="rv-src" aria-label="Source"></section></div></div>`;

function headHtml() {
  const path = state.preview?.path || '';
  return `<h1 title="${esc(path)}">${esc(baseName(path) || 'Notes')}</h1>${path ? `<button class="btn quiet" data-download="${esc(path)}">Download</button>` : ''}
    <button class="icon-btn" data-review-close aria-label="Close" title="Close">${icon('x')}</button>`;
}

// What the person does about a note: pick an answer, write one, or see what became of the one they gave.
function answerHtml(note) {
  const turn = answered(note);
  const said = reply(note);
  // What was said so far stays in view, also while a reply is written.
  const last = note.turns.filter((t) => t.comment).at(-1);
  const past = note.turns.filter((t) => t.comment).map((t) => {
    const sent = sentComment(t.comment);
    const verdict = t !== last ? '' : sent?.open ? 'The agent is working on it.' : sent?.verdict === 'done' ? 'This spot changed.' : sent?.verdict === 'unverified' ? 'The app could not match this answer to a change in the files.' : sent?.verdict === 'left' ? 'This spot did not change.' : '';
    return `<div class="nsaid"><span>Your answer: ${esc(t.label)}</span></div>${sent?.answer ? `<p>${linked(sent.answer)}</p>` : ''}${verdict ? `<p class="sub">${verdict}</p>` : ''}`;
  }).join('');
  if (state.review.reply?.n === note.n) {
    const word = turn?.comment ? 'Reply' : ownWord(note);
    const current = turn && !turn.comment ? `<div class="nsaid"><span>Current answer: ${esc(turn.label)}</span></div>` : '';
    return `${past}${current}<form id="note-form"><textarea id="note-own" aria-label="${word}" placeholder="${word}" ></textarea>${rememberHtml(state.review.reply)}
      <div class="ends"><button type="button" class="btn quiet small" data-note-cancel>Cancel</button><button class="btn primary small">Save answer</button></div></form>`;
  }
  if (turn && !turn.comment) return `${past}<div class="nsaid"><span>Your answer: ${esc(turn.label)}</span><button class="btn text small" data-note-undo="${note.n}" data-revision="${note.revision ?? 0}">Undo</button></div>`;
  const row = (attrs, i, label, tag = '') => `<button class="opt" ${attrs} ${state.review.busy ? 'disabled' : ''}><kbd>${i + 1}</kbd><span class="opt-body">${esc(label)}</span>${tag}</button>`;
  if (turn && said?.left) return `${past}<div class="opts">${row(`data-note-leave="${note.n}" data-revision="${note.revision ?? 0}"`, 0, 'Leave it as it is')}${row(`data-note-own="${note.n}"`, 1, 'Reply')}</div>`;
  if (turn) return `${past}${said && !said.working ? `<div class="ends"><button class="btn quiet small" data-note-own="${note.n}">Reply</button></div>` : ''}`;
  const suggested = note.kind === 'question' ? '<span class="pill live">Suggested</span>' : '';
  return `<div class="opts">${note.choices.map((c, i) => row(`data-note-pick="${note.n}.${i}" data-revision="${note.revision ?? 0}"`, i, c.label, c.keeps ? suggested : '')).join('')}${row(`data-note-own="${note.n}"`, note.choices.length, ownWord(note))}</div>`;
}

function bodyOf(note, walk) {
  const all = notes();
  // A cell was named and has no pin: it is not in the file, or the sheet does not draw it (an empty row at its end).
  const named = /!|^\$?[A-Z]{1,3}\$?\d/.test(note.at);
  const lost = !named || onCell(note) ? ''
    : onSheet(note) && !atSpot(note) ? `<p><button class="ref" data-note="${note.n}">Back to ${esc(note.at)}</button></p>`
    : `<p class="sub">${esc(note.at)} ${onSheet(note) ? 'is not shown on the sheet here' : 'was not found in the file'}.</p>`; // prettier-ignore
  const steps = walk
    ? `<div class="walk"><span class="count">${all.indexOf(note) + 1} of ${all.length}</span><span>
        <button class="icon-btn" data-note-step="-1" aria-label="Previous note" title="Previous note">${icon('back')}</button>
        <button class="icon-btn" data-note-step="1" aria-label="Next note" title="Next note">${icon('chev')}</button></span></div>`
    : '';
  return `<div class="nbody"><div class="words">${walk ? `<h2>${esc(note.title)}</h2>` : ''}${note.text ? `<p>${linked(note.text)}</p>` : ''}${lost}</div>${answerHtml(note)}${steps}</div>`;
}

// The sheet is at the note's own cell. A link in the note's words can take it to another one.
const atSpot = ({ spot }) => {
  const { path, ring } = state.preview || {};
  return path === spot.path && ring?.sheet === spot.sheet && ring?.cell === spot.cell;
};
// A note is written on its cell. One whose cell is not drawn is written in the list, so it can always be answered.
const onCell = (note) => onSheet(note) && atSpot(note) && !!state.preview && !state.preview.error && (!state.preview.data || !!$('#rv-sheet .ring'));

function itemHtml(note) {
  const on = state.review.at === note.n;
  if (on && !onCell(note)) return `<div class="nitem open"><span class="${pinClass(note)}">${pinMark(note)}</span><div><h4>${esc(note.title)}</h4>${bodyOf(note, false)}</div></div>`;
  const turn = answered(note);
  const draft = !on && drafts()[draftKey(note.n)]?.text ? '<div class="nsaid"><span>Answer not saved</span></div>' : '';
  const act = !turn ? '' : turn.comment ? `<span>${reply(note)?.working === false ? (reply(note).unverified ? 'Not verified' : reply(note).left ? 'Not changed' : 'Done') : 'Sent'}</span>` : `<button class="btn text small" data-note-undo="${note.n}" data-revision="${note.revision ?? 0}">Undo</button>`;
  return `<div class="nitem ${on ? 'on' : ''}"><span class="${pinClass(note)}">${pinMark(note)}</span><button data-note="${note.n}" ${on ? 'aria-current="true"' : ''}>${esc(note.title)}</button>
    ${turn ? `<div class="nsaid"><span title="${esc(turn.label)}">${esc(turn.label)}</span>${act}</div>` : ''}${draft}</div>`;
}

function railHtml() {
  const all = notes();
  const groups = Object.entries(KINDS).map(([kind, label]) => {
    const here = all.filter((n) => n.kind === kind);
    return here.length ? `<div><h3>${label}</h3>${here.map(itemHtml).join('')}</div>` : '';
  });
  const folds = [
    points().length ? foldRow('points', plural(points().length, 'smaller point'), list(points().map(linked))) : '',
    found().length ? foldRow('found', `${plural(found().length, 'point')} about your files`, list(found().map((e) => foundHtml(e, 'data-note-file')))) : '',
  ].join('');
  const left = open().length;
  const send = waiting().length;
  const tone = left || state.review.reply ? 'quiet' : 'primary'; // while an answer is written, Save is the main button
  const act = send
    ? `<button class="btn ${tone}" data-note-send ${state.review.busy || !canComment() ? 'disabled' : ''}>Send ${plural(send, 'change')}</button>`
    : `<button class="btn ${tone}" data-review-close>${left ? 'Finish later' : 'Finish review'}</button>`;
  return `<div class="rv-list">${groups.join('')}${folds ? `<div>${folds}</div>` : ''}</div>
    <div class="rv-foot">${state.review.error ? `<div class="notice bad" role="alert">${esc(state.review.error)}</div>` : ''}<div class="count">${left ? `${left} of ${all.length} left` : 'All notes reviewed'}</div>${act}</div>`;
}

// The notes' pins by cell, and what each cell held before the agent's last changes, for the sheet to draw.
function marks() {
  const { path, data } = state.preview || {};
  const pins = {};
  for (const note of notes()) {
    if (!onSheet(note) || note.spot.path !== path || note.spot.sheet !== data?.sheet) continue;
    const at = note.spot.cell.split(':')[0];
    pins[at] = `${pins[at] || ''}<button class="${pinClass(note)}" data-note="${note.n}" aria-label="Note ${note.n}: ${esc(note.title)}">${pinMark(note)}</button>`;
  }
  const was = state.review.changes;
  return { pins, was: was?.key === changesKey() ? was.cells : null };
}

// Cells the agent changed for the last answers sent show in green with what they held before.
const changesKey = () => `${state.preview?.path}|${state.preview?.data?.sheet || ''}|${state.rounds.length}|${state.rounds.at(-1)?.status}|${state.versions?.[0]?.number}`;
async function loadChanges(draw) {
  const view = state.preview;
  const key = changesKey();
  if (view?.data?.kind !== 'sheet' || state.rounds.at(-1)?.status !== 'done' || state.review.changes?.key === key) return;
  const review = state.review;
  review.changes = { key, cells: null };
  try {
    const got = await api(fileUrl('changes', view.path, view.data.sheet ? `&sheet=${encodeURIComponent(view.data.sheet)}` : ''));
    if (state.review !== review || review.changes.key !== key) return;
    review.changes.cells = got.cells || null;
    draw();
    placeCallout(true); // the old values widen the columns, so the cell may have moved out of view
  } catch {
    // without it the sheet shows as it is now; the agent's replies still say what changed
  }
}

// --- The file behind a note ----------------------------------------------------------

function sourceHtml() {
  const view = state.review.source;
  if (!view) return '';
  const note = noteAt(state.review.at);
  const many = !state.review.file && note?.sources.length > 1;
  const label = (s) => baseName(s.file) + (s.page && note.sources.every((x) => x.file === s.file) ? `, page ${s.page}` : ''); // two pages of one file
  const tabs = many
    ? `<div class="group-by" role="group" aria-label="Sources">${note.sources.map((s, i) => `<button data-note-tab="${i}" aria-pressed="${i === state.review.tab}" title="${esc(s.file)}">${esc(label(s))}</button>`).join('')}</div>`
    : `<div class="fname" title="${esc(view.name)}">${esc(baseName(view.name))}</div>`;
  const where = view.data?.kind === 'sheet' && view.data.sheet ? view.data.sheet : '';
  const pages = view.data?.pages > 1
    ? `<div class="pager"><button class="icon-btn" data-note-page="${view.page - 1}" aria-label="Previous page" ${view.page <= 1 ? 'disabled' : ''}>${icon('back')}</button>Page ${view.page} of ${view.data.pages}<button class="icon-btn" data-note-page="${view.page + 1}" aria-label="Next page" ${view.page >= view.data.pages ? 'disabled' : ''}>${icon('chev')}</button></div>`
    : '';
  return `<div class="rv-srchead ${many ? '' : 'one'}">${tabs}</div><div class="rv-page" id="rv-page">${where ? `<p class="sub">${esc(where)}</p>` : ''}${bodyHtml(view, { pins: {} })}${pages}</div>`;
}

function dropSource() {
  if (state.review?.source?.image) URL.revokeObjectURL(state.review.source.image);
  if (state.review) state.review.source = null;
}

// Open the file a note names at the words it quotes: the page with them outlined, the cell ringed, or the line marked.
async function loadSource(draw) {
  dropSource();
  const review = state.review;
  const src = review.file || noteAt(review.at)?.sources[review.tab];
  if (!src) return;
  const path = storedPath(src.file);
  const view = { path, name: src.file, data: null, page: 1, image: null, error: path ? '' : 'This file is not among the files of this run.', jump: true };
  review.source = view;
  draw();
  if (!path) return;
  const current = () => state.review === review && review.source === view;
  const locate = (values) => api(jobUrl('/locate'), { method: 'POST', body: JSON.stringify({ path, values }) }).catch(() => null);
  try {
    const place = src.quote ? await locate([src.quote.slice(0, 200)]) : null;
    if (!current()) return;
    const data = await api(fileUrl('preview', path));
    if (!current()) return;
    if (data.kind === 'sheet') await openRow(view, data, src, place);
    else {
      view.found = { page: src.page || place?.page || null, boxes: [], wanted: place?.wanted || [], jump: false };
      if (data.kind === 'pages') {
        view.page = Math.min(Math.max(1, view.found.page || 1), data.pages);
        view.found.page = view.page;
        view.found.boxes = place?.page === view.page ? place.boxes : await boxesOn(path, src.quote, view.page);
        view.image = await blobUrl(fileUrl('page', path, `&page=${view.page}`));
      } else if (data.kind === 'image') view.image = await blobUrl(fileUrl('file', path));
      view.data = data;
    }
    if (!current()) return view.image && URL.revokeObjectURL(view.image);
  } catch (error) {
    if (!current()) return;
    view.error = error.message;
  }
  draw();
}

// The quote on the page the agent named, when it also stands on another page that the search liked better.
async function boxesOn(path, quote, page) {
  if (!quote) return [];
  const { hits } = await api(fileUrl('find', path, `&q=${encodeURIComponent(quote.slice(0, 200))}`)).catch(() => ({ hits: [] }));
  return hits.filter((h) => h.page === page);
}

// A sheet opens at the row the agent named ("sheet Staff, row 48"), else where the words were first found.
async function openRow(view, first, src, place) {
  const spot = place?.spots?.[src.quote.slice(0, 200)];
  const named = first.sheets?.map((s) => s.name).filter((name) => src.where.includes(name)).sort((a, b) => b.length - a.length)[0];
  const sheet = named || spot?.sheet || first.sheet;
  const inWords = src.where.replace(named || '', '');
  const told = Number(/\brow\s+(\d+)/i.exec(inWords)?.[1] || /\b[A-Z]{1,3}(\d+)\b/.exec(inWords)?.[1]) || null;
  const row = told || (spot && (spot.sheet || null) === (sheet || null) ? Number(/\d+/.exec(spot.cell || '')?.[0]) : null) || null;
  const start = row > 500 ? Math.floor((row - 1) / 500) * 500 + 1 : 1;
  const data = sheet === first.sheet && start === 1 ? first : await api(fileUrl('preview', view.path, `${sheet ? `&sheet=${encodeURIComponent(sheet)}` : ''}&start_row=${start}`));
  view.data = data;
  if (!row) return;
  const cells = data.rows[row - start] || [];
  const look = { found: { wanted: place?.wanted || [] } };
  const at = cells.findIndex((v, i) => isFound(look, data.formats?.[`${data.columns[i]}${row}`]?.text ?? v) || isFound(look, v));
  const last = cells.findLastIndex((v) => v !== null && v !== '');
  if (at >= 0) view.ring = { cell: `${data.columns[at]}${row}`, sheet: data.sheet };
  else if (last >= 0) view.ring = { cell: `${data.columns[0]}${row}:${data.columns[last]}${row}`, sheet: data.sheet };
}

async function turnSource(page, draw) {
  const view = state.review?.source;
  if (!view?.data || page < 1 || page > view.data.pages) return;
  view.asked = page;
  const image = await blobUrl(fileUrl('page', view.path, `&page=${page}`));
  if (state.review?.source !== view || view.asked !== page) return URL.revokeObjectURL(image);
  URL.revokeObjectURL(view.image);
  Object.assign(view, { page, image });
  draw();
}

// --- Drawing it -----------------------------------------------------------------------

export function drawReview(paint, draw) {
  const review = state.review;
  const note = noteAt(review.at);
  paint('#rv-head', headHtml());
  const empty = !notes().length && !points().length && !found().length;
  $('#rv-cols').className = `rv-cols ${empty ? 'bare' : review.source ? '' : 'nosrc'}`;
  const mid = $('#rv-mid');
  const seen = [mid.scrollTop, mid.scrollLeft];
  if (paint('#rv-sheet', state.preview ? bodyHtml(state.preview, marks()) : '<p class="empty">There is no file to show.</p>')) mid.scrollTo(seen[1], seen[0]);
  const listed = $('.rv-list')?.scrollTop || 0; // the list comes after the sheet: it takes the notes whose cell is not drawn
  if (paint('#rv-rail', railHtml())) $('.rv-list').scrollTop = listed;
  const callout = note && onCell(note) && $('#rv-sheet .ring') ? `<div class="callout" id="callout" role="dialog" aria-label="Note ${note.n}">${bodyOf(note, true)}</div>` : '';
  paint('#rv-callout', callout);
  const jumped = state.preview?.ring?.jump && state.preview?.data;
  revealMarks($('#rv-sheet'));
  placeCallout(jumped || review.reply?.fresh); // the box for own words makes it taller
  if (paint('#rv-src', sourceHtml())) {
    const view = review.source;
    const mark = view?.jump && $('#rv-src').querySelector('.found, .ring');
    if (mark) mark.scrollIntoView({ block: 'center', inline: 'center' });
    if (view?.data && view.jump) view.jump = false;
  }
  const box = $('#note-own');
  if (box && review.reply) {
    if (box.value !== review.reply.text) box.value = review.reply.text;
    if (review.reply.fresh) {
      box.focus();
      $('.nitem.open #note-form .ends')?.scrollIntoView({ block: 'nearest' }); // Save stays in reach in the list
    }
    review.reply.fresh = false;
  }
  if (review.moved && note) $('.nitem.on, .nitem.open')?.scrollIntoView({ block: 'nearest' });
  review.moved = false;
  loadChanges(draw);
}

// The callout sits under its cell, over it where there is no room, and never covers it.
const GAP = 10;
export function placeCallout(scroll = false) {
  const box = $('#callout');
  const mid = $('#rv-mid');
  const ring = [...(mid?.querySelectorAll('#rv-sheet .ring') || [])].map((el) => el.getBoundingClientRect());
  if (!box || !ring.length) return;
  const around = mid.getBoundingClientRect();
  const [top, bottom] = [Math.min(...ring.map((r) => r.top)), Math.max(...ring.map((r) => r.bottom))].map((y) => y - around.top + mid.scrollTop);
  const [left, right] = [Math.min(...ring.map((r) => r.left)), Math.max(...ring.map((r) => r.right))].map((x) => x - around.left + mid.scrollLeft);
  const startsLeft = right - box.offsetWidth < 20;
  const room = Math.max($('#rv-sheet').offsetHeight, mid.clientHeight); // the sheet's own height: the callout itself adds to what scrolls
  const above = bottom + GAP + box.offsetHeight > room && top - GAP - box.offsetHeight > 0;
  box.classList.toggle('left', startsLeft);
  box.classList.toggle('above', above);
  box.style.left = `${startsLeft ? Math.max(20, left) : right - box.offsetWidth}px`;
  box.style.top = `${above ? top - GAP - box.offsetHeight : bottom + GAP}px`;
  if (!scroll) return;
  const [from, to] = above ? [top - GAP - box.offsetHeight, bottom] : [top, bottom + GAP + box.offsetHeight];
  if (to + 24 > mid.scrollTop + mid.clientHeight) mid.scrollTop = to + 24 - mid.clientHeight;
  if (from - 48 < mid.scrollTop) mid.scrollTop = Math.max(0, from - 48);
  if (right + 20 > mid.scrollLeft + mid.clientWidth) mid.scrollLeft = right + 20 - mid.clientWidth;
  if (left - 60 < mid.scrollLeft) mid.scrollLeft = Math.max(0, left - 60); // clear of the row numbers
}

// --- What the person does -----------------------------------------------------------------

// Open the review at a note, or at the first one not yet answered.
export async function openReview(n, draw) {
  if (!state.review) {
    closeFind();
    Object.assign(state, { previewMode: 'view', commentDraft: null, review: { at: null, tab: 0, reply: null, busy: false, error: '', source: null, was: { showFiles: state.showFiles } } });
  }
  await goTo(n ?? open()[0]?.n ?? waiting()[0]?.n ?? null, draw);
}

async function goTo(n, draw) {
  const review = state.review;
  const note = noteAt(n);
  Object.assign(review, { at: note ? note.n : null, tab: 0, reply: null, file: null, moved: true });
  const draft = note && drafts()[draftKey(note.n)];
  if (draft?.text) writeOwn(note.n); // an answer begun earlier is open again
  const main = made()[0]?.path;
  if (note && onSheet(note)) await Promise.all([loadSource(draw), openSpot(note.spot, draw)]);
  else {
    if (state.preview) state.preview.ring = null;
    const path = note?.spot?.path || state.preview?.path || main;
    await Promise.all([loadSource(draw), path && path !== state.preview?.path ? openFile(path, draw) : null]);
  }
  if (state.review === review) draw();
}

export function closeReview() {
  if (!state.review) return;
  const { showFiles } = state.review.was;
  dropSource();
  state.review = null;
  closeFile();
  state.showFiles = showFiles;
}

// An answer being written is kept as it is typed, for this browser tab, until it is saved or cancelled: moving to another
// note, leaving the review or reloading the page never loses it.
const DRAFTS = 'di-note-drafts';
const draftKey = (n) => `${state.job.id}.${n}`;
const drafts = () => JSON.parse(sessionStorage.getItem(DRAFTS) || '{}');
function keepDraft(n, value) {
  const all = drafts();
  if (value) all[draftKey(n)] = value;
  else delete all[draftKey(n)];
  sessionStorage.setItem(DRAFTS, JSON.stringify(all));
}
function writeOwn(n) {
  state.review.reply = { text: '', remember: false, remember_to: null, ...drafts()[draftKey(n)], revision: noteAt(n)?.revision ?? 0, n, fresh: true };
}
export function typeOwn(text) {
  const own = state.review?.reply;
  if (!own) return;
  own.text = text;
  keepDraft(own.n, text.trim() ? { text, remember: own.remember, remember_to: own.remember_to } : null);
}

async function change(call, draw) {
  const review = state.review;
  if (!review || review.busy) return false;
  Object.assign(review, { busy: true, error: '' });
  draw();
  try {
    const job = await call();
    if (state.job?.id === job.id) state.job = job;
    return true;
  } catch (error) {
    if (error.status === 409 && state.review === review) {
      const at = review.at;
      const job = await api(jobUrl()).catch(() => null);
      if (state.review !== review) return false;
      if (job && job.id === state.job?.id) {
        if (job.updated_at >= state.job.updated_at) state.job = job;
        if (review.at === at && noteAt(at)) await goTo(at, draw);
        toast('This note changed. Check it and try again.');
        return false;
      }
    }
    toast(error.status ? error.message : 'That was not saved. Check the connection, then try again.');
    return false;
  } finally {
    review.busy = false;
    draw();
  }
}

// Keep an answer, then move on to the next note without one.
async function answer(n, body, draw) {
  const order = notes().map((x) => x.n);
  const review = state.review;
  if (!(await change(() => api(jobUrl(`/notes/${n}/answer`), { method: 'POST', body: JSON.stringify(body) }), draw)) || state.review !== review) return;
  review.reply = null;
  keepDraft(n, null);
  const at = order.indexOf(n);
  const next = [...order.slice(at + 1), ...order.slice(0, at)].find((x) => noteAt(x) && !settled(noteAt(x)));
  await goTo(next ?? null, draw);
}

async function send(draw, refresh) {
  const review = state.review;
  if (review.busy) return;
  Object.assign(review, { busy: true, error: '' });
  draw();
  review.round ||= crypto.randomUUID(); // the same round when it is sent again, so nothing goes twice
  try {
    await api(jobUrl('/notes/send'), { method: 'POST', body: JSON.stringify({ round_id: review.round }) });
  } catch (error) {
    if (state.review !== review) return;
    review.error = error.status ? `The changes were not sent. ${error.message}` : 'The changes were not sent. Check the connection, then send them again.';
    review.busy = false;
    return draw();
  }
  const unsaved = notes().filter((n) => drafts()[draftKey(n.n)]?.text).length;
  if (unsaved) toast(`Sent. ${plural(unsaved, 'answer')} you have not saved ${unsaved === 1 ? 'was' : 'were'} kept, not sent`);
  if (state.review === review) closeReview();
  await refresh();
  draw();
}

// A click on the result's notes or the review screen. True when it was one of these.
export async function noteClick(target, draw, refresh) {
  let el;
  if ((el = target('[data-note-fold]'))) {
    const key = el.dataset.noteFold;
    state.notesOpen.has(key) ? state.notesOpen.delete(key) : state.notesOpen.add(key);
    draw();
  } else if (target('[data-review]')) await openReview(null, draw);
  else if ((el = target('[data-note]'))) await openReview(Number(el.dataset.note), draw);
  else if (!state.review) return false;
  else if (target('[data-review-close]')) {
    closeReview();
    draw();
  } else if ((el = target('[data-note-pick]'))) {
    const [n, choice] = el.dataset.notePick.split('.').map(Number);
    await answer(n, { choice, revision: Number(el.dataset.revision) }, draw);
  } else if ((el = target('[data-note-own]'))) {
    writeOwn(Number(el.dataset.noteOwn));
    draw();
  } else if ((el = target('[data-note-leave]'))) await answer(Number(el.dataset.noteLeave), { leave: true, revision: Number(el.dataset.revision) }, draw);
  else if (target('[data-note-cancel]')) {
    keepDraft(state.review.reply.n, null);
    state.review.reply = null;
    draw();
  } else if ((el = target('[data-note-undo]'))) {
    const n = Number(el.dataset.noteUndo);
    const review = state.review;
    const revision = Number(el.dataset.revision);
    if ((await change(() => api(jobUrl(`/notes/${n}/undo`), { method: 'POST', body: JSON.stringify({ revision }) }), draw)) && state.review === review) await goTo(n, draw);
  } else if ((el = target('[data-note-step]'))) {
    const all = notes();
    const at = all.findIndex((n) => n.n === state.review.at);
    const step = el.dataset.noteStep;
    await goTo(all[(at + Number(step) + all.length) % all.length].n, draw);
    $(`[data-note-step="${step}"]`)?.focus(); // the box was drawn anew; Enter goes on stepping
  } else if ((el = target('[data-note-tab]'))) {
    state.review.tab = Number(el.dataset.noteTab);
    await loadSource(draw);
  } else if ((el = target('[data-note-page]'))) await turnSource(Number(el.dataset.notePage), draw);
  else if ((el = target('[data-note-file]'))) {
    state.review.file = { file: el.dataset.noteFile, where: '', quote: '', page: JSON.parse(el.dataset.spot || '{}').page || null };
    await loadSource(draw);
  } else if (target('[data-note-send]')) await send(draw, refresh);
  else return false;
  return true;
}

const MAX_OWN = 2000; // as the server takes (feedback.MAX_TEXT)
export async function saveOwn(draw) {
  const own = state.review?.reply;
  const text = own?.text.trim();
  if (text?.length > MAX_OWN) return toast(`Keep the answer under ${MAX_OWN.toLocaleString('en')} characters. It has ${text.length.toLocaleString('en')}.`);
  if (!text) return $('#note-own')?.focus();
  await answer(own.n, { text, revision: own.revision, remember: !!own.remember, remember_to: own.remember_to }, draw);
}

// Keys on the review screen: a number picks an answer, Esc steps back out. True when the key was used.
export function noteKey(e, draw) {
  if (!reviewing() || document.querySelector('dialog[open]')) return false;
  if (e.key === 'Escape') {
    if (state.review.reply) state.review.reply = null;
    else if (state.review.at != null) {
      Object.assign(state.review, { at: null, file: null });
      dropSource();
      if (state.preview) state.preview.ring = null;
    } else closeReview();
    draw();
    return true;
  }
  if (e.target.id === 'note-own' && e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    saveOwn(draw).catch((error) => toast(error.message));
    return true;
  }
  if (e.target.matches?.('input, textarea, select') || e.metaKey || e.ctrlKey || e.altKey || !/^[1-9]$/.test(e.key)) return false;
  if (e.repeat) return true; // a key held down answers one note, not the next ones too
  const pick = document.querySelectorAll('.nbody .opt')[Number(e.key) - 1];
  pick?.click();
  return !!pick;
}
