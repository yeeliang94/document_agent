// Draws the app and handles what the person does. State and helpers live in core.js; the screens in thread.js,
// files.js and pages.js.

import {
  $, api, attr, baseName, btn, currentPlaybook, dateText, download, duration, esc, fileUrl, icon, inGroup, isActive, jobStatus, jobTitle, telling,
  jobUrl, keepPlanOpen, playbooks, savedCommentDraft, saveDrafts, SELECT_BUTTON, state, toast,
} from './core.js'; // prettier-ignore
import {
  MAX_BLOCK, blockCells, chooseRemember, columnName, commentAction, commenting, dropComment, editPin, forget, keepComment,
  loadRounds, placePop, popHtml, resolveComment, sendComments, sendReply, sentComment, syncPop, syncReply, writeAt,
} from './comments.js'; // prettier-ignore
import {
  chooseRunClient, clientActions, clientClick, clientDialogs, clientPage, clients, clientsPage, offerHtml, offerLocal, offerServer,
  openClient, refreshClients,
  submitClientDialog, suggestClient, syncClient, typeNotes,
} from './clients.js'; // prettier-ignore
import {
  backFile, closeFile, decideWorkspace, filesHtml, freshenOpenFile, loadMap, loadWorkspace, openFile, openSpot, proofHtml, railHtml, turnPage,
} from './files.js';
import { loadLinks } from './links.js';
import { closeReview, drawReview, noteClick, noteKey, notesMissing, openReview, placeCallout, REVIEW, reviewing, saveOwn, typeOwn } from './notes.js';
import './tips.js';
import { applyWidths, foldComments } from './panels.js';
import { logPage, settingProblem, settingsChanged, settingsPage, settingsValues, setupPage, syncSettings, syncSetup } from './pages.js';
import {
  applyPlace, canFind, closeFind, foundFor, loadChanges, locateRow, openFind, revealMarks, stepChange, stepFind, typed,
} from './review.js'; // prettier-ignore
import {
  askTune, leaveVersion, openPlaybook, playbookActions, playbookClick, playbookDialogs, playbookPage, playbooksPage, refreshPlaybookTab,
  startDraft, submitDialog, syncPlaybook, uploadSkill,
} from './playbooks.js'; // prettier-ignore
import { askPermission, clearMark, noticeRuns, tabTitle } from './alerts.js';
import { pageAddress, parseAddress } from './routes.js';
import { confirmStartOver, deleteRun, renameRecord, renameRun, runItems, submitRun } from './runs.js';
import { composerHtml, headHtml, nearLimits, planHtml, scriptKey, stagesHtml, threadHtml } from './thread.js';
import { continueFrom, loadVersions } from './versions.js';
import { dismissVoiceNote, initVoice, rememberCaret, syncVoice, toggleVoice } from './voice.js';
import { applyZoom, canZoom, wheelZoom, zoomAction } from './zoom.js';

const RUN = `
  <div id="notices"></div>
  <div class="work" id="work">
    <section class="chat">
      <header class="chat-head" id="chat-head"></header>
      <div class="stages" id="stages"></div>
      <div class="plan-wrap" id="plan"></div>
      <div id="offer"></div>
      <div class="scroll" id="scroll"><div class="thread" id="thread" role="log" aria-label="Conversation with the agent" aria-live="polite"></div></div>
      <div class="composer" id="composer-wrap"></div>
    </section>
    <div class="grip" id="files-grip" role="separator" aria-orientation="vertical" aria-label="Files panel width" tabindex="0"></div>
    <aside class="files" id="files" aria-label="Files"></aside>
  </div>`;

// --- Drawing ---------------------------------------------------------------

// Redraw one region only when its content changed, so typing, scrolling and open previews are left alone.
function paint(selector, html) {
  const el = $(selector);
  if (!el || el.__html === html) return false;
  el.innerHTML = html;
  el.__html = html;
  return true;
}

function sideHtml() {
  const here = listView();
  const link = (view, label) => `<button class="item ${here === view ? 'on' : ''}" data-view="${view}"><span>${label}</span></button>`;
  return `
    <div class="brand-row"><div class="brand">${icon('layers')}<span>Document Intelligence</span></div><button class="side-fold" id="side-hide" type="button" aria-label="Hide run list" title="Hide run list">${icon('back')}</button></div>
    ${btn('new', 'New run', 'quiet add', false, 'plus')}
    <nav class="runs" aria-label="Runs">${runItems().join('') || '<p class="empty item">No runs yet.</p>'}</nav>
    <div class="foot">${link('clients', 'Clients')}${link('playbooks', 'Playbooks')}${link('settings', 'Settings')}</div>`;
}

// A page of one playbook or client belongs to its list in the navigation.
const listView = () => ({ playbook: 'playbooks', client: 'clients' })[state.view] || state.view;

// Narrow screens swap the sidebar for one menu.
function topnavHtml() {
  const view = listView();
  const here = view === 'run' ? (state.job ? 'job:' + state.job.id : 'new') : view;
  const option = (value, label) => `<option value="${esc(value)}" ${attr('selected', value === here)}>${esc(label)}</option>`;
  const when = telling(state.jobs);
  const runs = state.jobs.map((j) =>
    option('job:' + j.id, `${jobTitle(j)}, ${when[j.id] || dateText(j.created_at)}`),
  );
  return `<div class="brand">${icon('layers')}<span>Document Intelligence</span></div>
    <select aria-label="Go to" data-nav>${SELECT_BUTTON}${option('new', 'New run')}${runs.join('')}${state.job ? option('log', 'Technical log') : ''}${option('clients', 'Clients')}${option('playbooks', 'Playbooks')}${option('settings', 'Settings')}</select>`;
}

function noticesHtml() {
  return [
    state.config && !state.config.configured
      ? `<div class="notice"><span>Add OPENAI_API_KEY to the .env file, then restart the app.</span>${btn('refresh-config', 'Check again', 'text')}</div>`
      : '',
    state.connectionError ? `<div class="notice bad">${esc(state.connectionError)}</div>` : '',
    state.notice ? `<div class="notice bad">${esc(state.notice)}</div>` : '',
  ].join('');
}

function tick() {
  for (const el of document.querySelectorAll('[data-since]')) {
    const since = new Date(el.dataset.since).getTime();
    if (since) el.textContent = duration(Date.now() - since);
  }
}

function syncComposer() {
  const box = $('#msg');
  if (!box) return;
  const draft = state.drafts[state.job.id] || '';
  if (box.value !== draft) box.value = draft;
  box.style.height = ''; // back to the one-line height in styles.css, which grows with the text size
  box.style.height = Math.min(140, box.scrollHeight) + 'px';
  $('.send').disabled = box.disabled || !(draft.trim() || attached().length);
}

// Files waiting to go with the next message to the agent.
const attached = () => (state.attachments[state.job?.id] ||= []);

function attach(files) {
  const list = attached();
  for (const file of files) {
    if (/\.zip$/i.test(file.name)) toast('Add the files inside a ZIP one by one.');
    else if (!list.some((f) => f.name === file.name && f.size === file.size)) list.push(file);
  }
  render();
  $('#msg')?.focus();
}

// Draw with the part just opened or closed sliding open or shut (thread.js `moving`), then let it rest: the next
// draw with nothing new leaves it alone, so the slide is not replayed.
function slide(key, open) {
  state.motion = { key, open };
  render();
  state.motion = null;
  if (state.view === 'run' && state.job && $('#thread')) {
    $('#thread').__html = threadHtml();
    $('#plan').__html = planHtml();
  }
}

// Bring a part just opened at the foot of the conversation into view, once it has slid open.
function inView(selector) {
  const el = $(selector);
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const show = () => el?.scrollIntoView({ block: 'end', behavior: reduced ? 'auto' : 'smooth' });
  if (!el || reduced) return show();
  el.querySelector('.slide')?.addEventListener('animationend', show, { once: true });
}

function focusSelector(el) {
  if (!(el instanceof Element)) return '';
  if (el.id) return '#' + CSS.escape(el.id);
  for (const attr of ['data-menu', 'data-book-tab', 'data-client-tab', 'data-filter', 'data-source-group', 'data-toggle', 'data-job']) {
    const val = el.getAttribute(attr);
    if (val != null) return `[${attr}="${CSS.escape(val)}"]`;
  }
  if (el.dataset?.segment && el.dataset?.value) {
    return `[data-segment="${CSS.escape(el.dataset.segment)}"][data-value="${CSS.escape(el.dataset.value)}"]`;
  }
  if (el.dataset?.step && el.dataset?.delta) {
    return `[data-step="${CSS.escape(el.dataset.step)}"][data-delta="${CSS.escape(el.dataset.delta)}"]`;
  }
  return '';
}

let dialogReturn = '';
$('#details')?.addEventListener('close', () => {
  if (!dialogReturn) return;
  const sel = dialogReturn;
  dialogReturn = '';
  $(sel)?.focus();
});

