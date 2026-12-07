# Implementation Plan: Scans read before the agent starts, and a workspace kept ready

**Overall Progress:** Steps 1 to 4 and 6 done, merged to main in PR #10 on 7 Dec 2026 (live-tested 6 Dec 2026). Step 5 dropped (no settings). Step 7 (a real packet through the work gateway) is the owner's.
**Builds on:** `reports/Performance audit - large packets.md` (ideas A1 and H1 on the review board)
**Last Updated:** 2026-12-06

## Summary

Today the lead agent reads every scan by looking at pictures of it. Each picture stays in its conversation and is sent again on every later step. A 51-file packet took 13 minutes and hit the 3-million-token cap.

The change has two parts:
- **Reader.** Before the lead starts, small readers read every scanned page and picture in parallel, outside the workspace. The lead gets their readings as text files in the workspace and works from them. It can still look at a page itself when a reading is unsure.
- **Warm workspace.** After a run, the workspace stays open for 18 minutes. A follow-up in that time carries on in the same workspace, with the agent's files and scripts in place, instead of starting over.

## What the live test showed (6 Dec 2026, direct OpenAI, gpt-6-luna at low thinking)

The reader read the 43 scanned pages of the 51-file test packet: 28 scanned PDFs and 11 pictures.

| Measure | First try | With sharper pages and a self-check |
|---|---|---|
| Time, 12 pages at once | 17.5 s | 12.6 s |
| Tokens, all pages | 63k | 84k |
| Report amounts read right (checked against the source Excel) | 82 of 84 | 84 of 84 |
| Pages it marked as unsure | 12 | 7 |

For comparison, the lead agent alone used 3.0 million tokens on the same packet.

The first try misread "65.0" as "50" in tiny print, and did not flag it. Two general fixes cured it:
- Draw each page sharper and trim its blank margins, so the print is larger.
- Have the reader add up the figures it read against any total printed on the page.

Only one test packet was used. It was made up, and its print is clean. Real scans are messier; Step 7 tests that.

## Live results (6 Dec 2026, same 51-file packet and settings as the baseline)

| Run | Baseline | With readings |
|---|---|---|
| First run | 13 min, 3.0M tokens, 42 looks at scans, largest step 229k | 6.3 min, 0.81M tokens (readers 84k), 0 looks at scans, largest step 60k |
| Second first run, after the fixes below | | 6.9 min, 0.81M tokens (readers 131k), largest step 83k |
| Follow-up: "add a payment method column" | 7.5 min, 1.1M tokens, 33 s to the first step | 4.2 min, 0.30M tokens, 4.5 s to the first step (same workspace, nothing uploaded again) |

The output matched the baseline row for row (45 claim rows, the same amounts and flags). One blurred invoice was misread by the reader on the first try (CP-3200, 960.00 against CP-3302, 980.00 on the page) with no doubt stated, and the lead trusted it. Two general fixes followed:
- A page the reader is not sure of is read again as four enlarged quarters, and every figure the two readings disagree on becomes a stated doubt. A clear invoice read the same way 4 times in 4; the blurred one differed each time.
- The lead's briefing says a reading that disagrees with another source, the file's own name included, is a doubt to settle, and a figure it still cannot be sure of goes in with a note for the person.

On the second run the lead asked a reader about the invoice and wrote CP-3302 and 980.00. Its date still reads 2024 where the page shows 2026; no reading of that scan, by the reader or the lead, gets that digit reliably.

Stopping the app deleted the kept workspace (checked: OpenAI no longer has it).

## Design decisions

