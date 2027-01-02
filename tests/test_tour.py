"""The guided tour on New run (web/tour.js): it is drawn by the app's own screen code with an example run, so these
tests run that code. They fail when a screen changes and a step no longer finds the part it explains."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app import jobstatus

WEB = Path(__file__).resolve().parents[1] / 'web'

# The page as a new visitor's browser has it, with a run of their own and a half-filled New run form.
SETUP = """
const store = () => { const m = new Map(); return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, String(v)) }; };
globalThis.sessionStorage = store();
globalThis.localStorage = store();
globalThis.addEventListener = () => {};
globalThis.window = { matchMedia: () => ({ matches: false }), addEventListener() {}, location: { hash: '' } };
globalThis.document = { addEventListener() {}, querySelector: () => null };
const { state } = await import('./core.js');
const tour = await import('./tour.js');
const { setupPage } = await import('./pages.js');
state.config = { configured: true, statuses: STATUSES, playbooks: [{ id: 'own', name: 'My own playbook' }] };
Object.assign(state, { instructions: 'My own goal', files: [{ name: 'my-own-file.pdf', size: 10 }], jobs: [{ id: 'mine', name: 'My own run', status: 'completed' }] });
state.clients = [{ id: 'c', name: 'My own client' }];
"""


def screen_code(script):
    setup = SETUP.replace('STATUSES', json.dumps(jobstatus.as_json()))
    out = subprocess.run(
        ['node', '--input-type=module', '-e', setup + script], cwd=WEB, capture_output=True, text=True, check=True
    )
    return json.loads(out.stdout)


needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='needs Node.js to run the screen code')


@needs_node
def test_every_step_finds_its_part_on_the_screen_and_shows_only_the_example():
    steps = screen_code("""
console.log(JSON.stringify(tour.STEPS.map((step) => {
  const drawn = tour.regions(step);
  const played = []; // what the step's short example looks for
  step.play?.({ querySelector: (what) => (played.push(what), {}), querySelectorAll: (what) => (played.push(what), []) });
  return { played, find: step.find, or: step.or, html: Object.values(drawn).join('\\n'), regions: Object.keys(drawn), main: drawn['#main'], stages: drawn['#stages'] };
})));
""")
    assert len(steps) == 7
    for step in steps:
        html, find = step['html'], step['find']
        mark = f'id="{find[1:]}"' if find[0] == '#' else f'class="{find[1:]}'
        # Every region the tour fills is there: the page's own, and those of the run page's frame.
        frame = '<div id="side"><div id="topnav"><div id="main">' + step['main']
        assert all(f'id="{region[1:]}"' in frame for region in step['regions']), find
        assert mark in html or f' {find[1:]}"' in html, find
        for name in re.findall(r'[.#]([\w-]+)', ' '.join(step['played'])):
            assert re.search(rf'(id|class)="([^"]* )?{name}[ "]', html), f'{find} plays on {name}'
        assert 'undefined' not in html and 'NaN' not in html and 'My own' not in html and 'my-own' not in html, find
    working, finished = steps[4]['html'], steps[5]['html']
    # The names the steps use are the ones on the screen.
    assert 'Start run' in steps[3]['html'] and '>Optional<' in steps[3]['html']
    assert all(name in working for name in ('Started in', 'Reading files', 'Filling in', 'Checking', 'Adding up the totals'))
    assert all(name in working for name in ('data-action="pause"', 'data-action="cancel"', 'Message the agent'))
    # The line above the conversation and the work itself name the same stage, and each file's mark fits a finished run.
    assert '<span class="now"><span class="sm now"></span>Checking</span>' in steps[4]['stages']
    assert '0s</time>' not in working and '0 actions' not in working and 'Read by the agent' not in finished
    assert steps[6]['or'].strip('[]') in steps[6]['html']  # what step 7 lights up where the Files panel is hidden
    assert '2 notes to review' in finished and 'Review notes' in finished and '4 checks passed' in finished


@needs_node
def test_the_example_leaves_the_persons_own_work_as_it_was_and_asks_the_server_nothing():
    got = screen_code("""
import { isDeepStrictEqual } from 'node:util';
let asked = 0;
globalThis.fetch = async () => { asked += 1; throw new Error('offline'); };
const { loadLinks } = await import('./links.js');
state.job = { id: 'mine', files: [], artifacts: [] };
Object.assign(state, { drafts: { mine: 'half a message' }, attachments: { mine: [{ name: 'a.pdf' }] }, toggled: new Map([[1, true]]), openFolders: new Set(['x']) });
state.voice.active = { target: 'run-instructions', phase: 'listening' }; // the person is dictating: the example's microphone rests
state.voice.settling.add({ target: 'msg' });
const before = { ...state };
const whole = structuredClone(before);
const heard = tour.STEPS.some((step) => Object.values(tour.regions(step)).join().match(/class="mic (listening|working|starting)/));
const same = Object.keys({ ...before, ...state }).filter((k) => before[k] !== state[k]);
let broke = false;
try { tour.lend({}, () => { throw new Error('a drawing failed'); }); } catch { broke = true; }
await loadLinks(() => {});
console.log(JSON.stringify({ changed: same, after: Object.keys({ ...before, ...state }).filter((k) => before[k] !== state[k]), broke, asked, heard, inside: isDeepStrictEqual(whole, { ...state }), links: state.links.found, wanted: state.links.wanted.size }));
""")
    assert got == {'changed': [], 'after': [], 'broke': True, 'asked': 0, 'heard': False, 'inside': True, 'links': {}, 'wanted': 0}


@needs_node
def test_the_tour_is_offered_until_it_is_answered_in_this_browser():
    got = screen_code("""
const shown = () => [setupPage().includes('Not now'), setupPage().includes('id="tour-open"')];
const first = shown();
tour.tourClick('decline', () => {});
const later = shown();
const kept = localStorage.getItem('di-tour-seen');
localStorage.setItem('di-tour-seen', '');
await tour.tourClick('start', () => {}).catch(() => {}); // no page here to open it on; the offer is answered first
console.log(JSON.stringify({ first, later, kept, started: localStorage.getItem('di-tour-seen') }));
""")
    assert got == {'first': [True, True], 'later': [False, True], 'kept': '1', 'started': '1'}
