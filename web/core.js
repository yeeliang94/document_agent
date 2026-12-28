// Shared state, small helpers and the network calls. The screens (thread.js, files.js, pages.js) read from here;
// app.js owns rendering and the event wiring.

export const $ = (selector) => document.querySelector(selector);
// The first child of every <select>: a button showing the chosen option, so a long name is cut short with "…"
// beside the arrow (styles.css, Drop-downs).
export const SELECT_BUTTON = '<button type="button"><selectedcontent></selectedcontent></button>';

export const esc = (value) =>
  String(value ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  );
export const attr = (name, on) => (on ? name : '');

const icons = {
  layers: 'M12 2L2 7l10 5 10-5-10-5ZM2 17l10 5 10-5M2 12l10 5 10-5',
  plus: 'M12 5v14M5 12h14',
  x: 'M18 6L6 18M6 6l12 12',
  back: 'M15 6l-6 6 6 6',
  chev: 'M9 6l6 6-6 6',
  tick: 'M5 12.5l4.5 4.5L19 7',
  down: 'M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3',
  clip: 'M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 8.84l-8.59 8.57a2 2 0 0 1-2.83-2.83l8.49-8.48',
  up: 'M12 20V8M7 13l5-5 5 5M5 4h14',
  find: 'M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16ZM21 21l-4.35-4.35',
  up1: 'M6 15l6-6 6 6',
  minus: 'M5 12h14',
  expand: 'M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7',
  shrink: 'M4 14h6v6M20 10h-6V4M14 10l7-7M3 21l7-7',
  down1: 'M6 9l6 6 6-6',
  more: 'M7 12a1 1 0 11-2 0 1 1 0 012 0zM13 12a1 1 0 11-2 0 1 1 0 012 0zM19 12a1 1 0 11-2 0 1 1 0 012 0z',
  comment: 'M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h7M16 5h6M19 2v6',
  mic: 'M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3ZM19 10v2a7 7 0 0 1-14 0v-2M12 19v3',
  stop: 'M6 6h12v12H6Z',
  spin: 'M12 4a8 8 0 108 8',
  send: 'M12 19V5M5 12l7-7 7 7',
  file: 'M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8ZM14 2v6h6',
  open: 'M7 17L17 7M7 7h10v10',
  warn: 'M12 3.5a8.5 8.5 0 110 17 8.5 8.5 0 010-17zM12 8v5M12 16v.01',
  bad: 'M12 3.5a8.5 8.5 0 110 17 8.5 8.5 0 010-17zM9.5 9.5l5 5M14.5 9.5l-5 5',
  paused: 'M9.5 7v10M14.5 7v10',
  idle: 'M12 4.5a7.5 7.5 0 110 15 7.5 7.5 0 010-15z',
  read: 'M2.5 12s3.5-6 9.5-6 9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6zM12 14.5a2.5 2.5 0 100-5 2.5 2.5 0 000 5z',
};
export const icon = (name) => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${icons[name]}"/></svg>`;
export const btn = (action, label, kind = 'quiet', disabled = false, glyph = '') =>
  `<button class="btn ${kind}" data-action="${action}" ${attr('disabled', disabled)}>${glyph ? icon(glyph) : ''}${esc(label)}</button>`;
// A long name is cut in the middle, so its end (the month, the version, the file type) stays readable; CSS shrinks
// the start only, and never below a few letters (.cut in styles.css). While a find is on, the match is marked.
const KEEP = 12;
export function nameHtml(name, query = '') {
  name = String(name ?? '');
  const at = query ? name.toLowerCase().indexOf(query.toLowerCase()) : -1;
  // Marks the match within one part of the name; a match across the cut is marked in each part it touches.
  const part = (text, from) => {
    if (at < 0) return esc(text);
    const a = Math.max(0, at - from);
    const b = Math.min(text.length, at + query.length - from);
    return a >= b ? esc(text) : `${esc(text.slice(0, a))}<mark>${esc(text.slice(a, b))}</mark>${esc(text.slice(b))}`;
  };
  if (name.length <= KEEP + 6) return `<span class="cut"><span class="start">${part(name, 0)}</span></span>`;
  const cut = name.length - KEEP;
  return `<span class="cut"><span class="start">${part(name.slice(0, cut), 0)}</span><span class="end">${part(name.slice(cut), cut)}</span></span>`;
}

