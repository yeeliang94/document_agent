// The run list in the sidebar: each run's own name and status, and a menu to rename or delete it.

import { $, STATUS, api, dateText, esc, icon, inGroup, jobTitle, state, toast } from './core.js';

const STILL_GOING = 'This run is still going. Stop it before you delete it.';

const statusOf = (job) => (job.id === state.job?.id ? state.job.status : job.status);
const listed = (id) => state.jobs.find((j) => j.id === id) || (state.job?.id === id ? state.job : null);

// The day heading a run sits under: Today, Yesterday, then the date.
function dayOf(t) {
  const d = new Date(t);
  if (!t || Number.isNaN(d.getTime())) return '';
  const start = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const ago = Math.round((start(new Date()) - start(d)) / 86400000);
  return ago === 0 ? 'Today' : ago === 1 ? 'Yesterday' : dateText(t);
}
const two = (n) => String(n).padStart(2, '0');
const clock = (t, seconds = false) => {
  const d = new Date(t);
  if (Number.isNaN(d.getTime())) return '';
  return `${two(d.getHours())}:${two(d.getMinutes())}${seconds ? `:${two(d.getSeconds())}` : ''}`;
};

// One line per run under its day: the name, then the time it started. A run that is not simply finished carries a
// small dot in its status's colour, named on hover and to screen readers.
export function runItems() {
  let day = null;
  // Two runs with the same name started in the same minute on the same day are told apart by the second.
  const key = (j) => `${jobTitle(j)}|${dayOf(j.created_at)}|${clock(j.created_at)}`;
  const keys = state.jobs.map(key);
  return state.jobs.map((j, i) => {
    const status = statusOf(j);
    const [tone, label] = STATUS[status] || ['', status];
    const on = j.id === state.job?.id && ['run', 'log'].includes(state.view);
    const open = state.menu === `run:${j.id}`;
    const title = jobTitle(j);
    const time = clock(j.created_at, keys.filter((k) => k === keys[i]).length > 1);
    const said = status === 'completed' ? '' : label;
    const heading = dayOf(j.created_at);
    const head = heading !== day ? `<h3>${esc(heading)}</h3>` : '';
    day = heading;
    const menu = open
      ? `<div class="drop" role="menu" aria-label="${esc(title)}">
          <button type="button" role="menuitem" data-run-rename="${esc(j.id)}">Rename</button>
          <button type="button" role="menuitem" data-run-delete="${esc(j.id)}">Delete</button></div>`
      : '';
    return `${head}<div class="item run ${on ? 'on' : ''}" data-job="${esc(j.id)}" title="${esc([title, said].filter(Boolean).join(', '))}">
      <button type="button" class="run-open" ${on ? 'aria-current="page"' : ''}><span>${esc(title)}</span>${said ? `<span class="sr">, ${esc(said)}</span>` : ''}</button>${said ? `<i class="${tone || 'idle'}" aria-hidden="true"></i>` : ''}<time>${esc(time)}</time>
      <span class="menu-wrap"><button type="button" class="icon-btn run-more" data-menu="run:${esc(j.id)}" aria-haspopup="menu" aria-expanded="${open}" aria-label="More for ${esc(title)}, ${esc(time)}" title="More">${icon('more')}</button>${menu}</span>
    </div>`;
  });
}

function dialog(title, body, does, id, label, tone = 'primary') {
  $('#details').innerHTML = `<div class="dialog-head"><h2>${esc(title)}</h2></div>
    <form class="dialog-body" id="run-form" data-does="${does}" data-id="${esc(id)}">${body}
      <div class="end"><button type="button" class="btn quiet" data-close>Cancel</button><button class="btn ${tone}">${esc(label)}</button></div></form>`;
  $('#details').showModal();
}

export function renameRun(id) {
  const job = listed(id);
  if (!job) return;
  // An empty name goes back to the one made from the run's goal, which the box shows as its placeholder.
  const made = jobTitle({ ...job, name: null });
  dialog(
    'Rename run',
    `<label>Name<input class="field" name="name" value="${esc(job.name || '')}" placeholder="${esc(made)}" autocomplete="off"></label>`,
    'rename',
    id,
    'Rename',
  );
  $('#run-form input').select();
}

export function renameRecord(targetId, currentLabel) {
  dialog(
    'Rename group',
    `<label>Name<input class="field" name="name" value="${esc(currentLabel || '')}" data-need-name autocomplete="off"></label>`,
    'rename-record',
    targetId,
    'Rename',
  );
  $('#run-form input').select();
}

export function deleteRun(id) {
  const job = listed(id);
  if (!job) return;
  if (inGroup('active', statusOf(job))) return toast(STILL_GOING);
  dialog(`Delete "${jobTitle(job)}"?`, '<p>Its files, results and history are removed for good. Tests a playbook kept from its comments stay with the playbook.</p>', 'delete', id, 'Delete run', 'danger');
}

// Start over sets the current files aside (they are kept as a version first), so it asks before it does.
export function confirmStartOver(id) {
  dialog('Start over?', '<p>The agent does the run again from the start. The current files are kept as a version.</p>', 'start-over', id, 'Start over');
}

// The rename, delete or start over the dialog asked for. Returns the id of a run that was deleted, so the caller can leave it.
export async function submitRun(form) {
  const { does, id } = form.dataset;
  $('#details').close();
  const url = `/api/jobs/${encodeURIComponent(id)}`;
  if (does === 'rename') {
    const job = await api(url, { method: 'PATCH', body: JSON.stringify({ name: new FormData(form).get('name') }) });
    if (state.job?.id === id) state.job.name = job.name;
  } else if (does === 'start-over') {
    await api(`${url}/start-over`, { method: 'POST' });
    return null;
  } else await api(url, { method: 'DELETE' });
  state.jobs = await api('/api/jobs');
  return does === 'delete' ? id : null;
}
