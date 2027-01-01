# 0011: Rates and FX pages computed on request from stored inputs

Date: 2026-12-30. Status: accepted.

## Context
The Rates and FX pages show curves, fits, z-scores, carry, rich and cheap Treasuries and two
pricers. Each could be computed when the data lands and stored, or computed when a page
asks. The pages must also replay any past moment showing only what was known then, and run
on the free recorded copy, which has no API.

## Options
1. Compute in a service after each load and publish results to new topics and tables.
   Fast reads, but every derived number needs a schema, and a replay must find the right
   stored result for its time.
2. Compute on request in the API from the stored inputs, filtered by publish time.
3. Compute in the browser. Duplicates `qcore` in TypeScript: two pricers to keep right.

## Decision
Option 2.
- The API reads inputs known at the as-of time (daily values and bond prices published at
  or before it) and calls `qcore`. Replay is the same code with an earlier time, so live
  and replay cannot disagree. Replay answers are cached; their inputs cannot change.
- Work that repeats is cached by its inputs: a day's curve build, and a day's bond spreads
  to that day's NSS fit (about 0.2 s a day; 60 days behind each z-score). The API computes
  the spread history in the background at start-up.
- The SONIA swap's key-rate DV01 bumps only the pillars up to the swap's maturity. The
  bootstrap solves pillars in maturity order, so later pillars cannot move anything the
  swap pays: the shortcut is exact (tested against bumping all pillars), and 3 to 10 times faster.
- SONIA par swap rates are read off the Bank of England's fitted OIS curve at 35 pillars
  (monthly to 6 months, 9M, 1Y, 18M, then yearly to 25 years with 30M and 42M). With 16
  pillars our curve strayed up to 2.7 bp from the Bank's between pillars. With 35 it stays
  within 0.53 bp beyond one month on every day of 2026; the one-month point can differ by up
  to 1.8 bp, since the Bank's spline rises within the first month and the Bank publishes no
  shorter point to build from (results/phase-2/validation.md).
- The recorded copy holds each page's view at the latest recorded time. Pricers with custom
  inputs need the server. Views built from Bank of England spreadsheets (SONIA, the sterling
  pairs, the swap pricer) are left out of the recording until the Bank grants permission to
  republish (`tools/export_replay.py --include-boe`).

## Consequences
- No new topics or tables for derived numbers; the price is CPU per request (0.02 to 0.35 s
  per page once warm, about 1 s for a 10-year swap's key rates).
- A cold US Treasury page takes about 15 s once after start-up, while the spread history
  builds; the warm-up runs before most users arrive.
- Charts are hand-built SVG (no chart library), with colours checked for colour-blind
  readers and every line labelled.