function render() {
  const active = document.activeElement;
  const focusedSel = focusSelector(active);
  const selection = active?.id ? active.selectionStart : null;
  paint('#side', sideHtml());
  paint('#topnav', topnavHtml());
  document.body.classList.toggle('loading', !!state.loading);
  document.title = tabTitle(`${state.job && state.view === 'run' ? jobTitle(state.job) + ', ' : ''}Document Intelligence`);

  if (reviewing()) {
    paint('#main', REVIEW);
    applyWidths(); // the whole window is the review's before the note is put on its cell
    drawReview(paint, render);
  } else if (state.view === 'run' && state.job) {
    paint('#main', RUN);
    $('#work').className = `work ${state.open ? 'viewing' : ''} ${state.showFiles ? 'show-files' : ''}`;
    paint('#notices', noticesHtml());
    paint('#chat-head', headHtml());
    paint('#stages', stagesHtml());
    paint('#plan', planHtml());
    paint('#offer', offerHtml());
    const box = $('#scroll');
    const first = box.__job !== state.job.id;
    const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
    const drewThread = paint('#thread', threadHtml());
    if (drewThread && (first || nearBottom)) {
      // The newest is at the end, but a finished run is read from its headline, however much stands under it.
      box.scrollTop = box.scrollHeight;
      const report = $('#thread .report');
      const over = report ? box.getBoundingClientRect().top + 16 - report.getBoundingClientRect().top : 0;
      if (over > 0) box.scrollTop -= over;
    }
    box.__job = state.job.id;
    // New items animate in once. Once drawn they count as seen, and the conversation is noted as it reads without
    // their animation, so the next draw with nothing new leaves it alone (no lost selection, no replayed animation).
    const newest = state.events.at(-1)?.seq || 0;
    if (newest > state.seen) {
      state.seen = newest;
      if (drewThread) $('#thread').__html = threadHtml();
    }
    paint('#composer-wrap', composerHtml());
    syncComposer();
    // A redraw of the viewer (a pin added, a row marked) must not lose the person's place in a long sheet.
    const places = ['.files-body', '.sheet', '.shot', '.rail'].map((sel) => [sel, $(sel)?.scrollTop, $(sel)?.scrollLeft]);
    const drawn = paint('#files', filesHtml());
    if (drawn) for (const [sel, top, left] of places) $(sel)?.scrollTo(left || 0, top || 0);
    applyZoom(drawn);
    revealMarks($('#files'));
    tick();
    loadOpenScript();
  } else if (starting) {
    paint('#main', '<div class="page"><p class="empty">Loading</p></div>');
  } else {
    const pages = {
      run: setupPage, playbooks: playbooksPage, playbook: playbookPage, clients: clientsPage, client: clientPage,
      settings: settingsPage, log: logPage,
    }; // prettier-ignore
    paint('#main', noticesHtml() + pages[state.view]());
    syncPlaybook();
    syncClient();
  }
  applyWidths(); // the dividers' kept widths, fitted to the window
  paint('#pop-root', popHtml());
  syncPop();
  syncReply();
  syncVoice(); // the recording clock, and the box it writes into locked while it listens
  loadLinks(render); // cells and files named in what was just drawn become links once the server has checked them

  const el = focusedSel && $(focusedSel);
  if (el && el !== document.activeElement) {
    el.focus();
    if (typeof selection === 'number' && ['textarea', 'search', 'text'].includes(el.type)) el.setSelectionRange(selection, selection);
  }
  syncAddress();
}

function detail(event) {
  $('#details').innerHTML = `
    <div class="dialog-head"><h2>${esc(event.name || 'Event')}</h2><button class="icon-btn" data-close aria-label="Close">${icon('x')}</button></div>
    <pre>${esc(JSON.stringify(event, null, 2))}</pre>`;
  $('#details').showModal();
}

// --- Actions ---------------------------------------------------------------

// Save sits at the top of a long page, so a refused value is brought into view and its field focused, once the
// page has been drawn with the message beside it.
function showSettingError() {
  setTimeout(() => {
    const name = Object.keys(state.settingsErrors || {})[0];
    const field = name && ($(`#setting-${name}`) || $(`#setting-${name}-error`));
    if (!field) return;
    field.scrollIntoView({ block: 'center' });
    field.focus?.({ preventScroll: true });
  });
}

// An action opened in full, or closed again.
function openAct(el) {
  const seq = Number(el.dataset.act);
  state.act = state.act === seq ? null : seq;
  state.actCode = false;
  render();
}

// The open action's code and what it printed, fetched after each drawing until they are in. A script still being
// saved by a run that is going (its name comes a moment after it finishes), or a failed request, is asked for again a
// few seconds later; only a finished run's 404 settles it as not kept.
const RETRY_MS = 3000;
async function loadOpenScript() {
  const el = $('.step.act.on');
  const { scriptRun: run, scriptName: name, scriptIndex: index, scriptOf: of } = el?.dataset || {};
  if (!run) return;
  const job = state.job.id;
  const key = scriptKey(job, { run, name, index, of });
  const had = state.scripts[key];
  if (had && (had.code !== undefined || had.final || had.pending || Date.now() - had.at < RETRY_MS)) return;
  state.scripts[key] = { ...had, pending: true };
  const query = new URLSearchParams(name ? { run, name } : { run, index, of });
  try {
    state.scripts[key] = await api(jobUrl(`/script?${query}`));
  } catch (e) {
    const gone = e.status === 404 && !isActive();
    const error = gone ? 'The code of this step was not kept.' : e.status === 404 ? 'Not ready yet.' : `It could not be loaded: ${e.message}`;
    state.scripts[key] = { error, final: gone, at: Date.now() };
    if (!gone) setTimeout(() => state.job?.id === job && render(), RETRY_MS);
  }
  if (state.job?.id === job) render();
}

async function refreshSettings() {
  try {
    const dirty = state.settings && state.settingsDraft && settingsChanged();
    const prior = dirty ? { ...state.settingsDraft } : null;
    state.settings = await api('/api/settings');
    state.settingsDraft = prior || { ...state.settings.values };
    if (!dirty) state.settingsErrors = {};
    state.settingsError = '';
  } catch (e) {
    state.settingsError = `Settings could not be loaded: ${e.message}`;
  }
}

async function refreshConfig() {
  state.config = await api('/api/config');
  state.playbook = currentPlaybook()?.id || '';
}

function leaveRun() {
  closeReview();
  state.notesOpen.clear();
  closeFile();
  Object.assign(state, { events: [], seen: 0, map: null, mapKey: '', itemKind: '', provenance: null, previewRows: Infinity, workspace: null, workspaceKey: '', wsBusy: '', showFiles: false, search: '', filter: 'all' });
  Object.assign(state, { fileQuery: '', openFolders: new Set(), sourceGroup: null, checksOpen: false });
  Object.assign(state, { commentDraft: null, rounds: [], roundsKey: '', versions: [], versionsKey: '', showVersions: false });
  Object.assign(state, { reply: null, activeComment: '', showResolved: false, menu: null });
  Object.assign(state.changes, { since: null, step: 0, jump: false }); // version numbers belong to one run
  state.toggled.clear();
  Object.assign(state, { act: null, actCode: false, scripts: {} });
}

let loads = 0; // each run opened counts one; a load another page or run has overtaken is dropped

// True once the run is on show; false when the person went elsewhere before it arrived.
async function loadJob(id) {
  const ticket = ++loads;
  const from = state.view;
  state.loading = true;
  render(); // the page on show fades while the run loads, so a click is seen to have done something
  try {
    const [job, events] = await Promise.all([api(`/api/jobs/${encodeURIComponent(id)}`), allEvents(id)]);
    if (ticket !== loads || state.view !== from) return false; // the person went elsewhere meanwhile
    leaveRun();
    const keptComment = savedCommentDraft(id);
    Object.assign(state, { job, events, view: 'run', notice: '', ...(keptComment ? { commentDraft: keptComment } : {}) });
    state.seen = events.at(-1)?.seq || 0; // an opened run appears whole, without animating in
    await Promise.all([loadMap(), loadWorkspace(), loadRounds(), loadVersions()]);
    return true;
  } finally {
    if (ticket === loads) state.loading = false;
    render(); // also after a failure, so the page does not stay faded
    wake(); // a run opened while it is going shows its progress from the first seconds
  }
}

// The setup typed so far (goal, files, template, client, month) stays until a run is made from it.
function newRun() {
  leaveRun();
  Object.assign(state, { job: null, view: 'run', notice: '' });
}

// Fills New run from a past run: its playbook, goal and client, and the month after its month. Files and the
// template are chosen afresh, since a new run works on new files.
// A goal already typed is kept; a client or playbook that no longer exists is left unset.
async function reuseRun(id) {
  if (state.busy) return;
  state.busy = true;
  render();
  try {
    const job = await api(`/api/jobs/${encodeURIComponent(id)}`);
    if (playbooks().some((p) => p.id === job.module)) state.playbook = job.module;
    else toast('That run\'s playbook no longer exists, so the playbook is unchanged.');
    if (!(state.instructions || '').trim()) state.instructions = job.instructions || '';
    const known = clients().some((c) => c.id === job.client?.id);
    Object.assign(state, { runClient: '', clientSuggestion: null, clientDecided: false });
    if (known) chooseRunClient(job.client.id);
    const [year, month] = String(job.period || '').split('-').map(Number);
    state.period = year && month ? (month === 12 ? `${year + 1}-01` : `${year}-${String(month + 1).padStart(2, '0')}`) : '';
  } finally {
    state.busy = false;
    render();
  }
}

let intakeAbort = null;
async function inspectIntake(files, seq) {
  if (intakeAbort) intakeAbort.abort();
  intakeAbort = null;
  state.intake = null;
  state.intakeError = '';
  state.intakeBusy = Boolean(files.length);
  if (!files.length) return;
  const controller = new AbortController();
  intakeAbort = controller;
  try {
    const form = new FormData();
    for (const f of files) form.append('files', f, f.webkitRelativePath || f.name);
    const data = await api('/api/intake/inspect', { method: 'POST', body: form, signal: controller.signal });
    if (seq !== choices) return;
    state.intake = data;
  } catch (err) {
    if (seq !== choices || err?.name === 'AbortError') return;
    state.intake = null;
    state.intakeError = err?.message || 'Could not inspect selected files.';
  } finally {
    if (seq === choices) state.intakeBusy = false;
  }
}

