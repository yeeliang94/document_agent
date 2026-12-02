# Document Agent design

How every screen in this app looks and reads. Read this before you build, change or prototype any screen, popover, dialog or prototype HTML.

This file is specific to Document Agent. Where it is silent, `~/.agents/taste/ui.md` fills the gap. Where the two disagree, this file wins. The live values are in `web/styles.css`; if you change a value there, change it here in the same commit. The owner approved this design on 1 Dec 2026; the boards are in the "Document Agent design system" Claude Design canvas.

## The feel

Clean, minimal and modern. Flat grey panels on a white page, black main buttons, one blue accent. No divider lines: group with space and soft grey fills. Calm enough to read documents in for an hour.

## Copy

- Professional business English. Not casual, no exclamation marks.
- The label is the copy. Each control gets a short label and nothing else. If a label needs explaining, rewrite the label.
- Say each thing once. A title appears in one place, not again in a subtitle, badge or panel header.
- Sentence case everywhere. Bold is for headings only.
- Never join facts with " · " or dashes. Use commas, colons, separate columns or new lines.
- Remove on sight: eyebrows (small labels above titles), helper sentences under fields, captions that explain a section, status written as small print, decorative dots and glyphs.

## Colour

Use the variables, never raw hex, in new code.

| Variable | Value | Use |
|---|---|---|
| `--bg` | `#ffffff` | Page background, popovers, dialogs |
| `--panel` | `#f5f5f6` | Run list, panels, settings lists, composer, hover fill |
| `--sheet` | `#ffffff` | Fields and controls sitting on a panel |
| `--grey-bg` | `#e9e9ec` | Secondary button, neutral tag |
| `--hover-grey` | `#dcdce0` | Secondary button and run-list row under the pointer (text on it turns `--text`) |
| `--hover-dark` | `#2e2e33` | Main button under the pointer |
| `--control-edge` | `#8a8a92` | Switch when off, plan step marks (3:1 on white and on a panel) |
| `--scroll-hover` | `#a3a3ab` | Scroll bar under the pointer (never text) |
| `--text` | `#18181b` | Body text, main button, switch on, chosen option, toast |
| `--muted` | `#66666e` | Labels, secondary text, table headers, times, ok, paused, idle and read status icons (4.5:1 on every grey fill, including hover) |
| `--accent` | `#2f6fdb` | Keyboard focus ring, selection edges in the file viewer, and the outline round a spot opened from a comment (one outline round the block, `--accent-bg` inside, never a box per cell) |
| `--accent-fg` | `#2557b0` | Links and blue text (passes 4.5:1 on the tint too) |
| `--accent-bg` | `#e8f0fd` | Live tag, selected cells, a chosen row's sources |
| `--line` | `#e7e7ea` | Only the cell lines of a spreadsheet in the file viewer |

A status (the state of a run, a file, a check or an upload) is a 16px icon, not words. Its words, with the detail behind them, are its hover hint: "Checked: all 5 checks passed", "Unclear: a photo of two payment slips…". Show one only where it carries meaning; a file the agent used as normal carries none.

| Status | Icon | Colour | Example |
|---|---|---|---|
| ok | tick | `--muted` | Finished, Checked, Passed |
| warn | ring with "!" | `--warn-fg` `#6b4206` | Review required, Draft, Unclear |
| bad | ring with "x" | `--bad-fg` `#b42318` | Failed, Not added |
| live | turning ring | `--accent` | Running, Queued to start, Checking |
| paused | two bars | `--muted` | Paused, Needs you |
| idle | empty ring | `--muted` | Ready, Cancelled, Not checked, Not relevant |
| read | eye | `--muted` | A source the agent has opened, until it decides each file |

One exception: the run's own heading keeps its status as a word, because it is the page's headline.

Tags are the text labels that are left: a pale fill with dark text that marks an option or a version, not a state (Optional, Suggested, New, Changed, Latest, Current, Queued, Remember).

