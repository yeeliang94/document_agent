// The pages around a run: starting a new one, the reusable instructions, Settings and the technical log.

import {
  attr, btn, bytes, currentPlaybook, esc, fmtTime, icon, isWarning, jobTitle, pill, playbooks, SELECT_BUTTON, state, status, telling,
} from './core.js'; // prettier-ignore
import { notifyNote } from './alerts.js';
import { micButton, voiceNote } from './voice.js';
import { clientRow } from './clients.js';

const page = (width, body) => `<div class="page"><div class="${width}">${body}</div></div>`;
const row = (label, control, tag = '') => `<div class="row"><span>${esc(label)}${tag}</span>${control}</div>`;
// The full name shows on hover; the box keeps the Client box's width (.pick), cutting a long name at its end.
const playbookSelect = () =>
  `<select class="field pick" aria-label="Playbook" title="${esc(currentPlaybook()?.name || '')}" data-playbook>${SELECT_BUTTON}${playbooks()
    .map((p) => `<option value="${esc(p.id)}" ${attr('selected', p.id === currentPlaybook()?.id)}>${esc(p.name)}</option>`)
    .join('')}</select>`;

// One two-way choice, one on/off switch and one number stepper, used everywhere they appear.
const segment = (name, value, label, on) =>
  `<button type="button" id="seg-${name}-${esc(value)}" class="${on ? 'on' : ''}" data-segment="${name}" data-value="${esc(value)}" aria-pressed="${on}">${esc(label)}</button>`;
const toggle = (name, label, on, described = '') =>
  `<button type="button" id="setting-${name}" class="switch ${on ? 'on' : ''}" data-toggle="${name}" role="switch" aria-checked="${on}" aria-label="${esc(label)}" ${described ? `aria-describedby="${described}"` : ''}></button>`;
const stepper = (name, label, value, low, high) => `
  <span class="stepper" role="group" aria-label="${esc(label)}">
    <button type="button" id="step-${name}-down" data-step="${name}" data-delta="-1" aria-label="Fewer" ${attr('disabled', value <= low)}>−</button>
    <b>${esc(value)}</b>
    <button type="button" id="step-${name}-up" data-step="${name}" data-delta="1" aria-label="More" ${attr('disabled', value >= high)}>+</button>
  </span>`;

export function startBlocked() {
  // Source files and a playbook always; then either a goal in words, or a template or format to work to.
  return state.busy || Boolean(startWhy());
}

// Why Start run is greyed out, shown when the pointer rests on it; '' once it can be pressed.
export function startWhy() {
  if (!state.files.length) return 'Choose source files to start.';
  if (!currentPlaybook()) return 'Make a playbook to start.';
  if (!goalGiven()) return 'Say what to produce, or choose a template.';
  return '';
}
const goalGiven = () => Boolean((state.instructions || '').trim() || state.template);

// Which parts of New run are filled in. The page is drawn from it, and typing (which does not redraw) syncs to it.
// A goal counts as given by words or by a template, the same as Start run asks.
const setupStatus = () => ({
  goal: goalGiven(),
  files: state.files.length > 0,
  playbook: Boolean(currentPlaybook()),
  output: Boolean(state.template || state.period),
});

export function syncSetup() {
  const start = document.querySelector('[data-action="start"]');
  if (start) {
    start.disabled = startBlocked();
    start.title = startWhy();
  }
  const status = setupStatus();
  for (const [key, done] of Object.entries(status)) {
    document.querySelector(`[data-ready="${key}"]`)?.classList.toggle('ok', done);
    const part = document.querySelector(`[data-part="${key}"]`);
    if (!part) continue;
    part.classList.toggle('done', done);
    part.querySelector('.mark').innerHTML = done ? icon('tick') : part.dataset.n;
  }
  const name = document.getElementById('run-name');
  if (name) name.placeholder = namePlaceholder();
}

