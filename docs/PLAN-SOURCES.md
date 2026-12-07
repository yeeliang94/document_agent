# Implementation Plan: Sources you can follow, and quieter statuses

**Overall Progress:** `100%` (9 of 9 steps)
**Design reference:** `prototype/sources/app.html` (approved 2 Dec 2026)
**Last Updated:** 2026-12-02

## Summary

The Files panel's source list gets a strict grid and can group files by the record they belong to (a voucher, an employee), not only by folder. A row of the output shows which files fed it and where in them; a source shows which rows it fed. The agent records the page and the figures it read, so the links reach scans and photos, which text search cannot. Statuses across the app become small icons whose words show on hover and on keyboard focus.

## Key Decisions

- **The agent names each file's record in `document_map.json`** ("item", and "part" when one record holds several). Why: the folder a person uploads does not always match the record (a photo covering two vouchers, a voucher split over folders), and the agent has read the files. Optional, so older runs and jobs without records still work; the list then groups by folder.
- **The agent records where it read each figure in `provenance.json`**: a source can be `{"file", "page", "values"}` as well as a plain path. Why: the screen's text search finds nothing in a scan or photo.
- **Figures cited on a page that does not show them are listed, not refused.** The agent is told to look again; the save still passes. Why: formats differ (860 and 860.00), and a false refusal would stop good work.
- **The voucher line links to its output rows with an arrow; a tick means "passed".** One meaning per icon.
- **Only statuses become icons.** Labels that mark an option or a version (Optional, Suggested, New, Changed, Latest, Current, Queued, Remember) stay as text. The run's own heading keeps its status as text.
- **A photo or scan has its page named but no spot outlined.** Outlining needs the position of the figure on the picture, which nothing records yet.

## Tasks

- [x] 🟩 **Step 1: Design system** — `DESIGN.md` describes status icons, the hover rule and the Files list grid.
  - **Verify:** the file reads as the approved prototype.
- [x] 🟩 **Step 2: Status icons** — `status()` in `core.js`; run list, outputs, checks, source decisions, uploads and log warnings use it. Hints also show on keyboard focus.
  - **Verify:** each screen in the browser: run list, a run, Files panel, Checks, a source, the log page. Checked 2 Dec; the playbook skill upload states were not shown (they need an upload in progress).
- [x] 🟩 **Step 3: The list grid** — every row in the Files panel on the 32px lead, name, right-edge grid, 36px rows; a folder folds and the folders inside it are headings.
  - **Verify:** browser, with a run of nested folders.
- [x] 🟩 **Step 4: Group by item** — when the map names items, "By voucher | By folder" (the word comes from the map), one folded line per item, parts as headings, an arrow to the item's rows.
  - **Verify:** browser, with a map that names items and with one that does not.
- [x] 🟩 **Step 5: From a row to its sources** — the chosen row's sources light up in the list beside the file and their item or folder opens; "came from" uses the recorded page and figures when text search finds nothing.
  - **Verify:** browser, a row fed by a photo and by a text PDF.
- [x] 🟩 **Step 6: From a source to the output** — an opened source shows its reason with its status icon, "Used in the output" with a link per row, and "Tell the agent" for an unclear file.
  - **Verify:** browser, a used, a reference and an unclear file.
- [x] 🟩 **Step 7: The agent names items** — briefing asks for "item", "part" and "item_kind"; the document map endpoint passes them on.
  - **Verify:** tests read the briefing and an item-bearing map through the endpoint.
- [x] 🟩 **Step 8: The agent records pages and figures** — briefing asks for `{"file", "page", "values"}`; checks accept both forms; figures not on a text page are listed as `figures_not_found`; the summary counts figures found; preview passes pages and values to the screen.
  - **Verify:** tests for both source forms, a figure found, one not found, and a scan (not checkable).
- [x] 🟩 **Step 9: Checks and review** — tests, build, browser pass, `ship-review`.
  - **Verify:** all pass; findings fixed or explained.
