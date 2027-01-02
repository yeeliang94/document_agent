// The guided tour: seven steps that light up one part of the screen at a time, on an example payroll run. New run
// has the button that starts it, and offers it once in each browser (pages.js draws both).
//
// The example is drawn by the app's own screen code, so the tour shows the screens as they are today. That code reads
// the shared state, so the example is lent to it for one drawing at a time (lend) and the person's own runs and
// half-filled form are never touched. The drawing goes in a shadow root over the page: the app looks things up by id
// and must not find the example's copies.

import { $, duration, freshState, state, toast } from './core.js';
import { filesHtml } from './files.js';
import { RUN, sideHtml, topnavHtml } from './frame.js';
import { setupPage } from './pages.js';
import { composerHtml, headHtml, stagesHtml, threadHtml } from './thread.js';
import { endVoice } from './voice.js';

const KEY = 'di-tour-seen'; // kept in this browser: the app has no accounts to keep it with

// --- The example ---------------------------------------------------------------

const GOAL = 'Fill in the November payroll summary from the payslips and the bank file, one row for each employee.';
const PLAYBOOK = { id: 'example', name: 'Monthly payroll' };
const RESULT = 'Payroll summary November.xlsx';
const FILES = [['Payslips November.pdf', 4_404_019], ['Bank file November.xlsx', 90_112], ['Leave record November.xlsx', 41_984], ['Allowances November.pdf', 317_440]];

const setup = (more) => ({ view: 'run', job: null, jobs: [], instructions: GOAL, ...more });
const chosen = FILES.map(([name, size]) => ({ name, size }));

// The run's events, each a number of seconds after it started.
function eventsOf(began, finished) {
  const at = (seconds, name, more = {}) => ({ type: 'engine', run: 1, name: `engine.${name}`, timestamp: new Date(began + seconds * 1000).toISOString(), ...more });
  const [slips, bank, leave, extras] = FILES.map(([name]) => name);
  const list = [
    at(0, 'run.preparing'),
    at(1, 'run.started', { setup: { files: FILES.length } }),
    at(2, 'sandbox.opening'),
    at(9, 'sandbox.opened', { setup: { seconds: 7 } }),
    at(12, 'sandbox.ready'),
    at(12, 'stage.changed', { stage: 'reading' }),
    at(30, 'code.ran', { message: 'Read the payslips and the allowances', files: [slips, extras] }),
    at(76, 'code.ran', { message: 'Read the bank file and the leave record', files: [bank, leave] }),
    at(80, 'stage.changed', { stage: 'filling' }),
    at(84, 'code.ran', { message: 'Listed the employees', files: [slips] }),
    at(150, 'code.ran', { message: 'Filled in one row for each employee', files: [RESULT] }),
    at(152, 'stage.changed', { stage: 'checking' }),
    at(153, 'thinking', { parts: [{ title: 'Checking the totals against the bank file' }] }),
    at(158, 'code.ran', { message: 'Matched the employees to the bank file', files: [bank] }),
    finished ? at(172, 'code.ran', { message: 'Added up the totals', files: [RESULT] }) : at(160, 'code.started'),
    ...(finished ? [] : [at(161, 'code.writing', { message: 'Adding up the totals' })]),
  ];
  return list.map((e, i) => ({ ...e, seq: i + 1 }));
}

function runOf(finished) {
  const began = Date.now() - 172_000;
  const note = (n, kind, title, cell, choices = []) => ({ n, kind, title, text: '', spot: { path: RESULT, sheet: 'Summary', cell }, choices, sources: [], turns: [] });
  const done = {
    report: { headline: 'The November payroll summary is filled in for 42 employees.' },
    artifacts: [{ name: RESULT, path: RESULT, size: 18_432, status: 'validated' }],
    engine_check: { passed: true, summary: { deliverable_problems: 0, totals: 3, totals_problems: 0, files: 4, files_decided: 4, rows_written: 42, rows_sourced: 42 } },
    notes: [
      note(1, 'question', 'Overtime for one employee differs between two files', 'F18', [{ label: '412.50, as on the payslip', keeps: true }, { label: '375.00, as in the bank file' }]),
      note(2, 'blank', 'One employee has no bank account in the files', 'H31'),
    ],
  };
  const job = {
    id: 'example', name: 'Example: November payroll', status: finished ? 'completed' : 'running', module: PLAYBOOK.id, instructions: GOAL,
    created_at: new Date(began).toISOString(), files: FILES.map(([name, size]) => ({ path: name, size, role: 'source' })), artifacts: [],
    progress: { stage: 'checking', steps: 9, max_steps: 60, minutes: 3, max_minutes: 30 }, ...(finished ? done : {}),
  }; // prettier-ignore
  const used = Object.fromEntries(FILES.map(([name]) => [name, { decision: 'used' }])); // decided by the end of a run
  return { view: 'run', job, jobs: [job], events: eventsOf(began, finished), map: finished ? used : null };
}