// One numbered part of the New run page; its number becomes a tick once it is filled in.
const part = (id, key, n, title, body, extra = '') => {
  const done = setupStatus()[key];
  return `
  <section class="setup-step ${done ? 'done' : ''}" id="${id}" data-part="${key}" data-n="${n}" aria-labelledby="${id}-title">
    <span class="mark">${done ? icon('tick') : n}</span>
    <div class="setup-body"><div class="setup-title"><h2 id="${id}-title">${esc(title)}</h2>${extra}</div>${body}</div>
  </section>`;
};
const optional = () => pill('', 'Optional');

function localFolders(files) {
  const map = new Map();
  files.forEach((f, i) => {
    const rel = (f.webkitRelativePath || f.name).replace(/\\/g, '/');
    const parts = rel.split('/');
    const folder = parts.length > 1 ? parts.slice(0, -1).join('/') : '(Top level)';
    const entry = map.get(folder) || { folder, count: 0, size: 0, files: [] };
    entry.count++;
    entry.size += f.size;
    entry.files.push({ path: rel, name: parts.at(-1), size: f.size, index: i, status: 'ok', issue: '' });
    map.set(folder, entry);
  });
  return [...map.values()].sort((a, b) => (a.folder === '(Top level)') - (b.folder === '(Top level)') || a.folder.localeCompare(b.folder));
}

function intakeChecksHtml(data) {
  if (state.intakeError) return `<div class="intake-checks"><div class="intake-check warn">${status('warn', 'Intake check failed')}<span>${esc(state.intakeError)}</span></div></div>`;
  if (!data) return state.intakeBusy ? '<div class="intake-note">Checking files locally…</div>' : '';
  const items = [];
  if (data.limit_issues?.length) {
    const sample = data.limit_issues.slice(0, 2).map((u) => `${u.path.split('/').at(-1)}: ${u.reason}`).join('; ');
    items.push(`<div class="intake-check warn">${status('warn', 'Upload limit reached')}<span>${data.limit_issues.length} upload limit issue${data.limit_issues.length === 1 ? '' : 's'}</span><span class="meta" title="${esc(sample)}">${esc(sample)}</span></div>`);
  }
  if (data.unreadable?.length) {
    const sample = data.unreadable.slice(0, 3).map((u) => `${u.path.split('/').at(-1)}: ${u.reason}`).join('; ');
    items.push(`<div class="intake-check warn">${status('warn', 'Unreadable or unsupported files')}<span>${data.unreadable.length} file${data.unreadable.length === 1 ? '' : 's'} need a look</span><span class="meta" title="${esc(sample)}">${esc(sample)}</span></div>`);
  }
  if (data.duplicates?.length) {
    const sample = data.duplicates.slice(0, 2).map((d) => d.paths.map((p) => p.split('/').at(-1)).join(' = ')).join('; ');
    items.push(`<div class="intake-check">${status('idle', 'Exact duplicates')}<span>${data.duplicates.length} exact duplicate group${data.duplicates.length === 1 ? '' : 's'}</span><span class="meta" title="${esc(sample)}">${esc(sample)}</span></div>`);
  }
  if (data.filename_references?.length) {
    const refs = data.filename_references.slice(0, 4).map((r) => `${r.reference} (${r.count})`).join(', ');
    items.push(`<div class="intake-check">${status('idle', 'Repeated filename references')}<span>${data.filename_references.length} repeated reference${data.filename_references.length === 1 ? '' : 's'} in filenames</span><span class="meta">${esc(refs)}, contents not read yet</span></div>`);
  }
  return items.length ? `<div class="intake-checks">${items.join('')}</div>` : '';
}