// The agent's own records among a run's outputs: its notes and summary, shown apart from what it made for the person,
// and the two files the app reads for itself, not listed at all.
export const HIDDEN_OUTPUTS = ['document_map.json', 'provenance.json'];
export const isNote = (name) => name === 'notes.md' || /(^|_)processing_summary\.txt$/i.test(name);
// A check the agent wrote for itself (check_report.json) is never a result. Any other data file counts as one only when
// nothing else was made, or when the person asked for JSON, in the goal, a message or a comment.
const isData = (name) => /\.json$/i.test(name);
const isOwnCheck = (name) => isData(name) && /(^|[^a-z])(checks?|validation|qa)([^a-z]|$)/i.test(name);
const askedForData = () =>
  [state.job?.instructions, ...state.events.filter((e) => e.type === 'user').flatMap((e) => [e.message, ...(e.comments || []).map((c) => c.text)])]
    .some((text) => /\bjson\b/i.test(text || '')); // prettier-ignore
const isDeliverable = (name, all) => {
  if (HIDDEN_OUTPUTS.includes(name) || isNote(name)) return false;
  if (!isData(name) || !all.some((a) => !isData(a.name) && !isNote(a.name))) return true;
  return !isOwnCheck(name) && askedForData();
};
// The files that are not the agent's own records: what the person came for, data files after the rest.
export const deliverables = (job) => {
  const all = job?.artifacts || [];
  return all.filter((a) => isDeliverable(a.name, all)).sort((a, b) => isData(a.name) - isData(b.name));
};

// Facts read as one line, joined by commas: "Reads monthly payslips, 2 programs". A full stop ending a fact goes.
export const facts = (...parts) =>
  parts
    .map((part) => String(part || '').trim())
    .filter(Boolean)
    .map((part, i, all) => (i < all.length - 1 ? part.replace(/\.$/, '') : part))
    .join(', ');

export const pill = (tone, label) => `<span class="pill ${tone}">${esc(label)}</span>`;
// A status as a small icon (DESIGN.md, Colour). Its words, with any detail, are its hover hint and its name for screen
// readers. A problem can take keyboard focus, so its detail can be read without a mouse.
const STATUS_ICONS = { ok: 'tick', warn: 'warn', bad: 'bad', live: 'spin', paused: 'paused', idle: 'idle', read: 'read' };
export const status = (tone, words) =>
  `<span class="status ${tone}" role="img" aria-label="${esc(words)}" title="${esc(words)}"${tone === 'warn' || tone === 'bad' ? ' tabindex="0"' : ''}>${icon(STATUS_ICONS[tone] || 'idle')}</span>`;

// Whether the plan at the top of a run shows every step: closed unless the person opened it, kept in this browser.
const PLAN_KEY = 'di-plan-open';
function planKept() {
  try {
    return localStorage.getItem(PLAN_KEY) === '1';
  } catch {
    return false; // storage blocked: the plan starts folded
  }
}
export function keepPlanOpen(open) {
  state.planOpen = open;
  try {
    localStorage.setItem(PLAN_KEY, open ? '1' : '0');
  } catch {
    // storage blocked: the choice lasts this visit only
  }
}

const DRAFTS_KEY = 'di-drafts';
function readDrafts() {
  try {
    return JSON.parse(sessionStorage.getItem(DRAFTS_KEY) || '{}') || {};
  } catch {
    return {};
  }
}
const keptDrafts = readDrafts();