// `find` is the part to light up, `or` the one that stands for it where a narrow window hides it, `pad` the room around one that has no box of its own, and `play` a short example
// of what happens there.
export const STEPS = [
  { find: '#setup-goal', title: 'Say what to produce', text: 'Write the result you want in your own words, or use the microphone and speak.', example: () => setup(), play: typeGoal },
  { find: '#setup-files', title: 'Add the source files', text: 'Drop in a folder, separate files or a ZIP. The app points out duplicates and files it cannot read.', example: () => setup({ files: chosen }), play: (root) => reveal(root, '.picked-file', 350) },
  { find: '#setup-playbook', title: 'Choose a playbook', text: 'A playbook holds the instructions for one type of work, so you write them once and use them for every run.', example: () => setup({ files: chosen }) },
  { find: '.setup-side', title: 'Start the run', text: 'Start run is ready once all three parts are ticked. The Output part is optional.', example: () => setup({ files: chosen }) },
  { find: '.worked', pad: 8, title: 'Follow the work', text: 'A run takes a few minutes. You can message the agent, pause it or stop it at any time.', example: () => runOf(false), play: (root) => reveal(root, '.work-stages > .stage', 700) },
  { find: '.notecard', title: 'Review the notes', text: 'The agent lists what needs your judgement. Review notes shows each one on its place in the file.', example: () => runOf(true) },
  { find: '#files', or: '[data-action="toggle-files"]', title: 'Trace a figure', text: 'In Files, open the result and choose a row to see the source files it came from.', example: () => runOf(true) },
]; // prettier-ignore

// --- Drawing it ------------------------------------------------------------------

// A new visit's state, so nothing of the person's own shows, with the server's settings and the example playbook.
const blank = () => ({ ...freshState(), config: { ...state.config, configured: true, playbooks: [PLAYBOOK] }, playbook: PLAYBOOK.id, seen: Infinity });

// Runs `draw` with the example in place of the person's own state, then puts every value back.
export function lend(example, draw) {
  const own = { ...state };
  Object.assign(state, blank(), example);
  try {
    return draw();
  } finally {
    for (const key of Object.keys(state)) if (!(key in own)) delete state[key];
    Object.assign(state, own);
  }
}

// The regions of the page for one step, as app.js fills them.
export function regions(step) {
  return lend(step.example(), () => {
    const around = { '#side': sideHtml(), '#topnav': topnavHtml() };
    if (!state.job) return { ...around, '#main': setupPage() };
    return { ...around, '#main': RUN, '#chat-head': headHtml(), '#stages': stagesHtml(), '#thread': threadHtml(), '#composer-wrap': composerHtml(), '#files': filesHtml() };
  });
}

const AWAY = 250; // ms the light takes to fade out, and
const ARRIVED = 400; // ms until a step's short example begins, once the light is back (0.35s); both follow styles.css dialog.tour
const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
const fade = (el) => calm() || el.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 300, easing: 'ease-out' });

let at = 0; // the step asked for
let lit = STEPS[0]; // the one on screen: the last one, while its light fades out
let shown = ''; // which example is on screen: 'setup', or the status of its run
let screen = null; // the shadow root the example is drawn in, while the tour is open
let timers = [];
const later = (fn, ms) => timers.push(setTimeout(fn, ms));
const stopPlay = () => {
  timers.forEach(clearTimeout);
  timers = [];
};

function typeGoal(root) {
  const box = root.querySelector('#run-instructions');
  box.value = '';
  for (let i = 1; i <= GOAL.length; i++) later(() => (box.value = GOAL.slice(0, i)), ARRIVED + i * 25);
}