function filesPart() {
  if (!state.files.length) {
    return part(
      'setup-files',
      'files',
      2,
      'Source files',
      `<div class="dropzone" id="dropzone"><span>Drop a folder, files or a ZIP here</span>
        <div class="drop-btns">${btn('folder', 'Choose folder', 'quiet', false, 'clip')}${btn('files', 'Choose files or ZIP', 'text')}</div></div>`,
    );
  }
  const indexByPath = new Map(state.files.map((f, i) => [(f.webkitRelativePath || f.name).replace(/\\/g, '/'), i]));
  const folders = state.intake?.folders?.length ? state.intake.folders : localFolders(state.files);
  const totalFiles = state.intake?.total_files ?? state.files.length;
  const totalBytes = state.intake?.total_bytes ?? state.files.reduce((sum, f) => sum + f.size, 0);
  const q = (state.intakeQuery || '').trim().toLowerCase();
  const findBox =
    totalFiles > 6
      ? `<label class="source-find intake-find">${icon('find')}<input id="intake-q" type="search" value="${esc(state.intakeQuery || '')}" placeholder="Find a file across all folders" aria-label="Find a source file" autocomplete="off"></label>`
      : '';
  const multiFolder = folders.length > 1;
  const folderRows = folders
    .map((g) => {
      const files = q ? g.files.filter((f) => f.path.toLowerCase().includes(q) || f.name.toLowerCase().includes(q)) : g.files;
      if (q && !files.length) return '';
      const open = !multiFolder || Boolean(q) || state.intakeFolders.has(g.folder);
      const head = multiFolder
        ? `<button type="button" class="intake-folder" data-intake-folder="${esc(g.folder)}" aria-expanded="${open}">
            <span class="chev">${icon(open ? 'down1' : 'chev')}</span>
            <span class="folder-name" title="${esc(g.folder)}">${esc(g.folder)}</span>
            <span class="num">${g.count.toLocaleString('en')}</span>
            <span class="num">${esc(bytes(g.size))}</span>
          </button>`
        : '';
      const rows = open
        ? files
            .map((f) => {
              const name = f.name || f.path.split('/').at(-1);
              const type = (name.match(/\.([a-z0-9]{1,5})$/i) || ['', ''])[1];
              const idx = f.index ?? indexByPath.get(f.path);
              const badge = f.status && f.status !== 'ok' ? status('warn', f.issue || f.status) : '';
              const remove =
                idx !== undefined
                  ? `<button class="btn text small" data-remove-file="${idx}" aria-label="Remove ${esc(name)}">Remove</button>`
                  : f.from_zip
                    ? `<span class="meta">in ${esc(f.from_zip.split('/').at(-1))}</span>`
                    : '';
              return `<div class="picked-file">${badge}<span class="tag">${esc(type)}</span><span class="picked-name" title="${esc(f.path)}">${esc(name)}</span><span class="num">${esc(bytes(f.size))}</span>${remove}</div>`;
            })
            .join('')
        : '';
      return `${head}${rows ? `<div class="intake-files ${multiFolder ? 'nested' : ''}">${rows}</div>` : ''}`;
    })
    .filter(Boolean)
    .join('');
  const body = `<div class="picked">
      ${findBox}
      <div class="picked-list">${folderRows || '<div class="picked-file more"><span>No matching files.</span><button type="button" class="btn text small" data-action="clear-intake-search">Clear search</button></div>'}</div>
      ${intakeChecksHtml(state.intake)}
      <div class="picked-foot"><span>${totalFiles === 1 ? '1 file' : `${totalFiles.toLocaleString('en')} files`}, ${esc(bytes(totalBytes))}</span>${btn('folder', 'Change folder', 'text small')}${btn('files', 'Change files', 'text small')}</div>
    </div>`;
  return part('setup-files', 'files', 2, 'Source files', body);
}

function outputPart() {
  const format = state.deliverable === 'format';
  const deliver = `<div class="seg">${segment('deliverable', 'template', 'Template', !format)}${segment('deliverable', 'format', 'Format', format)}</div>`;
  const file = state.template
    ? `<div class="chosen"><span title="${esc(state.template.name)}">${esc(state.template.name)}</span>${btn('no-template', 'Remove', 'text small')}</div>`
    : `<button type="button" class="btn quiet pick-file" data-action="template"><span>${format ? 'Choose format' : 'Choose workbook'}</span>${icon('file')}</button>`;
  const body = `<div class="rows">
    ${row('Deliver as', deliver)}
    ${row(format ? 'Format' : 'Workbook', file)}
    ${row('Month', `<input id="period" type="month" aria-label="Month" value="${esc(state.period)}">`)}
    ${row('Run name', `<input id="run-name" aria-label="Run name" maxlength="80" placeholder="${esc(namePlaceholder())}" value="${esc(state.runName || '')}">`)}
  </div>`;
  return part('setup-output', 'output', 4, 'Output', body, optional());
}

