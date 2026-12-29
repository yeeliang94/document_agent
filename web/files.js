// The Files panel: what the run made, the files the person gave it and the agent's notes, and a viewer for any of them.

import {
  api, attr, baseName, deliverables, HIDDEN_OUTPUTS, isNote, nameHtml, blobUrl, esc, extension, fileUrl, icon, inGroup, isActive, jobUrl, sources,
  outputStatus, state, status, storedPath,
} from './core.js'; // prettier-ignore
import {
  barHtml, blockCells, canComment, changedSpots, columnName, commenting, isBox, pendingHtml, pin, pinsOn, sentHtml, sentPin, sentPinsOn,
} from './comments.js'; // prettier-ignore
import {
  canFind, changedOnly, changeInFocus, changesBarHtml, changesOn, findBarHtml, isFound, loadChanges, marked, pageMarksHtml,
  placeHtml, rowProof, searchPdf, startMarks,
} from './review.js'; // prettier-ignore
import { versionMenuHtml, versionsOf } from './versions.js';
import { inline, lineLook, lineRoles, plainFor } from './markdown.js';
import { fullHtml, resetZoom, zoomHtml } from './zoom.js';

// What the agent decided about a source, as a status (DESIGN.md). In the list only a problem shows; a file set aside
// as not relevant is greyed instead.
const DECISIONS = {
  used: ['ok', 'Used'],
  reference: ['ok', 'Reference'],
  not_relevant: ['idle', 'Not relevant'],
  unclear: ['warn', 'Unclear'],
};

// --- What the agent recorded about each source file -------------------------

// The agent saves its file-by-file decisions, and where each row came from, with the outputs. Reload them when either
// file changes.
export async function loadMap() {
  const job = state.job;
  const saved = job?.artifacts?.find((a) => a.name === 'document_map.json');
  const proof = job?.artifacts?.find((a) => a.name === 'provenance.json');
  const version = (a) => (a ? `${a.size}.${a.modified ?? ''}` : '-');
  const key = saved || proof ? `${job.id}:${version(saved)}:${version(proof)}` : '';
  if (key === state.mapKey) return false;
  state.mapKey = key;
  state.map = null;
  state.itemKind = '';
  state.provenance = null;
  if (!key) return true;
  // Each loads on its own, so one that fails does not take the other with it; a failure tries again on the next
  // refresh. The server has already turned the row record's paths into stored ones.
  const [map, records] = await Promise.all([
    saved ? api(jobUrl('/document-map')).catch(() => null) : { files: [] },
    proof ? api(jobUrl('/provenance')).catch(() => null) : { records: null },
  ]);
  if (state.job?.id !== job.id) return false;
  if (!map || !records) state.mapKey = '';
  if (map) {
    state.map = {};
    for (const f of map.files) {
      const stored = storedPath(f.path);
      if (stored) state.map[stored] = f;
    }
    state.itemKind = map.item_kind || '';
  }
  state.provenance = records?.records || null;
  state.previewRows = records?.paginated ? Infinity : records?.preview_rows || Infinity;
  return true;
}

let workspaceSeq = 0;

export async function loadWorkspace(force = false) {
  const job = state.job;
  if (!job?.id) {
    state.workspace = null;
    state.workspaceKey = '';
    return false;
  }
  const saved = job.artifacts?.find((a) => a.name === 'document_map.json');
  const proof = job.artifacts?.find((a) => a.name === 'provenance.json');
  const key = `${job.id}:${job.status}:${saved?.size ?? 0}:${saved?.modified ?? ''}:${proof?.size ?? 0}:${proof?.modified ?? ''}:${(job.files || []).length}`;
  if (!force && key === state.workspaceKey) return false;
  state.workspaceKey = key;
  const seq = ++workspaceSeq;
  try {
    const data = await api(jobUrl('/workspace'));
    if (state.job?.id !== job.id || seq !== workspaceSeq) return false;
    state.workspace = data;
    return true;
  } catch {
    if (seq === workspaceSeq) {
      state.workspace = null;
      state.workspaceKey = '';
    }
    return false;
  }
}

export async function decideWorkspace(targetId, action, { note = '', label = '' } = {}) {
  const jobId = state.job?.id;
  const seq = ++workspaceSeq;
  const data = await api(jobUrl('/workspace/decision'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ target_id: targetId, action, note, label }),
  });
  if (state.job?.id !== jobId || seq !== workspaceSeq) return data;
  state.workspace = data;
  return data;
}

// Files the agent has opened so far, read from its activity: the files its scripts name, and for runs made by
// the earlier engine, the file each tool worked on.
function touched() {
  const read = new Set();
  for (const e of state.events) {
    const paths = e.type === 'engine' && Array.isArray(e.files) ? e.files : e.type === 'tool' ? [e.arguments?.path] : [];
    for (const path of paths) {
      const stored = storedPath(path);
      if (stored) read.add(stored);
    }
  }
  return read;
}

// The agent's decision on a file: its status tone, its word and its reason. Null before the map is saved.
export function decisionOf(path) {
  const entry = state.map?.[path];
  if (!entry) return null;
  const [tone, label] = (Object.hasOwn(DECISIONS, entry.decision) && DECISIONS[entry.decision]) || ['warn', 'Undecided'];
  return { tone, label, reason: entry.reason || '' };
}

// The mark beside a source in the list: only what needs a look. An unclear file says why on hover; before the map is
// saved, a file the agent has opened shows that it was read.
function sourceMark(path, seen) {
  const decision = decisionOf(path);
  if (decision) return decision.tone === 'warn' ? status('warn', decision.reason ? `${decision.label}: ${decision.reason}` : decision.label) : '';
  return seen.has(path) ? status('read', 'Read by the agent') : '';
}

// --- Where sources went in the output ---------------------------------------

