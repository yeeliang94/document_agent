// The conversation: what the person asked, what the agent said, and the work it did in between.
// Built from the job's events on every change, so a reloaded or resumed run reads the same as a live one.

import {
  attr, baseName, btn, deliverables, nameHtml, duration, esc, fmtTime, icon, inGroup, isActive, isWarning, jobStatus, jobTitle, money, pill, playbooks,
  outputStatus, plural, state, STATUS, storedPath,
} from './core.js'; // prettier-ignore
import { micButton, voiceNote } from './voice.js';
import { followingHtml } from './clients.js';
import { learnedHtml, offeredLessonHtml, roundHtml } from './comments.js';
import { linked } from './links.js';
import { hasNotes, notesCard, notesFolds, notesWait } from './notes.js';
import { versionRows, versionWhat } from './versions.js';
import { stageSummary, stagesOf, stepFiles, stepStages } from './stages.js';
import { startedLine, startingNow, startUpCard, startUpPanel } from './startup.js';

// The run setting up, step by step: each is said on the live line while it lasts.
const SETTING_UP = ['engine.run.preparing', 'engine.sandbox.opening', 'engine.sandbox.reused', 'engine.scans.reading', 'engine.files.uploading', 'engine.outputs.restoring', 'engine.sandbox.lost'];
// Engine events that are housekeeping, or that another item already shows.
const QUIET = new Set([
  'engine.question.answered', 'engine.run.finished', 'engine.instructions.delivered', 'engine.model.retry',
  'engine.thinking.refused', // the Settings page says some services send no thinking; the log keeps the warning
  'engine.cache_key.refused', // the run is unchanged; the Technical log keeps it
  'engine.scans.read', // the Technical log keeps how the pages were read
  ...SETTING_UP, 'engine.model.no_answer', 'engine.model.quiet', 'engine.model.answering', // said on the live line; the Technical log keeps them
  'engine.run.started', 'engine.sandbox.opened', 'engine.scans.none', 'engine.files.uploaded', 'engine.sandbox.ready', // the start-up steps show them (startup.js)
]); // prettier-ignore
// A plan update that changed the steps themselves, not only their ticks.
const planChanged = (e) => [e.added, e.changed, e.removed].some((list) => list?.length);
export const STAGE_NAMES = { reading: 'Reading files', filling: 'Filling in', checking: 'Checking' };
const ENDINGS = ['job.completed', 'job.partial', 'job.failed'];

const sentence = (text) => {
  const clean = String(text || '').replace(/_/g, ' ').trim();
  return clean.charAt(0).toUpperCase() + clean.slice(1);
};
const time = (event) => new Date(event.timestamp).getTime();

// Runs made before the sandbox engine logged one event per tool, with the file it worked on.
function toolStep(event) {
  const failed = isWarning(event) || event.status === 'failed';
  return {
    seq: event.seq,
    at: time(event),
    verb: sentence(event.message || event.name),
    file: event.arguments?.path || event.arguments?.filename || '',
    more: failed ? 'did not go through' : '',
    flag: failed,
  };
}

// The newest run of the agent: its engine events carry the run's number.
const latestRun = () => Math.max(0, ...state.events.filter((e) => e.type === 'engine').map((e) => e.run || 0));

// The near-limit warnings the person can still act on: from the run that is going now, since the last steps given.
export function nearLimits() {
  const { job, events } = state;
  if (!inGroup('active', job.status)) return [];
  const run = latestRun();
  const given = events.findLastIndex((e) => ['user.more_steps', 'engine.limit.extended'].includes(e.name));
  return events.filter((e, i) => i > given && e.name === 'engine.limit.near' && (e.run || 0) === run);
}

// Close to a limit: what is left, and steps to add when steps are what is running out.
function limitCard(near) {
  const left = near.map((e) => e.said || String(e.message).split('. ')[0]).join('. ');
  const dismissed = state.wrapped.has(`${state.job.id}:${near[0].seq}`);
  const more = state.config?.more_steps;
  const choices = [
    near.some((e) => e.what === 'turns') && more ? btn('more-steps', `Give it ${more} more steps`, 'primary', state.busy) : '',
    btn('wrap-up', 'Let it wrap up', 'text'),
  ].join('');
  return `<div class="card warn ${fresh(near[0].seq)}"><p>${esc(left)}. The agent is saving its work and writing down what is still open.</p>
    ${dismissed ? '' : `<div class="choices">${choices}</div>`}</div>`;
}