// The name a run gets when none is typed, shown as the Run name box's placeholder.
function namePlaceholder() {
  const name = jobTitle({ module: currentPlaybook()?.id, period: state.period, instructions: state.instructions });
  return name ? name[0].toUpperCase() + name.slice(1) : 'Run name';
}

function startPanel() {
  const status = setupStatus();
  const ready = (key, label) => `<li class="${status[key] ? 'ok' : ''}" data-ready="${key}"><span class="mark">${icon('tick')}</span>${esc(label)}</li>`;
  const past = state.jobs.slice(0, 3);
  const when = telling(past);
  const label = state.busy ? 'Working…' : state.config?.configured === false ? 'Upload files' : 'Start run';
  return `<aside class="setup-side" aria-label="Start">
    <h2>Ready to start</h2>
    <ul class="ready">
      ${ready('goal', 'Goal')}
      ${ready('files', 'Source files')}
      ${ready('playbook', 'Playbook')}
    </ul>
    <button class="btn primary" data-action="start" title="${esc(startWhy())}" ${attr('disabled', startBlocked())}>${esc(label)}</button>
    ${
      past.length
        ? `<h2>Start from a past run</h2><div class="past-runs">${past
            .map((j) => `<button type="button" data-reuse-run="${esc(j.id)}"><span>${esc(jobTitle(j))}</span><span class="when">${esc(when[j.id] || '')}</span></button>`)
            .join('')}</div>`
        : ''
    }
  </aside>`;
}

export function setupPage() {
  const optionalRow = (label, control) => row(label, control, optional());
  const goal = part(
    'setup-goal',
    'goal',
    1,
    'What should the agent produce?',
    `<div class="box"><textarea id="run-instructions" aria-labelledby="setup-goal-title">${esc(state.instructions || '')}</textarea>${micButton('run-instructions')}</div>${voiceNote('run-instructions')}`,
  );
  const client = clientRow(optionalRow);
  const book = part(
    'setup-playbook',
    'playbook',
    3,
    'Playbook',
    // The heading names the playbook box; with a Client row, the box lines up with the Client box under it.
    client ? `<div class="rows">${row('', `<div class="val wraps">${playbookSelect()}</div>`)}${client}</div>` : playbookSelect(),
    `<button class="btn text small" data-book="${esc(currentPlaybook()?.id || '')}">Open playbook</button>`,
  );
  return `<div class="page"><div class="setup">
    <div class="page-head"><h1>New run</h1></div>
    <div class="setup-grid">${goal}${filesPart()}${book}${outputPart()}${startPanel()}</div>
  </div></div>`;
}

// --- Settings ----------------------------------------------------------------

// Numbers typed on the Settings page: the unit shown beside each, and how many stored units make one shown unit
// (token limits are kept in thousands and shown in millions).
const UNITS = {
  max_turns: ['steps'],
  more_steps: ['steps'],
  time_limit_minutes: ['minutes'],
  token_limit_thousands: ['million tokens', 1000],
  question_wait_minutes: ['minutes'],
  condense_at_thousands: ['thousand tokens', 1, 'never'],
  versions_kept: ['versions'],
  daily_token_limit_thousands: ['million tokens', 1000, 'no limit'],
  voice_max_minutes: ['minutes'],
  voice_settle_seconds: ['seconds'],
  voice_file_wait_seconds: ['seconds'],
  // Prices are kept in ten-thousandths of a dollar, so a price can have four decimal places.
  price_input_per_million: ['USD', 10000],
  price_cached_per_million: ['USD', 10000, 'same as input'],
  price_output_per_million: ['USD', 10000],
};
// The word beside a number: its unit, or what 0 means where 0 turns the limit off ("never", "no limit").
function unitWord(name, value) {
  const [unit, , zero] = UNITS[name] || [''];
  return zero && storedValue(name, String(value)) === 0 ? zero : unit;
}
// Costs show only once an input or output price is set (app/costs.py).
const costsText = () => {
  const v = settingsValues();
  return v.price_input_per_million || v.price_output_per_million ? 'Shown' : 'Not shown: no price set';
};
// While a number is typed: the word beside it, and whether costs will show.
export function syncSettings(name, value) {
  const unit = document.querySelector(`[data-unit="${name}"]`);
  if (unit) unit.textContent = unitWord(name, value);
  const costs = document.getElementById('costs-shown');
  if (costs) costs.textContent = costsText();
}
const scaleOf = (name) => UNITS[name]?.[1] || 1;
const shownNumber = (n) => n.toLocaleString('en', { maximumFractionDigits: 4 });