export function saveDrafts() {
  try {
    const existing = readDrafts();
    const bookDrafts = { ...(existing.books || {}) };
    for (const [id, b] of Object.entries(state.books || {})) {
      if (b && (b.draft !== null || b.ask)) bookDrafts[id] = { draft: b.draft, base: b.base || null, ask: b.ask || '' };
      else delete bookDrafts[id];
    }
    const clientDrafts = { ...(existing.clients || {}) };
    for (const [id, c] of Object.entries(state.clientPages || {})) {
      if (c && c.draft !== null) clientDrafts[id] = { draft: c.draft, base: c.base || null };
      else delete clientDrafts[id];
    }
    const draftObj = state.commentDraft && state.job?.id
      ? { job: state.job.id, draft: { ...state.commentDraft, at: undefined } }
      : null;
    sessionStorage.setItem(
      DRAFTS_KEY,
      JSON.stringify({
        instructions: state.instructions || '',
        period: state.period || '',
        runName: state.runName || '',
        deliverable: state.deliverable || 'template',
        playbook: state.playbook || '',
        runClient: state.runClient || '',
        drafts: state.drafts || {},
        comments: state.comments || {},
        commentDraft: draftObj,
        sending: state.sending || null,
        books: bookDrafts,
        clients: clientDrafts,
      }),
    );
  } catch {
    // storage blocked or full: drafts still live in memory for this visit
  }
}

export function savedCommentDraft(jobId) {
  const saved = readDrafts().commentDraft;
  return saved && saved.job === jobId ? saved.draft : null;
}

export function savedBookDraft(id) {
  return readDrafts().books?.[id] || null;
}
export function savedClientDraft(id) {
  return readDrafts().clients?.[id] || null;
}