// Events in, conversation items out: { kind: 'me' | 'say' | 'note' | 'group', ... }.
export function threadItems() {
  const { job, events } = state;
  const items = [];
  let group = null;
  const running = []; // work blocks holding a script that has started but not yet reported what it was for
  let script = null; // the script running now, as far as it has streamed in
  // A run that says where its work moves on folds that work by stage, with the agent's thinking above the actions it
  // led to; a run made before then shows one block of work.
  const staged = new Set(events.filter((e) => e.name === 'engine.stage.changed').map((e) => e.run || 0));
  const kept = new Map(events.filter((e) => e.item && e.code).map((e) => [e.item, e.code])); // script id -> its file
  let stage = null; // the stage of the run going now, in a staged run
  let lastRun = 0; // the run the latest engine event came from, for the events that name none
  let ticked = new Set(); // the plan steps done so far
  let worked = stepStages(); // the stage each plan step was worked on in, in the run going now
  const scripts = []; // every action that is a script, to tell each how many scripts its run kept
  const counts = {}; // scripts per run
  const unfixed = {}; // per run, the saves whose checks found problems that no later save has passed
  const push = (item) => {
    group = null;
    items.push(item);
  };
  const step = (s) => {
    if (!group) {
      group = { kind: 'group', id: s.seq, seq: s.seq, from: s.at, steps: [], entries: [], code: 0 };
      items.push(group);
    }
    if (s.verb) {
      group.steps.push(s);
      group.entries.push({ kind: 'step', seq: s.seq, at: s.at, stage: s.stage, step: s });
    }
    group.to = s.at;
    group.seq = s.seq;
  };
  // A thinking note, a plan change or steps ticked: part of the block of work, not an action of its own.
  const mark = (entry) => {
    step({ seq: entry.seq, at: entry.at, stage: entry.stage });
    group.entries.push(entry);
  };
  if (job.instructions) items.push({ kind: 'me', seq: 0, text: job.instructions });

  // The run's last ending is drawn as the result card, and the question being asked as the question card.
  const ending = events.findLast((e) => ENDINGS.includes(e.name));
  const settled = ending && ending.name === 'job.' + job.status ? ending.seq : -1;
  // A run's last pause or stop is said by the stopped card instead.
  const stoppedAt = inGroup('stopped', job.status) && !job.legacy ? events.findLast((e) => e.name === 'job.' + job.status)?.seq : -1;
  const asked = job.status === 'waiting' ? events.findLast((e) => e.type === 'question' || e.name === 'engine.question.asked') : null;
  const near = nearLimits(); // drawn as one card, where the first of them came in

  const begun = new Set(); // runs whose agent has started: their start-up is one line above their work
  for (const e of events) {
    if (e.name === 'engine.run.started') stage = null;
    if (e.name === 'engine.stage.changed') {
      stage = e.stage;
      if (!begun.has(e.run || 0)) {
        begun.add(e.run || 0);
        push({ kind: 'startup', seq: e.seq, run: e.run || 0 });
      }
    }
    if (e.run) lastRun = e.run;
    const run = e.run || lastRun;
    const base = { seq: e.seq, at: time(e), stage: staged.has(run) ? stage || 'reading' : null };
    // A script cut short: the run stopped, or OpenAI dropped the reply it was part of.
    if (e.name === 'engine.run.started') worked = stepStages(); // a new run's steps are placed by its own work
    if (['engine.run.started', 'engine.model.retry', 'engine.report.unreadable', 'engine.sandbox.lost', 'job.paused', 'job.cancelled', ...ENDINGS].includes(e.name)) {
      script = null;
      running.length = 0;
    }
    if (['engine.stage.changed', 'engine.code.saved'].includes(e.name)) continue; // read above, and for `kept`
    if (e.name === 'engine.thinking') {
      const thought = { seq: e.seq, parts: e.parts || [] };
      // e.more: the whole of a note whose heading was shown as it was written; kept for the Technical log only.
      if (thought.parts.length && !e.more) mark({ kind: 'thought', ...base, thought });
      continue;
    }
    if (e.name === 'engine.plan.updated') {
      const done = (e.steps || []).filter((s) => s.status === 'done').map((s) => s.step);
      const newly = done.filter((s) => !ticked.has(s));
      ticked = new Set(done);
      // A step counts towards the stage it was worked on in: the agent often ticks it only once the next stage began.
      worked.on((e.steps || []).filter((s) => s.status === 'in_progress').map((s) => s.step));
      for (const s of newly) mark({ kind: 'tick', ...base, stage: worked.done(s, base.stage), steps: [s] });
      if (!e.first && planChanged(e)) mark({ kind: 'change', ...base, event: e });
      continue;
    }
    if (near.includes(e)) {
      if (e === near[0]) push({ kind: 'limit', ...base });
    } else if (e.name === 'feedback.sent') push({ kind: 'round', ...base, event: e });
    else if (e.name === 'feedback.done') {
      // What the agent's work did to the spots the comments pointed at, once it has finished.
      // Notes and questions on uploaded files are answered, not changed, so they are counted apart.
      const asked = e.changed + e.unchanged;
      const said = [
        asked ? `Changed ${e.changed} of ${plural(asked, 'commented spot')}.` : '',
        e.unverified ? `${plural(e.unverified, 'change')} could not be verified.` : '',
        e.notes ? `${plural(e.notes, 'note')} on ${e.notes > 1 ? 'uploaded files' : 'an uploaded file'}.` : '',
        e.elsewhere ? `${plural(e.elsewhere, 'other change')} in the files.` : '',
      ];
      push({ kind: 'note', ...base, text: said.filter(Boolean).join(' ') });
    } else if (e.name === 'lesson.saved') push({ kind: 'learned', ...base, lesson: e.lesson, version: e.version, scope: e.scope || 'playbook' });
    else if (e.name === 'lesson.offered') push({ kind: 'lesson-offer', ...base, lesson: e.lesson, round: e.round, n: e.n, scope: e.scope || 'playbook' });
    else if (e.name === 'user.more_steps') push({ kind: 'note', ...base, text: `Gave the agent ${e.added} more steps.` });
    else if (['user.continue_from', 'user.start_over'].includes(e.name)) push({ kind: 'note', ...base, text: e.message + '.' });
    else if (e.type === 'user') push({ kind: 'me', ...base, text: e.message, files: e.files || [], id: e.message_id });
    else if (e.name === 'engine.instructions.delivered' && e.interrupted) push({ kind: 'note', ...base, text: 'Stopped the current step to read your message.' });
    else if (e.type === 'question' || e.name === 'engine.question.asked') {
      if (e !== asked) push({ kind: 'say', ...base, text: String(e.message).replace(/^Question for you:\s*/, '') });
    } else if (e.type === 'tool') {
      if (e.status !== 'running') {
        worked.acted(base.stage);
        step(toolStep(e)); // earlier-engine runs logged a start and an end per tool
      }
    } else if (e.name === 'engine.code.started') {
      step(base);
      group.code += 1;
      running.push(group);
      script = { at: base.at, since: e.timestamp, text: '', files: [] };
    } else if (e.name === 'engine.code.writing' || e.name === 'engine.code.running') {
      // The script streaming in: what it is for, then the files it names. Shown on the live line, not as a step.
      if (script) {
        if (e.name === 'engine.code.writing' || !script.text || e.message !== 'Reading') script.text = e.message;
        if (e.files) script.files = e.files;
      }
    } else if (e.name === 'engine.code.finished' || e.name === 'engine.code.ran') {
      const secs = script && e.name === 'engine.code.finished' ? Math.round((base.at - script.at) / 1000) : undefined;
      // A script that never said what it was for reads only "Ran code in the sandbox": the Technical log keeps it.
      const quiet = e.name === 'engine.code.finished' && !script?.text;
      // Where its code is kept: named by newer runs; an older run's scripts are found by their place in the run.
      counts[run] = (counts[run] || 0) + 1;
      const code = { run, name: kept.get(e.item) || e.code || '', index: counts[run] };
      scripts.push(code);
      worked.acted(base.stage);
      step({ ...base, verb: sentence(e.message), files: e.files || [], plain: true, secs, code, quiet });
      const started = running.shift();
      if (started) started.code -= 1;
      if (e.name === 'engine.code.finished') script = null;
    } else if (e.type === 'engine') {
      // A limit coming close is a warning, not a problem with the work.
      const problem = isWarning(e) && e.name !== 'engine.limit.near';
      const back = e.name === 'engine.outputs.saved' && e.issues ? { passed: e.passed, issues: e.issues } : null;
      if (e.name === 'engine.outputs.saved') worked.acted(base.stage);
      // Status lines ("Sandbox ready", "Using save_outputs") are housekeeping: the Technical log keeps them. A save
      // with its checks' answer, and anything that went wrong, stay in view.
      const quiet = !back && !isWarning(e);
      // A save that failed its checks is marked as a problem until a later save in the same run passes them.
      const failed = Boolean(back && !back.passed);
      const verb = !back ? sentence(e.message) : back.passed ? 'Saved the work, and the checks passed' : `Saved the work: ${plural(back.issues.length, 'problem')} to fix`;
      const s = { ...base, verb, plain: true, flag: isWarning(e), problem: problem || failed, back, quiet };
      if (back) {
        if (back.passed) for (const earlier of unfixed[run] || []) earlier.problem = false;
        unfixed[run] = back.passed ? [] : [...(unfixed[run] || []), s];
      }
      if (!QUIET.has(e.name)) step(s);
    } else if (ENDINGS.includes(e.name)) {
      if (e.seq !== settled) push({ kind: e.name === 'job.failed' ? 'note' : 'say', ...base, text: e.message });
    } else if (e.seq === stoppedAt) continue;
    else if (e.name === 'job.paused') push({ kind: 'note', ...base, text: e.level === 'WARN' ? e.message : 'Paused.' });
    else if (e.name === 'job.cancelled') push({ kind: 'note', ...base, text: state.job.legacy ? e.message : 'Stopped. Everything so far is kept.' });
    else if (isWarning(e)) step({ ...base, verb: sentence(e.message), plain: true, flag: true });
  }
  for (const code of scripts) code.of = counts[code.run];
  items.script = script;
  return items;
}