// A typed number, in the units the server keeps; NaN when it is not a number.
function storedValue(name, value) {
  if (!UNITS[name] || typeof value !== 'string') return value;
  const text = value.replace(/,/g, '').trim();
  const n = text === '' ? NaN : Number(text);
  return Number.isFinite(n) ? Math.round(n * scaleOf(name) * 1e6) / 1e6 : NaN;
}

// What is wrong with a typed number, as a sentence for beside the field, or ''.
export function settingProblem(name, value) {
  const option = state.settings?.options?.[name];
  if (!option || !UNITS[name] || typeof value !== 'string') return '';
  const scale = scaleOf(name);
  const range = `from ${shownNumber(option.low / scale)} to ${shownNumber(option.high / scale)}`;
  const n = storedValue(name, value);
  if (Number.isNaN(n)) return `Enter a number ${range}.`;
  if (!Number.isInteger(n)) return scale === 1 ? `Choose a whole number ${range}.` : `Use at most ${Math.log10(scale)} decimal places.`;
  if (n < option.low || n > option.high) return `Choose a number ${range}.`;
  return '';
}

// The draft as the server takes it.
export const settingsValues = () =>
  Object.fromEntries(Object.entries(state.settingsDraft || {}).map(([name, value]) => [name, storedValue(name, value)]));
export const settingsChanged = () =>
  Object.entries(settingsValues()).some(([name, value]) => !Object.is(value, state.settings.values[name]));

