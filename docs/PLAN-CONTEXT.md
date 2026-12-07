# Implementation Plan: Keeping track of very large packets

**Overall Progress:** Phase 1 part done: the large-packet tests are run (1 Dec 2026). Scans and the long conversation are not yet tested. Phases 2 to 4 are on hold, as the results below do not call for them.
**Builds on:** `docs/PLAN-IMPROVEMENTS.md` (condensing, notes.md, the agent's plan, scouts)
**Research behind it:** `research_notes/Document agent design research/agent_architecture_and_harness.md` and the online check of 1 Dec 2026 (Anthropic context editing and memory tool, OpenAI Codex context management, Cognition's whole-codebase scanner)
**Last Updated:** 2026-12-01

## Summary

The question was how the agent keeps track of 50 to 100 files, and whether the app needs more: clearing old printouts, condensing sooner, and helper agents (scouts) that switch on by themselves.

The app's own records answer the first part. **At 50 to 120 files there is no memory problem today**, so none of the three changes would do anything at that size. This plan therefore measures first, on packets large enough to cause the problem, and builds only what the measurement shows is needed.

## What the past runs show (measured 1 Dec 2026, no new spend)

Read from the 209 run records kept in this folder (`data/` and `prototype/sandbox_agent/runs/`).

| Measured | Result |
|---|---|
| Largest single model call in any run | About 49,000 tokens. None reached 100,000. The condensing trigger is 200,000. |
| Times the history was condensed in a normal run | 0. It has only happened in tests with the trigger forced down to 20,000. |
| 122-file packet, one agent (4 runs) | Complete and 100% right every time, 2 to 4 minutes, 58,000 to 90,000 tokens in total |
| 122-file packet, with scouts (2 runs) | Also 100% right, but 4.5 to 8 minutes and about twice the tokens |
| All six packets, one agent against scouts (12 runs each) | Rows found: 99.4% against 98.2%. Files judged correctly: 98.1% against 92.7%. Scouts were slightly worse. |

Why one agent copes: it reads files with code and only short summaries enter its memory. A 122-file packet costs it about as much memory as a 12-file one.

Limits of this evidence: each result is from 2 to 12 runs, the packets are made-up test packets, and none is larger than 122 files.

## Live stress test (1 Dec 2026, gpt-6-luna, one agent, default settings)

New packets where **every file feeds the output**, unlike the 122-file packet where 2 files mattered. One October register per entity in six layouts (header on row 4, csv, a cover sheet first, foreign-language headers, amounts in thousands), with traps spread across the packet: superseded drafts, September files, terminated staff, and contractors that only one short notes file says to leave out. Each packet passed its self-test. The code that built them and scored the traps was removed afterwards at the owner's request (1 Dec). The built packets with their answer keys stay in `prototype/sandbox_agent/runs/stress/`, and the run records in `prototype/sandbox_agent/runs/stress-runs/`; both folders are outside git.

| Packet | Files | Rows wanted | Runs | Rows right | Traps missed | Minutes | Largest single call | Times condensed | Tokens per run |
|---|---|---|---|---|---|---|---|---|---|
| 250 entities, in folders | 332 | 2,964 | 4 | 100% in all 4 | 0 | 4.5 to 4.9 | 54,000 to 85,000 | 0 | 380,000 to 645,000 |
| 500 entities, in folders | 607 | 6,042 | 3 | 100% in all 3 | 0 | 4.1 to 5.9 | 33,000 to 75,000 | 0 | 180,000 to 520,000 |
| The same 250 entities, one folder | 332 | 2,964 | 3 | 100% in all 3 | 0 | 4.1 to 5.1 | 59,000 to 97,000 | 0 | 420,000 to 660,000 |

Every run was complete, every file was judged correctly, and no contractor, terminated employee, draft figure or September leaver reached the output. The one-folder runs asked three questions between them that they did not need to; the foldered runs asked none. All thirteen live runs (three were an earlier one-folder packet, replaced after review) used about 5.7 million tokens in total.

The one-folder packet is the heaviest case: two of its three runs had a call of 90,000 to 97,000 tokens, just under the 100,000 line. It is the first sign of strain, and the place to look first if packets grow.

To run a packet again: `python -m sandbox_agent run --job runs/stress/wide_300 --shape A` in `prototype/sandbox_agent`. The standard scorer gives rows and cells right; the per-trap counts would need the removed script rewritten.

**What this means, by the rule set in Step 4:** no call reached 100,000 tokens and accuracy held, so clearing printouts (Phase 2) and condensing sooner (Phase 3) are not built. One agent did not run out of steps or time and missed no files at 600 files, so automatic scouts (Phase 4) are not built.

**How hard the traps were.** The goal tells the agent to follow the close notes, and contractors also show "Contractor" as their position, so that trap is easier than a real one. Read "0 traps missed" as "handled the clear cases", not as proof against subtle ones.

**What this does not show.** These packets are large but regular: six layouts, so one script can read hundreds of files. The agent's memory fills when files must be read one at a time: scanned pages, letters and contracts in free text, or hundreds of files that each have their own layout. That is the case still to test, and the one most likely to need the changes in this plan.

## Where the problem could still appear

These are untested. Phase 1 tests each one.

- **Packets of several hundred files**, or folders of very large workbooks.
- **Stacks of scans.** Pictures are far heavier than text.
- **Long conversations on one job.** Each round of comments sends the whole history again.
- **Messy packets**, where a fact found early (which version wins) is needed much later.

## What the code allows (checked 1 Dec 2026)

| Idea | Does it fit? | Evidence |
|---|---|---|
| Clear old printouts | Yes, with one live check first | `app/engine/model_input.py` already swaps a sandbox step for a short note that keeps its code and printed text, and OpenAI accepts that (tried live). Clearing would swap many old steps the same way and shorten the kept text. Not yet tried: many swaps at once, and swaps in a history that OpenAI has already condensed. |
| Condense sooner | Yes | It is one number, `condense_at_thousands` in `app/app_settings.py`, default 200. |
| Tell the agent before memory is cleared | Partly | Today it is told after (`CONDENSED_NOTE` in `app/engine/agent.py`). OpenAI condenses on its side with no warning, so "before" is only possible for the app's own clearing. |
| Scouts switch on by packet size | Yes | The app counts the files before the agent starts (`inventory.json`) and already adds the scout tool and its briefing line only when scouts are allowed. |
| Check that scouts covered every file | Yes | `scout_many` in `app/engine/agent.py` knows which files it handed each scout and gets back the list each one profiled. Nothing compares the two today. |
| Scouts on a cheaper model | Engine yes, app no | The engine takes a separate scout model, but `app/engine/service.py` never passes one, so scouts use the main model. |
| Scouts on a packet with no sub-folders | No, needs a change | A scout is given a folder. A packet of 300 files in one folder cannot be split, and one scout has 15 steps and 4 minutes for its whole folder. Scouts would need to take batches of files. |

## Key Decisions

- **Measure before building.** Why: the records show no problem at today's sizes, and scouts made results slightly worse. A feature that never triggers is cost with no benefit.
- **No new on/off switches.** Whatever passes its test becomes how the app works for everyone. Whatever fails is not built. *(Your instruction, 1 Dec.)*
- **Everything the app does to the agent's memory is shown on the run.** A line when printouts are cleared, when history is condensed, when helpers start and what they covered. The finish report repeats it. *(Your instruction: nothing hidden.)*
- **Numbers stay on the Settings page.** The project rule is that every limit has a visible control. So the sizes that trigger clearing, condensing and scouts are Settings numbers with tested defaults. They are limits, not switches. *(Proposed; see Open Questions.)*
- **"Helper agents for large folders" stops being a manual choice.** Today it is 0 and easy to miss. If Phase 4 passes, the app decides by packet size, and the Settings number becomes the most helpers a run may use.
- **One agent stays the only writer.** Scouts only read. Every source reviewed agrees on this.
- **The file checks at save stay the final guard.** They do not rely on the agent's memory and are not changed here.

## Pre-Implementation Checklist

- [ ] 🟥 Agree a spending cap for the live tests in Phase 1 (estimate below)
- [ ] 🟥 Answer the Open Questions
- [ ] 🟥 Prototype for the run-screen lines and the memory reading (Step 6) approved before any screen changes

## Tasks

### Phase 1: Find where one agent stops coping (no change to the app)

- [ ] 🟨 **Step 1: Build four stress packets with known answers** (three built 1 Dec: 332 files, 607 files, 332 files in one folder, all with the messy traps built in; the scans packet is not built), using the packet maker that built the 122-file one (`prototype/sandbox_agent/sandbox_agent/`).
  - [ ] 🟥 300 files and 600 files, in the same style as the 122-file packet
  - [ ] 🟥 300 files in one folder with no sub-folders
  - [ ] 🟥 A messy packet: 150 files with 20 planted traps (old versions, a rule stated once in an early file and needed for the last rows, two files that disagree)
  - [ ] 🟥 A stack of 60 scanned pages
  - [ ] 🟥 Added 1 Dec: a packet of 150 to 300 documents that no single script can read (free-text letters and PDFs, each laid out differently), since the regular packets did not strain the agent
  - **Verify:** each packet has an answer key, and the scorer gives 100% to the answer key itself.

- [ ] 🟨 **Step 2: Run each packet with the app as it is** (done for the three built packets, results above; scans left), three times each, one agent, default settings.
  - [ ] 🟥 Record for each run: rows found, cells right, files judged correctly, traps caught, largest single call, times condensed, minutes, tokens
  - **Verify:** a results table like the one in `experiments/20261112-223916/summary.md`.

- [ ] 🟥 **Step 3: A long conversation.** (Not run. The test runner handles one round of comments today, so eight rounds needs a small addition to it.) One 28-file job taken through eight rounds of comments.
  - [ ] 🟥 Record the size of each call per round, and whether a fact from round 1 is still followed in round 8
  - **Verify:** a table of call size by round.

- [ ] 🟨 **Step 4: Decide what to build.** (For large regular packets: nothing. Scans, free-text documents and the long conversation still to decide.) The rule, set before the runs so the result cannot be bent:
  - Largest call stays under 100,000 and accuracy holds: Phases 2 and 3 are not built.
  - Calls pass 100,000, or accuracy falls late in a run: build Phase 2, then Phase 3.
  - One agent runs out of steps or time, or misses files, on the 300 or 600-file packets: build Phase 4.
  - **Verify:** you have seen the table and agreed which phases go ahead.

**Estimated cost of Phase 1:** about 18 runs. From the records, a 122-file run uses about 75,000 tokens in and 10,000 out. Allowing ten times that for the largest packets, the whole phase is about 5 to 10 million tokens. The exact figure is announced before the first run.

### Phase 2: Clear old printouts (only if Step 4 says so)

- [ ] 🟥 **Step 5: Live check.** Swap ten old sandbox steps for notes in one request, once before and once after OpenAI has condensed the history.
  - **Verify:** both requests are accepted. If not, this phase stops and Phase 3 carries the load.

- [ ] 🟥 **Step 6: Prototype the run-screen lines** (HTML, for your approval): "Cleared 14 old printouts to free memory", the condensed line, helper lines, and a plain reading of memory in use.
  - **Verify:** you approve it. `DESIGN.md` is updated if a component is added.

- [ ] 🟥 **Step 7: Build clearing.** Printouts older than the last few steps are swapped for a one-line note (what the script was for, and that it can be run again), in batches, so the price discount for repeated text is lost rarely. Before the first batch the agent is told once to put anything it still needs into notes.md.
  - [ ] 🟥 The trigger size is a Settings number
  - [ ] 🟥 A run-screen line and a finish-report line each time it happens
  - **Verify:** tests pass; a live run on the packet that passed 100,000 shows the line, the call size falls, and the score is no lower than in Step 2.

- [ ] 🟥 **Step 8: Measure it.** The same packets as Step 2, three runs each, clearing on.
  - **Verify:** accuracy the same or better, tokens lower. If accuracy drops, clearing is removed, not left as a switch.

### Phase 3: Condense sooner (only if Step 4 says so)

- [ ] 🟥 **Step 9: Compare 200,000 with 100,000** on the packets and the long conversation, three runs each.
  - [ ] 🟥 Count traps caught and round-1 facts kept, since condensing loses detail nobody wrote down
  - **Verify:** the default changes only if accuracy holds; the table is added to this plan.

### Phase 4: Scouts that switch on by themselves (only if Step 4 says so)

- [ ] 🟥 **Step 10: Scouts take batches of files, not only folders**, so a packet with no sub-folders can be split.
  - **Verify:** tests pass; the 300-files-in-one-folder packet is split into batches that together hold every file once.

- [ ] 🟥 **Step 11: Every file accounted for.** After the scouts return, the app compares what they profiled with what they were given. Missing files are named to the lead agent, which reads them itself. A scout must also list a file it could not open.
  - **Verify:** a test where a scout skips three files: the lead is told which three.

- [ ] 🟥 **Step 12: The app decides.** Above a file count set on the Settings page, the run gets scouts. Below it, none. The run screen says so in a line: "This packet has 412 files, so 6 helpers are reading it first."
  - [ ] 🟥 Scout model chosen on the Settings page, with the main model as the default
  - **Verify:** a small packet shows no helpers; a large one shows the line and the coverage result ("412 of 412 files read").

- [ ] 🟥 **Step 13: Measure it.** The 300 and 600-file packets, three runs each, with and without scouts, and with a cheaper scout model.
  - **Verify:** scouts become the default above the threshold only if accuracy is the same or better. The threshold is set from where one agent started to fail in Step 2.

### Phase 5: Hand over

- [ ] 🟥 **Step 14: Final report** — tests and build, the results tables, anything not verified, the ship review, and git state.

## Open Questions

- **Trigger sizes: Settings numbers, or fixed?** The project rule says every limit needs a control on the Settings page. You said no toggles that get missed. I have read that as "no on/off switches, numbers are fine". Say if you would rather the app owned these numbers with no control at all, which would mean changing the project rule.
- **Spending cap for Phase 1.** Is 10 million tokens acceptable?
- **How large do real packets get?** If your largest real job is under 150 files with no scans, Phase 1 could be cut to the messy packet and the long conversation.
- **Is there a real packet to test on?** Made-up packets are tidier than real ones. One real large job, with its correct output, would be the best test in this plan.

## Risks

- **Phase 1 may show nothing needs building.** That is a good result and saves the work.
- **Clearing may be refused by OpenAI** when many steps are swapped at once. Step 5 finds out before anything is built.
- **Clearing or early condensing may lose a fact** the agent did not write down. The messy packet's traps are there to catch this.
- **Scouts may stay slightly worse**, as in the earlier experiment. Step 13 decides, and they stay off if so.
- **Small samples.** Three runs per case shows a clear difference, not a small one.

## Not in this plan

- Splitting the writing across several agents. Every source reviewed advises against it.
- A search index over the files. The agent already searches with code in its sandbox.
- The scout that studies earlier runs (`docs/PLAN-IMPROVEMENTS.md`, Step 44). It is a different helper with its own plan.