export const state = {
  view: 'run', // run | playbooks | playbook | clients | client | settings | log
  playbook: keptDrafts.playbook || '', // the playbook a new run will use
  book: null, // the playbook page that is open; see playbooks.js
  books: {}, // each playbook opened in this visit, with any edit not yet saved
  clients: [], // every client, with its latest version; see clients.js
  client: null, // the client page that is open
  clientPages: {}, // each client opened in this visit, with any edit not yet saved
  runClient: keptDrafts.runClient || '', // the client a new run follows, only ever one the person chose
  clientSuggestion: null, // the client the chosen files point to, offered beside the client box
  clientDecided: false, // the person took or turned down the suggestion
  comments: keptDrafts.comments || {}, // comments pinned to files and not yet sent, by job id; see comments.js
  commentDraft: null, // the comment being written
  previewMode: 'view', // view: clicks in the preview check things; comment: clicks and drags make comments
  rounds: [], // the rounds of comments already sent on the open run
  roundsKey: '',
  versions: [], // the outputs kept at each save of the open run, newest first; see versions.js
  versionsKey: '',
  showVersions: false, // the stopped card shows the list of earlier versions
  sending: keptDrafts.sending || null, // the round of comments being sent, kept until the server has it
  reply: null, // the reply being written under a sent comment: { to: '1.2', text, round_id }
  review: null, // the review of the agent's notes, while open: the note on show, its source, the answer being written; see notes.js
  notesOpen: new Set(), // the folds under the result that are open: smaller points, files, what was done
  activeComment: '', // the sent comment last opened from the chat or the list, as '1.2'
  showResolved: false, // the file panel lists the resolved comments too
  menu: null, // the dropdown open in the file panel: 'version', 'since' or 'more'
  links: { key: '', found: {} }, // cells and files named in the agent's words, by text; see links.js
  forgotten: new Set(), // remembered comments taken back out of the playbook in this visit
  config: null,
  job: null,
  jobs: [],
  events: [],
  seen: 0, // highest event number already drawn, so only newer items animate in
  toggled: new Map(), // work blocks, stages and thinking notes the user opened or closed by hand: id to open or not
  act: null, // the action opened in full, by its event number; see thread.js
  actCode: false, // the opened action shows its code
  scripts: {}, // each opened action's code and what it printed, as fetched: { code, output } or { error }
  planOpen: planKept(), // the plan at the top of the run opened in full; kept in this browser for every run
  motion: null, // the part opened or closed by the click being drawn now, so it slides: { key, open }; see app.js slide
  sourcesOpen: null, // the run whose report shows the sources it rests on, by id
  wrapped: new Set(), // near-limit cards answered with Let it wrap up, as "job id:event number"
  files: [],
  template: null,
  period: keptDrafts.period || '', // a reporting month, for work that has one
  runName: keptDrafts.runName || '', // a name typed for the next run; empty, the run is named from its month and playbook
  deliverable: keptDrafts.deliverable || 'template', // a new run fills a template or builds to a format
  instructions: keptDrafts.instructions || '', // what the agent should produce, as typed on the New run page; kept when the playbook changes
  drafts: keptDrafts.drafts || {},
  attachments: {}, // files waiting to go with the next message, by job id
  open: null, // the file shown in the Files panel
  zoom: { level: 100, fit: false }, // how large the file on show is drawn; see zoom.js
  full: false, // the file on show fills the window
  preview: null, // { path, data, sheet, page, image, error }
  row: null,
  find: null, // the find bar in the preview, while open; see review.js
  // The preview shows what changed since the last round (since: null) or since a version (its number); `step` is the
  // change in focus, for Previous and Next.
  changes: { on: false, only: false, since: null, step: 0, jump: false },
  places: null, // where the selected row was found in its PDF sources
  map: null, // the agent's decision for each file, by stored path
  mapKey: '',
  itemKind: '', // what the agent calls one record it grouped the sources by ("voucher")
  provenance: null, // where the agent says each output row came from (files.js loadMap)
  previewRows: Infinity, // rows of an output sheet the preview shows; paginated past 500
  workspace: null, // unified records, bidirectional links, and exception queue (files.js loadWorkspace)
  workspaceKey: '',
  wsBusy: '', // target_id currently saving a decision
  intake: null, // local pre-run intake report from POST /api/intake/inspect
  intakeBusy: false,
  intakeError: '',
  intakeQuery: '',
  intakeFolders: new Set(),
  sourceGroup: null, // 'items', 'folders', or 'attention' when chosen; by item when the agent named items
  fileQuery: '', // the find box over the source files
  openFolders: new Set(), // folders and items folded or unfolded by a click, against how they start
  checksOpen: false, // the checks, folded into one line, unfolded
  rail: true, // at full screen with a file open, the list of files beside it
  showFiles: false,
  filter: 'all',
  search: '',
  busy: false,
  polling: false,
  loading: false,
  connectionError: '',
  notice: '',
  token: sessionStorage.getItem('di-token') || '',
  settings: null,
  settingsDraft: null,
  settingsSaved: false,
  settingsError: '',
  settingsErrors: {}, // a refused value's sentence, by setting, shown beside its field
};

// --- Derived state ---------------------------------------------------------

export const playbooks = () => state.config?.playbooks || [];
export const currentPlaybook = () => playbooks().find((p) => p.id === state.playbook) || playbooks()[0];
export const jobStatus = () => state.job?.status || 'ready';
// Status groups come from the server (/api/config) so the buttons always match what the API allows.
export const inGroup = (group, status = jobStatus()) => !!state.config?.statuses?.[group]?.includes(status);
export const isActive = () => !!state.job && inGroup('active');
export const isWarning = (event) => ['warn', 'warning', 'error'].includes(String(event.level).toLowerCase());

export const STATUS = {
  ready: ['', 'Ready'],
  queued: ['live', 'Queued'],
  running: ['live', 'Working'],
  pausing: ['live', 'Pausing'],
  paused: ['', 'Paused'],
  waiting: ['warn', 'Needs you'],
  completed: ['ok', 'Finished'],
  partial: ['warn', 'Partly done'],
  failed: ['bad', 'Failed'],
  cancelled: ['', 'Cancelled'],
};

const MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
// An output's status: checked when it passed its checks, a draft before.
export const outputStatus = (a) =>
  a.status === 'validated' ? status('ok', 'Checked: passed its checks') : a.status === 'draft' ? status('warn', 'Draft: not yet passed its checks') : '';