export function settingsPage() {
  const changed = !!state.settingsDraft && settingsChanged();
  const savedNote = !changed && state.settingsSaved ? '<span class="desc" role="status">Saved</span>' : '';
  const saveTip = changed ? '' : 'No unsaved changes';
  const saveBtn = `<button type="button" class="btn primary" data-action="save-settings" ${attr('disabled', state.busy || !changed)} ${saveTip ? `title="${saveTip}"` : ''}>Save</button>`;
  const head = `<div class="page-head"><h1>Settings</h1><div class="controls">${savedNote}${saveBtn}</div></div>`;
  if (state.settingsError) return page('narrow', `${head}<p class="problem">${esc(state.settingsError)}</p>`);
  if (!state.settingsDraft) return page('narrow', `${head}<p class="empty">Loading</p>`);
  const v = state.settingsDraft;
  const options = state.settings.options;
  const errors = state.settingsErrors || {};
  // A row whose value was refused shows why, beside the field.
  const field = (name, label, control, note = '') => {
    const error = errors[name];
    return `<div class="row keep ${error ? 'err' : ''}"><span>${esc(label)}</span>${control}${error ? `<p class="problem" id="setting-${name}-error">${esc(error)}</p>` : ''}${note}</div>`;
  };
  const invalid = (name) => (errors[name] ? `aria-invalid="true" aria-describedby="setting-${name}-error"` : '');
  const number = (name, label, note = '') => {
    const value = typeof v[name] === 'string' ? v[name] : shownNumber(v[name] / scaleOf(name)).replace(/,/g, '');
    return field(name, label, `<label class="unit ${errors[name] ? 'bad' : ''}"><input id="setting-${name}" data-setting="${name}" inputmode="decimal" autocomplete="off" value="${esc(value)}" aria-label="${esc(label)}" ${invalid(name)}><span data-unit="${name}">${esc(unitWord(name, value))}</span></label>`, note);
  };
  const choice = (name, label, labels) =>
    field(name, label, `<div class="seg" role="group" aria-label="${esc(label)}">${options[name].choices.map((c) => segment(name, c, labels[c] ?? c, v[name] === c)).join('')}</div>`);
  const steps = (name, label) => field(name, label, stepper(name, label, v[name], options[name].low, options[name].high));
  // A two-way choice reads as on or off: its first choice is on.
  const onOff = (name, label, note = '') => {
    const choices = options[name].choices;
    const on = choices.length ? v[name] === choices[0] : v[name];
    return field(name, label, toggle(name, label, on, note ? `setting-${name}-note` : ''), note);
  };
  const text = (name, label, placeholder = '') =>
    field(name, label, `<label class="unit ${errors[name] ? 'bad' : ''}"><input id="setting-${name}" data-setting="${name}" value="${esc(v[name])}" placeholder="${esc(placeholder)}" autocomplete="off" spellcheck="false" aria-label="${esc(label)}" ${invalid(name)}></label>`);
  const panel = (title, rows) => `<section class="rows"><h2>${esc(title)}</h2>${rows}</section>`;
  const millions = (thousands) => shownNumber(Math.round(thousands / 100) / 10);
  const daily = state.settings.values.daily_token_limit_thousands;
  const today = millions((state.settings.tokens_today || 0) / 1000);
  const connection = state.settings.connection;
  return page(
    'narrow',
    head +
      panel(
        'Agent',
        steps('max_scouts', 'Helper agents for large folders') +
          onOff('reviewer', 'Second agent reviews the result') +
          onOff('proof', 'Show and check where each row came from') +
          onOff('look_before_finish', 'Agent checks its files before finishing') +
          choice('effort', 'Thinking depth', { low: 'Low', medium: 'Medium', high: 'High' }) +
          onOff('thinking_summaries', "Show the agent's thinking") +
          steps('max_questions', 'Questions per run') +
          steps('runs_at_once', 'Runs at once') +
          choice('replay_tests', 'Review and replay past corrections on playbook changes', { never: 'Never', large: 'Big changes', every: 'Every change' }),
      ) +
      panel(
        'Limits per run',
        number('max_turns', 'Steps') +
          number('more_steps', 'Steps added by More steps') +
          number('time_limit_minutes', 'Time') +
          number('token_limit_thousands', 'AI usage') +
          number('question_wait_minutes', 'Wait for your answer') +
          number('condense_at_thousands', "Summarise the agent's earlier work at") +
          number('versions_kept', 'Output versions kept') +
          choice('sandbox_memory', "Agent's computer memory", { '1g': '1 GB', '4g': '4 GB', '16g': '16 GB' }),
      ) +
      panel(
        'Limits per day',
        number('daily_token_limit_thousands', 'AI usage') +
          field('', 'Used today', `<span class="value">${daily ? `${today} of ${millions(daily)} million` : `${today} million`}</span>`),
      ) +
      panel(
        'Price per million tokens',
        number('price_input_per_million', 'Input tokens') +
          number('price_cached_per_million', 'Cached input tokens') +
          number('price_output_per_million', 'Output tokens') +
          field('', 'Costs on runs', `<span class="value" id="costs-shown">${costsText()}</span>`),
      ) +
      panel(
        'Notifications',
        onOff('notify', 'Tell me when a run asks, finishes or stops', notifyNote(v.notify)),
      ) +
      panel(
        'Voice',
        // Live words are hidden unless the service offers Realtime transcription; off, words appear after you stop.
        onOff('voice_live', 'Show words while you speak') +
          (v.voice_live
            ? choice('voice_mode', 'Words appear', { live: 'As you speak', after: 'After you stop' }) + text('voice_live_model', 'Live voice model') +
              (v.voice_mode === 'live' ? number('voice_settle_seconds', 'Wait for the last words after you stop') : '')
            : '') +
          text('voice_file_model', 'Voice model for recordings') +
          number('voice_max_minutes', 'Longest recording') +
          number('voice_file_wait_seconds', 'Wait for the words of a recording'),
      ) +
      panel(
        'Connection',
        field('', 'Model', `<span class="value">${esc(connection.model)}</span>`) +
          field('', 'Service address', `<span class="value">${esc(connection.base_url)}</span>`) +
          text('litellm_provider', 'Provider name for the gateway', 'None') +
          onOff('model_on_create', 'Send the model name when a workspace starts') +
          field('', 'Check the connection', btn('connection', 'Test', 'quiet small', state.busy)) +
          (connection.warning ? `<p class="problem row">${esc(connection.warning)}</p>` : ''),
      ),
  );
}

