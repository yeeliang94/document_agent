# Document Intelligence design

How every screen in this app looks and reads. Read this before you build, change or prototype any screen, popover, dialog or prototype HTML.

This file is specific to Document Intelligence. It applies the owner's general principles in `~/.agents/taste/` to this one product: `purpose.md`, `ui.md`, `product.md`, `voice.md`, `motion.md` and `design-md.md`. Where this file is silent, those fill the gap. Where the two disagree, this file wins. The live values live in `web/styles.css`; if you change a value there, change it here in the same commit.

**Rule strength:**
- `MUST` / `MUST NOT` — invariant rules for this product.
- `SHOULD` — strong defaults; differ only with a stated reason.
- `OPEN` — choices left open within this system.

**Approved milestones:** 1 Dec 2026 (initial design system), 6 Dec 2026 ("Quiet system": computer's own font, smaller type, lighter greys, fewer thin icons), 13 Dec 2026 (**Option B — Hairline 4px + Underline tabs**, Lucide `24×24` `1.5px` stroke icons with the `layers` mark for Document Intelligence, quiet no-fill panel collapse chevrons, multi-output preview tabs with bottom worksheet tabs), 28 Dec 2026 (standardised name **Document Intelligence**, `--edge-ctrl` darkened to `#8b8c94` for WCAG `3:1` control outlines on white and grey surfaces, dead-end Needs attention buttons removed in favour of Notes).

---

## 1. Purpose & mode

Answers to the five questions in `~/.agents/taste/purpose.md`. Every design choice below follows from them.

| Question | Answer for Document Intelligence | What it settles here |
|---|---|---|
| Who uses it, and how often? | Finance and payroll staff who know their documents well, for a few runs each month | Plain labels and no tutorials, but nothing that needs remembering between visits |
| What is at stake? | Real pay and finance figures in a workbook someone will rely on | The agent asks when a choice calls for judgement, every figure can be traced to its source file, and a gap is shown as a gap |
| What character? | A calm, quiet working tool, as premium developer tools feel | The computer's own font, soft greys, black buttons, one blue accent, few and thin icons, quiet movement, a neutral voice |
| What does one visit look like? | Start a run, wait a few minutes, check the result, download it | The result and what still needs fixing lead the page once a run ends; files sit beside the conversation for checking |
| Where do people wait? | While the agent works, from one minute to many | The run always says what it is doing now, and the person can message, pause or stop it without waiting |

- **Responsive mode (`MUST`):** `desktop-only` (Chrome and Edge on desktop). Finance and payroll staff review wide multi-column workbooks and source PDFs side by side at a desk; phone widths, Firefox and Safari are out of scope. Narrow desktop windows (`≤1000px`) stack split panes cleanly.

---

## 2. Tokens

Live values live in `web/styles.css` (`:root`). Always use CSS variables, never raw hex, in new code (`MUST`).

### Colour tokens

| Category | Token | Value | Role / Usage | Rule |
|---|---|---|---|---|
| Surface | `--bg` | `#ffffff` | Page canvas, popovers, dialogs, white control fills | `MUST` |
| Surface | `--panel` | `#f7f7f8` | Panels, settings lists, hover fill, spreadsheet headers | `MUST` |
| Surface | `--sheet` | `#ffffff` | Fields and controls sitting on a panel | `MUST` |
| Surface | `--side` | `#f5f5f7` | Side panel surface (run list, Files panel, output tab bar, review rail) | `MUST` |
| Surface | `--desk` | `#edeef1` | Preview mat behind document pages and images | `MUST` |
| Surface | `--grey-bg` | `#ececee` | Active segmented option, neutral highlight, open run and open file in a list, message box edge | `MUST` |
| Surface | `--hover-grey` | `#e4e4e7` | Secondary button and list rows under the pointer (text turns `--text`) | `MUST` |
| Surface | `--hover-dark` | `#2e2e33` | Main button under the pointer | `MUST` |
| Border | `--edge` | `#d8d9de` | Subtle `1px` decorative panel and tab-bar hairlines | `MUST` |
| Border | `--edge-ctrl` | `#8b8c94` | Crisp `1px` border on secondary buttons, fields, segmented controls, tags (`3.35:1` on white, `3.13:1` on `--panel`, `3.07:1` on `--side`) | `MUST` |
| Border | `--edge-ctrl-hover` | `#71727a` | Control border under the pointer | `MUST` |
| Border | `--control-edge` | `#8a8a92` | Switch when off, plan step marks, finished stage dot, paused run dot (`3.43:1` on white) | `MUST` |
| Border | `--line` | `#e7e7ea` | Cell lines of a spreadsheet in the file viewer | `MUST` |
| Border | `--warn-edge` | `#e8cfa0` | Border on warning tags | `MUST` |
| Border | `--bad-edge` | `#f3c4c0` | Border on error tags | `MUST` |
| Border | `--accent-edge` | `#bdd3fa` | Border on live/suggested tags | `MUST` |
| Text | `--text` | `#1c1c1e` | Body text (`17.0:1`), main button, switch on, chosen option, toast | `MUST` |
| Text | `--muted` | `#646469` | Labels, secondary text, table headers, times, file types, neutral status icons (`5.88:1` on white, `4.64:1` on `--hover-grey`) | `MUST` |
| Text | `--scroll-hover` | `#a3a3ab` | Scroll bar thumb under the pointer (never used for text) | `MUST NOT` use for text |
| Accent | `--accent` | `#2f6fdb` | Keyboard focus ring, underline tab active bar, selection edges, quoted spot outline | `MUST` |
| Accent | `--accent-fg` | `#2557b0` | Links and blue text (`6.84:1` on white, `5.97:1` on `--accent-bg`) | `MUST` |
| Accent | `--accent-bg` | `#e8f0fd` | Live/suggested tag fill, selected cells, linked source rows | `MUST` |
| Status | `--ok-bg` / `--ok-fg` | `#e6f3e6` / `#24592a` | Changed or added content only (diff cells, added text, Back legend) — never for finished step ticks | `MUST` |
| Status | `--warn-bg` / `--warn-fg` | `#fbf0dc` / `#6b4206` | Warnings, Review required, Draft, Unclear | `MUST` |
| Status | `--bad-bg` / `--bad-fg` | `#fdecea` / `#b42318` | Errors, Failed, destructive confirm buttons only | `MUST` |
| Find | `--find` / `--find-now` | `#fff3b0` / `#ffd24d` | Every match / active match of Find in an open file | `MUST` |

Blue is never a button fill or an "on" state (`MUST NOT`). Chosen, pressed and on states read black (`--text` fill, white text).

### Type, spacing, shape, control & motion tokens

| Category | Token | Value | Role / Usage | Rule |
|---|---|---|---|---|
| Type | `--font` | `system-ui, -apple-system, 'Segoe UI', sans-serif` | All UI copy (San Francisco on macOS, Segoe UI on Windows) | `MUST` |
| Type | `--mono` | `ui-monospace, SFMono-Regular, Consolas, monospace` | File paths, code and technical logs only | `MUST` |
| Type | `--fs-1` | `0.9375rem` (15px), `600`, `1.4` | Page title (`h1`), `text-wrap: balance` | `MUST` |
| Type | `--fs-2` | `0.875rem` (14px), `600` | Section heading (`h2`), result headline | `MUST` |
| Type | `--fs-3` | `0.8125rem` (13px), `400` / `600`, `1.55` | Body and controls (intentional Quiet system override of `16px` web default); app name & Files heading `600` | `MUST` |
| Type | `--fs-4` | `0.75rem` (12px), `400` | Tags, hover hints, times in run list and work log, code | `MUST` |
| Spacing | scale | `4, 8, 16, 24, 32, 48` | `4` inside controls/tight lines; `8` within group; `16` between items & panel padding; `24` within section; `32` between sections & page sides; `48` page top/bottom | `MUST` |
| Layout | `--side-width` | `240px` (180–400px resizable) | Run-list column width on `.app` (never collide with `--side` surface token) | `MUST` |
| Shape | control radius | `4px` | Every control (buttons, fields, tags, chips, list rows, icon buttons, toast, notices, pins) | `MUST` |
| Shape | container radius | `6px` | Every container (panels, cards, menus, popovers, dialogs, sheets, composer, select picker) | `MUST` |
| Shape | circle / switch | `50%` / `10px` | Status dots, step marks, spinners (`50%`); switch track (`10px`) | `MUST` |
| Control | heights | `36px` / `32px` / `30px` / `28px` / `24px` | `36px` form controls/buttons; `32px` run header & composer icons; `30px` run/file rows; `28px` small actions & tabs; `24px` tags & status boxes; `≥44px` table rows. Use `min-height` on text controls | `MUST` |
| Depth | `--shadow` | `0 8px 24px rgba(24, 24, 27, 0.12)` | Floating elements only (menus, popovers, dialogs) | `MUST` |
| Motion | `--ease` | `cubic-bezier(0.23, 1, 0.32, 1)` | All quiet transitions (≤ `200ms` routine; `0ms` under reduced motion) | `MUST` |

Numbers use `tabular-nums` and right-align in tables (`.num`) (`MUST`). File content keeps its own bold (`700`), spreadsheet cell lines and Markdown rules.

### Status icons & tags

A status is a 16px icon in a 24px box (`role="img"`, words in `aria-label` and `title`), shown only where it carries meaning (`MUST`). Exceptions: the run list marks non-finished runs with a 6px dot, and the run heading keeps its status as a tag.

| Status | Icon | Colour | Example |
|---|---|---|---|
| `ok` | tick | `--muted` | Finished, Checked, Passed |
| `warn` | ring with `!` | `--warn-fg` | Partly done, Draft, Unclear |
| `bad` | ring with `x` | `--bad-fg` | Failed, Not added |
| `live` | turning ring | `--accent` | Working, Queued, Checking |
| `paused` | two bars | `--muted` | Paused, Needs you |
| `idle` | empty ring | `--muted` | Ready, Cancelled, Not checked |
| `read` | eye | `--muted` | Opened source before final decision |

---

## 3. Separation & surface

- **Chosen separation method (`MUST`):** Soft surface contrast (`--side` `#f5f5f7` panels on `--bg` `#ffffff`, `--desk` `#edeef1` behind document previews) paired with subtle `1px solid var(--edge)` hairlines between regions and crisp `1px solid var(--edge-ctrl)` borders on interactive controls.
- **One method per container (`MUST NOT`):** Never stack border + shadow + tinted fill on one non-floating container. Floating layers (`.drop`, `.pop`, `<dialog>`) sit on `--bg` with `--shadow`.
- **Alignment (`MUST`):** Exact to the pixel. One shared top line (`32px` height, `20px` from top) aligns the app name, run title, and Files heading. In the conversation, three left edges (`0px`, `24px` indent, `144px` summary column) and one right edge (`720px` column); cards stick out `16px` so words stay on the column's edges.

---

## 4. Component inventory

One component per job (`MUST`). Reuse the existing class before adding a new one.

| Component | Code path | Variants & classes | Defaults | MUST NOT |
|---|---|---|---|---|
| Button | `web/styles.css`, `web/core.js` (`btn`) | `.btn.primary`, `.btn.quiet`, `.btn.text`, `.btn.danger`, `.btn.small` | `36px` height, `4px` radius | >1 `.btn.primary` per view; `.btn.danger` outside confirm dialogs; destructive + ghost; disabled primary without `title` or inline reason |
| Icon action | `web/styles.css` | `.icon-btn`, `.mic`, `.side-fold`, `.side-show` | `36px` (`32px` in composer/Files head), `4px` radius, `1.5px` stroke | Icon-only button without `aria-label` and `title`; background fill on collapse chevrons |
| Status icon | `web/core.js` (`status`) | `.status` + `.ok`/`.warn`/`.bad`/`.live`/`.paused`/`.idle`/`.read` | `16px` icon in `24px` box, `role="img"` | Shown on ordinary finished runs or normally used files; colour without `aria-label`/`title` |
| Tag | `web/core.js` (`pill`) | `.pill` + `.ok`/`.warn`/`.bad`/`.live` | `24px` height, `4px` radius, `1px` border | Used for ordinary normal states |
| Tabs & filters | `web/styles.css`, `web/pages.js`, `web/playbooks.js`, `web/clients.js`, `web/files.js` | `.filter`, `.group-by`, `.output-bar`, `.sheet-tabs` | `2px` `--accent` underline (`sheet-tabs` docked below grid) | Missing `aria-selected`/`aria-pressed`; missing `←`/`→` keyboard support |
| Field & select | `web/styles.css`, `web/pages.js` | `.field`, `.unit`, `<select class="field">` (`SELECT_BUTTON`), `.pick-file`, `.box` | `36px` height, `1px solid var(--edge-ctrl)`, `4px` radius | Missing resting border (including inside dialogs and Settings `.unit`); helper text repeating the label |
| Switch & stepper | `web/pages.js` | `.switch` (`role="switch"`), `.seg`, `.stepper` | `36px` height (`switch` black when on), stable `id` | Re-rendering the switch DOM in a way that cancels its slide animation |
| Toolbar picker | `web/files.js`, `web/versions.js` | `.picker` + `.drop` (`role="menu"`) | `28px`, no fill at rest, `6px` menu with `--shadow` | Turning into a bordered form box; missing `↑`/`↓`/`Esc` keyboard navigation |
| Table | `web/styles.css`, `web/pages.js` | `.table`, `.num` | `36px` sticky `th`, `≥44px` `td`, left text / right tabular numbers | Centred columns; missing true-empty vs filtered-empty with Clear action |
| Dialog | `web/app.js`, `web/runs.js`, `web/playbooks.js`, `web/core.js` | `<dialog>` (`480px` compact `.dialog-body`, `760px` reading) | `6px` radius, `--shadow`, 30% backdrop, `160ms` fade-in | Native `alert()`/`confirm()`/`prompt()`; modal inside another modal; losing trigger focus on close |
| Popover & callout | `web/comments.js`, `web/notes.js` | `.pop` (`320px`), `.callout` (`344px`) | `6px` radius, `--shadow`, `140ms` fade-in | Ignoring `Esc` close or failing to restore focus |
| Empty state | `web/pages.js`, `web/files.js`, `web/playbooks.js`, `web/clients.js` | `.empty` | One plain sentence + Clear button when filtered | Reusing filtered-empty copy for true-empty lists; filtered-empty with no Clear action |
| Banner & toast | `web/styles.css`, `web/core.js` | `.notice` (`.bad`), `.voice-note`, `#toast` | `4px` radius; toast bottom-centre for brief actions | Toast for routine Settings save (show inline `Saved` beside Save instead) |
| Run & Files rows | `web/runs.js`, `web/files.js` | `.item.run`, `.frow`, `.fold-line`, `.sheet-pager` | `30px` row, `4px` radius, full-row click | More than one folder nesting level (deeper levels use `.fold-line.label`) |
| Conversation cards | `web/thread.js`, `web/startup.js`, `web/notes.js` | `.plan`, `.question`, `.card.notecard`, `.saved.learned`, `.composer` | `6px` container sticking out `16px` | Saying checks passed without naming what was checked; auto-saving lessons without user confirmation |

---

## 5. Accessibility & keyboard map (`MUST`)

| Control / Pattern | Keys | Focus & ARIA behaviour | Contrast / Target |
|---|---|---|---|
| Button / Link | `Enter`, `Space` | `2px` `--accent` outline (`2px` offset); disabled skipped by Tab | `≥4.5:1` text; `≥3:1` borders (`#8b8c94` = `3.35:1` on white, `3.13:1` on `--panel`); `36px` desktop height |
| Dialog (`<dialog>`) | `Esc`, `Tab` | Native modal focus trap; returns focus to opener (including redrawn menu triggers via `dialogReturn`) | `forced-colors` system borders active |
| Popover (`.pop`) | `Esc`, `Enter` | Focus enters input on open; `Esc` closes and restores focus to `.comment-btn` | `≥4.5:1` text |
| Menu (`.drop`) | `↑`, `↓`, `Home`, `End`, `Enter`, `Esc` | `role="menu"` / `menuitem`; arrows move focus; `Esc` closes and returns focus to trigger | `36px` item height |
| Tabs (`.filter`, `.group-by`, `.output-bar`, `.sheet-tabs`) | `←`, `→`, `Home`, `End`, `Enter` | `role="tablist"` / `role="tab"` + `aria-selected` (or `aria-pressed` on toolbar toggles); arrows move focus | `≥4.5:1` text; `2px` `--accent` active bar |
| Panel dividers (`.grip`) | `←`, `→`, `↑`, `↓`, `Home`, `End`, `Enter`/`Space` | `role="separator"` with `aria-valuenow/min/max`; Enter/Space toggles sidebar | `2px` `--accent` focus outline |
| Status icon (`.status`) | `Tab` (on warn/bad) | `role="img"`, `aria-label`, custom `#tip` on hover and focus; warn/bad take `tabindex="0"` | Never colour alone |
| App shortcuts | `Cmd/Ctrl+F`, `Cmd/Ctrl+±/0`, `C`, `Shift+C`, `1–9`, `Esc` | Find in open file; zoom file; toggle Comment mode; Tab to any sheet row or document line and press `Enter` (or `Shift+C` for quick pin); pick question choice; layered `Esc` close | Reduced motion disables animations and smooth scroll |

---

## 6. Motion

- **Level (`MUST`):** `quiet`. Movement explains where something came from or what changed; nothing moves for decoration.
- **Timings (`MUST`):** `0.15s` colour/background; `0.1s` press-in `scale(0.98)` on buttons/icon buttons; `0.14s–0.16s` fade/scale-in (`surface-in`) on menus, popovers and dialogs; `0.2s` fold open / toast / new message rise / Files panel resize; `0.15s` fold close. All ease out with `--ease`. Nothing routine exceeds `0.2s` (loops only for active work: spinner, live dot, shimmer).
- **Reduced motion (`MUST`):** `@media (prefers-reduced-motion: reduce)` disables animations/transitions and JS `inView()` uses instant scroll (`behavior: 'auto'`).
- **Disabled controls (`MUST`):** `40%` opacity, `cursor: not-allowed`, no hover/press reaction.

---

## 7. Words

- **Tone (`MUST`):** Professional British business English in a neutral third-person system voice. No warmth for its own sake, no first-person `"I"`/`"we"`, no exclamation marks, no emoji.
- **Examples:** `"Download"`, `"Delete run"`, `"Start run"`, `"4 checks passed"`, `"20 Nov 2026"`, `"20 Nov, 01:06"`, `"Add OPENAI_API_KEY to .env and restart the app."`
- **Canonical word list (`MUST` — one name per thing):**

| Concept | Use this word | Never use on screen |
|---|---|---|
| Product | **Document Intelligence** | Document Agent |
| One execution | **Run** | Job, task, session |
| Reusable rules | **Playbook** | Module, prompt, template rules |
| Client-specific rules | **Client notes** | Company profile |
| Agent's pinned review points | **Notes** | Exceptions, alerts, tickets |
| User's pinned feedback | **Comments** | Annotations, tickets |
| Input workbook to fill | **Template** (or **Format** for JSON spec) | Schema, blueprint |
| Failed run | **Failed** | Stopped (reserve Stopped/Cancelled for user action) |
| Unfinished run with saved work | **Partly done** | Incomplete |

- **Dates & times (`MUST`):** Day first with three-letter month (`"20 Nov 2026"` or `"20 Nov, 01:06"`), 24-hour clock everywhere (`"01:06"`, `"01:06:12"` in Technical log). Never ISO `2026-03-01` in UI text.
- **Drafts & commits (`MUST`):** Typed text drafts (New run, messages, comments, playbooks, clients) survive reloads in the same tab without being asked, and unsaved Settings edits survive navigating between pages in the visit; starting runs, saving playbooks/lessons, and deleting are deliberate acts.

---

## 8. Signature

Two purposeful details make Document Intelligence recognisable as a finance verification workspace rather than a generic chat app:

1. **Evidence desk beside the conversation:** Output workbooks and source documents sit on a calm `#edeef1` desk mat next to the run, with clickable row-to-source provenance links and cell-level review pins so finance staff can verify every figure in place.
2. **Quiet hairline precision:** Crisp `4px`/`6px` geometry, monochrome black actions, single-accent blue focus/tabs, and plain-English honest checks (`"Figures found where cited"`, `"Rows with a source"`) that never oversell certainty.

---

## 9. Never (`MUST NOT`)

- Raw hex colours outside `:root` (except `#fff` on solid dark/danger fills) or colliding surface/layout variable names (keep `--side` for colour, `--side-width` for width).
- Middle dots (`·`) joining facts (enforced by `tests/test_screen_text.py`), emoji, exclamation marks, or internal code/exception names in UI copy.
- Eyebrow labels above titles, coloured left-border accent bars, cards inside cards, stat-card strips, centred text in tables/forms/lists, or helper sentences repeating a label.
- Destructive + ghost buttons, >1 `.btn.primary` per view, modal opening another modal, or disabled primary buttons with no explanation.
- Native browser `alert()`, `confirm()`, or `prompt()`.
- Hidden settings without a Settings page control (enforced by `tests/test_settings_controls.py`).
- Silent paid AI calls or silent playbook/lesson mutations without user consent.

---

## Where the app does not match this file yet

Updated 28 Dec 2026 after cross-validated audit:
- Live Chrome visual verification of the `--side-width` fix, `4px`/`6px` corners, and `#8b8c94` control outlines is pending local DevTools permission (`EPERM`).
- Tab active underlines and source-file removal still snap rather than animating smoothly (low-priority polish).

## How screen work runs

1. Read this file.
2. For new screens, new layouts or major redesigns, build an HTML prototype in `docs/local/prototypes/` using these values and get the owner's approval; small tweaks go straight to code.
3. Change the app code, reusing the components in Section 4.
4. Update this file in the same commit whenever a token or component changes; flag unexpected drift and stop rather than hiding it.