// The source files for the next run, from the folder or file pickers, a drop or a Remove; the client suggestion
// and local intake check follow the files.
async function chooseSourceFiles(files) {
  const seq = ++choices; // a drop still being read loses to this choice
  state.files = files;
  state.intakeQuery = '';
  state.intakeFolders = new Set();
  render();
  await Promise.all([suggestClient(state.files), inspectIntake(state.files, seq)]);
  if (seq === choices) render();
}

// The files under a dropped folder, each keeping its path inside the folder as a chosen folder's files do.
async function droppedFiles(entries) {
  const files = [];
  const walk = async (entry, path) => {
    if (entry.isFile) {
      const file = await new Promise((done, fail) => entry.file(done, fail));
      if (path) Object.defineProperty(file, 'webkitRelativePath', { value: path + file.name });
      files.push(file);
    } else if (entry.isDirectory) {
      const reader = entry.createReader();
      for (;;) {
        const batch = await new Promise((done, fail) => reader.readEntries(done, fail)); // up to 100 at a time
        if (!batch.length) break;
        await Promise.all(batch.map((child) => walk(child, `${path}${entry.name}/`)));
      }
    }
  };
  await Promise.all(entries.map((entry) => walk(entry, '')));
  return files;
}

// While New run is on show, a file dropped anywhere on it is caught, so one that misses the drop area does not open
// in the tab in place of the app (and wash away what was typed); only the drop area takes it.
let choices = 0; // each choice of source files counts one; a slow folder read that a later choice overtook is dropped
const onSetup = () => Boolean($('#dropzone') || $('.picked'));
document.addEventListener('dragover', (e) => {
  if (!onSetup() || !e.dataTransfer?.types?.includes('Files')) return;
  e.preventDefault();
  $('#dropzone')?.classList.toggle('over', Boolean(e.target.closest?.('#dropzone')));
});
document.addEventListener('dragleave', (e) => e.target.closest?.('#dropzone')?.classList.remove('over'));
document.addEventListener('drop', async (e) => {
  if (!onSetup() || !e.dataTransfer?.types?.includes('Files')) return;
  e.preventDefault();
  $('#dropzone')?.classList.remove('over');
  if (!e.target.closest?.('#dropzone')) return;
  // The browser empties a drop once its handler first waits, so its entries and files are copied out now. A drop
  // that carries no folder entries (some apps drag plain files) gives its file list as it is.
  const entries = Array.from(e.dataTransfer.items).map((i) => i.webkitGetAsEntry?.()).filter(Boolean);
  const plain = Array.from(e.dataTransfer.files);
  const ticket = ++choices;
  try {
    const files = entries.length ? await droppedFiles(entries) : plain;
    if (ticket === choices && files.length) await chooseSourceFiles(files);
  } catch {
    toast('Those files could not be read. Try Choose folder instead.');
  }
});

async function uploadAndStart() {
  if (!state.job) {
    const form = new FormData();
    // The server copies the playbook's instructions and skills into the run; only its id is sent.
    form.append('playbook_id', currentPlaybook().id);
    if (state.period) form.append('period', state.period);
    form.append('instructions', state.instructions || '');
    if (state.runClient) form.append('client_id', state.runClient); // only a client the person chose
    if ((state.runName || '').trim()) form.append('name', state.runName.trim());
    for (const f of state.files) form.append('files', f, f.webkitRelativePath || f.name);
    if (state.template) form.append('template', state.template, state.template.name);
    const job = await api('/api/jobs', { method: 'POST', body: form });
    leaveRun();
    Object.assign(state, { job, files: [], template: null, runClient: '', clientSuggestion: null, clientDecided: false });
    Object.assign(state, { instructions: '', period: '', runName: '' }); // the next New run starts blank
    saveDrafts();
  }
  if (state.config?.configured) await api(jobUrl('/start'), { method: 'POST' });
  else toast('Files uploaded. Add OPENAI_API_KEY to .env and restart to run.');
  state.job = await api(jobUrl());
  state.jobs = await api('/api/jobs');
}

// --- Page addresses: Back, Forward and Refresh go by them (routes.js) ---------------------------------------------

let restoring = true; // until the page the app was opened at is on screen, and while going to an address
let starting = true; // until then, the page says Loading rather than showing New run
let replaceNext = false; // the next page takes the place of this one in history (a run just deleted)

// A new page on screen gets its own entry in the browser's history; `depth` counts the app's own entries, so a back
// arrow can tell whether there is a page of this app to go back to.
function syncAddress() {
  if (restoring) return;
  const want = pageAddress();
  if (!want || location.hash === want) return;
  if (replaceNext) history.replaceState(history.state, '', want);
  else history.pushState({ depth: (history.state?.depth || 0) + 1 }, '', want);
  replaceNext = false;
}

async function goTo({ view, id, version, review }) {
  if (view === 'run' || view === 'log') {
    if (state.job?.id !== id && !(await loadJob(id))) return; // overtaken: the page chosen since stays
    state.view = view;
    if (!review) closeReview();
    else if (!state.review && state.job.notes?.length) await openReview(null, render);
  } else if (view === 'playbook') await openPlaybook(id, { version });
  else if (view === 'client') await openClient(id, { keepTab: true, version });
  else if (view === 'new') newRun();
  else await openView(view);
}

// Opens the page the address names. One that is gone (a deleted run or playbook) opens its list, or New run.
async function followAddress(first = false) {
  restoring = true;
  const page = parseAddress(location.hash);
  try {
    await goTo(page);
  } catch (error) {
    const list = { playbook: 'playbooks', client: 'clients' }[page.view];
    if (list) await openView(list).catch(() => newRun());
    else newRun();
    toast(page.view === 'run' || page.view === 'log' ? 'That run could not be opened. It may have been deleted.' : error.message);
  } finally {
    // The address now names the page on show, without adding a step to Back.
    if (first || pageAddress() !== location.hash) history.replaceState({ ...history.state, depth: history.state?.depth || 0 }, '', pageAddress() || '#/new');
    restoring = starting = false;
    render();
  }
}
addEventListener('popstate', () => followAddress());

// A back arrow goes to the page before, as the browser's Back does; opened straight at this page, to its list.
async function goBack(list) {
  if (history.state?.depth > 0) history.back();
  else await openView(list);
}

// Actions that only change the screen; they run instantly.
const localActions = {
  'start-over': () => confirmStartOver(state.job.id),
  new: newRun,
  'no-template': () => (state.template = null),
  log: () => (state.view = 'log'),
  folder: () => $('#folder-picker').click(),
  files: () => $('#files-picker').click(),
  template: () => {
    // A run can build to a written format (.json) instead of filling a template.
    $('#template-picker').accept = state.deliverable === 'format' ? '.json' : '.xlsx';
    $('#template-picker').click();
  },
  'toggle-files': () => (state.showFiles = !state.showFiles),
  'toggle-rail': () => (state.rail = !state.rail),
  'toggle-checks': () => (state.checksOpen = !state.checksOpen),
  'allow-notify': () => askPermission(render),
  'close-file': closeFile,
  'skill-pick': () => $('#skill-picker').click(),
  attach: () => $('#attach-picker').click(),
  'wrap-up': () => state.wrapped.add(`${state.job.id}:${nearLimits()[0]?.seq}`),
  'show-versions': () => (state.showVersions = true),
  'hide-versions': () => (state.showVersions = false),
  'clear-files-search': () => {
    state.fileQuery = '';
    $('#files-q')?.focus();
  },
  'clear-intake-search': () => {
    state.intakeQuery = '';
    $('#intake-q')?.focus();
  },
  'clear-log-filters': () => {
    state.filter = 'all';
    state.search = '';
    $('#log-search')?.focus();
  },
  ...playbookDialogs,
  ...clientDialogs,
  ...offerLocal,
};
localActions['back-file'] = () => backFile(render);

// Actions that call the server; buttons are held while they run.
const serverActions = {
  ...offerServer,
  'refresh-config': refreshConfig,
  connection: async () => {
    const result = await api('/api/connection-check', { method: 'POST' });
    toast(`Connected to ${result.model}.`);
    await refreshConfig();
  },
  'save-settings': async () => {
    // A wrong value is named beside its field, here before sending and from the server's answer after.
    const errors = {};
    for (const name of Object.keys(state.settingsDraft)) {
      const problem = settingProblem(name, state.settingsDraft[name]);
      if (problem) errors[name] = problem;
    }
    state.settingsErrors = errors;
    if (Object.keys(errors).length) return showSettingError();
    try {
      state.settings = await api('/api/settings', { method: 'PUT', body: JSON.stringify({ values: settingsValues() }) });
    } catch (error) {
      if (!error.field) throw error;
      state.settingsErrors = { [error.field]: error.message };
      return showSettingError();
    }
    state.settingsDraft = { ...state.settings.values };
    state.settingsSaved = true;
    await refreshConfig(); // the run screen names the More steps amount from it
  },
  ...playbookActions,
  ...clientActions,
  'send-comments': async () => {
    await sendComments();
    await Promise.all([refreshJob(), refreshConfig(), refreshClients()]); // a remembered comment adds a version
  },
  start: uploadAndStart,
  interrupt: async () => {
    await api(jobUrl('/interrupt'), { method: 'POST' });
    await refreshJob();
  },
  'more-steps': async () => {
    await api(jobUrl('/more-steps'), { method: 'POST' });
    await refreshJob();
  },
  export: () => download(jobUrl('/logs'), `${state.job.id}.jsonl`),
  // A stopped run carries on from a kept version, or starts over; either way in a fresh sandbox.
  continue: async (number) => {
    await continueFrom(number);
    state.showVersions = false;
    await refreshJob();
    // Continued from the older version on show: it is now the latest.
    if (state.preview?.version) openFile(state.preview.path, render, { sheet: state.preview.data?.sheet, back: state.preview.back });
  },
  'send-reply': async () => {
    await sendReply();
    await refreshJob();
  },
};
for (const name of ['pause', 'resume', 'cancel']) {
  serverActions[name] = async () => {
    await api(jobUrl('/' + name), { method: 'POST' });
    await refreshJob();
  };
}