const fresh = (seq) => (seq > state.seen ? 'fresh' : '');
// Open as the person last left it by hand, else as it opens by default (a block the agent is working in is open).
const isOpen = (id, byDefault) => (state.toggled.has(id) ? state.toggled.get(id) : byDefault);
// The part the person just opened or closed slides open or shut, once: drawn with "opening" or "closing" for the one
// draw after the click (app.js clears state.motion), so later draws leave it still.
export const moving = (key) => (state.motion?.key === key ? (state.motion.open ? 'opening' : 'closing') : '');
// The body of a part that folds: its one inner box grows from nothing to its own height (styles.css .slide).
const fold = (cls, html) => `<div class="slide"><div><div class="${cls}">${html}</div></div></div>`;
// A dot before an action only when it hit a problem. A step that says whether it is a problem is taken at its word (a
// limit coming close is a warning, not a problem); older runs' steps only flag.
const actMark = (s) => {
  const hit = 'problem' in s ? s.problem : s.flag;
  return hit ? '<span class="sm problem"></span>' : '';
};
// The agent describes each script as "This script reads…": the line reads "Reads…".
const said = (verb) => sentence(String(verb || '').replace(/^this script\s+/i, ''));

export function typedName(name) {
  const dot = String(name).lastIndexOf('.');
  if (dot <= 0) return nameHtml(name);
  return `<span class="typed">${nameHtml(name.slice(0, dot))}<span class="ext">${esc(name.slice(dot))}</span></span>`;
}

function fileButton(path) {
  const stored = storedPath(path);
  const name = esc(baseName(path));
  return stored
    ? `<button class="file" data-open="${esc(stored)}" title="${esc(path)}">${name}</button>`
    : `<span class="file" title="${esc(path)}">${name}</span>`;
}


// One action: one line that opens to show it in full, with the files it named and what came back.
function stepHtml(s) {
  // Opened, a step shows its detail; one with nothing to show (no file, answer or code) stays a plain row.
  const detail = state.act === s.seq ? detailHtml(s) : '';
  const on = Boolean(detail);
  const more = [s.more, s.times > 1 ? `${s.times} times` : ''].filter(Boolean).join(', ');
  const took = s.secs !== undefined && !(s.times > 1) ? `<time>${duration(s.secs * 1000)}</time>` : '';
  const code = s.code ? Object.entries({ run: s.code.run, name: s.code.name, index: s.code.index, of: s.code.of }).map(([k, v]) => `data-script-${k}="${esc(v)}"`).join(' ') : '';
  const words = said(s.verb) + (more ? `, ${more}` : '');
  const line = `<button class="step act ${s.flag ? 'flag' : ''} ${on ? 'on' : ''} ${fresh(s.seq)}" data-act="${s.seq}" aria-expanded="${on}" title="${esc(words)}" ${code}>
    ${actMark(s)}<span class="words">${esc(words)}</span>${took}</button>`;
  return line + detail;
}

// Where an action's code is kept, as the key its fetched code is kept under (app.js fetches it on opening).
export const scriptKey = (jobId, code) => `${jobId}:${code.run}:${code.name || `${code.index}/${code.of}`}`;

function chip(path) {
  const stored = storedPath(path);
  return stored
    ? `<button class="chip" data-open="${esc(stored)}" title="${esc(path)}">${nameHtml(baseName(path))}</button>`
    : `<span class="chip" title="${esc(path)}">${nameHtml(baseName(path))}</span>`;
}

// What came back from an action: what a script printed, or what the checks said of a save.
function cameBack(s) {
  if (s.back) {
    if (s.back.passed && !s.back.issues.length) return '<span>All checks passed.</span>';
    return `<ul class="back">${s.back.issues.map((i) => `<li>${esc(i)}</li>`).join('')}</ul>`;
  }
  if (!s.code) return '';
  const got = state.scripts[scriptKey(state.job.id, s.code)];
  if (!got || got.pending) return '<span class="faint">Loading</span>';
  if (got.error) return `<span class="faint">${esc(got.error)}</span>`;
  return got.output ? `<pre>${esc(got.output)}</pre>` : '<span class="faint">Nothing was printed.</span>';
}

function detailHtml(s) {
  const names = stepFiles(s);
  const back = cameBack(s);
  const got = s.code ? state.scripts[scriptKey(state.job.id, s.code)] : null;
  const code = !s.code || got?.code === undefined ? '' : state.actCode && got ? `<pre>${esc(got.code)}</pre>` : '<button class="code" data-act-code>Show the code</button>';
  // An action that touched no file has no Files row; a save's answer is what its checks said.
  const rows = [
    names.length ? ['Files', `<div class="chips">${names.map(chip).join('')}</div>`] : null,
    back ? [s.back ? 'Checks' : 'What came back', back] : null,
    code ? ['', code] : null,
  ].filter(Boolean);
  return rows.length ? `<dl class="detail">${rows.map(([t, d]) => `<dt>${t}</dt><dd>${d}</dd>`).join('')}</dl>` : '';
}