| Tag | Fill | Text | Example |
|---|---|---|---|
| neutral (no class, or `.ok`) | `--grey-bg` | `--text` | Optional, Latest, Current, a queued message |
| live | `--accent-bg` | `--accent-fg` | Suggested, Sending now |
| warn | `--warn-bg` `#fbf0dc` | `--warn-fg` | The run heading's Review required and Draft |
| bad | `--bad-bg` `#fdecea` | `--bad-fg` `#b42318` | The run heading's Failed |

Green (`--ok-bg` `#e6f3e6`, `--ok-fg` `#24592a`) marks changed or added content only: changed cells, added text, the "Back" legend.

Blue is never a button fill or an "on" state. Chosen, pressed and on states read black (`--text` fill, white text): a chosen option, a pressed toggle such as Comment or Fit, the microphone while it listens.

## Type

- Font: Arial (`Arial, Helvetica, sans-serif`). Nothing is downloaded.
- Four sizes, set in rem so text follows the browser's text-size setting:

| Variable | Size | Use |
|---|---|---|
| `--fs-1` | 1.25rem (20px), bold | Page title (`h1`) |
| `--fs-2` | 1rem (16px), bold | Section heading (`h2`), the app name |
| `--fs-3` | 0.875rem (14px), regular | Everything else |
| `--fs-4` | 0.75rem (12px), regular | Tags, file type tags, hover hints, code |

- Two weights: 400 and 700. Line height 1.5 for body, 1.4 for titles, unitless. Two exceptions: the one-line message boxes use 1.25rem, so they are 36px tall at the normal text size and grow with it, and an opened document uses 1.7 for long reading.
- A file's own bold text shows at 700, because Arial has no in-between weight.
- Titles use `text-wrap: balance`, long text `text-wrap: pretty`. Paragraphs stay under about 80 characters wide.
- Numbers use `tabular-nums`; in tables they are right-aligned (`.num`).
- Monospace (`--mono`) only for file paths, code and logs.

## Space, corners, heights, depth