async function action(name, arg) {
  if (localActions[name]) {
    localActions[name]();
    if (!['folder', 'files', 'template', 'skill-pick', 'attach'].includes(name)) render();
    return;
  }
  state.busy = true;
  state.notice = '';
  render();
  try {
    await serverActions[name](arg);
  } catch (e) {
    state.notice = e.message;
  } finally {
    state.busy = false;
    render();
    wake();
  }
}

async function openView(view) {
  closeReview();
  state.view = view;
  state.notice = '';
  render();
  if (view === 'settings') await refreshSettings();
  else if (view === 'playbooks') await refreshConfig();
  else if (view === 'clients') [state.jobs] = await Promise.all([api('/api/jobs'), refreshClients()]);
  else return;
  render();
}

// Mark a row of an output sheet and fill in its sources in place: redrawing the sheet would lose the scroll position.
function markRow(tr) {
  state.row = Number(tr.dataset.row);
  $('.grid tr.sel')?.classList.remove('sel');
  tr.classList.add('sel');
  showProof(false);
  showRail();
  locateRow(showProof, placeFound); // fills in the page of each PDF source as the server finds it
}

// The list beside the file at full screen lights up the chosen row's sources. It is redrawn on its own, keeping its
// scroll, for the same reason as the proof; then the panel's record of its drawing is brought up to date, once.
function showRail() {
  const rail = $('.rail');
  if (rail) rail.innerHTML = railHtml();
  if ($('#files')) $('#files').__html = filesHtml();
}

// Open an output at a row, at full screen so the list beside it shows the row's sources.
async function openRow({ gotoPath: path, gotoSheet: sheet, gotoRow: row }) {
  if (!narrow.matches) state.full = true;
  await openFile(path, render, { sheet: sheet || null, row: Number(row) });
  if (state.preview?.path === path && state.row === Number(row)) locateRow(showProof, placeFound);
}

// Start a message to the agent about a file it could not place, leaving full screen so the message box shows.
function tellAbout(path) {
  const id = state.job.id;
  const draft = state.drafts[id] || '';
  state.drafts[id] = `${draft ? `${draft.trimEnd()}\n` : ''}${baseName(path)}: `;
  state.full = false;
  render();
  const box = $('#msg');
  box?.focus();
  box?.setSelectionRange(box.value.length, box.value.length);
}

// Redraw the row's sources in place. `done` also brings the panel's record of its drawing up to date, once, so the
// next redraw does not start over; doing it on every answer would rebuild the whole sheet each time.
function showProof(done) {
  const proof = $('#proof');
  if (proof) proof.innerHTML = proofHtml();
  if (done && proof) $('#files').__html = filesHtml();
}

// A source opened before the server found the row in it: outline what it found, at its page.
function placeFound(path, place) {
  const view = state.preview;
  if (!applyPlace(view, path, place)) return;
  const page = view.found.page; // where the search found the row, else the page the agent recorded
  if (page && page !== view.page) turnPage(page, render);
  else render();
}

// The line of a text file a click landed on, as the server wants a comment's spot described. Cells and places on a
// page are picked by pointer (see "Picking in the preview").
function spotAt(e, target) {
  const line = target('[data-line]');
  return line ? { path: state.preview.path, line: Number(line.dataset.line) } : null;
}

// Show an output as a kept version holds it, or the latest ('latest'). Comparing starts again from the plain file.
async function pickVersion(value) {
  const view = state.preview;
  if (!view) return;
  Object.assign(state.changes, { on: false, since: null, step: 0 });
  state.reply = null;
  await openFile(view.path, render, { sheet: view.data?.sheet || null, version: value === 'latest' ? null : Number(value), back: view.back });
}

// Open a sent comment's spot, from its row in the chat or in the file panel's list.
function openComment(key) {
  const [round, n] = key.split('.').map(Number);
  const sent = state.events.find((e) => e.name === 'feedback.sent' && e.round === round)?.comments?.find((c) => c.n === n);
  const c = sentComment(key)?.c || sent;
  if (!c) return;
  state.activeComment = key;
  foldComments({ open: true });
  const spot = Object.fromEntries(['path', 'sheet', 'cell', 'line', 'page', 'x', 'y', 'w', 'h'].filter((k) => c[k] != null).map((k) => [k, c[k]]));
  return openSpot(spot, render);
}

// Answer the agent's question with one click: a choice it offered, or leaving the choice to it.
async function answerWith(text) {
  if (state.busy || jobStatus() !== 'waiting' || !state.job.question || state.job.answer) return;
  state.busy = true;
  render();
  try {
    await api(jobUrl('/answer'), { method: 'POST', body: JSON.stringify({ answer: text }) });
    state.drafts[state.job.id] = ''; // a half-typed answer is no longer wanted
    saveDrafts();
    await refreshJob();
  } finally {
    state.busy = false;
    render();
    wake();
  }
}

async function sendText() {
  const id = state.job.id;
  const text = (state.drafts[id] || '').trim();
  const answering = jobStatus() === 'waiting' && state.job.question;
  // An answer carries no files: those added before the question stay, to go with the next message.
  const files = answering ? [] : attached().slice();
  if (!text && !files.length) return;
  state.drafts[id] = '';
  saveDrafts();
  if (!answering) state.attachments[id] = [];
  render();
  let sent = false;
  try {
    if (answering) await api(jobUrl('/answer'), { method: 'POST', body: JSON.stringify({ answer: text }) });
    else {
      // A message to a run that has stopped, a finished one included, starts it again.
      const form = new FormData();
      form.append('message', text);
      for (const f of files) form.append('files', f, f.name);
      await api(jobUrl('/message'), { method: 'POST', body: form });
    }
    sent = true;
    await refreshJob();
    state.jobs = await api('/api/jobs');
  } catch (e) {
    if (!sent) {
      state.drafts[id] = text; // keep what they typed and added only if the send itself failed
      saveDrafts();
      if (!answering) state.attachments[id] = files;
    } else {
      state.notice = `Your message was sent, but the screen could not refresh: ${e.message}`;
    }
    if (!sent) throw e;
  } finally {
    render();
    wake();
  }
}

// --- Event wiring ----------------------------------------------------------