// Repeats of the same plain step ("Made a note") fold into one line.
function folded(list) {
  const steps = [];
  for (const s of list) {
    const last = steps[steps.length - 1];
    if (last && !s.file && !s.files?.length && !s.more && !last.file && !last.files?.length && last.verb === s.verb && !s.flag && !s.code && !last.code) {
      last.times = (last.times || 1) + 1;
      last.seq = s.seq;
    } else steps.push({ ...s });
  }
  return steps;
}

// The work between two messages, folded to one quiet line: "Worked for 1m 43s" once done, "Working" while it goes.
// Opened, it lists the stages (or, in older runs, the actions); housekeeping lines are left to the Technical log.
// live: the live line, when this is the block of work going on now; it sits under the last step, as one list.
const WORK = 1e9; // the work line is toggled by its block's number plus this, apart from its stages and notes
const shown = (steps) => steps.filter((s) => !s.quiet);

function workHtml(g, live, body) {
  const id = WORK + g.id;
  const open = isOpen(id, Boolean(live));
  const flags = g.steps.filter((s) => s.problem).length;
  const label = live ? '<span class="shine">Working</span>' : `<span>Worked for ${duration(g.to - g.from)}</span>`;
  const log = live ? '' : '<button class="log-link" data-action="log">Every step is in the Technical log</button>';
  return `<div class="worked ${open ? 'open' : ''} ${moving(id)} ${fresh(g.id)}">
    <button class="work-head" data-group="${id}" aria-expanded="${open}">${label}${flags ? `<span class="flagged">${plural(flags, 'problem')}</span>` : ''}${icon('chev')}</button>
    ${fold('work-body', body + log)}</div>${open ? '' : live}`;
}

function groupHtml(g, live = '') {
  if (g.entries.some((en) => en.stage)) return stagedHtml(g, live);
  const steps = folded(shown(g.steps));
  // Scripts whose purpose was not reported (older runs, or a reply still in progress).
  if (g.code > 0 && !live) steps.push({ seq: g.seq, verb: 'Worked on the files', times: g.code, plain: true });
  if (!g.steps.length && !steps.length) return live; // just begun: the live line alone, with no block around it yet
  const open = isOpen(WORK + g.id, Boolean(live));
  return workHtml(g, live, `<div class="acts">${steps.map(stepHtml).join('')}${open ? live : ''}</div>`);
}

// --- Work folded by stage ------------------------------------------------------

const thinkingShown = () => (state.settings?.values?.thinking_summaries ?? 'on') !== 'off';

// A summary of the agent's thinking, as its heading only. The text under it is the agent's own reasoning, which belongs
// in the Technical log (each engine.thinking event keeps it), not in the conversation (DESIGN.md, Copy).
function thoughtHtml(t) {
  const title = String(t.parts[0].title || '').replace(/\*\*/g, '').trim();
  return `<div class="thought ${fresh(t.seq)}"><p class="th-head">${esc(title)}</p></div>`;
}

function changeHtml(e) {
  const said = [
    ...(e.added || []).map((s) => `added “${esc(s)}”`),
    ...(e.changed || []).map((c) => `changed “${esc(c.was)}” to “${esc(c.step)}”`),
    ...(e.removed || []).map((s) => `dropped “${esc(s)}”`),
  ];
  return `<div class="change ${fresh(e.seq)}"><b>Changed its plan: ${said.join('; ')}.</b>${e.why ? `<span>${esc(e.why)}</span>` : ''}</div>`;
}

function sectionHtml(g, sec, live, last) {
  const here = Boolean(live) && last;
  const open = isOpen(sec.id, here);
  const think = thinkingShown();
  // The stage's work: each thinking note heads the actions after it, up to the next note.
  const parts = [];
  let part = { thought: null, items: [] };
  parts.push(part);
  for (const en of sec.entries) {
    if (en.kind === 'thought') parts.push((part = { thought: think ? en.thought : null, items: [] }));
    else part.items.push(en);
  }
  if (last && g.code > 0 && !live) part.items.push({ kind: 'step', step: { seq: g.seq, verb: 'Worked on the files', times: g.code, plain: true } });
  const body = parts
    .map((p, i) => {
      const html = [];
      let run = [];
      const flush = () => {
        html.push(...folded(run).map(stepHtml));
        run = [];
      };
      for (const it of p.items) {
        if (it.kind === 'change') {
          flush();
          html.push(changeHtml(it.event));
        } else if (!it.step.quiet) run.push(it.step);
      }
      flush();
      if (here && i === parts.length - 1) html.push(live);
      // A heading with nothing done under it gives way to the next one, so headings never stack up on their own.
      // Only the part going on now keeps a heading alone: the agent is still at work under it.
      if (!html.length && (!p.thought || i < parts.length - 1 || !here)) return '';
      return `${p.thought ? thoughtHtml(p.thought) : ''}<div class="acts ${p.thought ? 'under' : ''}">${html.join('')}</div>`;
    })
    .join('');
  const flags = sec.entries.filter((en) => en.kind === 'step' && en.step.problem).length;
  const since = here ? new Date(sec.from).toISOString() : '';
  const took = since ? `<time data-since="${esc(since)}"></time>` : `<time>${duration(sec.to - sec.from)}</time>`;
  return `<div class="stage ${open ? 'open' : ''} ${moving(sec.id)} ${fresh(sec.id)}"><button class="stage-head" data-group="${sec.id}" aria-expanded="${open}"><span class="dot ${here ? 'now' : flags ? 'problem' : ''}"></span>
    <span class="name">${STAGE_NAMES[sec.stage] || sentence(sec.stage)}${icon('chev')}</span><span class="sum">${esc(stageSummary({ ...sec, entries: sec.entries.filter((en) => !en.step?.quiet) }))}${flags ? ` <span class="flagged">${plural(flags, 'problem')}</span>` : ''}</span>${took}</button>
    ${fold('stage-body', body)}</div>`;
}

function stagedHtml(g, live) {
  const sections = stagesOf(g.entries);
  if (!sections.length) return live; // just begun: the live line alone
  const html = sections.map((sec, i) => sectionHtml(g, sec, live, i === sections.length - 1)).join('');
  // The live line shows even when the person folded the stage going on now.
  const last = sections[sections.length - 1];
  const hidden = live && !isOpen(last.id, true) && isOpen(WORK + g.id, true);
  return workHtml(g, live, `<div class="work-stages">${html}</div>${hidden ? live : ''}`);
}

// --- The agent's plan, pinned at the top of the run ------------------------------