export function jobTitle(job) {
  if (job.name) return job.name; // the name the person gave the run
  // The run list carries the playbook's name; a run made before playbooks carries only its module.
  const named = typeof job.playbook === 'string' ? job.playbook : job.playbook?.name;
  const label = named || playbooks().find((p) => p.id === job.module)?.name || job.module || '';
  const [year, month] = String(job.period || '').split('-');
  const goal = String(job.title || job.instructions || '').split('\n')[0].trim();
  // Without a month picked, the first month and year the goal names ("October 2026"), as people name their runs.
  const namedMonth = goal.match(new RegExp(`\\b(${MONTH_NAMES.join('|')}) (\\d{4})\\b`, 'i'));
  const when = month
    ? new Date(year, month - 1).toLocaleString('en', { month: 'long', year: 'numeric' })
    : namedMonth ? `${namedMonth[1][0].toUpperCase()}${namedMonth[1].slice(1).toLowerCase()} ${namedMonth[2]}` : '';
  // A run with no month at all is told apart by how its goal begins.
  if (!when && goal) return brief(goal, 48);
  return `${when} ${label.toLowerCase()}`.trim() || 'Run';
}

// Text cut at a whole word with an ellipsis when longer than width, so a shortened line reads as shortened; a single
// word longer than width is cut inside it (the same rule as brief() in app/engine/agent.py).
export function brief(text, width) {
  if (text.length <= width) return text;
  const cut = text.slice(0, width - 1).replace(/\s+\S*$/, '');
  return cut.length < width - 1 ? `${cut} …` : `${cut}…`;
}

// Every date a person reads (a bare time of day uses fmtTime): "20 Nov", "20 Nov, 01:06" with time, and the year added when it is not this year
// ("20 Nov 2025"). Months are spelled here, not by the browser, whose British "Sept" has four letters.
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const two = (n) => String(n).padStart(2, '0');
export function dateText(t, { time = false, seconds = false } = {}) {
  const d = new Date(t);
  if (!t || Number.isNaN(d.getTime())) return '';
  const year = d.getFullYear() === new Date().getFullYear() ? '' : ` ${d.getFullYear()}`;
  const clock = time ? `, ${two(d.getHours())}:${two(d.getMinutes())}${seconds ? `:${two(d.getSeconds())}` : ''}` : '';
  return `${d.getDate()} ${MONTHS[d.getMonth()]}${year}${clock}`;
}

// Runs that would read the same in a list get the time they were started beside the name, so each can be told
// apart without opening it. Maps a run's id to that time, or '' when its name is already unique.
export function telling(jobs) {
  const titles = jobs.map((j) => jobTitle(j));
  const times = jobs.map((j) => dateText(j.created_at, { time: true }));
  const count = (list, i) => list.filter((x, k) => x === list[i] && titles[k] === titles[i]).length;
  return Object.fromEntries(
    jobs.map((j, i) => {
      if (titles.filter((t) => t === titles[i]).length < 2) return [j.id, ''];
      // Two started in the same minute are told apart by the second.
      return [j.id, count(times, i) > 1 ? dateText(j.created_at, { time: true, seconds: true }) : times[i]];
    }),
  );
}

export const baseName = (path) => String(path || '').split('/').pop();
export const extension = (path) => (baseName(path).includes('.') ? baseName(path).split('.').pop() : '');
export const sources = () => (state.job?.files || []).filter((f) => f.role !== 'template');

// The stored file a path refers to. The agent names paths inside the packet, which are the tail of a stored path.
export function storedPath(path) {
  const wanted = String(path || '').replace(/\\/g, '/');
  if (!wanted || !state.job) return null;
  const files = state.job.files || [];
  const hit = files.find((f) => f.path === wanted) || files.find((f) => f.path.endsWith('/' + wanted));
  if (hit) return hit.path;
  const output = (state.job.artifacts || []).find((a) => a.path === wanted || a.name === baseName(wanted));
  return output ? output.path : null;
}

