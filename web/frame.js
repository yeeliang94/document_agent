// What stands around every screen: the sidebar, the menu that takes its place in a narrow window, and the frame of a
// run's page, whose regions app.js fills. The guided tour (tour.js) draws its example with the same pieces.

import { attr, btn, dateText, esc, icon, jobTitle, SELECT_BUTTON, state, telling } from './core.js';
import { runItems } from './runs.js';

export const RUN = `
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

export function sideHtml() {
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
export function topnavHtml() {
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