export function planHtml() {
  const starting = state.job && startingNow();
  if (starting) return startUpPanel(starting); // the agent has written no plan yet in this run
  const steps = state.job?.plan?.steps;
  if (!steps?.length) return '';
  const going = isActive() || jobStatus() === 'waiting';
  const open = state.planOpen;
  // The latest change shows on its steps while the run goes: New, or Changed with what the step said before.
  const change = going ? state.events.findLast((e) => e.name === 'engine.plan.updated' && !e.first && (e.run || 0) === latestRun() && planChanged(e)) : null;
  const added = new Set(change?.added || []);
  const was = new Map((change?.changed || []).map((c) => [c.step, c.was]));
  const done = steps.filter((s) => s.status === 'done').length;
  const now = steps.find((s) => s.status === 'in_progress') || (going ? steps.find((s) => s.status === 'pending') : null);
  const count = done === steps.length ? `All ${steps.length} done` : `${done} of ${steps.length} done`;
  // Folded, the plan shows only the step the agent is on now; a finished run folds to the count alone. The other
  // steps are drawn either way and tucked away, so opening the plan slides them in.
  const rows = steps
    .map((s, i) => {
      const cls = s.status === 'done' ? 'done' : s === now && going ? 'now' : 'later';
      const tag = added.has(s.step) ? pill('new', 'New') : was.has(s.step) ? pill('new', 'Changed') : '';
      const mark = s.status === 'done' ? icon('tick') : i + 1;
      const result = s.result ? `<span class="result" title="${esc(s.result)}">${esc(s.result)}</span>` : '';
      return `<li class="${cls} ${cls === 'now' ? '' : 'tuck'}"><div><div class="step-row"><span class="mark">${mark}</span><span class="what">${esc(s.step)}${was.has(s.step) ? `<s>${esc(was.get(s.step))}</s>` : ''}</span>${result}${tag}</div></div></li>`;
    })
    .join('');
  return `<section class="plan ${open ? 'open' : ''} ${moving('plan')}" aria-label="The agent's plan"><button class="plan-head" data-plan aria-expanded="${open}">
    <h2>Plan</h2><span class="count">${count}</span>${icon('chev')}</button><ol>${rows}</ol></section>`;
}

// What the agent is doing this second, from the latest event.
// A running script shows what it is for in the agent's words and the file it opened, timed from when it started.
function liveLine(script) {
  const status = jobStatus();
  const last = state.events[state.events.length - 1];
  let text = 'Thinking';
  let since = last?.timestamp || state.job.updated_at || '';
  let file = '';
  if (status === 'queued') {
    const most = state.settings?.values?.runs_at_once;
    text = state.job.waiting_for_slot && most ? `Waiting for a free slot. ${plural(most, 'run')} at once is the limit in Settings.` : '';
    if (!text) return ''; // the Queued label says it all
  }
  else if (status === 'pausing') text = 'Finishing the current step';
  else if (script) {
    text = script.text ? said(script.text) : 'Working on the files';
    since = script.since;
    file = (script.files || []).slice(0, 1).map(fileButton).join('');
  } else if (['engine.scout.started', 'engine.review.started', ...SETTING_UP].includes(last?.name)) text = sentence(last.message);
  else if (['engine.model.no_answer', 'engine.model.quiet'].includes(last?.name)) {
    // A long script already shows as the script, above; a long think keeps its last title, now timed in full.
    const thought = state.events.findLast((e) => e.name === 'engine.thinking');
    if (last.name === 'engine.model.no_answer') text = 'Waiting for the AI service to answer';
    else if (thought?.message && thinkingShown()) text = String(thought.message).replace(/\*\*/g, '');
    since = last.since || since; // the clock counts the whole silence, not only since the minute last logged
  }
  else if (last?.name === 'engine.thinking' && last.message && thinkingShown()) text = String(last.message).replace(/\*\*/g, '');
  return `<div class="live-line"><span class="sm now"></span><b>${esc(text)}</b>${file}<time data-since="${esc(since)}"></time></div>`;
}

// What the person sends when they leave the choice to the agent; its instructions say what deciding involves.
const LET_AGENT_DECIDE = 'You decide.';

// The agent's question: the evidence behind it, choices to pick with one click or a number key, and a box for the
// person's own answer. The box is the run's message box, moved into the card while the question is open.
function questionCard(q) {
  const locked = state.busy || !!state.job.answer; // answered: the run picks the answer up within a second
  const choices = (q.choices || []).filter((c) => c && c.label);
  const evidence = (q.evidence || []).filter((e) => e && (e.value || e.file));
  // One line each: a long fact is cut short, and its full text shows on hover.
  const fact = (e) =>
    `<li><b title="${esc(e.value)}">${esc(e.value)}</b>${e.file ? fileButton(e.file) : ''}${e.where ? `<span class="where">${esc(e.where)}</span>` : ''}</li>`;
  const facts = evidence.length ? `<ul class="q-facts">${evidence.map(fact).join('')}</ul>` : '';
  const pick = (c, i) => `<button class="opt" data-choice data-answer="${esc(c.label)}" ${attr('disabled', locked)}><kbd>${i + 1}</kbd>
        <span class="opt-body"><span>${esc(c.label)}</span>${c.detail ? `<span class="opt-detail">${esc(c.detail)}</span>` : ''}</span>
        ${c.suggested ? pill('live', 'Suggested') : ''}</button>`;
  // Every choice is the same row, picked with one click or its number key (app.js); the suggested one comes first.
  const picks = [...choices.filter((c) => c.suggested), ...choices.filter((c) => !c.suggested)].map(pick).join('');
  const hint = choices.length ? 'Something else' : 'Type your answer';
  const own = `<form id="composer" class="own"><kbd>${choices.length ? choices.length + 1 : '›'}</kbd>
    <textarea id="msg" rows="1" aria-label="${hint}" placeholder="${hint}" ${attr('disabled', locked)}></textarea>
    ${micButton('msg', locked)}<button class="send" disabled>Send</button></form>${voiceNote('msg')}`;
  return `<section class="question" aria-label="Question from the agent"><h2>${esc(q.text)}</h2>${facts}
    <div class="opts" role="group" aria-label="Choices">${picks}${own}</div>
    <div class="q-foot"><button class="skip" data-answer="${esc(LET_AGENT_DECIDE)}" ${attr('disabled', locked)}>Let the agent decide</button></div></section>`;
}

// A run that stopped: what happened in a sentence, how far the saved work goes, and the ways back. The raw error is
// folded away under it, for whoever looks into it.

