# Document Agent design

How every screen in this app looks and reads. Read this before you build, change or prototype any screen, popover, dialog or prototype HTML.

This file is specific to Document Agent. It applies the owner's general principles in `~/.agents/taste/` to this one product: `purpose.md`, `ui.md`, `product.md`, `voice.md` and `motion.md`. Where this file is silent, those fill the gap. Where the two disagree, this file wins. The live values are in `web/styles.css`; if you change a value there, change it here in the same commit. The owner approved this design on 1 Dec 2026; the boards are in the "Document Agent design system" Claude Design canvas. On 6 Dec 2026 the owner chose the "Quiet system" look (prototype `docs/local/prototypes/run-view.html`): the computer's own font, smaller type, lighter greys and fewer, thinner icons. On 13 Dec 2026 the owner approved **Option B (Hairline 4px + Underline tabs)**, Lucide `24×24` (`1.5px` stroke) icons with the `layers` mark for Document Intelligence, quiet no-fill panel collapse chevrons, and multi-output preview tabs with bottom worksheet tabs (`docs/local/prototypes/document-workspace.html`).

## Purpose

The answers to the five questions in `~/.agents/taste/purpose.md`. Every choice below follows from them. If one of these answers changes, revisit the choices that depend on it.

| Question | Answer for Document Agent | What it settles here |
|---|---|---|
| Who uses it, and how often? | Finance and payroll staff who know their documents well, for a few runs each month | Plain labels that need no explaining, nothing that needs remembering between visits, and one short tour that is offered once and never starts by itself |
| What is at stake? | Real pay and finance figures in a workbook someone will rely on | The agent asks when a choice calls for judgement, every figure can be traced to its source file, and a gap is shown as a gap |
| What character? | A calm, quiet working tool, as premium developer tools feel | The computer's own font, soft greys, black buttons, one blue accent, few and thin icons, quiet movement, a neutral voice |
| What does one visit look like? | Start a run, wait a few minutes, check the result, download it | The result and what still needs fixing lead the page once a run ends; files sit beside the conversation for checking |
| Where do people wait? | While the agent works, from one minute to many | The run always says what it is doing now, and the person can message, pause or stop it without waiting |

## On every screen

- **The content leads.** File names, figures, the result and the next action are the loudest things on screen. Labels and frames step back.
- **Every mark carries meaning.** A colour, status label, icon or weight is there because it tells the person something. A label that every row would carry tells nobody anything, so show a status only where it differs from the ordinary: a finished run in a list needs none; a paused, stopped, failed or review-required one does.
- **Say each thing once.** A fact has one home on a screen. An output's Draft mark is shown once, in the conversation's result card, not again in the Files list or above the open file. When that card is not on screen, the mark moves to where the person is: a run that stopped, waits for an answer or is working again marks its draft in the Files list, and a draft open at full screen, or on a run with no result card, carries it in the open file's bar. The checks are listed once: in the result card, or in a stopped run's card.
- **Never sound better than the truth.** Say what was checked, not only that something was. "4 checks passed", with the checks named, beats "Checked". What the agent could not find or do is listed, never filled in.
- **Same job, same look.** One component per job (see Components). This ranks above making any one screen leaner.
- **Decide, do not hand back.** A default is filled in wherever most people would choose the same thing. An option appears only where people really differ.

## The feel

Quiet system (Option B, Hairline 4px): calm and premium, in the manner of Codex or Claude Code. Soft grey side panels (`--side`) separated by subtle `1px` hairlines (`--edge`) on a white page, black main buttons, crisp `1px` hairline-bordered secondary buttons and fields on white, underline tabs with a `2px` `--accent` active bar, and document previews on a darker desk mat (`--desk`). Labels, times and counts step back in grey so names and results lead. Icons follow the Lucide `24×24` `1.5px`-stroke family; panel collapse chevrons have no background fill. Calm enough to read documents in for an hour.

## Copy