export const fmtTime = (t) =>
  t ? new Date(t).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' }) : '';
export const bytes = (n) => (n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.ceil((n || 0) / 1024)} KB`);
// A money figure from the cost API: cents, or less than a cent.
export const money = (usd) => (usd >= 0.01 || !usd ? `$${usd.toFixed(2)}` : '<$0.01');
export const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
export function duration(ms) {
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  return m < 60 ? `${m}m ${s % 60}s` : `${Math.floor(m / 60)}h ${m % 60}m`;
}

// --- Network ---------------------------------------------------------------

// A short message at the bottom of the screen. `action` is one button's HTML (an Undo), handled like any other click.
export function toast(message, action = '') {
  const box = $('#toast');
  box.innerHTML = `<span>${esc(message)}</span>${action}`;
  box.classList.toggle('acts', !!action);
  box.classList.add('visible');
  clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(hideToast, action ? 10000 : 6000);
}
export const hideToast = () => $('#toast').classList.remove('visible');

// The app's own small dialog asks for the access token. Requests refused at the same moment share one dialog,
// and one Cancel stands for all of them, so the box does not come straight back for each.
let declinedAt = 0;
let asking = null;
function askToken() {
  if (Date.now() - declinedAt < 2000) return Promise.resolve(null);
  return (asking ||= new Promise((done) => {
    const box = document.createElement('dialog');
    box.innerHTML = `<div class="dialog-head"><h2>Access token</h2></div>
      <form class="dialog-body" method="dialog"><input class="field" name="token" type="password" aria-label="Access token" autocomplete="off" required>
        <div class="end"><button type="button" class="btn quiet" data-token-cancel>Cancel</button><button class="btn primary" value="ok">Continue</button></div></form>`;
    box.querySelector('[data-token-cancel]').addEventListener('click', () => box.close(''));
    box.addEventListener('close', () => {
      const token = box.returnValue === 'ok' ? box.querySelector('input').value.trim() : '';
      if (!token) declinedAt = Date.now();
      asking = null;
      box.remove();
      done(token || null);
    });
    document.body.append(box);
    box.showModal();
  }));
}

export async function request(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (state.token) headers.set('Authorization', `Bearer ${state.token}`);
  // JSON unless the body says otherwise: a form or a file (a recording) carries its own type.
  if (options.body && !(options.body instanceof FormData) && !(options.body instanceof Blob) && !headers.has('Content-Type'))
    headers.set('Content-Type', 'application/json');
  const sent = state.token;
  let res = await fetch(path, { ...options, headers });
  if (res.status === 401) {
    // Several requests refused at once ask once: those after the first use the token it was given.
    const token = state.token && state.token !== sent ? state.token : await askToken();
    if (token) {
      state.token = token;
      sessionStorage.setItem('di-token', token);
      headers.set('Authorization', `Bearer ${token}`);
      res = await fetch(path, { ...options, headers });
    }
  }
  if (!res.ok) {
    let detail, field;
    try {
      ({ detail, field } = await res.json()); // field: the setting or form field the sentence is about
    } catch {}
    const error = new Error(typeof detail === 'string' ? detail : detail?.message || `Request failed (${res.status})`);
    error.status = res.status;
    error.field = field;
    throw error;
  }
  return res;
}

export async function api(path, options = {}) {
  const res = await request(path, options);
  return res.status === 204 ? null : res.json();
}

// A file fetched with the access token, as a link the page can show in an <img> or hand to the browser to save.
export async function blobUrl(path) {
  return URL.createObjectURL(await (await request(path)).blob());
}

export async function download(path, name) {
  const url = await blobUrl(path);
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

export const jobUrl = (rest = '') => `/api/jobs/${encodeURIComponent(state.job.id)}${rest}`;
export const fileUrl = (route, path, more = '') => jobUrl(`/${route}?path=${encodeURIComponent(path)}${more}`);