function rawDetail(job) {
  if (!job.error_detail || job.error_detail === job.error) return '';
  const failed = state.events.findLast((e) => e.name === 'job.failed' || e.name === 'job.paused');
  const p = job.progress || {};
  const where = [p.run ? `run ${p.run}` : '', p.steps ? `step ${p.steps}` : '', fmtTime(failed?.timestamp)].filter(Boolean);
  return `<details><summary>Technical detail</summary><pre>${esc(job.error_detail)}${where.length ? '\n' + esc(where.join('\n')) : ''}</pre></details>`;
}

// The list of saved versions, shown in place of the choices that open it: on a stopped run and a partly done one.
function versionsCard() {
  return `<div class="card"><h2>Saved versions</h2><div class="versions">${versionRows(state.versions || [])}</div>
    <div class="choices">${btn('hide-versions', 'Back', 'text')}</div></div>`;
}
const showingVersions = () => state.showVersions && (state.versions || []).length > 0;

function stoppedCard(job) {
  const kept = state.versions || [];
  if (showingVersions()) return versionsCard();
  const failed = job.status === 'failed';
  const starting = startingNow();
  if (starting) {
    // Ended before the agent started: the step it was on, what is kept, and the way back from there.
    const { head, text } = startUpCard(starting, job.error);
    const more = kept.length ? `${btn('show-versions', 'Earlier versions', 'text')}${btn('start-over', 'Start over', 'text', state.busy)}` : '';
    const choices = failed
      ? `${btn('resume', 'Try again', 'primary', state.busy)}${btn('connection', 'Check the connection', 'text', state.busy)}`
      : `${btn('resume', 'Continue', 'primary', state.busy)}${more}`;
    return `<div class="card ${failed ? 'bad' : ''}"><h2>${esc(head)}</h2><p>${esc(text)}</p><div class="choices">${choices}</div>${failed ? rawDetail(job) : ''}</div>`;
  }
  // The plain error is what happened, then what to do about it: the first sentence heads the card.
  const [, said, next] = String(job.error || (failed ? 'The run stopped.' : '')).match(/^(.*?[.!?])(?:\s+(.*))?$/s) || ['', job.error || '', ''];
  const latest = kept[0];
  const where = latest
    ? `Your work is saved up to step ${latest.step}${versionWhat(latest) ? ': ' + versionWhat(latest) : ''}.`
    : 'The run stopped before anything was saved. Your files are still uploaded.';
  const choices = latest
    ? `${btn('resume', 'Continue', 'primary', state.busy)}
       ${kept.length ? btn('show-versions', 'Earlier versions', 'text') : ''}${btn('start-over', 'Start over', 'text', state.busy)}`
    : `${btn('resume', failed ? 'Try again' : 'Resume', 'primary', state.busy)}${failed ? btn('connection', 'Check the connection', 'text', state.busy) : ''}`;
  return `<div class="card ${failed ? 'bad' : ''}">${said ? `<h2>${esc(said)}</h2>` : ''}
    <p>${esc([next, where].filter(Boolean).join('\n'))}</p><div class="choices">${choices}</div>${checksHtml(job)}${rawDetail(job)}</div>`;
}

// --- The report a finished run ends with -------------------------------------

// Every piece of report text goes through here, so cells and file names in it can become links in one place.

function reportPart(title, lines) {
  const shown = (lines || []).filter(Boolean);
  if (!shown.length) return '';
  return `<section><h3>${esc(title)}</h3><ul>${shown.map((l) => `<li>${linked(l)}</li>`).join('')}</ul></section>`;
}

// A run made before reports ended with one paragraph, which may carry the checks' "Still to fix" line: that list
// is shown once, under the paragraph.
const oldSummary = (summary) =>
  String(summary || '')
    .split('\n')
    .filter((line) => !line.startsWith('Still to fix:'))
    .join('\n')
    .trim();

// "Cost $0.42": what the run cost, when prices are set in Settings. The time it took is said once, on its work line.
const spent = (job) => (job.cost ? `Cost ${money(job.cost.usd)}` : '');

// The checks the result went through, named: folded to "4 checks passed", or to how many need a look. Opened, one
// line each with what it found. Only a check that did not pass is marked.
function checksHtml(job) {
  const check = job.engine_check;
  if (!check) return '';
  const s = check.summary || {};
  const rows = [];
  const add = (label, value, good) => rows.push({ label, value, good });
  if (s.deliverable_problems !== undefined) add('Template rules followed', s.deliverable_problems ? plural(s.deliverable_problems, 'problem') : 'Passed', !s.deliverable_problems);
  // A workbook with no totals has nothing to add up: shown, but neither passed nor flagged.
  if (s.totals !== undefined) {
    const none = !s.totals && !s.totals_problems;
    add('Totals add up', none ? 'No totals' : s.totals_problems ? plural(s.totals_problems, 'problem') : 'Passed', none ? null : !s.totals_problems);
  }
  if (s.files !== undefined) add('Every file decided', `${s.files_decided} of ${s.files}`, s.files_decided === s.files);
  if (s.rows_written != null) add('Rows with a source', `${s.rows_sourced} of ${s.rows_written}`, s.rows_sourced === s.rows_written && s.rows_written > 0);
  if (s.figures_checked) add('Figures found where cited', `${s.figures_found} of ${s.figures_checked} (PDF text)`, s.figures_found === s.figures_checked);
  else if (s.rows_written > 0) add('Figures found where cited', 'Not checked automatically', null);
  if (check.review_failed) add('Reviewer', 'Could not finish', false);
  else if (check.review_unresolved) {
    const serious = check.serious_doubts || check.doubts || 0;
    add('Reviewer', serious ? `${plural(serious, 'serious doubt')} not finished` : 'Follow-up not finished', false);
  } else if (check.reviews) {
    const hasSplit = check.serious_doubts !== undefined;
    const serious = check.serious_doubts || 0;
    const minor = check.minor_doubts || 0;
    const text = hasSplit
      ? serious
        ? `${plural(serious, 'serious doubt')} followed up${minor ? `, ${minor} minor not followed up` : ''}`
        : minor
          ? `${plural(minor, 'minor doubt')} not followed up`
          : 'No doubts'
      : check.doubts
        ? `${plural(check.doubts, 'doubt')} checked`
        : 'No doubts';
    add('Reviewer', text, true);
  }
  if (!rows.length && check.passed) return '';
  const bad = rows.filter((r) => r.good === false).length;
  const passed = rows.filter((r) => r.good).length;
  // The saved verdict wins: a check can fail on an issue no summary row counts.
  const failed = bad || !check.passed;
  const label = bad ? `${plural(bad, 'check')} to look at` : failed ? 'Checks not passed' : `${plural(passed, 'check')} passed`;
  const open = state.checksOpen;
  const list = rows.map((r) => `<span>${esc(r.label)}</span><span class="${r.good === false ? 'flagged' : ''}">${esc(r.value)}</span>`).join('');
  // A finished run lists what is still to fix in its report, so the list shows once, there. Otherwise it stays in
  // view, folded or not: it is what the person most needs from the checks.
  const issues = !check.passed && check.issues?.length && !inGroup('finished', job.status)
    ? `<ul class="fix">${check.issues.map((i) => `<li>${esc(i)}</li>`).join('')}</ul>` : '';
  return `<div class="checks ${open ? 'open' : ''}"><button class="work-head" data-action="toggle-checks" aria-expanded="${open}"><span class="${failed ? 'flagged' : ''}">${label}</span>${icon('chev')}</button>
    ${open ? `<div class="check-rows">${list}</div>` : ''}${issues}</div>`;
}

