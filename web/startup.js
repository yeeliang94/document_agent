// The steps a run takes before its agent starts, built from the run's events: what each is doing and how far it has
// got. While the run starts they fill the panel where the agent's plan goes (thread.js planHtml); once the agent
// starts they fold into one line at the top of its work. Pause and Stop work at every step (app/engine/agent.py
// _stoppable), so a run can also end here, paused, stopped or failed, with the step it was on marked.

import { bytes, duration, esc, icon, jobStatus, plural, state } from './core.js';

// How far an upload has got: "9 of 14 MB", with one decimal for a small packet ("0.4 of 1.9 MB").
function sentOf(done, size) {
  const whole = size >= 10 * 1048576;
  const mb = (n) => (whole ? Math.round(n / 1048576) : (n / 1048576).toFixed(1));
  return `${mb(done)} of ${mb(size)} MB`;
}
const at = (e) => (e ? new Date(e.timestamp).getTime() : 0);

// The newest run of the agent: its engine events carry the run's number.
export const latestRun = () => Math.max(0, ...state.events.filter((e) => e.type === 'engine').map((e) => e.run || 0));

// One run's start-up: { steps: [{ key, what, state, result, from, to }], began, started (the agent's start event, or
// null), ended ('paused', 'cancelled', 'failed' or '') }. The scans step also carries its pages: { done, all }.
// null for a run with no start-up events.
export function startUp(run = latestRun()) {
  const events = state.events.filter((e) => e.type === 'engine' && (e.run || 0) === run);
  const first = (name) => events.find((e) => e.name === 'engine.' + name);
  const last = (name) => events.findLast((e) => e.name === 'engine.' + name);
  const began = first('run.preparing');
  if (!began) return null;
  const started = first('stage.changed') || null;
  const ready = first('sandbox.ready') || started;
  const figures = (e) => e?.setup || {};

  const files = first('run.started');
  const reused = first('sandbox.reused');
  const opening = first('sandbox.opening') || reused;
  const opened = first('sandbox.opened') || reused || first('files.uploading') || ready;
  const reading = first('scans.reading');
  const read = first('scans.read') || first('scans.failed') || first('scans.none');
  const uploading = first('files.uploading');
  const uploaded = first('files.uploaded') || ready;

  const scans = () => {
    const f = figures(read);
    if (read?.name === 'engine.scans.none') return 'None in the packet';
    if (read?.name === 'engine.scans.failed') return 'The agent will look at them itself';
    if (read) {
      const fresh = f.read_now || 0;
      const before = (f.pages || 0) - fresh;
      const said = !before ? plural(f.pages || 0, 'page') : fresh ? `${plural(fresh, 'new page')}, ${before} read before` : `${plural(f.pages || 0, 'page')} read before`;
      return f.not_read ? `${said}, ${f.not_read} not read` : said;
    }
    if (!reading) return '';
    return now.before ? `${now.done || 0} of ${plural(now.pages || 0, 'new page')}, ${now.before} read before` : `${now.done || 0} of ${plural(now.pages || 0, 'page')}`;
  };
  const sent = () => {
    const f = figures(first('files.uploaded'));
    if (first('files.uploaded')) return reused ? (f.count ? plural(f.count, 'file') : 'Nothing changed') : bytes(f.size);
    const now = figures(last('files.uploading'));
    return now.done ? sentOf(now.done, now.size) : ''; // nothing beside the turning mark until some of it is up
  };
  const now = figures(last('scans.reading'));

  // doing: what the cards say it was doing when paused; fail: what they say could not be done.
  const steps = [
    { key: 'files', what: 'Getting the files ready', doing: 'getting the files ready', fail: 'get the files ready', from: began, to: files || opening, result: figures(files).files != null ? plural(figures(files).files, 'file') : '' }, // older runs kept no count
    { key: 'workspace', what: reused ? 'Carrying on in your last workspace' : 'Opening the workspace', doing: 'opening the workspace', fail: 'open the workspace', from: opening, to: opened, result: reused ? 'Ready at once' : first('sandbox.opened') ? `Ready in ${duration(figures(first('sandbox.opened')).seconds * 1000)}` : '' },
    { key: 'scans', what: 'Reading scans and pictures', doing: 'reading the scans', fail: 'read the scans', from: reading || read, to: read || ready, result: scans(), pages: reading && !read ? { done: now.done || 0, all: now.pages || 0 } : null },
    { key: 'upload', what: reused ? 'Uploading what changed' : 'Uploading the files', doing: 'uploading the files', fail: 'upload the files', from: uploading, to: uploaded, result: sent() },
    { key: 'brief', what: 'Briefing the agent', doing: 'briefing the agent', fail: 'brief the agent', from: uploaded && (read || ready) ? ready || uploaded : null, to: started, result: '' },
  ];
  const scansStep = steps[2];
  // How the run ended before its agent started: the job's own last word, when this is its latest run.
  const status = jobStatus();
  const ended = !started && run === latestRun() && ['paused', 'cancelled', 'failed'].includes(status) ? status : '';
  const going = !started && run === latestRun() && ['running', 'pausing'].includes(status);
  for (const s of steps) {
    if (s.to) s.state = 'done';
    else if (!s.from) s.state = 'later';
    else if (going) s.state = 'now';
    else s.state = ended ? 'stopped' : 'later';
  }
  // A failed start marks the first step it had not finished. Reading is the last suspect: a page it cannot read is
  // left to the agent, so reading alone never fails a run.
  if (ended === 'failed') {
    const open = steps.filter((s) => s.state === 'stopped');
    const blamed = open.find((s) => s !== scansStep) || open[0];
    if (blamed) blamed.state = 'problem';
  }
  return { steps, began, started, ended, going };
}