- Professional business English in a neutral tone: this is a working tool, so no warmth for its own sake. Not casual, no exclamation marks.
- The label is the copy. Each control gets a short label and nothing else. If a label needs explaining, rewrite the label.
- Say each thing once. A title appears in one place, not again in a subtitle, badge or panel header.
- Sentence case everywhere. Bold is for headings only.
- Never join facts with " · " or dashes. Use commas, colons, separate columns or new lines.
- Remove on sight: eyebrows (small labels above titles), helper sentences under fields, captions that explain a section, status written as small print, decorative dots and glyphs, and counts that repeat what the list under them already shows.
- A button names what it does: "Download", "Delete run", "Start run". Never "OK" or "Yes".
- A message says what happened and what to do, in one sentence.
- Dates read day first with a three-letter month: "20 Nov 2026". Where the year is obvious, as in the run list, "20 Nov, 01:06". Never "2026-03-01" in anything a person reads.
- What the agent writes to the person follows the same rules as the rest of the screen. The result comes first, in a sentence. It is as short as a system message, with no account of its own reasoning; that belongs in the Technical log. A figure points to the source file it came from.

## Colour

Use the variables, never raw hex, in new code.

| Variable | Value | Use |
|---|---|---|
| `--bg` | `#ffffff` | Page background, popovers, dialogs |
| `--panel` | `#f7f7f8` | Panels, settings lists, hover fill, spreadsheet headers |
| `--sheet` | `#ffffff` | Fields and controls sitting on a panel |
| `--grey-bg` | `#ececee` | Active segmented option, neutral highlight, the open run and the open file in a list, the message box's edge |
| `--hover-grey` | `#e4e4e7` | Secondary button and list rows under the pointer (text on it turns `--text`) |
| `--hover-dark` | `#2e2e33` | Main button under the pointer |
| `--control-edge` | `#8a8a92` | Switch when off, plan step marks, a finished stage's dot and a paused run's dot (3:1 on white and on a panel) |
| `--scroll-hover` | `#a3a3ab` | Scroll bar under the pointer (never text) |
| `--text` | `#1c1c1e` | Body text, main button, switch on, chosen option, toast |
| `--muted` | `#646469` | Labels, secondary text, table headers, times, file types, and the ok, paused, idle and read status icons (5.9:1 on white, 4.6:1 on the hover grey, so it passes on every grey fill) |
| `--accent` | `#2f6fdb` | Keyboard focus ring, selection edges in the file viewer, and the outline round a spot opened from a comment (one outline round the block, `--accent-bg` inside, never a box per cell) |
| `--accent-fg` | `#2557b0` | Links and blue text (passes 4.5:1 on the tint too) |
| `--accent-bg` | `#e8f0fd` | Live tag, selected cells, a chosen row's sources |
| `--line` | `#e7e7ea` | Cell lines of a spreadsheet in the file viewer |
| `--side` | `#f5f5f7` | Side panel surface (run list, Files panel) |
| `--desk` | `#edeef1` | Preview mat behind document pages and images |
| `--edge` | `#d8d9de` | Subtle `1px` panel and tab-bar hairlines |
| `--edge-ctrl` | `#c6c7ce` | Crisp `1px` border on secondary buttons, fields, segmented controls, and tags |
| `--edge-ctrl-hover` | `#b0b2bc` | Control border under the pointer |
| `--find` | `#fff3b0` | Every match of Find in an open file: a sheet, a document or a page picture (on a picture it multiplies with the page, so the words stay dark) |
| `--find-now` | `#ffd24d` | The match Find is on |

The colours are few on purpose: grey and black carry the tool, blue marks where the person is, and a tint appears only when something needs them.

A status (the state of a run, a file, a check or an upload) is a 16px icon, not words. Its words, with the detail behind them, are its hover hint: "Checked: all 5 checks passed", "Unclear: a photo of two payment slips…". Show one only where it carries meaning; a file the agent used as normal carries none. Two exceptions: the run list marks a run with a small dot (see Layout), and the run's own heading keeps its status as a word, because it is the page's headline.

| Status | Icon | Colour | Example |
|---|---|---|---|
| ok | tick | `--muted` | Finished, Checked, Passed |
| warn | ring with "!" | `--warn-fg` `#6b4206` | Review required, Draft, Unclear |
| bad | ring with "x" | `--bad-fg` `#b42318` | Failed, Not added |
| live | turning ring | `--accent` | Running, Queued to start, Checking |
| paused | two bars | `--muted` | Paused, Needs you |
| idle | empty ring | `--muted` | Ready, Cancelled, Not checked, Not relevant |
| read | eye | `--muted` | A source the agent has opened, until it decides each file |