// The report first, then the deliverable with its Download, then what the person can do next. A partly done run reads
// the same way, with why it stopped under the headline and Continue as the one primary button.
function reportCard(job) {
  const partial = job.status === 'partial' && !job.legacy;
  const report = job.report;
  const left = job.engine_check && !job.engine_check.passed ? job.engine_check.issues || [] : [];
  const why = job.status === 'partial' ? job.stopped_because
    : job.engine_check?.review_failed ? 'The second-agent review could not finish. Only the automatic checks ran.' : '';
  const took = spent(job);
  const meta = took ? `<p class="spent">${esc(took)}</p>` : '';
  const top = report
    ? `${report.headline ? `<h2>${linked(report.headline)}</h2>` : ''}${meta}${why ? `<p class="why">${esc(why)}</p>` : ''}`
    : oldSummary(job.summary)
      ? `<p class="say">${linked(oldSummary(job.summary))}</p>${meta}`
      : meta;
  const noted = hasNotes(job); // the run left notes: they take the place of the report's lists
  const parts = [
    noted ? '' : reportPart('What the agent did', report?.done),
    reportPart('Decisions made', report?.decisions),
    reportPart('Still to fix', left),
    reportPart('Still open', job.unresolved),
    reportPart('Check before you send', report?.to_check),
  ].join('');
  const files = deliverables(job)
    .map(
      (a, i) => `<div class="filerow">${icon('file')}
        <button class="name" data-open="${esc(a.path)}" title="${esc(a.name)}">${typedName(a.name)}</button>
        <span class="file-acts">${a.status === 'draft' ? outputStatus(a) : ''}
        <button class="btn ${!partial && i === 0 && !notesWait() ? 'primary' : 'quiet'} small" data-download="${esc(a.path)}">Download</button></span></div>`,
    )
    .join('');
  // The agent's notes are listed once, in the Files panel.
  const choices = showingVersions()
    ? versionsCard()
    : partial
      ? `<div class="choices">${btn('resume', 'Continue', 'primary', state.busy)}
      ${(state.versions || []).length > 1 ? btn('show-versions', 'Earlier versions', 'text') : ''}</div>`
      : '';
  const checks = checksHtml(job);
  const card = files || checks ? `<div class="card deliver">${files}${checks}</div>` : '';
  const folds = noted ? `<div class="note-folds">${notesFolds(report?.done)}</div>` : '';
  return `<div class="report">${top}${parts}</div>${noted ? notesCard(partial) : ''}${card}${folds}${sourcesHtml(report?.sources)}${choices}`;
}

// The facts the result rests on, folded: each with its file, where in it, what it was used for and its words as
// written there.
function sourcesHtml(sources) {
  if (!sources?.length) return '';
  const open = state.sourcesOpen === state.job.id;
  const row = (s) => `<div class="src"><div class="src-where">${baseName(s.file).includes('.') ? `<span class="tag">${esc(s.file.split('.').pop())}</span>` : ''}${fileButton(s.file)}
      ${s.where ? `<span class="at">${esc(s.where)}</span>` : ''}${s.used_for ? `<span class="used">${esc(s.used_for)}</span>` : ''}</div>
      <q>${esc(s.quote)}</q></div>`;
  return `<div class="sources ${open ? 'open' : ''} ${moving('sources')}"><button class="more-head" data-sources aria-expanded="${open}">Based on ${plural(sources.length, 'source')}${icon('chev')}</button>
    ${fold('', `<div class="srcs">${sources.map(row).join('')}</div>`)}</div>`;
}

function endCard(job) {
  const status = job.status;
  if (status === 'waiting' && job.question) return questionCard(job.question);
  const notes = hasNotes(job) ? notesCard(true) : ''; // a run stopped while it reworked the files still has its notes
  if (inGroup('stopped', status) && !job.legacy) return stoppedCard(job) + notes;
  if (status === 'failed') return `<div class="card bad"><p>${esc(job.error || 'The run stopped.')}</p>${checksHtml(job)}</div>${notes}`;
  return inGroup('finished', status) ? reportCard(job) : '';
}

// The messages the agent has not read yet: it reads them at its next step, or at once after Send now.
function waitingIds() {
  const job = state.job;
  if (!inGroup('active', job.status)) return new Set(); // a run that is not going reads them when it starts
  return new Set((job.pending_messages || []).map((m) => m?.id).filter(Boolean));
}

function meHtml(it, waiting, last) {
  const files = (it.files || []).map((f) => `<button class="chip" data-open="${esc(f.path)}" title="${esc(f.packet)}"><span>${esc(baseName(f.path))}</span></button>`);
  const queued = waiting.has(it.id);
  const bubble = `<div class="me ${queued ? 'queued' : ''} ${fresh(it.seq)}">${it.text ? esc(it.text) : ''}${files.length ? `<div class="att">${files.join('')}</div>` : ''}</div>`;
  if (!queued || !last) return bubble;
  const now = state.job.interrupt
    ? pill('live', 'Sending now')
    : `${pill('', 'Queued')}${jobStatus() === 'running' ? btn('interrupt', 'Send now', 'text small', state.busy) : ''}`;
  return `${bubble}<div class="queue-foot">${now}</div>`;
}