// Rows as words: "row 9", "rows 8 to 11", "rows 2, 5 and 9 to 12".
export function rowsText(rows) {
  const runs = [];
  for (const n of rows) {
    const last = runs.at(-1);
    if (last && n === last[1] + 1) last[1] = n;
    else runs.push([n, n]);
  }
  const parts = runs.map(([a, b]) => (a === b ? `${a}` : `${a} to ${b}`));
  const joined = parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts.at(-1)}` : parts[0];
  return `${rows.length === 1 ? 'row' : 'rows'} ${joined}`;
}

const outputPath = (name) => (state.job?.artifacts || []).find((a) => a.name === name)?.path || null;

// The first output sheet the agent says these files fed, and the rows there.
function outputRows(paths) {
  const wanted = new Set(paths);
  let hit = null;
  for (const record of state.provenance || []) {
    if (!record.rows.length || !record.sources.some((s) => wanted.has(s.path))) continue;
    hit ||= { file: record.file, sheet: record.sheet, rows: new Set() };
    if (hit.file === record.file && hit.sheet === record.sheet) for (const n of record.rows) hit.rows.add(n);
  }
  if (!hit || !outputPath(hit.file)) return null;
  return { ...hit, path: outputPath(hit.file), rows: [...hit.rows].sort((a, b) => a - b) };
}

// Whether a row of an output can be opened at: the preview shows only the sheet's first rows.
const inPreview = (row) => row <= (state.previewRows ?? Infinity);

// A link to an output row, as an arrow at a line's right edge (DESIGN.md, "Go to the output").
function toOutput(paths) {
  const hit = outputRows(paths);
  if (!hit || !inPreview(hit.rows[0])) return '';
  const words = `${hit.file}, ${hit.sheet}, ${rowsText(hit.rows)}`;
  return `<button class="to" data-goto-path="${esc(hit.path)}" data-goto-sheet="${esc(hit.sheet ?? '')}" data-goto-row="${hit.rows[0]}" aria-label="Open ${esc(words)}" title="Open in the output: ${esc(words)}">${icon('open')}</button>`;
}

// Every row the agent says this source fed, by output sheet: [{file, sheet, path, rows: [{row, values}], later}].
// `later` are the ranges past what a preview shows, kept as ranges.
function usedIn(path) {
  const by = new Map();
  for (const record of state.provenance || []) {
    const mine = record.sources.filter((s) => s.path === path);
    if (!mine.length) continue;
    const key = `${record.file}|${record.sheet}`;
    if (!by.has(key)) by.set(key, { file: record.file, sheet: record.sheet, path: outputPath(record.file), rows: new Map(), later: [] });
    const values = [...new Set(mine.flatMap((s) => s.values))];
    for (const [first, last] of record.later || []) by.get(key).later.push({ first, last, values });
    for (const n of record.rows) {
      const known = by.get(key).rows.get(n) || [];
      by.get(key).rows.set(n, [...new Set([...known, ...values])]);
    }
  }
  return [...by.values()].map((g) => ({ ...g, rows: [...g.rows].sort((a, b) => a[0] - b[0]).map(([row, values]) => ({ row, values })) }));
}

// The sources of the output row that is chosen, so the list beside the file can light them up.
function linkedPaths() {
  const data = state.preview?.data;
  if (!state.row || !data?.row_sources) return new Set();
  return new Set((data.row_sources[state.row] || []).map((s) => storedPath(s.path)).filter(Boolean));
}

// --- The list --------------------------------------------------------------
// The Quiet system list (DESIGN.md, "The Files panel"): a thin page outline, the name with its type muted, then marks
// on the right edge (a status icon, the arrow to the output, a count). The name is one button; marks sit beside it,
// never inside it.

const named = (name, query = '') => {
  const ext = extension(name);
  const base = ext ? name.slice(0, -(ext.length + 1)) : name;
  // A find that reaches into the type ("pdf", "inv.pdf") is marked there too.
  const tail = ext ? `.${ext}` : '';
  const hit = query ? name.toLowerCase().indexOf(query.toLowerCase()) : -1;
  const at = hit - base.length;
  const a = Math.max(0, at);
  const b = at + query.length;
  const end = hit >= 0 && b > 0 ? `${esc(tail.slice(0, a))}<mark>${esc(tail.slice(a, b))}</mark>${esc(tail.slice(b))}` : esc(tail);
  return `<span class="typed">${nameHtml(base, query)}${tail ? `<span class="ext">${end}</span>` : ''}</span>`;
};
const marks = (inner) => (inner ? `<span class="marks">${inner}</span>` : '');

// One file. `linked` lights it up as a source of the chosen output row (in the list beside a file at full screen).
function row(path, name, { right = '', dim = false, linked = false, query = '', label = name } = {}) {
  const cls = ['frow', dim ? 'dim' : '', linked ? 'linked' : ''].filter(Boolean).join(' ');
  return `<div class="${cls}"><button class="fopen" data-open="${esc(path)}" title="${esc(path)}" aria-current="${state.open === path}">${icon('file')}<span class="name">${named(label, query)}</span></button>${marks(right)}</div>`;
}
// A line that folds (a folder, an item, the agent's notes): its name, the arrow on hover and once open, then marks.
const foldRow = (key, label, open, right = '', title = label) =>
  `<div class="fold-line"><button class="fold" data-fold="${esc(key)}" aria-expanded="${open}" title="${esc(title)}"><span class="name">${esc(label)}</span>${icon('chev')}</button>${marks(right)}</div>`;
// A heading inside a fold: a folder inside a folder, or a part of an item. It does not fold, so the list is never
// more than one level deep.
const labelRow = (label, right = '') => `<div class="fold-line label"><span class="name" title="${esc(label)}">${esc(label)}</span>${marks(right)}</div>`;
const inside = (html) => (html ? `<div class="inside">${html}</div>` : '');
const count = (n) => `<span class="count">${n}</span>`;

// "a voucher", "an employee": the agent names the kind of record, so its article follows the word.
const article = (word) => (/^[aeiou]/i.test(word) ? 'an' : 'a');
const MANY = 40; // past this many sources, folders start folded
const byName = (a, b) => a.localeCompare(b, 'en', { numeric: true, sensitivity: 'base' });
// Opened by a click, or by default; a find or the chosen output row opens what holds its files.
const isOpen = (key, byDefault, forced) => forced || byDefault !== state.openFolders.has(key);

// By folder: files at the top first, then each top folder, folded; folders inside it are headings.
function foldersHtml(all, shown, fileRow, forced) {
  // Folder names drop the part every file shares (the upload folder and the zip's own name).
  const dirs = all.map((f) => f.path.split('/').slice(0, -1));
  let shared = dirs[0] || [];
  for (const d of dirs) {
    let same = 0;
    while (same < shared.length && d[same] === shared[same]) same += 1;
    shared = shared.slice(0, same);
  }
  const dirOf = (f) => f.path.split('/').slice(shared.length, -1);
  const sorted = [...shown].sort((a, b) => byName(baseName(a.path), baseName(b.path)));
  const top = sorted.filter((f) => !dirOf(f).length).map(fileRow).join('');
  const folders = [...new Set(sorted.filter((f) => dirOf(f).length).map((f) => dirOf(f)[0]))].sort(byName);
  const size = (name) => all.filter((f) => dirOf(f)[0] === name).length;
  return top + folders.map((name) => {
    const mine = sorted.filter((f) => dirOf(f)[0] === name);
    const open = isOpen(`dir:${name}`, all.length <= MANY, forced(mine));
    let body = '';
    if (open) {
      const subs = [...new Set(mine.map((f) => dirOf(f).slice(1).join('/')))].sort(byName);
      body = subs.map((sub) => {
        const files = mine.filter((f) => dirOf(f).slice(1).join('/') === sub);
        return (sub ? labelRow(sub.split('/').join(' / '), count(files.length)) : '') + files.map(fileRow).join('');
      }).join('');
    }
    return foldRow(`dir:${name}`, name, open, count(size(name)), [...shared, name].join('/')) + inside(body);
  }).join('');
}

// By item: one folded line per record the agent named (a voucher), an arrow to its rows in the output. Inside, a
// record of several parts has a heading per part, each with its own arrow. Files in no record come last.
function itemsHtml(all, shown, fileRow, forced, kind) {
  const items = new Map();
  const loose = [];
  for (const f of all) {
    const names = state.map?.[f.path]?.items || [];
    if (!names.length) loose.push(f);
    for (const name of names) (items.get(name) || items.set(name, []).get(name)).push(f);
  }
  const visible = new Set(shown.map((f) => f.path));
  // The files that say where an item went: its own used files first. A file shared with another item (a photo of two
  // slips) would send both items to the same rows, so it counts only when the item has nothing of its own.
  const usedFirst = (files) => {
    const own = files.filter((f) => (state.map?.[f.path]?.items || []).length <= 1);
    const pick = own.length ? own : files;
    const used = pick.filter((f) => state.map?.[f.path]?.decision === 'used');
    return (used.length ? used : pick).map((f) => f.path);
  };
  const wsByAi = new Map((state.workspace?.records || []).map((r) => [r.ai_name, r]));
  const group = (key, name, files) => {
    const mine = files.filter((f) => visible.has(f.path));
    if (!mine.length) return '';
    const rec = key !== 'item:' ? wsByAi.get(name) : null;
    const displayName = rec?.name || name;
    const open = isOpen(key, false, forced(mine));
    const unclear = files.filter((f) => decisionOf(f.path)?.tone === 'warn');
    const warn = !open && unclear.length ? status('warn', `Unclear: ${unclear.map((f) => baseName(f.path)).join(', ')}`) : '';
    const renameBtn = rec
      ? `<button type="button" class="btn text small" data-ws-rename="${esc(rec.id)}" data-ws-label="${esc(displayName)}" title="Rename ${esc(displayName)}">Rename</button>`
      : '';
    let body = '';
    if (open) {
      const partOf = (f) => state.map?.[f.path]?.part || '';
      const parts = [...new Set(mine.map(partOf).filter(Boolean))];
      const firstRow = (p) => outputRows(usedFirst(mine.filter((f) => partOf(f) === p)))?.rows[0] ?? Infinity;
      parts.sort((a, b) => firstRow(a) - firstRow(b) || byName(a, b));
      const split = parts.length > 1;
      body = mine.filter((f) => !split || !partOf(f)).map(fileRow).join('');
      if (split) {
        body += parts.map((p) => {
          const files = mine.filter((f) => partOf(f) === p);
          return labelRow(p, toOutput(usedFirst(files))) + files.map(fileRow).join('');
        }).join('');
      }
    }
    return foldRow(key, displayName, open, warn + renameBtn + toOutput(usedFirst(files)) + count(files.length)) + inside(body);
  };
  const names = [...items.keys()].sort(byName);
  return names.map((name) => group(`item:${name}`, name, items.get(name))).join('') + (loose.length ? group('item:', `Not in ${article(kind)} ${kind}`, loose) : '');
}

const EXC_KIND = {
  ocr_doubt: 'Uncertain reading',
  document_issue: 'Unclear document',
  duplicate: 'Exact duplicate',
  unreadable: 'Unreadable file',
};
const DECISION_LABEL = {
  approve: 'Approved',
  hold: 'Held',
  exclude: 'Excluded',
  dismiss: 'Dismissed',
};

function attentionHtml(query) {
  const list = state.workspace?.exceptions || [];
  const q = query.trim().toLowerCase();
  const shown = q
    ? list.filter((e) => (e.reason || '').toLowerCase().includes(q) || (e.files || []).some((f) => f.toLowerCase().includes(q)))
    : list;
  if (!shown.length) return `<div class="empty">${list.length ? 'No exception matches.' : 'Nothing needs attention.'}</div>`;
  return `<div class="exc-list">${shown
    .map((e) => {
      const tone = e.is_open ? 'warn' : 'ok';
      const kindLabel = EXC_KIND[e.kind] || e.kind;
      const conf = e.confidence && !['exact', 'agent'].includes(e.confidence) ? `, ${e.confidence} confidence` : '';
      const stateLabel = DECISION_LABEL[e.decision] || '';
      const stateTag = stateLabel ? `<span class="meta ${e.decision === 'hold' ? 'warn-text' : ''}">${esc(stateLabel)}</span>` : '';
      const busy = state.wsBusy === e.id;
      const fileLinks = (e.files || [])
        .map((p) => {
          const pageNum = e.page != null ? esc(String(e.page)) : '';
          const spot = e.page != null ? ` data-spot="${esc(JSON.stringify({ page: e.page }))}"` : '';
          return `<button type="button" class="file" data-open="${esc(p)}"${spot} title="${esc(p)}">${esc(baseName(p))}${pageNum ? ` (p. ${pageNum})` : ''}</button>`;
        })
        .join(', ');
      const undoBtn =
        e.decision !== 'open'
          ? `<button type="button" class="btn text small" data-ws-decide="undo" data-ws-target="${esc(e.id)}" ${attr('disabled', busy)}>Undo</button>`
          : '';
      const actions = e.is_open
        ? `<button type="button" class="btn quiet small" data-ws-decide="approve" data-ws-target="${esc(e.id)}" ${attr('disabled', busy)}>Approve</button>
           <button type="button" class="btn ${e.decision === 'hold' ? 'primary' : 'quiet'} small" data-ws-decide="hold" data-ws-target="${esc(e.id)}" ${attr('disabled', busy)}>Hold</button>
           <button type="button" class="btn text small" data-ws-decide="dismiss" data-ws-target="${esc(e.id)}" ${attr('disabled', busy)}>Dismiss</button>${undoBtn}`
        : undoBtn;
      return `<div class="exc-item ${e.is_open ? '' : 'resolved'}">
        <div class="exc-head">${status(tone, kindLabel)}<span class="exc-kind">${esc(kindLabel + conf)}</span>${stateTag}</div>
        <div class="exc-reason">${esc(e.reason)}</div>
        ${fileLinks ? `<div class="exc-files">${fileLinks}</div>` : ''}
        <div class="exc-actions">${actions}</div>
      </div>`;
    })
    .join('')}</div>`;
}

// Your files: the template first (it is what the result is built on, and says so on the right), then the sources with
// a find box and, when the agent named records or exceptions exist, underline tabs for grouping.
function sourcesHtml({ rail, template }) {
  const all = sources();
  const seen = state.map ? new Set() : touched(); // read marks matter only until the agent decides each file
  const query = state.fileQuery.trim();
  const q = query.toLowerCase();
  const matches = (f) => !q || f.path.toLowerCase().includes(q) || (state.map?.[f.path]?.items || []).some((n) => n.toLowerCase().includes(q));
  const shown = all.filter(matches);
  const linked = rail ? linkedPaths() : new Set();
  const forced = (files) => !!q || files.some((f) => linked.has(f.path));
  const grouped = all.some((f) => state.map?.[f.path]?.items?.length);
  const kind = state.itemKind || 'item';
  const excTotal = state.workspace?.exceptions?.length || 0;
  const excOpen = state.workspace?.progress?.exceptions_open || 0;
  // A run with notes lists these under its result instead (notes.js), and one still working has not weighed them yet.
  const hasAttention = excTotal > 0 && !state.job.notes && !isActive();
  let group = state.sourceGroup;
  if (group === 'attention' && !hasAttention) group = null;
  if (group === 'items' && !grouped) group = null;
  if (!group) group = grouped ? 'items' : 'folders';
  const fileRow = (f) => {
    const decision = state.map?.[f.path]?.decision;
    return row(f.path, baseName(f.path), { right: sourceMark(f.path, seen), dim: decision === 'not_relevant', linked: linked.has(f.path), query });
  };
  const choice = (id, label) => `<button data-source-group="${id}" aria-pressed="${group === id}">${esc(label)}</button>`;
  const find = all.length > 8
    ? `<label class="source-find">${icon('find')}<input id="files-q" type="search" value="${esc(state.fileQuery)}" placeholder="Find a file${grouped ? ` or ${article(kind)} ${esc(kind)}` : ''}" aria-label="Find a file" autocomplete="off"></label>`
    : '';
  const showTabs = grouped || hasAttention;
  const choose = showTabs
    ? `<div class="group-by" role="group" aria-label="Group your files">${grouped ? choice('items', `By ${kind}`) : ''}${choice('folders', 'By folder')}${hasAttention ? choice('attention', `Needs attention (${excOpen})`) : ''}</div>`
    : '';
  const body =
    group === 'attention'
      ? attentionHtml(query)
      : group === 'items'
        ? itemsHtml(all, shown, fileRow, forced, kind)
        : foldersHtml(all, shown, fileRow, forced);
  const lead = template ? row(template.path, baseName(template.path), { right: `<span class="meta">${/\.json$/i.test(template.path) ? 'Format' : 'Template'}</span>` }) : '';
  const total = all.length + (template ? 1 : 0);
  return `<div class="list sources"><h3>Your files${total > 8 ? count(total) : ''}</h3>
    ${lead}${find || choose ? `<div class="sift">${find}${choose}</div>` : ''}
    ${body || (all.length ? '<div class="empty">No file matches.</div>' : lead ? '' : '<div class="empty">No files.</div>')}</div>`;
}

// Every file of the run, in the order a person looks for them: what they get, what they gave, then what the agent kept
// for itself, folded. The checks are in the conversation, under the result. `rail` is the list beside an open file at
// full screen.
const NOTES = ':notes'; // the Agent's notes fold, kept open or shut with the folders
function groupsHtml(job, { rail = false } = {}) {
  const outputs = (job.artifacts || []).filter((a) => !HIDDEN_OUTPUTS.includes(a.name));
  const made = deliverables(job);
  const notes = outputs.filter((a) => !made.includes(a)); // its notes and its own checks
  const template = (job.files || []).find((f) => f.role === 'template');
  // A draft is marked once, in the result card. Only a finished run has one: a run that stopped, waits for an answer
  // or is working again marks its draft here instead.
  const mark = (a) => (a.acts || (!rail && a.status === 'draft' && !inGroup('finished', job.status)) ? outputStatus(a) : '');
  const open = state.openFolders.has(NOTES);
  const kept = notes.length
    ? `<div class="list agent-notes">${foldRow(NOTES, "Agent's notes", open, count(notes.length))}${open ? inside(notes.map((a) => row(a.path, a.name)).join('')) : ''}</div>`
    : '';
  return `
    <div class="list"><h3>Result</h3>${made.length ? made.map((a) => row(a.path, a.name, { right: mark(a) })).join('') : '<div class="empty">No result yet.</div>'}</div>
    ${sourcesHtml({ rail, template })}
    ${kept}`;
}

// The list beside a file at full screen, redrawn on its own when the chosen row changes.
export const railHtml = () => (state.job ? groupsHtml(state.job, { rail: true }) : '');

function listHtml(job) {
  return `
    <div class="files-head"><h2>Files</h2>${fullHtml()}<button class="icon-btn only-narrow" data-action="toggle-files" aria-label="Close">${icon('x')}</button></div>
    <div class="files-body">
      ${pendingHtml()}
      ${groupsHtml(job)}
    </div>${barHtml()}`;
}

// --- The viewer ------------------------------------------------------------

// A colour from the file, only if it is a plain #rrggbb, so nothing else can reach the style attribute.
const hex = (c) => (/^#[0-9a-f]{6}$/i.test(c || '') ? c : '');
const BORDER = /^[1-3]px (solid|double) #[0-9a-f]{6}$/i;

// One of the sheet's styles from the file (bold, colours, alignment, borders) as an inline style.
function lookStyle(look) {
  const css = [];
  if (look.bold) css.push('font-weight:700');
  if (look.italic) css.push('font-style:italic');
  const lines = [look.underline ? 'underline' : '', look.strike ? 'line-through' : ''].filter(Boolean).join(' ');
  if (lines) css.push(`text-decoration:${lines}`);
  if (hex(look.color)) css.push(`color:${look.color}`);
  if (hex(look.fill)) css.push(`background:${look.fill}`);
  if (['left', 'center', 'right'].includes(look.align)) css.push(`text-align:${look.align}`);
  for (const [side, line] of Object.entries(look.border || {})) {
    if (['top', 'right', 'bottom', 'left'].includes(side) && BORDER.test(line)) css.push(`border-${side}:${line}`);
  }
  return css.join(';');
}

// A cell's value as the preview shows it: the text Excel shows (like $1,200.00) when the file says, else the value.
// One formatter for every cell: making one per call is slow on a 500-row sheet.
const NUMBERS = new Intl.NumberFormat('en', { maximumFractionDigits: 6 });
const plainText = (value) => (typeof value === 'number' ? NUMBERS.format(value) : String(value ?? ''));
const shownText = (value, text) => (typeof text === 'string' ? text : plainText(value));

// A column's plain numbers (those the file gives no format) all show the most decimal places any of them has, so
// 6,940.80 lines up under 3,933.12. One formatter per number of places.
const PLACES = new Map();
const placesOf = (value) => (NUMBERS.format(value).split('.')[1] || '').length;
function columnPlaces(data) {
  const most = data.columns.map(() => 0);
  data.rows.forEach((r, i) =>
    r.forEach((value, c) => {
      if (typeof value === 'number' && typeof data.formats?.[`${data.columns[c]}${i + 1}`]?.text !== 'string') most[c] = Math.max(most[c], placesOf(value));
    }),
  );
  return most;
}
function columnText(value, text, places) {
  if (typeof text === 'string' || typeof value !== 'number' || !places) return shownText(value, text);
  if (!PLACES.has(places)) PLACES.set(places, new Intl.NumberFormat('en', { minimumFractionDigits: places, maximumFractionDigits: places }));
  return PLACES.get(places).format(value);
}

// One cell. `spot` is its address (B3) when it can take a comment; `mark` is the pin of a comment waiting on it.
// `look` is how the file formats it: the text Excel shows and any formula behind a worked-out value; `css` is its
// style, worked out once.
// `picked` is its place in a block being commented on: 'held' for a block with a comment waiting, or the edges
// ('sel t l') of the block being picked. `was` is what it showed before the agent's last rework, when that changed;
// `found` says it holds a value of the row this source was opened from. `shown` is the text it shows, worked out once.
function cell(value, { spot = '', changed = false, mark = '', look = {}, css = '', picked = '', was = null, found = false, ring = '', shown = shownText(value, look.text) } = {}) {
  const plain = typeof look.text === 'string' ? plainText(value) : shown;
  const cls = [typeof value === 'number' ? 'num' : '', changed || was ? 'changed' : '', found ? 'found' : '', ring, picked].filter(Boolean).join(' ');
  // A value the preview worked out from a formula shows that formula on hover.
  const tip = typeof look.formula === 'string' ? look.formula : typeof value === 'string' || shown !== plain ? shown : '';
  const title = tip ? ` title="${esc(tip)}"` : '';
  // A colour the number format picks, like [Red] for negatives, wins over the style's text colour.
  const style = [css, hex(look.color) ? `color:${look.color}` : ''].filter(Boolean).join(';');
  const before = was && (was.value ?? was.text ?? '') !== '' ? `<s class="was">${esc(shownText(was.value, was.text))}</s>` : '';
  return `<td${cls ? ` class="${cls}"` : ''}${style ? ` style="${style}"` : ''}${spot ? ` data-cell="${spot}"` : ''}${title}>${mark}${before}${marked(shown)}</td>`;
}

// `marks` is given by the review screen (notes.js): it draws the notes' own pins ({A1: html}) and what each changed
// cell held before (`was`), in place of the comments, the row's sources and the sheet's own controls.
function sheetHtml(view, marks = null) {
  const { data, path } = view;
  const picks = !marks && data.row_sources && Object.keys(data.row_sources).length > 0;
  const latest = !marks && !view.version; // an older version takes no comments and shows none: they are on the latest
  const spots = canComment() && latest;
  const changed = latest ? changedSpots(path) : new Set();
  const waiting = latest ? pinsOn(path, { sheet: data.sheet }) : [];
  const pins = { ...marks?.pins }; // a block's pin sits on its first cell, beside any other pin there
  // Sent comments keep their pin, in the colour of the code's verdict, while open and with Changes off.
  if (latest && !changesOn(view)) {
    for (const t of sentPinsOn(path, { sheet: data.sheet })) {
      const first = String(t.root.c.cell || '').split(':')[0];
      if (first) pins[first] = (pins[first] || '') + sentPin(t);
    }
  }
  for (const c of waiting) pins[c.cell.split(':')[0]] = (pins[c.cell.split(':')[0]] || '') + pin(c);
  // The spot opened from a comment or a link, or the change in focus, is ringed: one outline round the whole block,
  // so each ringed cell carries the edges of the block it sits on ('ring rt rl' for the top left one).
  const ringed = new Map();
  const ring = changesOn(view) ? null : view.ring; // with Changes on, the change in focus is the one ringed
  if (ring?.cell && (ring.sheet || null) === (data.sheet || null)) {
    const cells = blockCells(ring.cell);
    const [[top, left], [bottom, right]] = [cells[0], cells[cells.length - 1]];
    for (const [r, col] of cells) {
      ringed.set(`${columnName(col)}${r}`, ['ring', r === top && 'rt', r === bottom && 'rb', col === left && 'rl', col === right && 'rr'].filter(Boolean).join(' '));
    }
  }
  const focus = changesOn(view) ? changeInFocus(view) : null;
  if (focus) ringed.set(focus, 'ring rt rb rl rr');
  const held = new Set(waiting.filter((c) => c.cell.includes(':')).flatMap((c) => blockCells(c.cell).map(([r, col]) => `${r},${col}`)));
  const draft = state.commentDraft;
  // The block of the comment being written. A block being dragged out is drawn by the drag itself (app.js).
  const live = draft?.cell && draft.path === path && (draft.sheet || null) === (data.sheet || null) ? draft.cell : '';
  const block = live ? blockCells(live) : [];
  const [top, left] = block[0] || [];
  const [bottom, right] = block[block.length - 1] || [];
  const picked = (row, col) => {
    if (live && row >= top && row <= bottom && col >= left && col <= right) {
      return ['sel', row === top && 't', row === bottom && 'b', col === left && 'l', col === right && 'r'].filter(Boolean).join(' ');
    }
    return held.has(`${row},${col}`) ? 'held' : '';
  };
  const css = (data.styles || []).map(lookStyle);
  const diff = marks ? marks.was : changesOn(view)?.cells || null; // what each changed cell showed before, with Changes on
  const places = columnPlaces(data);
  const startRow = data.start_row || 1;
  const one = (r, i, c) => {
    const rowNum = startRow + i;
    const at = `${data.columns[c]}${rowNum}`;
    const look = data.formats?.[at] || {};
    const shown = columnText(r[c], look.text, places[c]);
    return cell(r[c], {
      shown,
      spot: spots ? at : '',
      changed: changed.has(`${data.sheet || ''}!${at}`),
      mark: pins[at] || '',
      look,
      css: css[look.style] || '',
      picked: picked(rowNum, c + 1),
      was: diff?.[at] || null,
      found: !!view.found && (isFound(view, shown) || isFound(view, shownText(r[c], look.text))), // as shown, or as the plain value
      ring: ringed.get(at) || '',
    });
  };
  // With "Changed rows only", the first row stays as the heading.
  const only = !marks && changedOnly(view);
  const kept = (i) => !only || i === 0 || data.columns.some((c) => diff[`${c}${startRow + i}`]);
  const hidden = data.sheets.find((s) => s.name === data.sheet)?.hidden;
  const endRow = startRow + data.rows.length - 1;
  const pager =
    startRow > 1 || data.more
      ? `<span class="sheet-pager">Rows ${startRow.toLocaleString('en')}–${endRow.toLocaleString('en')}${data.total_rows ? ` of ${data.total_rows.toLocaleString('en')}` : ''}
          ${startRow > 1 ? `<button type="button" class="btn text small" data-preview-row="${Math.max(1, startRow - 500)}">Previous 500</button>` : ''}
          ${data.more ? `<button type="button" class="btn text small" data-preview-row="${startRow + 500}">Next 500</button>` : ''}</span>`
      : '';
  const meta = [hidden ? '<span>Hidden sheet</span>' : '', pager].filter(Boolean).join('');
  const own = view === state.preview; // a source beside the sheet has no sheets or rows to step through
  const tabs = own && data.sheets.length > 1 ? tabsHtml(view) : '';
  const grid = data.rows.length
    ? `<div class="sheet-wrap"><div class="sheet"><table class="grid ${picks ? 'pick' : ''} ${commenting() ? 'spots' : ''}"><thead><tr><th></th>${data.columns.map((c) => `<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>
        ${data.rows.map((r, i) => {
          if (!kept(i)) return '';
          const rowNum = startRow + i;
          return `<tr ${picks ? `data-row="${rowNum}" tabindex="0"` : ''} class="${picks && state.row === rowNum ? 'sel' : ''}"><td>${rowNum}</td>${data.columns.map((_, c) => one(r, i, c)).join('')}</tr>`;
        }).join('')}
      </tbody></table></div>${tabs}</div>`
    : `<p class="empty">This sheet is empty.</p>${tabs}`;
  return `${meta && own ? `<div class="meta">${meta}</div>` : ''}${grid}${marks ? '' : `<div class="proof list" id="proof">${picks ? proofHtml() : ''}</div>`}`;
}

// The uploaded files behind the selected row of an output sheet: which of its values came from which file, and
// where in it. A source none of the values was found in is still listed, so it can be opened.
export function proofHtml() {
  if (!state.row) return '';
  const data = state.preview?.data;
  const cited = data?.row_sources?.[state.row] || [];
  const head = `<h2>Row ${state.row} came from</h2>`;
  if (!cited.length) return `${head}<div class="empty">No source file is recorded for this row.</div>`;
  const stored = [...new Set(cited.map((c) => storedPath(c.path)).filter(Boolean))];
  const { groups, left } = rowProof(data, state.row, stored);
  // A source opens where the value was found (its sheet and cell, line or page), with the row's values outlined.
  const file = (path, spot = null) => {
    const at = spot ? ` data-spot="${esc(JSON.stringify(spot))}"` : '';
    return `<button class="file" data-open="${esc(path)}"${at} title="${esc(path)}">${esc(baseName(path))}</button>`;
  };
  const line = (label, value, from) => `<tr><td>${esc(label)}</td><td class="num">${esc(value)}</td><td>${from}</td></tr>`;
  const rows = groups.map((g) =>
    line(g.label, g.shown, g.from ? `${file(g.from.path, g.from.spot)} <span class="where">${esc(g.from.where)}</span>` : `<span class="where">${esc(g.status)}</span>`),
  );
  // Sources no value was found in (a picture, a scan), and cited files that are not among the uploads.
  for (const path of left) rows.push(line('Other source', '', `${file(path)} ${placeHtml(path)}`));
  // An answer the user gave, shown with the question it answers; the number counts the answered questions from 1.
  const answered = (state.job?.engine_questions || []).filter((q) => !q.unanswered);
  for (const c of cited.filter((c) => c.question != null)) {
    const q = answered[c.question - 1];
    rows.push(line(`Your answer ${c.question}`, '', q ? `<span>${esc(q.answer)}</span> <span class="where">${esc(q.question)}</span>` : '<span class="where">Not found in this job</span>'));
  }
  for (const c of cited.filter((c) => c.question == null && !storedPath(c.path))) rows.push(line('Other source', '', `<span>${esc(c.path)}</span>`));
  return `${head}<table class="came-from">${rows.join('')}</table>`;
}

export function bodyHtml(view, marks = null) {
  if (view.error) return `<p class="empty problem">${esc(view.error)}</p>`;
  const data = view.data;
  if (!data) return '<p class="empty">Loading</p>';
  if (data.kind === 'sheet') return sheetHtml(view, marks);
  if (data.kind === 'text') {
    // Each line can take a comment, so each is its own piece.
    const latest = !marks && !view.version;
    const diff = marks ? null : changesOn(view);
    const pins = {};
    if (latest && !diff) for (const t of sentPinsOn(view.path)) if (t.root.c.line) pins[t.root.c.line] = (pins[t.root.c.line] || '') + sentPin(t);
    if (latest) for (const c of pinsOn(view.path)) pins[c.line] = (pins[c.line] || '') + pin(c);
    const changed = latest ? changedSpots(view.path) : new Set();
    const ringLine = diff ? changeInFocus(view) : view.ring?.line ? String(view.ring.line) : null;
    const only = !marks && changedOnly(view);
    // Lines the agent took out show, struck through, where they were.
    const removed = {};
    for (const r of diff?.removed || []) (removed[r.after] ||= []).push(`<span class="ln gone"><s>${esc(r.text)}</s></span>`);
    let gap = false; // with "Changed lines only", a run of hidden lines shows as one gap
    // A Markdown file is shown formatted, line by line, so each line can still take a comment (markdown.js).
    const md = /\.(md|markdown)$/i.test(view.path);
    const all = data.text.split('\n');
    const roles = md ? lineRoles(all) : [];
    const plain = plainFor(state.find?.query);
    const lines = (removed[0] || []).concat(all.flatMap((line, i) => {
      const n = String(i + 1);
      const after = removed[i + 1] || [];
      if (only && !(n in diff.lines)) {
        const first = !gap;
        gap = !after.length;
        return [...(first ? ['<span class="gap">⋯</span>'] : []), ...after];
      }
      gap = false;
      const look = md ? lineLook(roles[i]) : { cls: '', attrs: '', before: '' };
      const cls = ['ln', look.cls, changed.has(`line ${n}`) || (diff && n in diff.lines) ? 'changed' : '', view.found && isFound(view, line) ? 'found' : '', n === ringLine ? 'ring' : ''].filter(Boolean).join(' ');
      const was = diff?.lines[n] ? ` title="Was: ${esc(diff.lines[n])}"` : '';
      const shown = md ? inline(marked(roles[i].text), plain || roles[i].role === 'code' || roles[i].role === 'table') : marked(line);
      return [`<span class="${cls}"${look.attrs}${was} ${canComment() && latest ? `data-line="${n}"` : ''}>${pins[n] || ''}${look.before}${shown}</span>`, ...after];
    }));
    const more = data.more ? '<p class="meta">The rest of the file is not shown.</p>' : '';
    if (md) return `<div class="doc md ${commenting() ? 'spots' : ''}">${lines.join('')}</div>${more}`;
    return `<pre class="doc ${commenting() ? 'spots' : ''}">${lines.join('\n')}</pre>${more}`;
  }
  if (data.kind === 'pages' || data.kind === 'image') {
    // Comments on a page or picture are pinned where the person clicked, as a share of its width and height.
    const where = data.kind === 'pages' ? { page: view.page } : {};
    // A drawn box shows its outline, with its pin on the top-left corner.
    const area = (a, cls) => `<span class="area ${cls}" style="left:${a.x * 100}%;top:${a.y * 100}%;width:${a.w * 100}%;height:${a.h * 100}%"></span>`;
    const at = (c) => `left:${c.x * 100}%;top:${c.y * 100}%`;
    const sent = (marks ? [] : sentPinsOn(view.path, where))
      .filter((t) => t.root.c.x != null)
      .map((t) => sentPin(t, at(t.root.c)))
      .join('');
    const ring = view.ring && view.ring.x != null && (view.ring.page || null) === (where.page || null) && isBox(view.ring) ? area(view.ring, 'ring') : '';
    const pins = sent + ring + (marks ? [] : pinsOn(view.path, where))
      .map((c) => (isBox(c) ? area(c, 'held') : '') + pin(c).replace('class="pin"', `class="pin" style="${at(c)}"`))
      .join('');
    const draft = state.commentDraft;
    const drawn = draft?.path === view.path && (draft.page || null) === (where.page || null) && isBox(draft) ? draft : null;
    const picture = `<div class="stage ${commenting() ? 'spots' : ''}" ${canComment() ? 'data-stage' : ''}><img src="${view.image}" alt="${esc(data.name)}${data.kind === 'pages' ? `, page ${view.page}` : ''}" draggable="false">${data.kind === 'pages' ? pageMarksHtml(view) : ''}${pins}${drawn ? area(drawn, 'live') : ''}</div>`;
    const shot = `<div class="shot">${view.image ? picture : '<span class="empty">Loading</span>'}</div>`;
    // Quick clicks count on from the page last asked for, not the one still showing while it loads.
    const asked = view.wanted || view.page;
    const pager = data.kind === 'pages' && data.pages > 1 && view === state.preview
      ? `<div class="pager"><button class="icon-btn" data-page="${asked - 1}" aria-label="Previous page" ${asked <= 1 ? 'disabled' : ''}>${icon('back')}</button>
          Page ${asked} of ${data.pages}<button class="icon-btn" data-page="${asked + 1}" aria-label="Next page" ${asked >= data.pages ? 'disabled' : ''}>${icon('chev')}</button></div>`
      : '';
    const failed = view.pageError ? `<p class="meta problem">${esc(view.pageError)}</p>` : '';
    return shot + pager + failed;
  }
  return `<p class="empty">${data.error ? 'This file could not be opened for preview.' : 'There is no preview for this kind of file.'}</p>`;
}

// Whether the file on show has places a comment can go: a sheet with rows, text, or a page or picture once loaded.
function hasSpots(view) {
  const data = view.data;
  if (!data || view.error) return false;
  if (data.kind === 'sheet') return data.rows.length > 0;
  return data.kind === 'text' || (['pages', 'image'].includes(data.kind) && !!view.image);
}

// The sheets of a workbook, as bottom worksheet tabs (Excel-style) so file-level output tabs stay separate at the top.
function tabsHtml(view) {
  const data = view.data;
  if (data?.kind !== 'sheet' || data.sheets.length < 2) return '';
  return `<div class="sheet-tabs" role="group" aria-label="Sheets">${data.sheets.map((s) => `<button type="button" class="${s.name === data.sheet ? 'on' : ''}" data-sheet="${esc(s.name)}" aria-pressed="${s.name === data.sheet}">${esc(s.name)}</button>`).join('')}</div>`;
}

// When a run produces multiple deliverables, show top underline tabs (+ overflow menu past 3) for one-click switching.
function outputBarHtml(view) {
  const made = deliverables(state.job);
  if (made.length < 2 || !made.some((a) => a.path === view.path)) return '';
  const primary = made.slice(0, 3);
  const more = made.slice(3);
  const activeMore = more.find((a) => a.path === view.path);
  const open = state.menu === 'outputs';
  const tabs = primary
    .map(
      (a) =>
        `<button type="button" class="output-tab ${a.path === view.path ? 'on' : ''}" data-open="${esc(a.path)}" title="${esc(a.name)}" aria-pressed="${a.path === view.path}"><span class="ell">${esc(a.name)}</span></button>`,
    )
    .join('');
  const overflow = more.length
    ? `<span class="menu-wrap output-more">
        <button type="button" class="output-tab ${activeMore ? 'on' : ''}" data-menu="outputs" aria-haspopup="true" aria-expanded="${open}" title="${esc(activeMore ? activeMore.name : `${more.length} more outputs`)}"><span class="ell">${esc(activeMore ? activeMore.name : `+${more.length} more`)}</span>${icon('down1')}</button>
        ${open ? `<div class="drop" role="menu">${more.map((a) => `<button type="button" data-open="${esc(a.path)}" role="menuitemradio" aria-checked="${a.path === view.path}" title="${esc(a.name)}">${esc(a.name)}</button>`).join('')}</div>` : ''}
      </span>`
    : '';
  return `<div class="output-bar" role="group" aria-label="Run outputs">${tabs}${overflow}</div>`;
}

function viewerHtml(view) {
  const decision = decisionOf(view.path);
  // What the agent made of a source: its reason led by its status, a way to tell the agent about a file it could not
  // place, and below the file the rows it fed. An output's Draft mark lives in the result card; when that card is not
  // on screen (the file at full screen, or a run with no result card), the open draft carries it beside its tabs.
  const artifact = (state.job.artifacts || []).find((a) => a.path === view.path);
  const hidden = state.full || !inGroup('finished', state.job.status);
  // A file that acts by itself says so wherever it is open; the server looked at the very version on show.
  const acts = view.data?.acts;
  const mark = acts ? outputStatus({ acts }) : !decision && artifact?.status === 'draft' && hidden ? outputStatus(artifact) : '';
  let reason = '';
  if (decision) {
    const words = `<span>${esc(decision.reason || decision.label)}</span>`;
    reason = `<p class="reason">${status(decision.tone, decision.label)}${words}</p>`;
    if (decision.tone === 'warn' && !state.job.legacy && inGroup('accepts_messages')) {
      reason += `<div class="file-bar"><button class="btn quiet small" data-tell="${esc(view.path)}">Tell the agent</button></div>`;
    }
  }
  // The body is drawn first: the find bar counts the matches it marked.
  startMarks();
  const body = bodyHtml(view);
  const full = state.full;
  const back = view.back ? (view.back.row ? `Back to row ${view.back.row}` : `Back to ${baseName(view.back.path)}`) : '';
  // Back only when there is somewhere to go back to, such as the row a source was opened from: otherwise the X
  // (or, at full screen, the list beside the file) closes it.
  const backBtn = view.back ? `<button class="icon-btn" data-action="back-file" aria-label="${esc(back)}" title="${esc(back)}">${icon('back')}</button>` : '';
  const railBtn = full
    ? `<button class="icon-btn" data-action="toggle-rail" aria-pressed="${state.rail}" aria-label="${state.rail ? 'Hide' : 'Show'} the file list" title="${state.rail ? 'Hide' : 'Show'} the file list">${icon(state.rail ? 'back' : 'chev')}</button>`
    : '';
  const find = canFind(view) ? `<button class="icon-btn" data-find aria-label="Find in file" title="Find in file" aria-pressed="${!!state.find}">${icon('find')}</button>` : '';
  // An older version is for looking only: no comments, and a way to carry on from it or go back to the latest.
  const older = view.version
    ? `<div class="older"><span>An older version. Comments go on the latest.</span>
        <button class="btn quiet small" data-continue="${view.version}" ${attr('disabled', state.busy || isActive())}>Continue from here</button>
        <button class="btn quiet small" data-pick-version="latest">Back to latest</button></div>`
    : '';
  const loaded = view.data && !view.error;
  // Under the file's name: a draft's mark when the result card is out of sight, and the Changes switch (worksheet tabs sit under the grid).
  const changes = loaded ? changesBarHtml(view) : '';
  const bar = mark || changes ? `<div class="file-bar">${mark}${changes}</div>` : '';
  // The comments sent on this file, with their answers, on the latest and with Changes off.
  const sent = !view.version && !changesOn(view) && loaded ? sentHtml(view.path) : '';
  const close = full ? '' : `<button class="icon-btn" data-action="close-file" aria-label="Close" title="Close">${icon('x')}</button>`;
  const head = `
    <div class="files-head">${railBtn}${backBtn}
      <h2 title="${esc(view.path)}">${nameHtml(baseName(view.path))}</h2>
      ${versionMenuHtml(view.path, view.version)}
      ${canComment() && hasSpots(view) && !view.version ? commentHtml() : ''}${toolsHtml(view, find)}${fullHtml()}${close}</div>${outputBarHtml(view)}`;
  const used = decision && !view.version ? usedHtml(view.path) : '';
  const content = `${findBarHtml(view)}<div class="files-body">${older}${bar}${reason}${body}${used}${sent}</div>`;
  if (full && state.rail) {
    return `${head}<div class="split"><nav class="rail" aria-label="Files in this run">${groupsHtml(state.job, { rail: true })}</nav><div class="pane">${content}</div></div>${barHtml()}`;
  }
  return `${head}${content}${barHtml()}`;
}

// Zoom, find and download sit in the header while the panel is wide enough; in a narrow panel they move into a More
// menu (styles.css decides which, by the panel's width).
function toolsHtml(view, find) {
  const open = state.menu === 'more';
  const download = `<button class="icon-btn" data-download="${esc(view.path)}" ${view.version ? `data-file-version="${view.version}"` : ''} aria-label="Download" title="Download">${icon('down')}</button>`;
  return `<span class="menu-wrap more-wrap">
      <button type="button" class="icon-btn more" data-menu="more" aria-haspopup="true" aria-expanded="${open}" aria-label="More" title="More">${icon('more')}</button>
      <span class="tools ${open ? 'open' : ''}" role="group" aria-label="File tools">${zoomHtml()}${find}${download}</span></span>`;
}

// The rows a source fed, by output sheet: a link per row, with the figures the agent says it read there. Rows next
// to each other that took the same figures run together ("Rows 2 to 40"). Rows past what a preview shows are named,
// not linked. Shown only when the agent recorded where its rows came from.
function usedHtml(path) {
  if (!state.provenance) return '';
  const groups = usedIn(path);
  const head = '<h2>Used in the output</h2>';
  if (!groups.length) return `<div class="proof list">${head}<div class="empty">Nothing in the output comes from this file.</div></div>`;
  const several = groups.length > 1;
  const lines = [];
  for (const g of groups) {
    const runs = [];
    for (const r of g.rows) {
      const last = runs.at(-1);
      if (last && r.values.join('|') === last.values.join('|') && r.row === last.rows.at(-1) + 1) last.rows.push(r.row);
      else runs.push({ rows: [r.row], values: r.values });
    }
    // Ranges past the preview come as ranges: [first, last] with the figures taken there.
    for (const later of g.later) runs.push({ rows: [later.first, later.last], values: later.values, range: true });
    for (const run of runs) {
      const label = (run.range ? (run.rows[0] === run.rows[1] ? `row ${run.rows[0]}` : `rows ${run.rows[0]} to ${run.rows[1]}`) : rowsText(run.rows)).replace(/^r/, 'R');
      const link = g.path
        ? `<button class="file" data-goto-path="${esc(g.path)}" data-goto-sheet="${esc(g.sheet ?? '')}" data-goto-row="${run.rows[0]}">${esc(label)}</button>`
        : esc(label);
      const took = run.values.length ? `Took ${run.values.join(', ')}` : '';
      const where = several ? `<span class="where">${esc(`${g.file}, ${g.sheet}`)}</span>` : '';
      lines.push(`<tr><td>${link}</td><td>${esc(took)}${took && where ? ' ' : ''}${where}</td></tr>`);
    }
  }
  const wsDoc = state.workspace?.documents?.find((d) => d.path === path);
  const linkedRecs = wsDoc?.records?.length
    ? `<div class="ws-meta"><span>Related ${esc(state.workspace.item_kind || 'record')}s: ${esc(wsDoc.records.join(', '))}</span></div>`
    : '';
  const ocrNotes = wsDoc?.ocr_doubts?.length
    ? `<div class="ws-meta warn">${wsDoc.ocr_doubts.map((d) => `<div>${status('warn', 'Uncertain reading')} Page ${esc(String(d.page))} (${esc(d.confidence)}): ${esc(d.unsure)}</div>`).join('')}</div>`
    : '';
  return `<div class="proof list">${linkedRecs}${ocrNotes}${head}<table class="came-from used">${lines.join('')}</table></div>`;
}

// One button for comment mode, lit while it is on: what a click in the preview does. The C key flips it.
function commentHtml() {
  const on = state.previewMode === 'comment';
  return `<button class="icon-btn comment-btn" data-mode="${on ? 'view' : 'comment'}" aria-pressed="${on}" aria-label="Comment on this file" title="${on ? 'Stop commenting (C)' : 'Comment: click a cell, line or spot (C)'}">${icon('comment')}</button>`;
}

export function filesHtml() {
  return state.open && state.preview ? viewerHtml(state.preview) : listHtml(state.job);
}

// --- Opening a file --------------------------------------------------------

function dropImage() {
  if (state.preview?.image) URL.revokeObjectURL(state.preview.image);
}

export function closeFile() {
  dropImage();
  state.open = state.preview = state.row = state.places = null;
  state.full = false;
}

// Loads in steps and calls `draw` after each, so the panel opens at once and fills in.
// `back` remembers the output and row a source was opened from, so Back returns there; `found` is what to outline
// in that source (see review.js), and `page` the page of a PDF to open at.
// `version` opens an output as that kept version holds it (null for the latest); `ring` is a spot to ring and bring
// into view: a cell, a line, or a box on a page.
export async function openFile(path, draw, { sheet = null, row = null, startRow = null, back = null, found = null, page = 1, version = null, ring = null } = {}) {
  dropImage();
  const pageStart = startRow || (row && row > 500 ? Math.floor((row - 1) / 500) * 500 + 1 : 1);
  // Back to a row brings that row into view again, as it was when the person left it.
  const view = { path, data: null, page: 1, image: null, error: '', back, found, hits: null, changes: null, version, ring: ring && { ...ring, jump: true }, rowJump: Boolean(row), seen: version ? undefined : newestOf(path) };
  state.menu = null;
  if (state.open !== path) resetZoom();
  state.open = path;
  state.preview = view;
  state.showFiles = true;
  state.row = row;
  draw();
  const current = () => state.preview === view;
  try {
    const extra =
      (sheet ? `&sheet=${encodeURIComponent(sheet)}` : '') +
      (pageStart > 1 ? `&start_row=${pageStart}` : '') +
      versionOf(view);
    view.data = await api(fileUrl('preview', path, extra));
    if (!current()) return;
    draw();
    loadChanges(view, draw);
    if (view.data.kind === 'image') view.image = await blobUrl(fileUrl('file', path, versionOf(view)));
    else if (view.data.kind === 'pages') {
      // A row's place in this source may have come in while the file loaded.
      view.page = Math.min(Math.max(1, view.found?.page || page), view.data.pages);
      view.image = await blobUrl(fileUrl('page', path, `&page=${view.page}${versionOf(view)}`));
      if (state.find) searchPdf(view, turnPage, draw);
    } else return;
    if (!current()) return URL.revokeObjectURL(view.image);
  } catch (error) {
    if (!current()) return;
    view.error = error.message;
  }
  draw();
}

export function backFile(draw) {
  const back = state.preview?.back;
  if (!back) {
    closeFile();
    return draw();
  }
  return openFile(back.path, draw, { sheet: back.sheet, row: back.row });
}

const versionOf = (view) => (view.version ? `&version=${view.version}` : '');

// What tells one save of an output from the next: its version, or when it was written if no version was kept.
const newestOf = (path) => versionsOf(path)[0]?.number || state.job?.artifacts?.find((a) => a.path === path)?.modified;

// An output open at its latest version is fetched again when the run saves a newer one, so the panel never shows an
// older version's contents under the newer version's label. The sheet and page on show stay; a workbook or text file
// is swapped in place, so it is not closed or blanked while the new contents load.
export async function freshenOpenFile(draw) {
  const view = state.preview;
  if (!view?.data || view.error || view.version || !String(view.path).startsWith('outputs/')) return;
  const newest = newestOf(view.path);
  if (!newest || newest === view.seen) return; // seen: the version it was opened at, or last fetched
  if (view.data.kind === 'pages' || view.data.kind === 'image') {
    return openFile(view.path, draw, { sheet: view.data.sheet || null, back: view.back, page: view.page });
  }
  const sheet = view.data.sheet ? `&sheet=${encodeURIComponent(view.data.sheet)}` : '';
  const startRow = view.data.start_row > 1 ? `&start_row=${view.data.start_row}` : '';
  try {
    const data = await api(fileUrl('preview', view.path, sheet + startRow));
    if (state.preview !== view) return; // another file was opened meanwhile
    view.seen = newest;
    view.data = data;
    view.changes = null;
    draw();
    loadChanges(view, draw);
  } catch {
    // the file may be mid-write; seen is unchanged, so the next look tries again
  }
}

// Open a file at a spot: a sent comment's, or a cell or file the agent named. The spot is ringed and scrolled into
// view; a file already on show (the latest, at that sheet and page) is not loaded again.
export function openSpot(spot, draw, back = null) {
  state.changes.on = false; // the plain file, with its pins, as the spot was commented on
  state.menu = null;
  const view = state.preview;
  const cellRow = spot.cell ? Number((String(spot.cell).match(/\d+/) || [])[0]) || null : null;
  const wantStart = cellRow && cellRow > 500 ? Math.floor((cellRow - 1) / 500) * 500 + 1 : 1;
  const curStart = view?.data?.start_row || 1;
  const same = view?.path === spot.path && !view.version && view.data && !view.error;
  if (same && (!spot.sheet || spot.sheet === view.data.sheet) && (!spot.page || spot.page === view.page) && (!cellRow || curStart === wantStart)) {
    view.ring = { ...spot, jump: true };
    return draw();
  }
  const from = view && view.path !== spot.path ? { path: view.path, sheet: view.data?.sheet } : back;
  return openFile(spot.path, draw, { sheet: spot.sheet || null, row: cellRow, startRow: wantStart, page: spot.page || 1, ring: spot, back: from });
}

export async function turnPage(page, draw) {
  const view = state.preview;
  if (!view?.data || page < 1 || page > view.data.pages) return;
  // The page asked for last is the one that shows: a slower answer for an earlier click is thrown away.
  view.wanted = page;
  const stale = () => state.preview !== view || view.wanted !== page;
  try {
    const image = await blobUrl(fileUrl('page', view.path, `&page=${page}${versionOf(view)}`));
    if (stale()) return URL.revokeObjectURL(image);
    dropImage();
    Object.assign(view, { page, image, pageError: '' });
  } catch (error) {
    if (stale()) return;
    // A page that would not load is said under the page on show, which keeps its controls to try again.
    view.pageError = error.message;
    view.wanted = view.page;
  }
  draw();
}