document.addEventListener('click', async (e) => {
  const target = (selector) => e.target.closest(selector);
  let el;
  // A dropdown closes on any click outside it.
  if (state.menu && !target('.menu-wrap')) {
    state.menu = null;
    render();
  }
  try {
    let spot;
    if (await noteClick(target, render, refreshJob)) return wake();
    if (target('[data-close]')) $('#details').close();
    else if ((el = target('[data-mic]'))) await toggleVoice(el.dataset.mic);
    else if (target('[data-voice-dismiss]')) dismissVoiceNote();
    else if ((el = target('[data-menu]'))) {
      const opening = state.menu !== el.dataset.menu;
      state.menu = opening ? el.dataset.menu : null;
      render();
      if (opening && e.detail === 0) {
        // Opened via keyboard (Enter/Space): move focus straight into the first menu item so ArrowDown works immediately.
        $(`[data-menu="${CSS.escape(state.menu)}"]`)?.closest('.menu-wrap')?.querySelector('.drop button:not(:disabled)')?.focus();
      }
    } else if ((el = target('[data-run-rename]')) || (el = target('[data-run-delete]'))) {
      const id = el.dataset.runRename || el.dataset.runDelete;
      dialogReturn = `[data-menu="run:${CSS.escape(id)}"]`;
      state.menu = null;
      render();
      if (el.dataset.runRename) renameRun(id);
      else deleteRun(id);
    } else if ((el = target('[data-pick-version]'))) await pickVersion(el.dataset.pickVersion);
    else if ((el = target('[data-compare]'))) {
      Object.assign(state.changes, { since: el.dataset.compare ? Number(el.dataset.compare) : null, step: 0, jump: true });
      state.menu = null;
      render();
      await loadChanges(state.preview, render);
    } else if ((el = target('[data-change-step]'))) {
      stepChange(Number(el.dataset.changeStep));
      render();
    } else if ((el = target('[data-goto]'))) await openComment(el.dataset.goto);
    else if ((el = target('[data-link]'))) {
      const { link: path, linkSheet: sheet, linkCell: cell } = el.dataset;
      await openSpot({ path, ...(sheet ? { sheet } : {}), ...(cell ? { cell } : {}) }, render);
    } else if ((el = target('[data-reply]'))) {
      state.reply = { to: el.dataset.reply, text: '', round_id: null };
      state.activeComment = el.dataset.reply;
      render();
      $('#reply-text')?.focus();
    } else if (target('[data-reply-cancel]')) {
      state.reply = null;
      render();
    } else if ((el = target('[data-resolve]')) || (el = target('[data-reopen]'))) {
      await resolveComment(el.dataset.resolve || el.dataset.reopen, !!el.dataset.resolve);
      render();
    } else if (target('[data-show-resolved]')) {
      state.showResolved = !state.showResolved;
      render();
    }
    else if ((el = target('[data-comment]'))) {
      commentAction(el.dataset.comment);
      render();
    } else if ((el = target('[data-remember]'))) {
      chooseRemember(el.dataset.remember);
      typeOwn(state.review?.reply?.text); // kept with the answer being written
      render();
    } else if (target('#pop-root')) return;
    else if ((el = target('[data-pin]'))) {
      editPin(el.dataset.pin, e.clientX, e.clientY);
      render();
    } else if ((el = target('[data-drop-comment]'))) {
      dropComment(el.dataset.dropComment);
      render();
    } else if ((el = target('[data-forget]'))) {
      try {
        await forget(Number(el.dataset.forget), el.dataset.scope);
      } finally {
        await Promise.all([refreshConfig(), refreshClients()]); // refused or not, show what the latest version now is
        render();
      }
    } else if (target('[data-fold-comments]')) {
      foldComments();
      render();
    } else if ((el = target('[data-zoom]'))) {
      if (zoomAction(el.dataset.zoom)) render();
    } else if ((el = target('[data-unattach]'))) {
      attached().splice(Number(el.dataset.unattach), 1);
      render();
    } else if ((el = target('[data-action]'))) await action(el.dataset.action);
    else if ((el = target('[data-continue]'))) await action('continue', Number(el.dataset.continue));
    else if (await playbookClick(target, render)) return;
    else if (await clientClick(target, render)) return;
    else if ((el = target('[data-remove-file]'))) await chooseSourceFiles(state.files.filter((_, i) => i !== Number(el.dataset.removeFile))); else if ((el = target('[data-reuse-run]'))) await reuseRun(el.dataset.reuseRun);
    else if ((el = target('[data-use-client]'))) {
      chooseRunClient(el.dataset.useClient);
      render();
    }
    else if ((el = target('[data-mode]'))) setMode(el.dataset.mode);
    else if (target('[data-find]')) {
      if (state.find) closeFind();
      else openFind();
      render();
      $('#find-q')?.focus();
    } else if (target('[data-find-close]')) {
      closeFind();
      render();
    }
    else if ((el = target('[data-find-step]'))) await stepFind(Number(el.dataset.findStep), turnPage, render);
    else if ((el = target('[data-changes]'))) {
      const name = el.dataset.changes;
      state.changes[name] = !state.changes[name];
      if (name === 'on') Object.assign(state.changes, { step: 0, jump: state.changes.on });
      render();
      if (name === 'on') await loadChanges(state.preview, render);
    }
    else if (commenting() && target('[data-line]') && (spot = spotAt(e, target))) {
      // In Comment mode a click on a line starts a comment there; cells and pages are picked by pointer below.
      writeAt(spot, e.clientX, e.clientY);
      render();
    }
    else if ((el = target('[data-answer]'))) await answerWith(el.dataset.answer);
    else if ((el = target('[data-back]'))) await goBack(el.dataset.back);
    else if ((el = target('[data-view]'))) await openView(el.dataset.view);
    else if ((el = target('[data-job]'))) {
      // The run already open is shown as it was left (its preview, its scroll), not loaded afresh.
      if (state.job?.id === el.dataset.job) {
        state.view = 'run';
        render();
      } else await loadJob(el.dataset.job);
    }
    else if ((el = target('[data-download]'))) {
      const version = el.dataset.fileVersion ? `&version=${el.dataset.fileVersion}` : ''; // an older version on show
      await download(fileUrl('file', el.dataset.download, version), baseName(el.dataset.download));
      const left = String(el.dataset.download).startsWith('outputs/') && !version ? notesMissing() : '';
      if (left) toast(`Downloaded with ${left}`);
    }
    else if ((el = target('[data-goto-path]'))) await openRow(el.dataset);
    else if ((el = target('[data-tell]'))) tellAbout(el.dataset.tell);
    else if ((el = target('[data-open]'))) {
      const from = target('.proof') && state.preview;
      const back = from ? { path: from.path, sheet: from.data?.sheet, row: state.row } : null;
      // A source opened from a row opens where the row's values are, with them outlined, at the spot of the value
      // the link stands for when it is known.
      const path = el.dataset.open;
      const found = from ? foundFor(path) : null;
      const spot = el.dataset.spot ? JSON.parse(el.dataset.spot) : {};
      // A link that names its page (the figure was read there) wins over where the row as a whole was found.
      if (found && spot.page) {
        if (found.page !== spot.page) found.boxes = []; // the boxes the search drew are on its own page
        found.page = found.pinned = spot.page;
      }
      const ring = spot.cell || spot.line ? { path, ...spot } : null;
      await openFile(path, render, { back, found, ring, sheet: spot.sheet || null, page: spot.page || found?.page || 1 });
    } else if ((el = target('[data-sheet]'))) await openFile(state.open, render, { sheet: el.dataset.sheet, back: state.preview?.back, version: state.preview?.version });
    else if ((el = target('[data-page]'))) await turnPage(Number(el.dataset.page), render);
    else if ((el = target('tr[data-row]'))) markRow(el);
    else if ((el = target('[data-group]'))) {
      const id = Number(el.dataset.group);
      state.toggled.set(id, el.getAttribute('aria-expanded') !== 'true');
      slide(id, state.toggled.get(id));
    } else if ((el = target('[data-act]'))) openAct(el);
    else if ((el = target('[data-act-code]'))) {
      state.actCode = true;
      render();
    } else if ((el = target('[data-startup]'))) {
      // The start-up steps: the panel while the run starts, or the line they fold into once the agent started.
      const key = el.dataset.startup;
      state.toggled.set(key, el.getAttribute('aria-expanded') !== 'true');
      slide(key, state.toggled.get(key));
    } else if ((el = target('[data-plan]'))) {
      keepPlanOpen(el.getAttribute('aria-expanded') !== 'true');
      slide('plan', state.planOpen);
    } else if ((el = target('[data-sources]'))) {
      const open = el.getAttribute('aria-expanded') !== 'true';
      state.sourcesOpen = open ? state.job.id : null;
      slide('sources', open);
      if (open) inView('.sources');
    } else if ((el = target('[data-segment]'))) {
      const { segment: name, value } = el.dataset;
      if (name === 'deliverable') {
        state.deliverable = value;
        state.template = null;
        saveDrafts();
      } else {
        state.settingsDraft[name] = value;
        state.settingsSaved = false;
      }
      render();
    } else if ((el = target('[data-toggle]'))) {
      const name = el.dataset.toggle;
      const [on, off] = state.settings.options[name].choices; // a two-way choice shown as a switch
      const v = state.settingsDraft;
      v[name] = on === undefined ? !v[name] : v[name] === on ? off : on;
      state.settingsSaved = false;
      // Update switches that don't reveal/hide rows in place so the knob slide transition actually plays.
      if (name !== 'voice_live' && name !== 'notify') {
        const isOn = on === undefined ? Boolean(v[name]) : v[name] === on;
        el.classList.toggle('on', isOn);
        el.setAttribute('aria-checked', String(isOn));
        const save = $('[data-action="save-settings"]');
        if (save) {
          const changed = settingsChanged();
          save.disabled = state.busy || !changed;
          save.title = changed ? '' : 'No unsaved changes';
        }
        $('.page-head .controls [role="status"]')?.remove();
      } else {
        render();
      }
      if (name === 'notify' && v[name]) await askPermission(render); // the browser asks once, on this click
    } else if ((el = target('[data-step]'))) {
      const { step: name, delta } = el.dataset;
      const option = state.settings.options[name];
      state.settingsDraft[name] = Math.min(option.high, Math.max(option.low, state.settingsDraft[name] + Number(delta)));
      state.settingsSaved = false;
      render();
    } else if ((el = target('[data-fold]'))) {
      const name = el.dataset.fold;
      state.openFolders.has(name) ? state.openFolders.delete(name) : state.openFolders.add(name);
      render();
    } else if ((el = target('[data-preview-row]'))) {
      await openFile(state.open, render, {
        sheet: state.preview?.data?.sheet || null,
        startRow: Number(el.dataset.previewRow),
        back: state.preview?.back,
        version: state.preview?.version,
      });
    } else if ((el = target('[data-ws-rename]'))) {
      dialogReturn = focusSelector(el);
      renameRecord(el.dataset.wsRename, el.dataset.wsLabel);
    } else if ((el = target('[data-lesson-save]')) || (el = target('[data-lesson-dismiss]'))) {
      const [round, n] = (el.dataset.lessonSave || el.dataset.lessonDismiss).split(':');
      const act = el.dataset.lessonSave ? 'save' : 'dismiss';
      state.busy = true;
      render();
      try {
        await api(jobUrl(`/lessons/${encodeURIComponent(round)}/${encodeURIComponent(n)}`), {
          method: 'POST',
          body: JSON.stringify({ action: act }),
        });
        await Promise.all([refreshJob(), refreshConfig(), refreshClients()]);
      } finally {
        state.busy = false;
        render();
      }
    } else if ((el = target('[data-intake-folder]'))) {
      const name = el.dataset.intakeFolder;
      state.intakeFolders.has(name) ? state.intakeFolders.delete(name) : state.intakeFolders.add(name);
      render();
    } else if ((el = target('[data-source-group]'))) {
      state.sourceGroup = el.dataset.sourceGroup;
      render();
    } else if ((el = target('[data-filter]'))) {
      state.filter = el.dataset.filter;
      render();
    } else if ((el = target('[data-event]'))) {
      const item = state.events.find((x) => String(x.seq) === el.dataset.event);
      if (item) detail(item);
    }
  } catch (err) {
    toast(err.message);
  }
});