// The run's start-up is what the screen shows now: it is going, or it ended before the agent started.
export function startingNow() {
  const s = startUp();
  return s && !s.started && (s.going || s.ended) ? s : null;
}

const isOpen = (key, byDefault) => (state.toggled.has(key) ? state.toggled.get(key) : byDefault);
const moving = (key) => (state.motion?.key === key ? (state.motion.open ? 'opening' : 'closing') : '');

// The panel in the plan's place while the run starts: each step with its mark and how far it has got. Folded, it
// keeps only the steps going on now and the one the run stopped on.
export function startUpPanel(s) {
  const open = isOpen('startup', true);
  const done = s.steps.filter((x) => x.state === 'done').length;
  const since = s.going ? `, <time data-since="${esc(s.began.timestamp)}"></time>` : '';
  const rows = s.steps
    .map((x, i) => {
      const cls = x.state === 'stopped' ? 'later' : x.state;
      const mark = x.state === 'done' ? icon('tick') : x.state === 'problem' ? '!' : i + 1;
      const tuck = ['now', 'stopped', 'problem'].includes(x.state) ? '' : 'tuck';
      const result = x.result ? `<span class="result" title="${esc(x.result)}">${esc(x.result)}</span>` : '';
      return `<li class="${cls} ${tuck}"><div><div class="step-row"><span class="mark">${mark}</span><span class="what">${esc(x.what)}</span>${result}</div></div></li>`;
    })
    .join('');
  return `<section class="plan ${open ? 'open' : ''} ${moving('startup')}" aria-label="Getting started"><button class="plan-head" data-startup="startup" aria-expanded="${open}">
    <h2>Getting started</h2><span class="count">${done} of ${s.steps.length} done${since}</span>${icon('chev')}</button><ol>${rows}</ol></section>`;
}

// Once the agent has started: one folded line at the top of its work, "Started in 32s", which opens to the steps.
export function startedLine(run) {
  const s = startUp(run);
  if (!s?.started) return '';
  const key = `startup:${run}`;
  const open = isOpen(key, false);
  const files = s.steps[0].result;
  const read = state.events.find((e) => e.name === 'engine.scans.read' && (e.run || 0) === run)?.setup;
  const pages = read?.pages ? `${plural(read.pages, 'page')} read: ${read.sure || 0} sure, ${(read.doubts || 0) - (read.not_read || 0)} with doubts` : '';
  const sum = [files, pages].filter(Boolean).join(', ');
  const lines = s.steps
    .map((x) => {
      const ms = x.from && x.to ? at(x.to) - at(x.from) : 0;
      const took = ms >= 1000 ? `<time>${duration(ms)}</time>` : ''; // a step over at once needs no time
      // The workspace's time is already on the line: its "Ready in 13s" would say it twice.
      const result = x.key === 'workspace' && took ? '' : x.result;
      const under = result ? `<span class="step-files"><span class="more">${esc(result)}</span></span>` : '';
      // Done, like every action in the work, so no mark: the words start on the same edge as the other stages' steps.
      return `<div class="step plain"><span class="words">${esc(x.what)}</span>${took}${under}</div>`;
    })
    .join('');
  // Drawn as a stage of the work (thread.js sectionHtml): a dot, the name with its arrow, then what it came to.
  return `<div class="stage ${open ? 'open' : ''} ${moving(key)}"><button class="stage-head" data-startup="${esc(key)}" aria-expanded="${open}"><span class="dot"></span>
    <span class="name">Started in ${duration(at(s.started) - at(s.began))}${icon('chev')}</span><span class="sum">${esc(sum)}</span></button>
    <div class="slide"><div><div class="stage-body"><div class="acts">${lines}</div></div></div></div></div>`;
}

// The card of a run that ended before its agent started: the step it was on, what is kept, and the way back.
// error: the job's error, for a failed start. Returns { head, text }.
export function startUpCard(s, error = '') {
  const scans = s.steps.find((x) => x.key === 'scans');
  const at = s.steps.find((x) => x.state === 'problem') || (scans.state === 'stopped' ? scans : s.steps.find((x) => x.state === 'stopped'));
  const pages = scans.pages;
  if (s.ended === 'failed') {
    const kept = pages?.done ? `Your files and the ${plural(pages.done, 'page')} read so far are kept.` : 'Your files are kept.';
    return { head: at ? `Could not ${at.fail}.` : 'The run stopped.', text: [error, kept].filter(Boolean).join(' ') };
  }
  const head = `${s.ended === 'paused' ? 'Paused' : 'Stopped'} while ${at ? at.doing : 'getting started'}.`;
  const text = at === scans && pages
    ? `${pages.done} of the ${pages.all} pages are read and kept. Continue reads the other ${pages.all - pages.done}, then the agent starts.`
    : 'What was done is kept. Continue picks up from this step, then the agent starts.';
  return { head, text };
}