const FILTERS = [
  ['all', 'All'],
  ['engine', 'Agent'],
  ['user', 'You'],
  ['warnings', 'Warnings'],
  ['comments', 'Comments'],
];
const isComment = (event) => /(^|\.)feedback\./.test(event.name || '');

// Lower-cased JSON of each event, built once, so searching thousands of events stays quick.
const searchText = new WeakMap();
function matches(event) {
  const shown = { all: () => true, warnings: isWarning, comments: isComment }[state.filter] || ((e) => e.type === state.filter);
  if (!shown(event)) return false;
  if (!state.search) return true;
  if (!searchText.has(event)) searchText.set(event, JSON.stringify(event).toLowerCase());
  return searchText.get(event).includes(state.search.toLowerCase());
}

function facts(job) {
  if (!job) return '';
  const usage = job.usage || {};
  const team = job.engine_team;
  const runs = job.runs || [];
  const total = (key) => runs.reduce((sum, r) => sum + (r[key] || 0), 0);
  const duration = (s) => (s >= 60 ? `${Math.floor(s / 60)} min ${Math.round(s % 60)} s` : `${Math.round(s)} s`);
  const rows = [
    ['Run', job.id.slice(0, 8)],
    ['Model', state.config?.model],
    team ? ['Agents', `Main${team.max_scouts ? ` + ${team.max_scouts} ${team.max_scouts === 1 ? 'helper' : 'helpers'}` : ''}${team.reviewer ? ' + reviewer' : ''}`] : null,
    // Every round of this run counts: the first one and each one your comments or answers started.
    runs.length ? ['Time', duration(total('seconds'))] : null,
    runs.length > 1 ? ['Rounds', runs.length] : null,
    ['Model calls', runs.length ? total('requests') : (job.request_count ?? usage.requests)],
    ['Input tokens', (runs.length ? total('input_tokens') : usage.input_tokens)?.toLocaleString()],
    ['Output tokens', (runs.length ? total('output_tokens') : usage.output_tokens)?.toLocaleString()],
    job.engine_questions ? ['Questions asked', job.engine_questions.length] : null,
  ].filter((r) => r && r[1] != null && r[1] !== '');
  return `<div class="facts">${rows.map(([a, b]) => `<div><span>${a}</span>${esc(b)}</div>`).join('')}</div>`;
}

export function logPage() {
  const list = state.events.filter(matches);
  const rows = list
    .map(
      (e) => `
        <tr tabindex="0" data-event="${e.seq}">
          <td class="when">${fmtTime(e.timestamp)}</td>
          <td class="what">${esc(e.name)}<div>${esc(String(e.message ?? '').slice(0, 300))}</div></td>
          <td class="small">${isWarning(e) ? status('warn', 'Warning') : ''}</td>
        </tr>`,
    )
    .join('');
  return page(
    'wide',
    `<div class="page-head"><h1>Technical log</h1>
      <div class="controls">${state.job ? `<button class="btn quiet" data-back="run">${icon('back')}Back to run</button>` : ''}${btn('export', 'Export', 'quiet', !state.job, 'down')}</div></div>
    ${facts(state.job)}
    <div class="toolbar">
      <div class="filter" role="tablist" aria-label="Filter log events">${FILTERS.map(([id, label]) => `<button type="button" id="log-filter-${id}" role="tab" aria-selected="${state.filter === id}" data-filter="${id}" class="${state.filter === id ? 'on' : ''}">${label}</button>`).join('')}</div>
      <input type="search" id="log-search" aria-label="Search the log" placeholder="Search" value="${esc(state.search)}">
    </div>
    ${
      list.length
        ? `<table class="table"><thead><tr><th>Time</th><th>Event</th><th></th></tr></thead><tbody>${rows}</tbody></table>`
        : `<p class="empty">${
            !state.job
              ? 'Open a run to see its log.'
              : state.events.length
                ? 'Nothing matches. <button type="button" class="btn text small" data-action="clear-log-filters">Clear filters</button>'
                : 'No events yet.'
          }</p>`
    }`,
  );
}