Tags are the text labels that are left: a pale fill with dark text that marks an option or a version, not a state (Optional, Suggested, New, Changed, Latest, Current, Queued, Remember).

| Tag | Fill | Text | Example |
|---|---|---|---|
| neutral (no class, or `.ok`) | `--bg` + `1px` `--edge-ctrl` | `--text` | Optional, Latest, Current, a queued message |
| live | `--accent-bg` | `--accent-fg` | Suggested, Sending now |
| warn | `--warn-bg` `#fbf0dc` | `--warn-fg` | The run heading's Review required and Draft |
| bad | `--bad-bg` `#fdecea` | `--bad-fg` `#b42318` | The run heading's Failed |

Green (`--ok-bg` `#e6f3e6`, `--ok-fg` `#24592a`) marks changed or added content only: changed cells, added text, the "Back" legend. A finished step's tick is neutral (`--grey-bg` fill, `--text` tick), not green.

Blue is never a button fill or an "on" state. Chosen, pressed and on states read black (`--text` fill, white text): a pressed toggle such as Comment or Fit, the microphone while it listens. Tabs and filters (`.filter`, `.group-by`, `.output-bar`) use a `2px` `--accent` bottom underline on a `1px solid var(--edge)` hairline with `--text` semibold words and no background fill; worksheet tabs (`.sheet-tabs`) sit under the spreadsheet grid with a white active tab. Segmented controls (`.seg`) highlight the active half with `--grey-bg` and semibold `--text`.

## Type

- Font: the computer's own (`system-ui`): San Francisco on a Mac, Segoe UI on Windows. Nothing is downloaded.
- Four sizes, set in rem so text follows the browser's text-size setting:

| Variable | Size | Use |
|---|---|---|
| `--fs-1` | 0.9375rem (15px), semibold | Page title (`h1`) |
| `--fs-2` | 0.875rem (14px), semibold | Section heading (`h2`), the result's headline |
| `--fs-3` | 0.8125rem (13px), regular | Everything else, the app name and the Files heading included (semibold) |
| `--fs-4` | 0.75rem (12px), regular | Tags, hover hints, times in the run list and the work log, code |