- Spacing: 4, 8, 16, 24, 32 (and 48 for page top and bottom). 4 only inside a control or between tight list lines; 8 inside a group; 16 between items and as panel padding; 24 between groups; 32 for page sides.
- Corners: two only. 8px for every control (buttons, fields, tags, status icon boxes, chips, menu items, list rows, icon buttons, dots) and 12px for every container (panels, cards, menus, popovers, dialogs). No pills and no circles mixed with rectangles. Two exceptions: the switch, which follows the board (a rounded track with a round knob), and the step marks (the run's plan, the New run parts and the Ready to start list) and progress spinners (the live status icon too), which are true circles so the turning ring stays round.
- Heights: 36px for buttons, fields, segmented controls, icon buttons and sidebar rows; 28px for small controls (chips, tabs, filters, `.btn.small`); 24px for tags and status icons (a 16px icon in a 24px box); table headers 36px and table rows at least 44px. Anything holding text uses `min-height`, never a fixed height, so text is never cut off. Icon-only buttons are fixed 36px squares.
- Side-by-side headers share one line: the run title and the Files panel heading both sit 48px from the top.
- Depth is flat. No borders and no divider lines anywhere in the app's own interface; the run list is set apart by its grey fill. Panels are `--panel` on `--bg`; fields are `--sheet` on a panel. The one shadow (`--shadow`) is for things that float: menus, popovers, dialogs.
- Alignment is strict. Items in a column share one left edge; side-by-side controls share one height; text inside sidebar rows lines up with the app name and the "Recent" heading.

## Accessibility (from Google's Modern Web Guidance)

- Text at least 4.5:1 against its background; icons and control states at least 3:1. Do not bring back the old pale grey (`#a3a3ab`) for text.
- Keyboard focus: a 2px `--accent` outline, offset 2px. Text boxes show it on the whole box (`:focus-within`).
- Fields have no border, by the owner's choice. In Windows high-contrast mode a `forced-colors` block gives controls, fields and floating panels a system-coloured edge.
- Use the browser's own elements: `<button>`, `<dialog>`, `<select>`. Checkboxes and radios take `accent-color`.
- A `<select>` is drawn to the Dropdown board with `appearance: base-select`: the closed box like a field with a 16px chevron, the open list white with 12px corners, 8px padding, `--shadow` and 36px options, the chosen one on `--panel`, no tick.
- Never `alert()`, `confirm()` or `prompt()`: ask in an app dialog.
- A blocking dialog for deleting, overwriting or a short form (a name, the access token). These are a compact 480px card. Reading a skill or an event's details uses the wide 760px one. Everything else is a popover, a menu or inline.
- Hover hints: write them as a `title` attribute; `tips.js` shows them in the app's style, never the system's grey box, on hover and on keyboard focus. An icon-only button also needs an `aria-label`.
- A status icon is `role="img"` with its words as its `aria-label`. A warn or bad status takes keyboard focus (`tabindex="0"`), so its detail can be read without a mouse.
- Reduced motion turns off animations and transitions.

## Layout

- Shell: run list on the left (240px, resizable, can collapse to a 40px rail), a grip that shows only when pointed at, then the main area. The run list sits on a `--panel` fill from top to bottom, which sets it apart from the white page without a line. Its rows turn `--hover-grey` under the pointer, and the open page's row is white (`--sheet`).
- An open file's comments sit under it: they take what they need up to 45% of the panel and scroll inside. A grip above them (shown when pointed at) drags the share up or down, and the Comments heading is a fold that shrinks them to one line. Both are kept in this browser.
- Pages: `.narrow` (704px max) for forms and settings, `.wide` (1104px max) for tables and files. 48px top and bottom, 32px sides, 24px between sections.
- New run (`.setup`) fills the width up to 1680px: four numbered parts in two columns (goal and source files, then playbook and output) and a 288px start panel on the right that stays in view. Below 1280px wide the parts stack in one column. Optional parts carry an "Optional" tag beside their heading or label, not a note elsewhere. The Playbook part's heading names its box (no second label); with a Client row, the Playbook and Client boxes are both the 220px picker width so they line up.
- Panels grow to fill the space. A panel scrolls only when its content truly exceeds the window.
- Side-by-side panels share the same top line for their headers.
- Desktop only, in Chrome and Edge. Do not design or test for phone widths, Firefox or Safari.

## Components

One component per job. Reuse the class before making a new one.

| Need | Use | Notes |
|---|---|---|
| Main action | `.btn.primary` | Black, white text. One per view. |
| Secondary action | `.btn.quiet` | `--grey-bg` fill, no outline. |
| Low-key action | `.btn.text` | Muted text, grey fill on hover. |
| Destructive confirm | `.btn.danger` | Red fill, only inside a confirm dialog. Its label names the thing: "Delete run", "Remove skill". |
| Cancel in a dialog | `.btn.quiet` | Grey fill, left of the main button. |
| Small action | `.btn.small` | 28px high. |
| Icon action | `.icon-btn` (and the microphone, `.mic`) | 36px square, 8px corners, `--grey-bg` fill, `--hover-grey` on hover. Icons appear only on buttons and as status icons. |
| Status | `status(tone, words)` → `.status` + `.ok` / `.warn` / `.bad` / `.live` / `.paused` / `.idle` / `.read` | 16px icon in a 24px box; words in the hover hint. See Colour. |
| Tag | `.pill` + `.ok` / `.warn` / `.bad` / `.live` | 24px high, 8px corners, 12px text. Only for options and versions, and the run heading's status. |
| Banner | `.notice` (`.bad` for errors) | 8px corners, 8px by 16px padding, warn tint by default. A voice problem (`.voice-note`) has the same shape. |
| On/off setting | `.switch` | Grey when off, black when on. |
| Pick from a list | `<select class="field">` starting with `${SELECT_BUTTON}` | See Accessibility: drawn to the Dropdown board. The button shows the chosen name, cut short with "…" beside the arrow. |
| Pick one of a few | `.seg` | White track, chosen option black, 36px. |
| Small whole number | `.stepper` | Minus, value, plus, 36px. |
| Settings list | `.rows` > `.row` | Label left in `--muted`, control right, no line between rows. |
| Text input on a panel | `.field` or `.row input` | White fill, no border, 8px corners, 36px. |
| Big text | `.box` with a textarea | Panel fill, no border, no padding of its own, grows with what is written (no drag handle), then scrolls; the playbook instructions box keeps Save in view. |
| Search box | `input type="search"` | No browser clear button. |
| Files list row | `.ln-row` | Three columns on one grid: a 32px lead (file type tag or fold arrow), the name, then status icons, counts and links on the right edge. 36px rows; headings start on the lead's edge. One level in (`.level`), a row's lead sits under its parent's name (40px). Never more than one level: deeper folders and an item's parts are grey heading rows (`.ln-row.label`). |
| Group the sources | `.seg` across the full width | "By voucher" (the word the agent gives) and "By folder". Shown only when the agent named items. |
| Go to the output | arrow icon (`.to`) at a row's right edge | 28px, muted, grey fill on hover. Its hint names the rows; a click opens the output there. |
| A row's sources | `.ln-row.linked` | `--accent-bg` fill and `--accent-fg` name on the sources of the output row that is chosen. |
| Data table | `.table` | No lines. Muted headers 36px high, rows at least 44px; the row under the pointer gets a grey fill with 8px corners. |
| Key facts | `.facts` | Grid of label and value pairs on a panel. |
| A numbered part of a form | `.setup-step` | Panel with a step mark (number, then a tick once filled in), a heading and its controls. |
| Drop files | `.dropzone` | White on the panel, 160px tall, no border; the accent edge shows while files are dragged over. |
| Chosen files | `.picked` | White list on the panel: type, name, size and Remove per file, the count below. Past 50 files, one muted line says how many more are not listed. |
| A chosen file in a row | `.chosen` | White, its name cut short with "…", and a Remove text button. |
| What a start needs | `.ready` | Labels only, each with a step mark; no status text under them. |
| Nothing to show | `.empty` | One plain sentence, such as "No runs yet." |
| Dropdown menu | `.drop` | White, 12px corners, 8px padding, `--shadow`, 36px items. |
| Popover | `.pop` | 320px, white, 12px corners, `--shadow`. |
| Dialog | `<dialog>` | 480px for a question or short form, 760px for reading; 12px corners, `--shadow`, 30% dark backdrop. |
| Hover hint | `title` attribute, shown by `#tip` | Black, white 12px text, 8px corners, 320px max. |
| Brief confirmation | `#toast` | Black, 8px corners, 36px, bottom centre. |
| Chat input | `.composer` + `.send` | Panel box, black "Send" word button, 36px high. |
| Agent's question | `.question` | Panel card: the question as a heading, up to three one-line facts (cut short, full text on hover), then every choice as the same white row with its number key, the suggested one first with a Suggested pill, then the "Something else" box and "Let the agent decide" on the left. |
| Stop a run | `.btn.quiet` + filled `stop` icon | In the chat input beside Send while a run is going. Pause, and Stop for a paused or waiting run, stay at the top of the run. |

Icons are 16px line icons: `stroke-width` 1.8, round caps and joins, `currentColor`.

What a file shows stays as the file has it: a spreadsheet keeps its cell lines, and Markdown keeps its quote bar and rules.

## Motion

Short and quiet: 0.15s for colour and background, 0.1s press-in (`scale(0.98)`) on buttons, 0.2s for the toast. No bouncing, no slides longer than that. None at all when reduced motion is on.

## States to check

Every screen change is checked in the browser in each state it has: each page, dropdown, popover, dialog, empty state, error state, disabled state and keyboard focus.

## How screen work runs

1. Read this file.
2. Build an HTML prototype using these values and get the owner's approval.
3. Change the app code, reusing the components above.
4. If you add a component or change a value, update this file in the same change.