// Each thing keeps its place from the start, so nothing moves as they appear. Clear, not hidden: an open stage shows
// its own work even inside a hidden one (styles.css .slide).
function reveal(root, what, gap) {
  root.querySelectorAll(what).forEach((el, i) => {
    el.style.opacity = '0';
    later(() => {
      el.style.opacity = '';
      el.classList.add('fresh');
    }, ARRIVED + i * gap);
  });
}

// The part a step lights up, as it is on screen now.
function partOf(step) {
  const part = screen?.querySelector(step.find);
  return step.or && part && !part.getClientRects().length ? screen.querySelector(step.or) : part;
}

// The card goes beside the part it is about, else under or over it, and always inside the window.
function place() {
  const card = $('#tour .tour-card');
  const part = partOf(lit);
  if (!card || !part) return;
  const pad = lit.pad || 0;
  const { x, y, width, height } = part.getBoundingClientRect();
  const box = new DOMRect(x - pad, y - pad, width + pad * 2, height + pad * 2);
  const [w, h, gap, edge] = [card.offsetWidth, card.offsetHeight, 16, 8];
  let spot = [box.left, box.top - gap - h];
  if (box.right + gap + w <= innerWidth - edge) spot = [box.right + gap, box.top];
  else if (box.left - gap - w >= edge) spot = [box.left - gap - w, box.top];
  else if (box.bottom + gap + h <= innerHeight - edge) spot = [box.left, box.bottom + gap];
  const inside = (v, room) => `${Math.max(edge, Math.min(v, room - edge))}px`;
  card.style.left = inside(spot[0], innerWidth - w);
  card.style.top = inside(spot[1], innerHeight - h);
  const ring = $('#tour .tour-ring').style;
  ring.left = `${box.left}px`;
  ring.top = `${box.top}px`;
  ring.width = `${box.width}px`;
  ring.height = `${box.height}px`;
  // The part's shape, which the veil leaves out as far as the light is on (styles.css).
  const shape = `<svg xmlns="http://www.w3.org/2000/svg" width="${innerWidth}" height="${innerHeight}"><rect x="${box.x}" y="${box.y}" width="${box.width}" height="${box.height}" rx="6"/></svg>`;
  $('#tour .tour-veil').style.setProperty('--part', `url("data:image/svg+xml,${encodeURIComponent(shape)}")`);
}

// The part is brought into view first: the example cannot be scrolled by hand.
function light() {
  partOf(lit).scrollIntoView({ block: 'nearest' });
  place();
}

// Once a second while the tour is open: the example's clocks run, and the tour closes if the page under it is no longer
// New run (a click on a notification opens its run).
function beat() {
  if (!screen) return;
  if (state.view !== 'run' || state.job) return $('#tour').close();
  for (const el of screen.querySelectorAll('[data-since]')) el.textContent = duration(Date.now() - new Date(el.dataset.since).getTime());
}

// The light and the card fade out where they are, then in at the next step's part. Pressed again meanwhile, they come
// back at the last step asked for. `button` is the one the focus goes to, so a press can be repeated from the keyboard.
function show(n, button = 'next') {
  stopPlay();
  at = n;
  if (calm()) return drawStep(button);
  $('#tour').classList.add('away');
  later(() => drawStep(button), AWAY);
}

function drawStep(button) {
  const n = at;
  const step = (lit = STEPS[n]);
  for (const [selector, html] of Object.entries(regions(step))) screen.querySelector(selector).innerHTML = html;
  beat();
  const example = step.example().job?.status || 'setup';
  // What another example changes comes in softly, and what stays does not move: the page beside the sidebar, or in the
  // same run only its conversation.
  if (shown && example !== shown) fade(screen.querySelector([example, shown].includes('setup') ? '#main' : '#thread'));
  shown = example;
  const last = n === STEPS.length - 1;
  $('#tour-title').textContent = step.title;
  $('#tour-text').textContent = step.text;
  $('#tour .count').textContent = `${n + 1} of ${STEPS.length}`;
  $('#tour [data-tour="close"]').hidden = last;
  $('#tour [data-tour="back"]').hidden = n === 0;
  $('#tour [data-tour="next"]').textContent = last ? 'Finish' : 'Next';
  light();
  $('#tour').classList.remove('away');
  $(`#tour [data-tour="${n ? button : 'next'}"]`).focus();
  if (step.play && !calm()) step.play(screen);
}