- Two weights: 400 and 600. Line height 1.55 for body, 1.4 for titles, unitless. Two exceptions: the one-line message boxes use 1.25rem, and an opened document uses 1.7 for long reading.
- A file's own bold text shows at 700, as the file has it.
- Titles use `text-wrap: balance`, long text `text-wrap: pretty`. Text in the conversation (the report, the agent's messages) runs to the column's right edge, so the column keeps one right edge; the 720px column keeps lines readable.
- Numbers use `tabular-nums`; in tables they are right-aligned (`.num`).
- Monospace (`--mono`) only for file paths, code and logs. The plan's step results are plain text.
- Times of day read on the 24-hour clock everywhere: "01:06", and "01:06:12" in the Technical log.

## Space, corners, heights, depth

- Spacing: 4, 8, 16, 24, 32 (and 48 for page top and bottom). 4 only inside a control or between tight list lines; 8 inside a group; 16 between items and as panel padding; 24 between the parts of one group; 32 between groups (the sections of the Files panel, the parts of a page) and for page sides.
- Corners: two only. `4px` for every control (buttons, fields, tags, status icon boxes, chips, menu items, list rows, icon buttons, comment pins) and `6px` for every container (panels, cards, menus, popovers, dialogs, sheets). No pills and no circles mixed with rectangles. Two exceptions: the switch (a rounded track with a round knob), and the step marks and progress spinners, which are true circles so the turning ring stays round.
- Heights: 36px for buttons, fields, segmented controls and icon buttons on pages and in dialogs; 32px for the run page's header links, the message box's icons and Send, and the Files heading's button; 30px for run-list rows and file rows; 28px for small controls (chips, tabs, filters, `.btn.small`) and list headings; 26px for a line of the work log; 24px for tags and status icons (a 16px icon in a 24px box); table headers 36px and table rows at least 44px. Anything holding text uses `min-height`, never a fixed height, so text is never cut off.
- One top line: the app name, the run title and the Files heading are each a 32px line 20px from the top, so their centres meet.
- Depth is crisp and quiet. Subtle `1px` hairlines (`--edge`) separate side panels from the main area, and `1px` control borders (`--edge-ctrl`) frame secondary buttons, fields, segmented controls, and tags on white. Document previews sit on `--desk` with bordered white pages. The one shadow (`--shadow`) is for things that float: menus, popovers, dialogs.

## Alignment

Alignment is exact. A near miss of a pixel or two counts as a bug.

- **Few edges.** Everything in a column starts on one line, and every right-hand item ends on one line. A third line needs a reason.
- **The conversation's grid.** Three left edges and one right edge, nothing else: the column's edge (titles, Plan, Worked for, the report's headings and paragraphs); the indent, 24px in (a 16px slot for a mark and 8px: stage names, steps, the start-up steps, thinking headings, plan steps, report bullets' words, a file's name after its icon); and the summary column, 144px in (a stage's summary, the problem count beside Worked for). Marks (stage dots, a step's problem dot, plan step marks, file icons) sit in the slot at the column's edge, never in front of the words. Times, results, values and buttons end on the right edge. The Files panel steps by the same 24px.
- **One height, one centre in a row.** Side-by-side controls share one height and one centre line. An icon sits on the middle of its word.
- **Text lines up with text.** Text inside a padded row lines up with the plain text above it: sidebar rows line up with the app name and the day headings. The box sticks out; the words do not move. In the conversation every box (your message, the result card, a stopped or question card, the plan, the message box) sticks out 16px, so its words start and end on the column's edges; a hover row sticks out 8px. A fold leaves 8px of room on each side for that, so the row is never cut off.
- **One reading edge.** Words start on the left and numbers end on the right. Centre only what sits inside a button or alone in an empty area.
- **Shared top line.** Side-by-side headers sit on one line (see Space, corners, heights, depth).

## Behaviour

- **Never a blank wait.** A run that takes more than a few seconds says what it is doing now and how far it has got, in words. The person can keep reading files, send a message, pause or stop while it works.
- **Keep the draft; let the person commit.** What is typed is kept without being asked: a New run form keeps its contents, and a failed action keeps the text. Starting a run, saving a playbook and deleting anything are deliberate acts.
- **The agent acts alone only where it is safe.** It carries routine steps through without asking. Where a choice calls for judgement about the figures, it asks, with its evidence and a suggested answer, and the person can let it decide.
- **Undo for small things, ask for big ones.** A small action happens at once. Deleting and overwriting ask first, in a dialog whose button names the thing.
- **Every result can be checked.** Each output row shows the source files it came from, and the Technical log holds every step.
- **Errors sit where they happened,** keep what was typed and say how to fix it.

## Accessibility (from Google's Modern Web Guidance)

- Text at least 4.5:1 against its background; icons and control states at least 3:1. Do not bring back the old pale grey (`#a3a3ab`) for text.
- Keyboard focus: a 2px `--accent` outline, offset 2px. Text boxes show it on the whole box (`:focus-within`).
- Fields and secondary controls carry a `1px solid var(--edge-ctrl)` hairline border. In Windows high-contrast mode a `forced-colors` block gives controls, fields, active tabs and floating panels a system-coloured edge.
- Use the browser's own elements: `<button>`, `<dialog>`, `<select>`. Checkboxes and radios take `accent-color`.
- A `<select>` is drawn to the Dropdown board with `appearance: base-select`: the closed box like a field with a 16px chevron, the open list white with `6px` corners, 8px padding, `--shadow` and 36px options, the chosen one on `--panel`, no tick.
- Never `alert()`, `confirm()` or `prompt()`: ask in an app dialog.
- A blocking dialog for deleting, overwriting or a short form (a name, the access token). These are a compact 480px card. Reading a skill or an event's details uses the wide 760px one. Everything else is a popover, a menu or inline.
- Hover hints: write them as a `title` attribute; `tips.js` shows them in the app's style, never the system's grey box, on hover and on keyboard focus. An icon-only button also needs an `aria-label`.
- A status icon is `role="img"` with its words as its `aria-label`. A warn or bad status takes keyboard focus (`tabindex="0"`), so its detail can be read without a mouse.
- Reduced motion turns off animations and transitions.

## Layout

- Shell: run list on the left (240px, resizable, can collapse to a 40px rail via the quiet no-fill `<` chevron or double-clicking the divider), a grip that shows only when pointed at, then the main area. The run list sits on a `--side` fill with a `1px solid var(--edge)` right hairline. Runs are grouped under Today, Yesterday and then the date, one line each: the name, then the time it started on the right. A run that is not simply finished has a small dot before its time in its status's colour (blue and breathing while it works, amber when it needs you, red when it stopped, grey when paused), named on hover. Rows turn `--hover-grey` under the pointer and the open run's row is `--grey-bg`; the menu button takes the time's place under the pointer.
- Run page: the title, the conversation and the message box share one 720px column, centred. The Files panel is a full-height `--side` column on the right with a `1px solid var(--edge)` left hairline, its text 20px in.
- The conversation: your message, then the agent's work folded to one muted line ("Worked for 1m 43s", or "Working" while it goes). Opened, it lists the stages (a dot, the name, what it did, how long), each opening to its steps, one line each, cut short with the full text on hover. The agent's thinking shows as its heading only, a plain line in `--text` above the steps it led to; a heading with nothing done under it gives way to the next. Its text stays in the Technical log. An opened step (`.detail`, sticking out 8px like the step, so its labels start on the step's words) lists its files (no row when it touched none) and what came back, named Checks for a save. A save whose checks found problems reads "Saved the work: 2 problems to fix" and carries the problem dot until a later save passes. Above the plan, the stages read Starting › Reading files › Filling in › Checking, the one the run is in in `--text` with the live mark while the run goes. Status lines and scripts that never said what they were for stay in the Technical log, which a link under the work names. Then the result: the headline, the report, and a card with the file, Download and its checks folded to "4 checks passed". While the run works, the header shows no status label: the work's own line says "Working". Other states (Queued, Pausing, Paused, Needs you, Wrapping up, Stopped) are named in the header.
- The Files panel, in the order a person looks, its sections 32px apart: Result (what the run made), Your files (the template first, marked Template, then the sources; with many files a find box, and when the agent named records, By voucher or By folder), then Agent's notes folded at the bottom. Each file is a thin page outline and its name, the type muted after it. A source shows a status icon only when it needs a look: unclear (with the reason on hover), or read by the agent while it has not yet decided every file. A file set aside as not relevant is greyed. A record that fed the output has an arrow to its rows. An opened source leads with its status and reason, offers Tell the agent when unclear, and lists the rows it fed; a chosen output row lists the files it came from.
- An open file's comments sit under it: they take what they need up to 45% of the panel and scroll inside. A grip above them (shown when pointed at) drags the share up or down, and the Comments heading is a fold that shrinks them to one line. Both are kept in this browser.
- Pages: `.narrow` (704px max) for forms and settings, `.wide` (1104px max) for tables and files. 48px top and bottom, 32px sides, 32px between sections.
- New run (`.setup`) fills the width up to 1680px: four numbered parts in two columns (goal and source files, then playbook and output) and a 288px start panel on the right that stays in view. Below 1280px wide the parts stack in one column. Optional parts carry an "Optional" tag beside their heading or label, not a note elsewhere. The Playbook part's heading names its box (no second label); with a Client row, the Playbook and Client boxes are both the 220px picker width so they line up. The labels in a part share one width (at least 88px), so boxes that give way in a narrow column still start on one edge.
- Panels grow to fill the space. A panel scrolls only when its content truly exceeds the window.
- Side-by-side panels share the same top line for their headers.
- Desktop only, in Chrome and Edge. Do not design or test for phone widths, Firefox or Safari.

## Components

One component per job. Reuse the class before making a new one.

| Need | Use | Notes |
|---|---|---|
| Main action | `.btn.primary` | Black, white text. One per view. |
| Secondary action | `.btn.quiet` | White (`--bg`) fill with `1px solid var(--edge-ctrl)` border, `4px` corners; `--panel` fill on hover. |
| Low-key action | `.btn.text` | Muted text, grey fill on hover. |
| Destructive confirm | `.btn.danger` | Red fill, only inside a confirm dialog. Its label names the thing: "Delete run", "Remove skill". |
| Cancel in a dialog | `.btn.quiet` | White fill with `1px` `--edge-ctrl` border, left of the main button. |
| Small action | `.btn.small` | 28px high. |
| Guided tour | `#tour-open`, `.tour-offer`, `dialog.tour` | "Take the tour" (`.btn.text`) ends New run's heading line. On the first visit in a browser an offer (`.pop`) hangs under it until it is answered. The tour covers the window with example screens drawn by the app's own code (`web/tour.js`), shades and slightly blurs all but one part (`.tour-veil`: the dialog backdrop's shade, `2px` blur, a hole with `6px` corners) and explains that part on a `.pop` card 16px beside it: a title, one or two sentences, "2 of 7", then Skip, Back and Next. Esc closes it and the arrow keys move through it. A new part of a screen joins the tour only if a first run cannot be done without it. |
| Icon action | `.icon-btn` (and the microphone, `.mic`) | 36px square, `4px` corners, white fill with `1px` `--edge-ctrl` border, `--panel` on hover. In the message box and the Files heading they have no fill and are 32px. Icons appear only on buttons, before a file's name and as status icons. |
| Panel hide/show chevron | `.side-fold`, `.side-show` | 28px square, `14px` thin chevron, no fill at rest or on hover, `--muted` deepening to `--text`. |
| Status | `status(tone, words)` → `.status` + `.ok` / `.warn` / `.bad` / `.live` / `.paused` / `.idle` / `.read` | 16px icon in a 24px box; words in the hover hint. See Colour. |
| Tag | `.pill` + `.ok` / `.warn` / `.bad` / `.live` | 24px high, `4px` corners, `1px` border, 12px text. Only for options and versions, and the run heading's status. |
| Banner | `.notice` (`.bad` for errors) | `4px` corners, 8px by 16px padding, warn tint by default. A voice problem (`.voice-note`) has the same shape. |
| Output file tabs | `.output-bar` > `.output-tab` | Shown at the top of the viewer when a run produces 2+ deliverables: up to 3 underline tabs (`2px` `--accent` active bar) + `+N more` overflow dropdown. |
| Worksheet tabs | `.sheet-tabs` | Docked directly under the spreadsheet grid (Excel-style) when a workbook has 2+ sheets, keeping sheet tabs separate from output file tabs. |
| File-pick field button | `.pick-file` | Full-width (`280px` on New run), `min-height: 36px`, left-aligned label with trailing muted file icon so it lines up with text/date inputs. |
| On/off setting | `.switch` | Grey when off, black when on. |
| Pick from a list in a form | `<select class="field">` starting with `${SELECT_BUTTON}` | See Accessibility: drawn to the Dropdown board. The button shows the chosen name, cut short with "…" beside the arrow. Used where it sits among fields: New run (Playbook, Client) and the New playbook dialog. |
| Pick from a list in a toolbar | `.picker` opening a `.drop` | The chosen name and a small arrow, no fill until hovered or open, 28px. Used where it sits among icon buttons and tabs: an open file's Version and Compare with. The owner chose this quiet look on 7 Dec 2026; do not turn it into a field box. |
| Pick one of a few | `.seg` | Flush `1px` bordered bar (`4px` outer corners, `1px` internal divider), chosen option `--grey-bg` with semibold `--text`, 36px. |
| Small whole number | `.stepper` | Minus, value, plus, 36px. |
| Settings list | `.rows` > `.row` | Label left in `--muted`, control right, no line between rows. A label never explains itself in brackets: where 0 turns a limit off, the unit beside the number says so ("never", "no limit"). Numbers end on the right with their unit after them, prices too ("0.40 USD"). A list row's name (`.name`) reads in `--text`. |
| Text input on a panel | `.field` or `.row input` | White fill, `1px` `--edge-ctrl` border, `4px` corners, 36px. |
| Big text | `.box` with a textarea | White fill, `1px` `--edge-ctrl` border, `4px` corners, grows with what is written (no drag handle), then scrolls; the playbook instructions box keeps Save in view. |
| Search box | `input type="search"` | No browser clear button. |
| Files list row | `.frow` | 30px: a thin page outline, the name (one button, `.fopen`) with its type muted after it, then marks on the right edge (`.marks`: a status icon, the arrow to the output, a count). |
| Files fold | `.fold-line` > `.fold` | 28px, muted: the name, its arrow on hover and once open, then marks and a count on the right edge. Folders, the agent's records and Agent's notes. Inside (`.inside`) rows sit 24px in, so a folder's rows start where the file names above them do. Never more than one level: deeper folders and a record's parts are grey heading lines (`.fold-line.label`). |
| Group the sources | `.group-by` under the find box | "By voucher" (the word the agent gives), "By folder", and "Needs attention (N)" when exceptions exist, as underline tabs. |
| Exception queue | `.exc-list` > `.exc-item` | `6px` bordered white cards in the Needs attention tab: status icon, kind/confidence, reason, clickable file/page link, and Approve / Hold / Dismiss / Undo buttons. Held items stay open. |
| Sheet row pager | `.sheet-pager` | Inline row range (`Rows 501–650 of 650`) with Previous 500 / Next 500 text buttons above spreadsheets past 500 rows. |
| Go to the output | arrow icon (`.to`) in a row's marks | 24px, muted, shown on hover and keyboard focus, grey fill on hover. Its hint names the rows; a click opens the output there. |
| A row's sources | `.frow.linked` | `--accent-bg` fill and `--accent-fg` name on the sources of the output row that is chosen, in the list beside a file at full screen. |
| Data table | `.table` | No lines. Muted headers 36px high, rows at least 44px; the row under the pointer gets a grey fill with `4px` corners. |
| Key facts | `.facts` | Grid of label and value pairs on a panel. |
| A numbered part of a form | `.setup-step` | Panel (`6px` corners) with a step mark (number, then a tick once filled in), a heading and its controls. |
| Drop files | `.dropzone` | White on the panel, 160px tall, `1px` `--edge-ctrl` border, `4px` corners; the accent edge shows while files are dragged over. |
| Chosen files | `.picked` | White list on the panel (`1px` `--edge-ctrl` border, `4px` corners): searchable across all files, collapsible `.intake-folder` rows with file counts and sizes, ZIP contents, and an honest `.intake-checks` strip (duplicates, unreadable/unsupported files, repeated filename references). |
| A chosen file in a row | `.chosen` | White (`1px` `--edge-ctrl` border, `4px` corners), its name cut short with "…", and a Remove text button. |
| What a start needs | `.ready` | Labels only, each with a step mark; no status text under them. |
| Nothing to show | `.empty` | One plain sentence, such as "No runs yet." |
| Dropdown menu | `.drop` | White, `6px` corners, 8px padding, `--shadow`, 36px items. |
| Popover | `.pop` | 320px, white, `6px` corners, `--shadow`. |
| Dialog | `<dialog>` | 480px for a question or short form, 760px for reading; `6px` corners, `--shadow`, 30% dark backdrop. |
| Hover hint | `title` attribute, shown by `#tip` | Black, white 12px text, `4px` corners, 320px max. |
| Brief confirmation | `#toast` | Black, `4px` corners, 36px, bottom centre. |
| Chat input | `.composer` + `.send` | White box with a faint `--grey-bg` edge and soft shadow; the text first, then Add files and the microphone without fills, then a 32px black Send with an arrow. Other boxes keep the "Send" word. |
| Agent's question | `.question` | Panel card: the question as a heading, up to three one-line facts (cut short, full text on hover), then every choice as the same white row with its number key, the suggested one first with a Suggested pill, then the "Something else" box and "Let the agent decide" on the left. |
| Stop a run | `.btn.quiet` + filled `stop` icon | In the chat input beside Send while a run is going. Pause (`.btn.quiet` + `paused` icon, a button because it acts, apart from the header's links), and Stop for a paused or waiting run, stay at the top of the run. Both work at every step, the start-up steps included. |
| Start-up steps | `.plan` headed "Getting started" | In the plan's place until the agent starts: five steps, each with its step mark and a figure ("19 of 43 pages"), the time since the start in the head. Folded, it keeps the steps going on now and the one the run stopped on. A step that failed gets the red "!" mark (`li.problem`, `--bad-bg` and `--bad-fg`). Once the agent starts, it folds into one `.stage` line at the top of the work, drawn like the work's stages (a dot, "Started in 32s" with its arrow, what it came to), which opens to the same steps without marks, as done actions carry none. No live line under the panel while it shows. |
| Notes from the agent | `.card.notecard` > `.nrow` | Under a run's headline: how many are left, the one button ("Review notes", "Continue review", "Send changes", "Open notes"), then one 30px row a note with its pin and what the file holds or the answer given. While any is left or unsent it holds the view's main button and Download is quiet. |
| A note's pin | `.npin` + `.did` / `.off` | 20px, `4px` corners, `--accent` with its number in white; `.did` is settled (`--grey-bg`, a tick), and a note whose sent answer did not change its spot goes back to its number; `.off` has no cell to sit on (white, `--edge-ctrl` border). |
| Folds under a result | `.note-folds` > `.work-head` | Smaller points, points about your files, what the agent did: closed until asked for, as a `.small-points` list. |
| Review screen | `.rv` > `.rv-rail`, `.rv-mid`, `.rv-src` | The whole window: the notes (288px), the file with a pin on each cell, the source with the quoted spot ringed. The source column leaves when a note has none. At 1000px and below the source sits under the file. |
| A note on its cell | `.callout` (`.above`, `.left`) holding `.nbody` | 344px, white, `6px` corners, `--shadow`, a small point at its cell: title, reason, then the answers as `.opt` rows with their number keys, the suggested one first. It opens under the cell, or over it where there is no room. A note with no cell opens in the list as `.nitem.open`. What was said stays above the answers; a reply that changed nothing offers "Leave it as it is" and "Reply". An answer typed and not saved is kept, and its row in the list says "Answer not saved". |

Icons are thin line icons: `stroke-width` 1.5, round caps and joins, `currentColor`; 16px on buttons, 14px before a file name, 12px for fold arrows.

What a file shows stays as the file has it: a spreadsheet keeps its cell lines, and Markdown keeps its quote bar and rules.

## Motion

Short and quiet, as a working tool should be. Movement explains where something came from or what changed; nothing moves for decoration. Things settle softly and leave faster than they arrive. Pointing at a row changes its shade only. A fold's arrow fades in on hover. The step going on now shines softly from left to right.

The values: 0.15s for colour and background, 0.1s press-in (`scale(0.98)`) on buttons and icon buttons, 0.2s for the toast. Folds open in 0.2s and close in 0.15s; a new message rises and the Files panel widens in 0.2s; all of these ease out with `--ease`. No bouncing, and nothing longer than 0.2s except the loops that show work going on (the spinner and the live dot). None at all when reduced motion is on. The guided tour alone runs longer, because it is seen once and shows how something happens. Between steps the light and its card fade out in 0.25s where they are and fade in at the next part in 0.35s; they never slide across the screen. The part of the screen that another example replaces fades in over 0.3s, while the sidebar and the run's heading stay. Then the example goal types itself, and the files and stages appear one by one, each time the step opens. Next works at any moment.

A disabled control shows at 40% and does not react to the pointer.

## States to check

Every screen change is checked in the browser in each state it has: each page, dropdown, popover, dialog, empty state, error state, disabled state and keyboard focus.

## Where the app does not match this file yet

Found on 4 Dec 2026 and in the full screen check on 6 Dec 2026. Each needs a prototype and the owner's approval before the app changes. Remove a line when it is fixed.

None at the moment.

## How screen work runs

1. Read this file.
2. Build an HTML prototype using these values and get the owner's approval.
3. Change the app code, reusing the components above.
4. If you add a component or change a value, update this file in the same change.