- **What gets read:** every page of every PDF and every picture file in the packet. A page that has a text layer goes to the reader with that text, so figures come from the exact text and the reader adds what only the eye sees: stamps, signatures, handwriting, ticks and layout.
- **What stays as it is:** Excel, CSV and text files are read by code, as today, because code reads them exactly. Word documents are read by code too. When a Word file holds pictures, those pictures go to the reader.
- **Pictures as JPEG:** pages and pictures go to the reader as JPEG. Measured, that is 35% fewer bytes than PNG, which helps through the work gateway. It does not cut tokens: the AI counts a picture by its size in pixels. Drawings of spreadsheets stay PNG, because thin gridlines and small digits blur in JPEG and those files are small anyway.
- **Readings are kept:** each reading is saved on this computer under the page's fingerprint. A follow-up, a re-run or another run on the same file reads nothing again. A changed file gets a new fingerprint and is read again.
- **The lead's instructions change:** the lead works from the readings. It looks at a page with look_at_file only when a reading lists doubts, rates itself low, or disagrees with another source. Today the instructions say figures always come from its own look; that line changes.
- **A new tool, ask_about_page:** the lead asks a reader a question about one page ("What is the total on page 2?") and gets an answer in words. A doubt gets settled without a picture entering the lead's conversation.
- **Packet pictures drawn from this computer:** when the lead looks at a packet file, the picture is drawn from the copy on this computer, not downloaded from the workspace. That saves about 5 seconds per look. Its own outputs still come from the workspace.
- **Condensing is left as it is (200k).** No old pictures are removed. With the readings, a run should seldom reach 200k, so condensing and its one cache miss should seldom happen.

## No new settings (owner's decision, 6 Dec 2026)

The app decides these itself, so none is a setting:
- Reading is how the app reads scans and pictures; there is no switch to turn it off.
- The reader uses the main model.
- Eight pages are read at once. When the service says it is busy, the call waits and tries again.
- There is no page limit: the run's and the day's token limits already cover what reading costs (84k tokens for 43 pages).
- The workspace is kept for 18 minutes after a run, just under the 20 minutes after which OpenAI deletes an idle one.

## Tasks

- [x] **Step 1: The reader.** Add `app/engine/reader.py`. It finds pages, draws each one sharp, trims it and saves it as JPEG. It sends pages to the reader model in parallel up to the setting, keeps each reading under the page's fingerprint, and writes one Markdown file per packet file plus `readings/index.md` (each file with its page count, confidence and doubts).
  - Verify: unit tests for page finding, trimming, fingerprint reuse and the index. On the 51-file packet, 84 of 84 amounts are right, and a second run reads 0 pages.
- [x] **Step 2: Into the run.** Run the reader after the packet is zipped and before the lead starts. Put the readings into the packet upload, so it is still one upload. Show the status line and add the Technical log line. Count reader tokens toward the run's and the day's limits.
  - Verify: a live run shows the status line, the readings are under `/mnt/data/readings/`, and the reader's tokens appear in the run's totals.
- [x] **Step 3: The lead works from readings.** Change the briefing lines about scans. Add ask_about_page. Draw packet pictures from this computer.
  - Verify: tests for ask_about_page and the local drawing. Then a live run on the 51-file packet, compared with the baseline (13 min, 3.0M tokens, 42 looks). Expect far fewer looks and tokens, and the same rows in the output.
- [x] **Step 4: Warm workspace.** When a run ends, keep its workspace instead of deleting it, for 18 minutes (OpenAI deletes an idle workspace after 20). A follow-up inside that time reuses it. It uploads only what changed (new files, outputs edited since) and skips the rest. The follow-up's briefing says the earlier files, scripts and readings are still in place. After the time is up, or if the workspace has gone, start fresh as today. Delete any kept workspaces when the app shuts down. Any OpenAI deletes by itself after 20 idle minutes, so none are left behind.
  - Verify: tests for reuse, expiry and gone-away. A live follow-up ("add a payment method column") is compared with the baseline: 33 s to the first step and 7.5 min in total.
- [x] **Step 5: Settings.** Dropped: the owner chose fixed defaults (see above).
- [x] **Step 6: Full checks.** Run the whole test suite and the build, then ship-review.
- [ ] **Step 7: Real scans (owner).** Run one real packet from work through the gateway. Check the readings' doubts, and check whether the gateway passes the cache through: `cached_tokens` in `events.jsonl`.

## Risks

- **A misreading the lead trusts.** Guarded by sharper pages, the reader's self-check against totals, its own list of doubts, and the lead checking readings against other sources (for example, the Excel beside a scan). It is not zero: handwriting and faint stamps are the weak spots.
- **Reader calls through the gateway.** Eight calls at once may meet the gateway's rate limits. Each busy answer is waited for and tried again three times; a page still refused is left for the agent to look at.
- **Cost of the warm workspace.** OpenAI bills a workspace while it is open. Eighteen idle minutes after each run is a small charge.
- **The other agent's work.** It has uncommitted edits in `app/engine/agent.py` (one briefing line) and in `web/pages.js`. This work is done on its own branch from `design-fixes` and merged after, so neither overwrites the other.