async function start() {
  const box = $('#tour');
  if (screen) return;
  endVoice(); // its Stop button is about to be covered
  box.innerHTML = `<div class="tour-screen" inert></div><div class="tour-veil"></div><div class="tour-ring"></div>
    <div class="pop tour-card"><div class="tour-words" aria-live="polite"><h2 id="tour-title"></h2><p id="tour-text"></p></div>
      <div class="tour-foot"><span class="count"></span><button class="btn text small" data-tour="close">Skip</button><button class="btn quiet small" data-tour="back">Back</button><button class="btn primary small" data-tour="next"></button></div></div>`;
  screen = box.querySelector('.tour-screen').attachShadow({ mode: 'open' });
  // The stylesheet itself, not a copy of its loaded rules: the browser's text of a rule leaves out what var() fills in.
  const styles = document.querySelector('link[rel="stylesheet"]').cloneNode();
  const app = $('.app').cloneNode(false); // with the run list as wide, or as hidden, as the person has it
  app.innerHTML = '<aside class="side" id="side"></aside><div class="grip"></div><div class="topnav" id="topnav"></div><main id="main"></main>';
  const styled = new Promise((done) => {
    styles.onload = () => done(true);
    styles.onerror = () => done(false);
  });
  const mine = screen;
  mine.append(styles, app);
  const ready = await styled; // nothing is measured or shown before it has its styles
  if (screen !== mine) return; // the person went to another page meanwhile
  if (!ready) {
    screen = null;
    return toast('The tour could not be opened. Check that the app is running, then try again.');
  }
  box.showModal();
  shown = '';
  at = 0;
  drawStep('next');
  fade($('#tour .tour-veil'));
}

// --- What the person does -----------------------------------------------------------

function seen() {
  try {
    return localStorage.getItem(KEY) === '1';
  } catch {
    return true; // storage blocked: offering it on every visit would be a nuisance, and the button is there
  }
}
state.tourOffer = !seen();

function settle() {
  state.tourOffer = false;
  try {
    localStorage.setItem(KEY, '1');
  } catch {
    // storage blocked: it is not offered then either
  }
}

// A click on a [data-tour] button: the two on New run, and those on the tour's own card.
export async function tourClick(does, draw) {
  if (does === 'start' || does === 'decline') {
    settle();
    draw();
    if (does === 'start') await start();
    else $('#tour-open')?.focus();
  } else if (does === 'back') show(Math.max(0, at - 1), 'back');
  else if (does === 'next' && at < STEPS.length - 1) show(at + 1);
  else if (does === 'close' || lit === STEPS[at]) $('#tour').close(); // Finish, once the last step has been shown
}

// Closed by Finish, Skip or Esc: back on New run, on the button that opens the tour again.
export function initTour() {
  const box = $('#tour');
  box.addEventListener('close', () => {
    stopPlay();
    screen = null;
    box.innerHTML = '';
    box.classList.remove('away');
    $('#tour-open')?.focus();
  });
  // A key pressed on the tour is the tour's alone: the page under it has keys of its own, such as a number that answers
  // the agent. A click on the example keeps the focus on the card, so the keys go on working.
  box.addEventListener('mousedown', (e) => e.target.closest('button') || e.preventDefault());
  box.addEventListener('keydown', (e) => {
    e.stopPropagation();
    if (e.altKey || e.ctrlKey || e.metaKey) return; // the browser's own Back and Forward
    if (e.key === 'ArrowRight' && at < STEPS.length - 1) show(at + 1);
    if (e.key === 'ArrowLeft' && at > 0) show(at - 1);
  });
  // A held Enter presses once: it would run on through the steps, or start the tour again from the button it closes on.
  document.addEventListener('keydown', (e) => e.repeat && e.key === 'Enter' && e.target.closest?.('[data-tour]') && e.preventDefault(), true);
  addEventListener('resize', () => box.open && light()); // not while it is still opening, with nothing drawn
  addEventListener('popstate', () => (box.open ? box.close() : (screen = null)));
  setInterval(beat, 1000);
}