document.addEventListener('keydown', (e) => {
  if (noteKey(e, render)) return e.preventDefault(); // the key is used up, so a picked number is not typed as well
  if (reviewing()) return;
  // Cmd/Ctrl+F searches the file on show, in place of the browser's own search of the whole page.
  if ((e.metaKey || e.ctrlKey) && !e.altKey && e.key?.toLowerCase() === 'f' && state.view === 'run' && canFind(state.preview)) {
    e.preventDefault();
    openFind();
    render();
    $('#find-q')?.select();
    return;
  }
  if (e.target?.id === 'find-q' && (e.key === 'Enter' || e.key === 'Escape')) {
    e.preventDefault();
    if (e.key === 'Escape') {
      closeFind();
      return render();
    }
    return stepFind(e.shiftKey ? -1 : 1, turnPage, render);
  }
  if (e.key === 'Escape' && state.menu) {
    const was = state.menu;
    state.menu = null;
    render();
    return $(`[data-menu="${was}"]`)?.focus(); // back to the button that opened it
  }
  if (e.key === 'Escape' && e.target?.id === 'reply-text') {
    state.reply = null;
    return render();
  }
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.target?.id === 'reply-text') {
    e.preventDefault();
    return $('#reply-form').requestSubmit();
  }
  if (e.key === 'Escape' && (state.commentDraft || drag)) {
    dropPick();
    state.commentDraft = null;
    saveDrafts();
    render();
    return $('.comment-btn')?.focus();
  }
  // Arrow-key navigation inside open custom menus (.drop) and tab bars (.filter, .group-by, .output-bar, .sheet-tabs).
  if (e.target instanceof Element) {
    if (e.key === 'ArrowDown' && e.target.matches('[data-menu]')) {
      const menuId = e.target.dataset.menu;
      if (state.menu !== menuId) {
        state.menu = menuId;
        render();
      }
      const first = $(`[data-menu="${CSS.escape(menuId)}"]`)?.closest('.menu-wrap')?.querySelector('.drop button:not(:disabled)');
      if (first) {
        e.preventDefault();
        return first.focus();
      }
    }
    const menu = e.target.closest('.drop[role="menu"]');
    if (menu && ['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) {
      const items = [...menu.querySelectorAll('button:not(:disabled)')];
      const i = items.indexOf(e.target);
      if (items.length && i !== -1) {
        e.preventDefault();
        const next = e.key === 'Home' ? 0 : e.key === 'End' ? items.length - 1 : (i + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
        return items[next].focus();
      }
    }
    const bar = e.target.closest('.filter, .group-by, .output-bar, .sheet-tabs');
    if (bar && ['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) {
      const tabs = [...bar.querySelectorAll('button:not(:disabled)')];
      const i = tabs.indexOf(e.target);
      if (tabs.length && i !== -1) {
        e.preventDefault();
        const next = e.key === 'Home' ? 0 : e.key === 'End' ? tabs.length - 1 : (i + (e.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
        return tabs[next].focus();
      }
    }
  }
  if (e.key === 'Escape' && e.target?.id === 'files-q' && state.fileQuery) {
    state.fileQuery = ''; // Esc in the find box clears it first
    return render();
  }
  if (e.key === 'Escape' && e.target?.id === 'intake-q' && state.intakeQuery) {
    state.intakeQuery = '';
    return render();
  }
  if (e.key === 'Escape' && state.full && state.view === 'run' && !document.querySelector('dialog[open]')) {
    state.full = false;
    return render();
  }
  // Esc on an opened version of a playbook's or client's History goes back to the list, as Back does.
  const rec = { playbook: state.book, client: state.client }[state.view];
  if (e.key === 'Escape' && rec?.tab === 'history' && rec.open && !document.querySelector('dialog[open]')) return void leaveVersion(rec, render);
  // Ctrl/Cmd with +, - or 0 zooms the file on show, in place of the browser's zoom of the whole page.
  const zoomKey = { '=': 'in', '+': 'in', '-': 'out', 0: 'reset' }[e.key];
  if (zoomKey && (e.metaKey || e.ctrlKey) && !e.altKey && state.view === 'run' && state.open && canZoom()) {
    e.preventDefault();
    if (zoomAction(zoomKey)) render();
    return;
  }
  // C flips the preview between View and Comment; Shift+C while in Comment mode pins a comment at a valid spot by keyboard.
  const writing = e.target instanceof Element && e.target.matches('input, textarea, select, [contenteditable]');
  if (e.key === 'C' && e.shiftKey && !writing && !e.metaKey && !e.ctrlKey && !e.altKey && commenting() && state.preview?.data && !state.commentDraft) {
    const view = state.preview;
    const kind = view.data.kind;
    let spot = null;
    let anchorEl = null;
    if (kind === 'sheet' || kind === 'csv') {
      anchorEl = $('.grid tr.sel td[data-cell]') || $('.grid td[data-cell]');
      if (anchorEl) spot = { path: view.path, cell: anchorEl.dataset.cell, ...(view.data.sheet ? { sheet: view.data.sheet } : {}) };
    } else if (kind === 'text' || kind === 'markdown' || kind === 'docx') {
      anchorEl = $('.doc .ln[data-line]');
      if (anchorEl) spot = { path: view.path, line: Number(anchorEl.dataset.line) };
    } else if (kind === 'pages' || kind === 'image') {
      anchorEl = $('.stage');
      spot = { path: view.path, x: 0.5, y: 0.5, ...(kind === 'pages' ? { page: view.page } : {}) };
    }
    if (!spot) return;
    e.preventDefault();
    const box = anchorEl?.getBoundingClientRect();
    writeAt(spot, box ? box.left + 24 : 240, box ? box.top + 24 : 200);
    return render();
  }
  if (e.key?.toLowerCase() === 'c' && !e.shiftKey && !writing && !e.metaKey && !e.ctrlKey && !e.altKey && $('.comment-btn') && !state.commentDraft) {
    return setMode(state.previewMode === 'view' ? 'comment' : 'view');
  }
  if (!(e.target instanceof Element)) return;
  if (e.key === 'Enter' && e.target.matches('tr[data-row]') && commenting() && state.preview?.data && !state.commentDraft) {
    const td = e.target.querySelector('td[data-cell]');
    if (td) {
      e.preventDefault();
      const rect = td.getBoundingClientRect();
      writeAt({ path: state.preview.path, cell: td.dataset.cell, ...(state.preview.data.sheet ? { sheet: state.preview.data.sheet } : {}) }, rect.left + 24, rect.top + 16);
      return render();
    }
  }
  if (e.key === 'Enter' && e.target.matches('.doc .ln[data-line]') && commenting() && state.preview?.data && !state.commentDraft) {
    e.preventDefault();
    const rect = e.target.getBoundingClientRect();
    writeAt({ path: state.preview.path, line: Number(e.target.dataset.line) }, rect.left + 24, rect.top + 16);
    saveDrafts();
    return render();
  }
  if (e.key === 'Enter' && e.target.matches('tr[data-event], tr[data-row]')) e.target.click();
  // Enter sends a comment or a request to the agent; Shift+Enter starts a new line in a comment.
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.target.id === 'note') {
    e.preventDefault();
    $('#comment-form').requestSubmit();
  }
  // While the agent's question is open, a number picks that choice; the next number goes to the answer box.
  const picks = [...document.querySelectorAll('.question [data-choice]')];
  const typing = e.target.matches('input, textarea, select') || $('#details').open || state.commentDraft || e.metaKey || e.ctrlKey || e.altKey;
  if (picks.length && /^[1-9]$/.test(e.key) && !typing) {
    const n = Number(e.key);
    if (n <= picks.length) picks[n - 1].click();
    else if (n === picks.length + 1) {
      e.preventDefault();
      $('#msg')?.focus();
    }
  }
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.target.id === 'msg') {
    e.preventDefault();
    $('#composer').requestSubmit();
  }
});

// --- Picking in the preview ---------------------------------------------------
// In Comment mode a press on a cell starts a block that follows the pointer (shift-click extends the last one), and a
// press on a page or picture draws a box; letting go opens the comment box for what was picked. A press that does
// not move picks one cell, or a point on the page. While the pointer moves, only the picked cells' classes or the
// box's size change: redrawing a 500-row sheet on every move would lag behind the pointer.

function setMode(mode) {
  if (state.commentDraft) commentAction('away'); // a comment being typed is kept, as a click elsewhere keeps it
  state.previewMode = mode === 'comment' ? 'comment' : 'view';
  dropPick();
  render();
}

let drag = null;
let anchor = null; // the cell a shift-click block starts from, on this file and sheet
const EDGES = ['sel', 't', 'b', 'l', 'r'];

// The block from one cell to another, as C3 or C3:E5, or null when it would be larger than a comment can cover.
function block(from, to) {
  const cells = blockCells(`${from}:${to}`);
  if (cells.length > MAX_BLOCK) return null;
  const [[r1, c1], [r2, c2]] = [cells[0], cells[cells.length - 1]];
  const name = (r, c) => `${columnName(c)}${r}`;
  return cells.length === 1 ? name(r1, c1) : `${name(r1, c1)}:${name(r2, c2)}`;
}

function showBlock(cell) {
  for (const td of drag.marked) td.classList.remove(...EDGES);
  const cells = blockCells(cell);
  const [[top, left], [bottom, right]] = [cells[0], cells[cells.length - 1]];
  drag.marked = cells.map(([r, c]) => drag.tds.get(`${columnName(c)}${r}`)).filter(Boolean);
  for (const td of drag.marked) {
    const [, letters, row] = /^([A-Z]+)(\d+)$/.exec(td.dataset.cell);
    const r = Number(row);
    const c = blockCells(`${letters}1`)[0][1];
    td.classList.add('sel', ...[r === top && 't', r === bottom && 'b', c === left && 'l', c === right && 'r'].filter(Boolean));
  }
}

function showBox(pick) {
  Object.assign(drag.area.style, { left: `${pick.x * 100}%`, top: `${pick.y * 100}%`, width: `${pick.w * 100}%`, height: `${pick.h * 100}%` });
}

function stageShare(e, stage) {
  const box = stage.querySelector('img').getBoundingClientRect();
  const share = (at, from, size) => Math.min(1, Math.max(0, (at - from) / size));
  return [share(e.clientX, box.left, box.width), share(e.clientY, box.top, box.height)];
}

// Take the drag's own marks off the page: they were drawn straight onto it, not by a redraw.
function endDrag() {
  for (const td of drag.marked || []) td.classList.remove(...EDGES);
  drag.area?.remove();
  const ended = drag;
  drag = null;
  return ended;
}

function dropPick() {
  if (drag) endDrag();
}

document.addEventListener('pointerdown', (e) => {
  if (e.button !== 0 || !commenting() || state.commentDraft || !state.preview?.data || e.target.closest('.pin')) return;
  const view = state.preview;
  const td = e.target.closest('td[data-cell]');
  const stage = !td && e.target.closest('[data-stage]');
  if (!td && !stage) return;
  e.preventDefault(); // no text selection while dragging
  try {
    e.target.setPointerCapture(e.pointerId); // the drag ends here even if the pointer leaves the window
  } catch {
    // a pointer the browser no longer tracks: the drag still works while it stays over the preview
  }
  drag = { pointer: e.pointerId, view };
  if (td) {
    const here = td.dataset.cell;
    const place = `${view.path}!${view.data.sheet || ''}`;
    const from = e.shiftKey && anchor?.place === place && block(anchor.cell, here) ? anchor.cell : here;
    anchor = { place, cell: from };
    Object.assign(drag, { kind: 'cells', from, marked: [], tds: new Map([...document.querySelectorAll('td[data-cell]')].map((el) => [el.dataset.cell, el])) });
    drag.pick = { cell: block(from, here) };
    showBlock(drag.pick.cell);
  } else {
    const [x, y] = stageShare(e, stage);
    Object.assign(drag, { kind: 'box', x, y, stage, area: document.createElement('span') });
    drag.area.className = 'area live';
    stage.append(drag.area);
    drag.pick = { x, y, w: 0, h: 0 };
    showBox(drag.pick);
  }
});

document.addEventListener('pointermove', (e) => {
  if (!drag || e.pointerId !== drag.pointer) return;
  if (drag.kind === 'cells') {
    const td = document.elementFromPoint(e.clientX, e.clientY)?.closest('td[data-cell]');
    const cell = td && block(drag.from, td.dataset.cell); // past the size limit the block stops growing
    if (cell && cell !== drag.pick.cell) showBlock((drag.pick = { cell }).cell);
    return;
  }
  const [x, y] = stageShare(e, drag.stage);
  drag.pick = { x: Math.min(drag.x, x), y: Math.min(drag.y, y), w: Math.abs(x - drag.x), h: Math.abs(y - drag.y) };
  showBox(drag.pick);
});

document.addEventListener('pointerup', (e) => {
  if (!drag || e.pointerId !== drag.pointer) return;
  const { view, kind, pick } = endDrag();
  if (state.preview !== view) return render(); // the file changed under the drag
  const round = (v) => Math.round(v * 10000) / 10000;
  let spot;
  if (kind === 'cells') spot = { path: view.path, cell: pick.cell, ...(view.data.sheet ? { sheet: view.data.sheet } : {}) };
  else {
    const box = pick.w > 0.01 || pick.h > 0.01; // a press that barely moved is a point, as a click always was
    spot = { path: view.path, x: round(pick.x), y: round(pick.y), ...(box ? { w: round(pick.w), h: round(pick.h) } : {}) };
    if (view.data.kind === 'pages') spot.page = view.page;
  }
  writeAt(spot, e.clientX, e.clientY);
  render();
});

// A drag the browser takes over (a touch scroll, a context menu) leaves nothing picked behind.
document.addEventListener('pointercancel', dropPick);
document.addEventListener('contextmenu', dropPick);

let searchTimer;
// Full screen is offered only on a wide window. A window made narrow while in full screen leaves it, so the panel
// gets its Close and Back again.
const narrow = matchMedia('(max-width: 1000px)');
function leaveFullWhenNarrow() {
  if (narrow.matches && state.full) {
    state.full = false;
    render();
  }
}
narrow.addEventListener('change', leaveFullWhenNarrow);
addEventListener('resize', leaveFullWhenNarrow);
addEventListener('resize', () => placeCallout());
addEventListener('resize', placePop); // the comment box keeps beside its spot, or becomes a sheet below 560 wide

document.addEventListener('input', (e) => {
  const { id, value } = e.target;
  if (e.target.matches?.('#details input[aria-invalid="true"]')) clearDialogProblem(e.target);
  if (id === 'msg') {
    state.drafts[state.job.id] = value;
    saveDrafts();
    syncComposer();
  }
  if (id === 'run-instructions') {
    state.instructions = value;
    saveDrafts();
    syncSetup(); // a goal in words is enough to start, so the marks and Start run follow the typing
  }
  if (id === 'note' && state.commentDraft) {
    state.commentDraft.text = value;
    saveDrafts();
  }
  if (id === 'note-own' && state.review?.reply) typeOwn(value);
  if (id === 'reply-text' && state.reply) {
    state.reply.text = value;
    syncReply();
  }
  if (id === 'find-q' && state.find) typed(value, turnPage, render);
  if (id === 'files-q') {
    state.fileQuery = value;
    // As in the log search, the list is filtered once typing pauses, not redrawn on every key.
    clearTimeout(searchTimer);
    searchTimer = setTimeout(render, 150);
  }
  if (id === 'intake-q') {
    state.intakeQuery = value;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(render, 150);
  }
  if (id === 'playbook-text') startDraft(state.book, value);
  if (id === 'client-notes') typeNotes(value);
  if (id === 'tune') {
    state.book.ask = value;
    saveDrafts();
  }
  if (id === 'playbook-text' || id === 'tune') syncPlaybook();
  if (id === 'period') {
    state.period = value;
    saveDrafts();
    syncSetup();
  }
  if (id === 'run-name') {
    state.runName = value;
    saveDrafts();
  }
  if (e.target.dataset.setting) {
    state.settingsDraft[e.target.dataset.setting] = value;
    state.settingsSaved = false;
    $('.page-head .controls [role="status"]')?.remove();
    syncSettings(e.target.dataset.setting, value);
    const save = $('[data-action="save-settings"]'); // Save is lit once something differs from what is saved
    if (save) {
      const changed = settingsChanged();
      save.disabled = state.busy || !changed;
      save.title = changed ? '' : 'No unsaved changes';
    }
  }
  if (id === 'log-search') {
    state.search = value;
    // Wait for a pause in typing before filtering the log.
    clearTimeout(searchTimer);
    searchTimer = setTimeout(render, 150);
  }
});

document.addEventListener('change', async (e) => {
  if (e.target.matches('[data-playbook]')) {
    state.playbook = e.target.value;
    saveDrafts();
  }
  else if (e.target.matches('[data-run-client]')) chooseRunClient(e.target.value);
  else if (e.target.dataset.setting && state.settingsErrors) {
    // A number is checked once it has been typed, and its message shown beside it.
    const name = e.target.dataset.setting;
    const problem = settingProblem(name, e.target.value);
    if (problem) state.settingsErrors[name] = problem;
    else delete state.settingsErrors[name];
  }
  else if (e.target.id === 'skill-picker') {
    const file = e.target.files[0];
    e.target.value = '';
    if (file) await uploadSkill(file, render);
  }
  else if (e.target.matches('[data-nav]')) {
    const value = e.target.value;
    try {
      if (value === 'new') newRun();
      else if (value.startsWith('job:')) return await loadJob(value.slice(4));
      else return await openView(value);
    } catch (err) {
      toast(err.message);
    }
  } else if (e.target.id === 'folder-picker' || e.target.id === 'files-picker') {
    const files = Array.from(e.target.files);
    e.target.value = '';
    await chooseSourceFiles(files); // the names may point to a known client, offered beside the client box
  } else if (e.target.id === 'attach-picker') {
    const files = Array.from(e.target.files);
    e.target.value = '';
    return attach(files);
  } else if (e.target.id === 'template-picker') {
    state.template = e.target.files[0] || null;
    e.target.value = '';
  } else return;
  render();
});

// A problem with what a dialog asks for shows in the dialog, under the name box, not in a toast behind it. Typing
// in the box clears it, and the dialog is drawn afresh each time it opens, so Cancel leaves nothing behind.
function dialogProblem(form, message) {
  const box = form.querySelector('input[name="name"]');
  form.querySelector('.problem')?.remove();
  const problem = document.createElement('p');
  problem.className = 'problem';
  problem.id = 'dialog-problem';
  problem.setAttribute('role', 'alert');
  problem.textContent = message;
  if (box) {
    box.closest('label').after(problem);
    box.classList.add('bad');
    box.setAttribute('aria-invalid', 'true');
    box.setAttribute('aria-describedby', problem.id);
    box.focus();
  } else form.querySelector('.end').before(problem);
}

function clearDialogProblem(box) {
  box.closest('form')?.querySelector('.problem')?.remove();
  box.classList.remove('bad');
  box.removeAttribute('aria-invalid');
  box.removeAttribute('aria-describedby');
}

document.addEventListener('submit', async (e) => {
  const form = e.target.id;
  if (!['composer', 'comment-form', 'tune-form', 'book-form', 'reply-form', 'run-form', 'note-form'].includes(form)) return;
  e.preventDefault();
  if (form === 'reply-form') return action('send-reply');
  if (form === 'note-form') return saveOwn(render).catch((error) => toast(error.message));
  const needed = e.target.querySelector('[data-need-name]');
  if (needed && !needed.value.trim()) return dialogProblem(e.target, 'Enter a name.');
  try {
    if (form === 'composer') return await sendText();
    if (form === 'run-form') {
      if (e.target.dataset.does === 'rename-record') {
        const label = e.target.elements.name.value.trim();
        await decideWorkspace(e.target.dataset.id, 'rename', { label });
        $('#details')?.close();
        return render();
      }
      const starting = e.target.dataset.does === 'start-over';
      if ((await submitRun(e.target)) === state.job?.id) {
        newRun(); // the run on show was deleted: New run takes its place in history, so Back does not reach it
        replaceNext = true;
      }
      if (starting) {
        state.showVersions = false;
        await refreshJob();
        wake();
      }
      return render();
    }
    if (form === 'comment-form') keepComment();
    else if (form === 'book-form') (await submitClientDialog(e.target)) || (await submitDialog(e.target));
    else {
      const ask = state.book.ask.trim();
      if (!ask) return;
      const asking = askTune(ask);
      render(); // show the request and that the agent is working on it
      await asking;
    }
    if (form === 'book-form') await refreshConfig();
  } catch (err) {
    if (form === 'book-form' && $('#details').open) return dialogProblem(e.target, err.message);
    toast(err.message);
  }
  render();
});

// --- Zoom with the wheel, and files dropped on the conversation ----------------

// Ctrl/Cmd with the scroll wheel, or a pinch on a trackpad, zooms the file on show, not the page.
document.addEventListener(
  'wheel',
  (e) => {
    if (!(e.ctrlKey || e.metaKey) || !e.target.closest?.('#files .files-body') || !canZoom()) return;
    e.preventDefault();
    if (wheelZoom(e.deltaY)) render();
  },
  { passive: false },
);

let resizing;
window.addEventListener('resize', () => {
  clearTimeout(resizing);
  resizing = setTimeout(() => state.zoom.fit && applyZoom(), 100); // Fit follows the window
});

const canAttach = () => state.view === 'run' && !!$('#composer [data-action="attach"]:not(:disabled)');
let dragDepth = 0;
const dropShown = (on) => $('.chat')?.classList.toggle('dropping', on);
document.addEventListener('dragenter', (e) => {
  if (!e.dataTransfer?.types?.includes('Files') || !e.target.closest?.('.chat') || !canAttach()) return;
  dragDepth += 1;
  dropShown(true);
});
document.addEventListener('dragleave', (e) => {
  if (!e.target.closest?.('.chat')) return;
  dragDepth = Math.max(0, dragDepth - 1);
  if (!dragDepth) dropShown(false);
});
document.addEventListener('dragover', (e) => {
  if (e.target.closest?.('.chat') && canAttach() && e.dataTransfer?.types?.includes('Files')) e.preventDefault();
});
document.addEventListener('drop', (e) => {
  if (!e.target.closest?.('.chat') || !canAttach()) return;
  e.preventDefault();
  dragDepth = 0;
  dropShown(false);
  attach(Array.from(e.dataTransfer.files || []));
});

// --- Polling ---------------------------------------------------------------

// One look at the open run at a time. A button press while the regular look is out waits for it and then looks
// again, so an older answer can never land after a newer one (Pause flashing back, an answered question unlocking).
let refreshing = null;
let refreshQueued = null;
function refreshJob() {
  if (refreshQueued) return refreshQueued;
  if (!refreshing) return (refreshing = fetchJob().finally(() => (refreshing = null)));
  refreshQueued = refreshing.catch(() => {}).then(() => {
    refreshQueued = null;
    return refreshJob();
  });
  return refreshQueued;
}

// The server hands out events 500 at a time (store.py), so a long run is read to its end before it is drawn: it opens
// whole rather than filling in over several looks, with older items animating in as if new.
const EVENT_PAGE = 500;
async function allEvents(id, after = 0) {
  const all = [];
  for (;;) {
    const page = await api(`/api/jobs/${encodeURIComponent(id)}/events?after=${after}`);
    all.push(...page);
    if (page.length < EVENT_PAGE) return all;
    after = page[page.length - 1].seq;
  }
}

async function fetchJob() {
  if (!state.job) return;
  const id = state.job.id;
  const after = state.events.reduce((n, ev) => Math.max(n, ev.seq), 0);
  const [job, events] = await Promise.all([api(`/api/jobs/${id}`), allEvents(id, after)]);
  if (state.job?.id !== id) return;
  const statusChanged = job.status !== state.job.status;
  state.connectionError = '';
  if (!(job.updated_at < state.job.updated_at)) state.job = job; // an answer kept while this look was out is newer
  const seen = new Set(state.events.map((ev) => ev.seq));
  const fresh = events.filter((ev) => !seen.has(ev.seq));
  state.events.push(...fresh);
  // The agent added a lesson to the playbook: its new version is needed at once, to offer Undo beside the lesson.
  if (fresh.some((ev) => ev.name === 'lesson.saved')) [state.config] = await Promise.all([api('/api/config'), refreshClients()]);
  await Promise.all([loadMap(), loadWorkspace(false), loadRounds(), loadVersions()]);
  await freshenOpenFile(render); // a file on show follows the run's newest save
  if (statusChanged) state.jobs = await api('/api/jobs');
}

let listedAt = 0; // when the run list was last fetched for other runs going meanwhile

// The next regular look is booked when the last one ends, from how busy the run was then. A press that sets a run
// going (Start, Send, Resume) books it again from the run's new state, so live progress shows within seconds rather
// than after the idle wait.
let pollTimer;
let pollBusy = false;
let pollAgain = false;
function wake() {
  if (pollBusy) pollAgain = true;
  else {
    clearTimeout(pollTimer);
    pollTimer = setTimeout(poll, 1500);
  }
}

async function poll() {
  clearTimeout(pollTimer);
  pollBusy = true;
  try {
    await pollOnce();
  } finally {
    pollBusy = false;
  }
  // While a run works the screen asks every 1.5 seconds: each ask reads one job row and only the events since the last.
  const idle = isActive() || (jobStatus() === 'waiting' && state.job?.answer) || state.book?.tests?.running ? 1500 : 8000;
  pollTimer = setTimeout(poll, pollAgain ? 1500 : idle);
  pollAgain = false;
}

async function pollOnce() {
  if (state.job && !state.polling && !state.loading) {
    state.polling = true;
    try {
      await refreshJob();
    } catch (e) {
      state.connectionError = e.message;
    } finally {
      state.polling = false;
    }
    render();
  }
  // Other runs going meanwhile are looked at too, so one that asks, finishes or stops can say so (alerts.js).
  try {
    const others = state.jobs?.some((j) => j.id !== state.job?.id && (inGroup('active', j.status) || j.status === 'waiting'));
    if (others && Date.now() - listedAt > 8000) {
      listedAt = Date.now(); // at most every 8 seconds, however often the open run is looked at
      state.jobs = await api('/api/jobs');
    }
    await noticeRuns(state.jobs, loadJob, render);
  } catch {
    // the next round looks again
  }
  try {
    await refreshPlaybookTab(render); // a check of past corrections fills in while its tab is open
  } catch {
    // the next round tries again
  }
}

initVoice(render);
// Back on the tab: the mark a run left on it clears.
document.addEventListener('visibilitychange', () => clearMark(render));
addEventListener('focus', () => clearMark(render));
// The microphone button takes the focus on a click, so the cursor's place in the box is noted first.
document.addEventListener('pointerdown', (e) => {
  const mic = e.target.closest?.('[data-mic]');
  if (mic) rememberCaret(mic.dataset.mic);
}, true); // prettier-ignore
// Ctrl+M in a box with a microphone starts or stops speaking into it.
document.addEventListener('keydown', (e) => {
  if (!e.ctrlKey || e.metaKey || e.altKey || e.key.toLowerCase() !== 'm' || !e.target.id) return;
  if (!document.getElementById(`mic-${e.target.id}`)) return;
  e.preventDefault();
  e.stopPropagation();
  toggleVoice(e.target.id);
}, true); // prettier-ignore
render();
setInterval(tick, 1000);
(async () => {
  try {
    await Promise.all([refreshConfig(), refreshSettings(), refreshClients()]); // refreshSettings keeps its own error for its page
    state.jobs = await api('/api/jobs');
  } catch (e) {
    state.notice = e.message;
  }
  await followAddress(true); // the page the address names: after a Refresh, the one that was on show
  poll();
})();