export function threadHtml() {
  const items = threadItems();
  const waiting = waitingIds();
  const lastWaiting = items.findLast((it) => it.kind === 'me' && waiting.has(it.id));
  const active = isActive();
  const line = active && !startingNow() ? liveLine(items.script) : ''; // while it starts, the start-up panel says it
  const inGroupLine = items[items.length - 1]?.kind === 'group';
  const html = items.map((it, i) => {
    if (it.kind === 'group') return groupHtml(it, i === items.length - 1 ? line : '');
    if (it.kind === 'startup') return startedLine(it.run);
    if (it.kind === 'round') return roundHtml(it.event, fresh(it.seq));
    // Undo sits on the last lesson of a version: one version holds every lesson of a round.
    if (it.kind === 'learned') return learnedHtml(it, !items.slice(i + 1).some((x) => x.kind === 'learned' && x.version === it.version && x.scope === it.scope), fresh(it.seq));
    if (it.kind === 'lesson-offer') {
      const live = (state.job?.lessons || []).find((x) => x.round === it.round && x.n === it.n);
      return live?.status === 'offered' ? offeredLessonHtml(it, fresh(it.seq)) : '';
    }
    if (it.kind === 'me') return meHtml(it, waiting, it === lastWaiting);
    if (it.kind === 'limit') return limitCard(nearLimits());
    // What the agent says can name cells and files, which open the spot; notes are the app's own words.
    if (it.kind === 'say') return `<p class="say ${fresh(it.seq)}">${linked(it.text)}</p>`;
    return `<p class="say note ${fresh(it.seq)}">${esc(it.text)}</p>`;
  });
  return html.join('') + (inGroupLine ? '' : line) + followingHtml(state.job) + endCard(state.job);
}

export function headHtml() {
  const status = jobStatus();
  const wrapping = status === 'running' && nearLimits().length > 0;
  const [tone, label] = wrapping ? ['warn', 'Wrapping up'] : STATUS[status] || ['', status];
  const playbook = playbooks().find((p) => p.id === (state.job.playbook?.id || state.job.module)); // one that still exists
  const controls = [
    status === 'ready' ? btn('start', 'Start run', 'primary', state.busy || !state.config?.configured) : '',
    inGroup('pausable', status) ? btn('pause', 'Pause', 'quiet', state.busy, 'paused') : '', // an action: a button, like Stop
    ['paused', 'waiting'].includes(status) ? btn('cancel', 'Stop', 'text', state.busy) : '', // going: in the message box
    playbook ? `<button class="btn text hide-narrow" data-book="${esc(playbook.id)}">${esc(playbook.name)}</button>` : '',
    `<span class="hide-narrow">${btn('log', 'Technical log', 'text')}</span>`,
    `<span class="only-narrow">${btn('toggle-files', 'Files')}</span>`,
  ].join('');
  // A finished run needs no label: the result says it. Nor does a plain working run: the work's own line says
  // "Working" and what it is doing. Every other state is named, Wrapping up included.
  const quiet = status === 'completed' || (status === 'running' && !wrapping);
  return `<h1>${esc(jobTitle(state.job))}</h1><div class="controls">${quiet ? '' : pill(tone, label)}${controls}</div>`;
}

// Three stages and how far the run has got against its limits: "Step 14 of 60, 6 of 30 min". The engine sends
// both as the job's progress; a run made before it did shows the stages only, worked out from its events.
const STAGES = ['reading', 'filling', 'checking'];

function stageAt(progress) {
  if (jobStatus() === 'completed') return STAGES.length;
  if (progress?.stage) return Math.max(0, STAGES.indexOf(progress.stage));
  const current = state.events.filter((e) => e.type === 'engine' && (e.run || 0) === latestRun());
  if (current.some((e) => e.name === 'engine.outputs.saved')) return 2;
  return current.some((e) => e.name.startsWith('engine.code.')) ? 1 : 0;
}

function budget(p) {
  const status = jobStatus();
  if (!p || !(isActive() || ['waiting', 'paused', 'failed', 'cancelled'].includes(status))) return '';
  const minutes = p.minutes == null ? '' : p.max_minutes ? `${p.minutes} of ${p.max_minutes} min` : `${p.minutes} min`;
  if (status === 'waiting' || p.clock_paused) return minutes ? `Clock paused at ${minutes}` : 'Clock paused';
  const steps = p.max_steps ? `Step ${p.steps} of ${p.max_steps}` : `Step ${p.steps}`;
  return [steps, minutes].filter(Boolean).join(', ');
}

export function stagesHtml() {
  const progress = state.job.progress;
  // A finished run's report says where it got to; the stages are for a run still on its way.
  if (inGroup('finished') || (!progress && !state.events.some((e) => e.type === 'engine'))) return '';
  // Starting comes first: the steps before the agent starts (startup.js).
  const starting = startingNow();
  const at = starting ? 0 : stageAt(progress) + 1;
  const names = ['Starting', 'Reading files', 'Filling in', 'Checking'];
  const said = starting ? '' : budget(progress); // an earlier run's steps and minutes are not this run's
  return (
    // The stage the run is in carries the live mark while it works, so it stands out from the stages done.
    names.map((n, i) => `<span class="${i < at ? 'done' : i === at ? 'now' : ''}">${i === at && ['running', 'pausing'].includes(jobStatus()) ? '<span class="sm now"></span>' : ''}${n}</span>`).join('<span>›</span>') +
    (said ? `<span class="budget">${esc(said)}</span>` : '')
  );
}

export function composerHtml() {
  const status = jobStatus();
  if (status === 'waiting' && state.job.question) return ''; // the question card holds the message box while it is open
  const usable = !state.job.legacy && inGroup('accepts_messages', status);
  // A message to a run that has stopped, a finished one included, starts it again.
  const hint = !usable
    ? status === 'ready' ? 'Start the run to message the agent' : 'This run has ended'
    : inGroup('finished', status) ? 'Ask for a change' : 'Message the agent';
  const files = usable ? state.attachments[state.job.id] || [] : [];
  const chips = files.length
    ? `<div class="chips">${files.map((f, i) => `<span class="chip" title="${esc(f.name)}"><span>${esc(f.name)}</span><button type="button" aria-label="Remove ${esc(f.name)}" data-unattach="${i}">${icon('x')}</button></span>`).join('')}</div>`
    : '';
  // While the run is going, Stop sits beside Send: a message still goes in between the agent's steps.
  const stop = isActive() ? btn('cancel', 'Stop', 'quiet', state.busy, 'stop').replace('<button', '<button type="button"') : '';
  // The typed text is put back by app.js after drawing, so typing never redraws the box.
  return `<form id="composer">${chips}<div class="line">
    <textarea id="msg" rows="1" aria-label="${hint}" placeholder="${hint}" ${attr('disabled', !usable)}></textarea>
    <button type="button" class="icon-btn" data-action="attach" aria-label="Add files" title="Add files" ${attr('disabled', !usable)}>${icon('clip')}</button>
    ${micButton('msg', !usable)}${stop}<button class="send" disabled aria-label="Send" title="Send">${icon('send')}</button></div>${voiceNote('msg')}</form>`;
}
