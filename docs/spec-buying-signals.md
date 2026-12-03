# Spec: buying signals (Phase 11)

**How to start a Claude Code session on this:** "Read CLAUDE.md, V2.md and docs/spec-buying-signals.md. Work the items in order, P0 first. Stop at each checkpoint and show me the result before moving on. Respect the timeboxes: if an item runs past its box, stop, tell me, and we cut to its cut line."

## Status (2026-12-03)

Built in one session without access to the private run or the open web:

| Item | State | What is left, and who does it |
|---|---|---|
| P0 | Vendor lists written: 10 vendors in 4 categories for the shipped vertical. Each has an evidence page found by web search. | **Suhaani:** open every evidence page (the session's network blocked them), fix any entry the page does not support, and set `evidence_opened: true`. Better still, swap a vendor's help page for a real business's page that shows the link. |
| P1 | `src/signals/web.py` and `src/signals/site_vendors.py` built, registered in both verticals, with tests on made-up pages and one run against a local test site. Brief fact, export column and public hiding done. | **Suhaani's machine:** `make enrich` (it runs only the new signal on the existing run), then `make score public`. Hand-check 20 detections and 10 `none_found` accounts and record the counts. |
| P2 | Vendor columns in `triggers.yaml`, unit-tested. Per-category columns only, not `vendors_found` as well, so one change fires once. A new generic `require` option skips a column unless both runs read the site. | The first vendor run is the baseline. A refresh at least a week later gives the first real count. |
| P3 | Phoenix vendor list written (6 vendors in 2 categories), same evidence caveat. | Run on the Phoenix sample (`RUN=` as in Phase 10) and spot-check 10. |
| P4 | `make notify` built and tested with Slack mocked; `make refresh` ends with it; crontab example in the runbook. | Add `SLACK_WEBHOOK_URL` for a private test channel, then `make notify CONFIRM=1` once. |
| P5 | README, runbook, V2 and both `evals.yaml` updated to say built, not measured. | Replace "not measured" with the spot-check numbers once they exist. |

`make checks` passed on this branch except the leak test, which needs `outputs/raw/` and so cannot run without the private files.

---

This is a new phase, not polish on Phase 10. It builds V2 items B1 to B3. It has two goals:

1. Make the engine notice which software an account's website shows, and tell a rep when that changes.
2. Put the trigger list in front of a rep without them having to open a CSV, so the open question "are triggers worth acting on?" can finally get an answer.

Budget: about 13 hours over 2 days, plus a wait of at least a week for a refresh pair (P2). Claude Code builds; Suhaani writes the vendor list, spot-checks and reviews.

## Rules for this phase

- The CLAUDE.md rules still apply. `make check-generic` must pass at every checkpoint. Vendor names, URL patterns and page words live only in `config/verticals/<name>/`; the signal module knows no vendor.
- **Say what the page shows, not what the business did.** A website that links to a vendor's login page shows that link on the date checked. It does not show a purchase, a contract, a switch, a renewal date or how much the vendor is used. Trigger labels, brief facts, Slack lines and the README use "the website links to / embeds X", never "bought", "uses", "switched to", "contract" or "renewal".
- "Could not check" stays separate from "none found", as in every other signal.
- Nothing is claimed that was not measured. Detection rates are quoted only with the spot-check beside them.

---

## P0. The vendor list for the shipped vertical (2 hours, Suhaani with Claude Code)

The list is seller knowledge, so Suhaani owns it. Claude Code can propose entries from public pages, but every entry needs evidence.

**Build:** a `site_vendors` block in `config/verticals/home_care_post_acute/signals.yaml`:
- `categories`: the kinds of software that matter to the seller, for example agency management and scheduling, visit verification, payroll, recruiting and onboarding, staff or client portals. The existing hiring-system detection already covers applicant-tracking systems; do not duplicate it.
- `vendors`: each entry has `name`, `category`, `patterns` (domains, URL paths or exact phrases, matched on boundaries so a short pattern cannot match inside another word) and `evidence`: the URL of one real public page where the pattern appears.
- `page_words`: link texts that point to pages worth reading beyond the homepage and careers page, such as staff login or client portal links. First-party pages only.

**Done when:** at least 8 vendors across at least 3 categories, each with an evidence URL Suhaani has opened.

**Cut line:** 5 vendors in 2 categories.

**Checkpoint:** the config block, and the evidence URLs opened.

---

## P1. A generic `site_vendors` signal (4 hours)

**Build:**
- **Shared fetching:** move the polite-fetch helpers in `src/signals/careers_page.py` (robots.txt, per-host delay, byte cap, user agent, the online check) into `src/signals/web.py`, and have both signals use it. This also starts on V2 #22 (duplicate logic), but only for these helpers. *Cut line:* if the move fights back, `site_vendors` imports the helpers from `careers_page` and the move goes to V2.
- **`src/signals/site_vendors.py`**, with no vendor or vertical terms. It reads the homepage, the careers page if one is found, and up to a configured number of first-party pages whose link text matches `page_words`. It matches each vendor's patterns against link targets, script and iframe sources, and visible text.
- **Output columns:**
  - `vendors_status`: `no_website`, `site_unreachable`, `robots_disallowed`, `none_found` or `detected`
  - `vendors_found`: vendor names, sorted, `"; "`-joined
  - `vendor_<category>`: the vendor names in each configured category
  - `vendors_evidence_url`: the first page where a match was seen
- **Registration:** add the signal to the vertical's `signals.yaml` with `uses_website: true` and parallel mode, so `enrich` and `refresh` run it and re-run it when the website on file changes.
- **Export:** add `vendors_found` to the CRM export mapping in `export.yaml`. Check the public build and the leak test: vendor names are not account identifiers, but `vendors_evidence_url` is the account's own site and must stay private, like `jobs_source_url`.
- **Brief fact (optional):** if brief facts can take a new source and fact from config alone, add a "Company website" fact of the form "the website links to a <category> login from <vendor>". Add "switched", "contract" and "renewal" to the brief's rejected claim words. If facts need core code changes, leave briefs unchanged this phase and say so in V2.
- **Tests,** all on fixture HTML with no network:
  - detection by link, by script source and by phrase
  - a short pattern does not match inside a longer word or domain
  - `none_found` is told apart from `no_website`, `site_unreachable` and `robots_disallowed`
  - a page outside the account's domain is never fetched
  - the per-category columns follow the config, so a new category needs no code

**Prove it:**
1. Run the signal across the NYC run. It makes HTTP calls only, with no paid API; print the estimated run time first.
2. Report card, new section "Vendors on websites": accounts with a readable site, how many have at least one vendor, and the count per category.
3. Spot-check by hand: open 20 detections (are they right?) and 10 `none_found` accounts with a readable site (was something missed?). Record both counts in the report card.
4. If fewer than 18 of 20 detections are right, fix the patterns and re-check before going on.

**Cut line:** homepage and careers page only, without `page_words`.

**Checkpoint:** the report-card section and the spot-check counts.

---

## P2. Vendor changes in the trigger list (1 hour, then a wait)

**Build:**
- Add each `vendor_<category>` column to `triggers.yaml`, with labels worded per the rules above (for example "Scheduling vendor on website"). Not `vendors_found` as well, or one change would fire twice.
- `vendors_status` values `site_unreachable` and `robots_disallowed` are already covered by `ignore_values`; check that this holds.
- Unit test: two fixture runs where a vendor changes produce one trigger; a run where the site did not answer produces none.

**Prove it:** `triggers.py` skips a column the previous run did not have, so the first run after P1 is only the baseline. At least a week after P1's run, run `make refresh` and record the vendor trigger count by category in the report card, next to the existing trigger counts.

**Cut line:** if the phase has to close before a week has passed, ship with the unit test, and leave "first real vendor change count" open in V2 with the date the baseline was taken.

**Checkpoint:** the unit test, and either the real count or the stated cut.

---

## P3. Vendor list for the second vertical (1.5 hours)

The Phoenix sample is where this matters most: its main signal is readable for only 6 of 137 contractors.

- Add a `site_vendors` block to `config/verticals/home_services/signals.yaml` (field-service, booking and call-handling tools), with the same evidence rule as P0. Minimum 5 vendors.
- Run the signal on the 137-account Phoenix run (`RUN=` as in Phase 10).
- Spot-check 10 detections by hand.
- In `docs/second-vertical.md`, record how many accounts show a vendor against the 6 with a readable job feed. Say whether it should feed the rubric, but do not change the rubric this phase.

**Cut line:** skip P3 if P0 to P2 ran over, and leave it in V2.

**Checkpoint:** the coverage number beside 6 of 137, and the spot-check.

---

## P4. Weekly Slack digest (3 hours)

**Build:**
- **Config:** a `notify` block in the vertical's `triggers.yaml` sets which tiers are included (default A and B), which change types, the maximum number of lines (default 15), and the header text. Message text comes from config and the trigger labels, not code.
- **`src/notify.py`**, generic, and `make notify`:
  - Reads `outputs/raw/triggers.csv`. One line per account: tier, name, what changed (before → after), the source link and the date checked. A header with the two run dates and the counts; a footer with the total and how many lines were left out.
  - When nothing changed it posts one line saying so, so silence is never mistaken for a broken job.
  - **Dry run by default.** It prints the message and sends nothing. `make notify CONFIRM=1` posts to the Slack incoming webhook in `.env` as `SLACK_WEBHOOK_URL`. Add the variable to `.env.example`.
  - A missing webhook or a Slack error fails with a plain message.
- **`make refresh`** ends with `make notify` (dry run unless `CONFIRM=1` is passed through).
- **Schedule:** a crontab example in `docs/runbook.md` for a weekly `make refresh CONFIRM=1` on the machine that holds the run. No hosted scheduler: the private outputs and keys live on that machine.
- **Privacy:** the digest carries real account names, so it goes to a private channel only. Any screenshot committed to `docs/img/` must show anonymized names (the public build's aliases) and pass the leak test; if that cannot be done cleanly, no screenshot is committed.
- **Tests,** all HTTP mocked:
  - a dry run makes no request
  - the tier and change-type filters
  - the line cap and the "left out" count
  - the no-change message
  - a missing webhook fails plainly
  - a Slack error is reported

**Prove it:** post the real digest once to a private test channel. Record in the report card that it posted and how many lines it held.

**Cut line:** dry run only (print the digest). Posting stays in V2.

**Checkpoint:** the dry-run output and confirmation that the test post arrived.

---

## P5. Docs (1 hour)

- **README:** add vendor detection to "How it works" step 3 and the digest to step 7. Add a limit: vendor detection shows only what an account's own website links to; most accounts have no website on file; detection is not a purchase or a contract. Quote the spot-check counts.
- **Runbook:** the new make target, the env variable and the schedule example.
- **V2.md:** move B1 to B3 to "Built, not proven yet" with what was measured. "A rep says whether the triggers are worth acting on" stays open; the digest is how to ask.
- **`scripts/check_generic.py`:** this spec names the shipped verticals, so it is excluded the same way `docs/spec-ship-week.md` is.

---

## Definition of done

- The vendor list for the shipped vertical meets P0, each entry with evidence.
- `site_vendors` has run on the NYC run, the report card has the detection counts, and a hand spot-check of 20 detections and 10 misses is recorded beside them.
- Vendor columns are in the trigger list, with either a real vendor change count from a refresh pair or the P2 cut line stated.
- `make notify` dry-runs, and has posted once to a test channel or the P4 cut line is stated.
- P3 has run or is left in V2, and the report says which.
- No trigger label, brief, digest or doc says an account bought, switched or renewed anything.
- `make checks` passes, including `make check-generic`.

## Not in this phase

Contract renewal dates (V2 lists why not), an RFP watcher, public contract awards (B4, which needs a dataset check first), buying patterns over time (B5), rubric changes that use vendor data, reading job-description text for vendor names, a hosted scheduler, and contacts. They stay in V2.md.
