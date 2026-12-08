# Scrape Leads with Apify

## Goal
Turn a lead request (niche + segment + quantity) into a clean, verified lead list in Google Sheets. Use a reliable Apify Store actor at a cost the user approved in advance. Keep nothing on disk afterwards.

## Inputs
- **Niche:** one of the three niches below. These are the only niches ever scraped. If asked for another, confirm with the user before doing anything.
- **Filters (always asked, never assumed):** location (country → state(s) → city(ies)), company size, job titles/seniority, off-niche exclusions, email status, quantity, tab split. See the intake in step 2.
- **Quantity:** default 1,000 per batch. Month-1 target: 4,000 total, spread over a few weeks.
- **Budget:** Apify Free plan = $5/month credit. Check what's left with `check`.
- `APIFY_API_TOKEN` in `.env` (set up and verified 2026-12-07).

### What a "lead" is
**Required:** First Name, Last Name, Email, Website. A row missing any of these is not a lead. `export` drops it and counts it.
**Also kept:** company name, job title, LinkedIn, city/state/country, company size, industry, email status. These feed personalization later.

### The three niches (default actor: `pipelinelabs/leads-finder-with-emails-apollo-lusha-zoominfo`)
| # | Niche | `companyKeywordIncludes` | `companyKeywordExcludes` | Pool, whole US (count 2026-12-07) |
|---|-------|--------------------------|--------------------------|-----------------------------------|
| 1 | Personal Training Studios | personal training, personal trainer, personal training studio | pilates, pilates studio, reformer pilates | ~900 |
| 2 | Med Spas | med spa, medical spa, medspa, medical aesthetics, aesthetic clinic | – | ~260 |
| 3 | Interior Design | interior design, interior designer, interior design firm | – | ~3,100 |

- Pilates is **not** a niche (dropped 2026-12-07). Personal Training excludes Pilates keywords so no Pilates studios end up in its Sheet. (~65 businesses tagged both are left out.)
- **Pool numbers are filtered counts, not every business that exists.** They are for the whole US, 1–50 employees, owner-level titles, verified emails, and the keywords above, inside the actor's B2B database (businesses with an online/LinkedIn-style profile). Different filters give different pools. Re-count with `countOnly: true` before every batch (no lead charge).

### Filter → input field (pipelinelabs; confirm with `info --options`)
| Filter asked in intake | Input field | Allowed values |
|---|---|---|
| Country | `companyLocationCountryIncludes` | full names, e.g. `United States` |
| State(s) | `companyLocationStateIncludes` | full names, e.g. `Texas`, `Florida` |
| City(ies) | `companyLocationCityIncludes` | free text, e.g. `Austin` |
| Company size | `companySizeIncludes` | `1-10`, `11-50`, `51-200`, `201-500`, … |
| Job titles | `personTitleIncludes` (+ `seniorityIncludes`, `roleMatchMode: "any"`) | e.g. owner, founder, ceo, president, principal, medical director |
| Email status | `emailStatusIncludes` | `verified`, `unverified` |
| Keywords | `companyKeywordIncludes` / `companyKeywordExcludes` | from the niche table |
| Off-niche exclusions | `companyKeywordExcludes` (added to the niche's), `companyIndustryExcludes`, `personTitleExcludes`, `seniorityExcludes` | from `suggested_exclusions` in `execution/niche_rules.json`, only if the user says yes |
| Other filters (only if the user asks) | `functionIncludes` (department), `annualRevenueIncludes` (`lt_1m`, `1m_10m`, …), `companyEmployeeMin`/`Max` (exact headcount), `hasPhone`, `includeTitleVariants` (wider title match), `technologiesIncludes`, `personLocation*` (where the person is, not the company) | look up values with `info --find` |
| Industry (optional) | `companyIndustryIncludes` | 93 fixed names, e.g. `Health, Wellness & Fitness`, `Design`. Only if the user asks; it can drop real niche businesses that are tagged differently |
Always also set `companyMatchMode: "all"` (all company filters must match) and `companyKeywordMode: "broad"`.
Find exact values with `py execution/apify_run.py info <actor> --find <word>` (e.g. `--find texas`, `--find furniture`). Never guess a value.

### Google Sheets (the only place lead data lives)
- **One Sheet per niche**, kept forever and grown over time: `Apify, Personal Training Studios` · `Apify, Med Spas` · `Apify, Interior Design`. All are in the Drive folder **`Apify Leads`**. The Sheets connection creates the folder and the Sheets on first use and stores their IDs in `sheets.json`.
- **Tabs:**
  1. **All Leads**: every lead for the niche.
  2. **One tab per filter value**: e.g. one tab per State (default), or the batch's tab-split choice.
  3. **Off-Niche**: leads flagged by `execution/niche_rules.json` (e.g. apps, software, apparel, furniture makers, vice presidents), with a **Flag Reason** column. They're kept out of All Leads and the State tabs, so the user can review them and the rules or exclusions can be tuned. They're stacked the same way (newest on top, one empty row between batches).
  4. **Scrape Info**: a log with one row per batch: Scraped At, Niche, Segment, Country, State(s), City(ies), Company Size, Job Titles, Seniority, Keywords, Excluded Keywords, Industries, Excluded Industries, Excluded Titles, Excluded Seniority, Email Status, Other Filters, Leads Requested, Raw Rows, Leads Delivered, Flagged Off-Niche, the drop counts (incomplete, duplicates, already in Sheet, not leads), Cost, Source, Actor, Tab By, Run IDs. **This is where you see where every batch came from.**
- **Newest batch on top, one empty row between batches.** Each new batch is inserted directly under the header row of every lead tab it touches, then one fully empty row, then the older batches. Example: yesterday 100 leads, today 10 → rows 2–11 are today's, row 12 is empty, rows 13–112 are yesterday's.
- **Lead columns, in order:** First Name · Last Name · Email · Website · Company Name · Job Title · LinkedIn URL · City · State · Country · Company Size · Industry · Email Status · Niche · Segment · Source · **Scraped At** (date + time, e.g. `2026-12-08 14:05`) · Personalization (left blank for the AI icebreaker step later).
- Leads already in the niche's Sheet (same email) are skipped automatically and counted in Scrape Info.
- Written with `RAW` values, so nothing in the data can run as a formula.
- This replaces the course's one-Sheet-per-batch naming. The user chose one growing Sheet per niche (2026-12-07). The batch's date and filters live in Scraped At and Scrape Info.
- Don't upload leads to Instantly, Smartlead or any cold-email platform. That comes later and needs approval.

Background knowledge (pricing, inputs, outputs, storage, webhooks): `apify_reference.md`.

## Steps
1. **Read Learnings** at the bottom of this file.
2. **Session intake.** Run `py execution/apify_run.py check` (free) and `py execution/google_sheets.py status` (this month's leads and cost per niche, read from each Sheet's Scrape Info). Tell the user: credit used/left, leads this month vs 4,000. **If `.tmp/apify/` still has files, an earlier batch was never pushed or cleaned up: tell the user and ask (push it, or delete it) before starting a new one.** Then ask the questions below **in this order**, in two short rounds.

   **Ask every question every time, even for small or follow-up runs. Never fill in answers from an earlier run.** Suggestions are fine, but the user must answer. Location is never assumed.

   **If the user's message already states filters** (e.g. "1,000 med spa owners in Texas, small companies"), use those as the answers to the matching questions, then ask only the questions still open. Map plain words to exact values ("small" → size `1-10`, `11-50`; "owners" → titles owner/founder + seniority `owner`) and show the mapping in the filter table. Answers in the current message count. Answers from earlier runs never do.

   **Round 1: what and where**
   1. **Niche?** 1 Personal Training Studios · 2 Med Spas · 3 Interior Design.
   2. **Country?** (e.g. United States)
   3. **State(s)?** One, several, or "all".
   4. **City(ies)?** Specific cities, or "all cities in those states".

   **Round 2: who and how much**
   5. **Company size?** Suggest 1–10 and 11–50 employees.
   6. **Job titles?** Suggest owner, founder, co-founder, CEO, president, principal (+ medical director for med spas).
   7. **Exclude off-niche companies and titles?** Show the niche's `suggested_exclusions` from `execution/niche_rules.json`: keywords (e.g. app, software, apparel), industries (e.g. Computer Software, Furniture), and VP titles/seniority. The user can take all, some or none. Warn that industry excludes can also drop real niche businesses that are tagged in that industry (e.g. a design studio tagged Furniture). Use only what the user says yes to.
   8. **Emails:** verified only (suggested) or include unverified?
   9. **How many leads?** Suggest 1,000. Show "≈Z leads of credit left".
   10. **Split into tabs by?** State (suggested) · City · Company Size · Job Title · none.

   **Filter check (mandatory before ANY run: count, test or full).** Show this table and wait for "yes". Never run anything with a filter the user hasn't seen.

   | Filter | Value |
   |---|---|
   | Niche / keywords | … |
   | Excluded keywords / industries / titles | … |
   | Country / State(s) / City(ies) | … |
   | Company size | … |
   | Job titles / seniority | … |
   | Email status | … |
   | Leads to pull | … |
   | Tab split | … |
   | Spend cap | leads × $0.002 + 10% |

   After the count (step 5), show the pool size found and ask for a final yes before the paid run. If any filter changes after the user said yes, show the table again.
3. **Confirm the actor is healthy (free):** `py execution/apify_run.py info pipelinelabs/leads-finder-with-emails-apollo-lusha-zoominfo`. Check that price, success rate and "not deprecated" are unchanged. If it's broken or worse, compare alternatives (`search`, then `info --options`). Fallbacks are listed in Learnings.
4. **Build the input JSON** at `.tmp/apify/inputs/<name>.json` from the user's answers (niche keywords from the table above, plus every filter they confirmed). Use only field names and option values that `info --find`/`--options` lists. Send only fields the answers call for: leave unused fields out entirely (no `null` or empty lists). Always add `companyMatchMode: "all"` and `companyKeywordMode: "broad"`.
5. **Count first (no lead charge):** run the input with `countOnly: true`. If the pool is smaller than the request, tell the user and offer to widen the segment. A count of 0 means the filters are too narrow or a value is misspelled: check it with `info --find` before suggesting what to loosen.
6. **Test (only for a new niche, new segment or new actor):** `totalResults: 10`, `dontSaveProgress: true`. Run `export` and confirm the 4 required fields are filled and the leads match the niche. Skip this for a repeat segment that has already been tested.
7. **Full run (paid, approved):** set `totalResults` to N and **leave saved progress on**, so the next batch of the same segment continues where this one stopped.
   `py execution/apify_run.py run <actor> --input <file> --max-items <N> --max-charge <approved $>`
8. **If a run doesn't succeed,** or returns one "message" row: the script exits non-zero or prints a WARNING. Read the message and the console link. Fix and retry once (with approval if paid), then try the fallback actor.
9. **Export:**
   ```
   py execution/apify_run.py export <raw json> --actor <id> --niche "<niche>" --segment "<segment>" \
     --input .tmp/apify/inputs/<name>.json --tab-by <State|City|...> --cost <actual $> --run-ids <id> \
     --out .tmp/apify/batch_<niche>
   ```
   This maps columns, removes duplicates (by email, and by person + company), drops incomplete rows, flags off-niche leads (reason printed), stamps "Scraped At", records every filter from the input, and writes a batch file. Show the user the flagged list in the report.
10. **Push to the Sheet:** `py execution/google_sheets.py push .tmp/apify/batch_<niche>.json`. It inserts the batch at the top of All Leads and each filter tab (one empty row above the older batches), skips emails already in the Sheet, and logs the batch in Scrape Info. It creates the niche Sheet, tabs and folder if they don't exist yet.
11. **Verify:** open the printed Sheet link. Check that the new rows are on top, the empty separator row is there, the tab counts match the push output, and the Scrape Info row lists the filters.
12. **Clean up:** `py execution/apify_run.py cleanup` deletes everything in `.tmp/apify/`. Nothing about leads stays on disk.
13. **Report:** Sheet link, leads delivered, flagged off-niche (with reasons), rows dropped (and why), actual cost (`check` before/after), month-to-date vs 4,000 (`google_sheets.py status`), credit left.
    Also flag result counts that look off: delivered far below requested (a narrow pool or many dropped rows; say which), or raw rows exactly equal to the request (more leads are available for the next batch).
14. **Record Learnings** for anything new.

## Scripts used
- `execution/apify_run.py`:
  - `check`, `search`, `info [--options] [--find <word>]` (free).
  - `run` (paid; `--max-items` and `--max-charge` required).
  - `fetch` (re-download a dataset by ID).
  - `export` (raw JSON → clean batch file).
  - `cleanup` (deletes `.tmp/apify/`).
- `execution/niche_rules.json`: off-niche flag patterns and suggested exclusions per niche. When the Off-Niche tab shows a pattern is wrong (flags good leads or misses bad ones), propose an edit, get an OK, and log it in Learnings.
- `execution/google_sheets.py`:
  - `auth` (one-time Google sign-in; uses `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` from `.env`; setup steps in the file header).
  - `push` (batch → top of the niche Sheet).
  - `status` (month-to-date per niche).

## Outputs
- The niche's Google Sheet in `Apify Leads`, with the new batch on top of All Leads and each filter tab, plus a Scrape Info log row.
- A short report in chat.
- Nothing left on disk: `.tmp/apify/` is emptied after every push. `sheets.json` holds only Sheet IDs.

## Defaults
- Actor: `pipelinelabs/leads-finder-with-emails-apollo-lusha-zoominfo` ($2/1,000 leads, every lead has an email, start fee near zero; no free-plan lead cap).
- Suggested in intake (the user must still confirm): 1–50 employees, owner-level titles, verified emails only, tabs by State. **Location has no default. Always ask.**
- Batch 1,000 (or the whole pool if smaller). Month target 4,000. $5 free credit ≈ 2,400 leads/month at current price.
- `--max-charge` = leads × $0.002 + 10% margin. **`--max-charge` is the real safety cap.** Some actors ignore `--max-items`.
- No paid add-ons. Don't keep or name datasets on Apify.

## Needs approval
- Every paid run (test, full, retry), and raising any cap.
- Widening a segment (bigger companies, unverified emails, other countries).
- Switching actors.
- Pushing a batch to its niche Sheet (and creating that Sheet/folder the first time) is approved as part of a batch the user approved. Any other Drive/Sheets change, such as deleting rows, renaming or restructuring, needs a separate OK.
- Creating schedules, webhooks, saved tasks or named datasets on Apify.
- Any outreach or upload to a cold-email platform. This directive never sends anything.

## Examples
- **Good:** "Interior design, US, Texas and Florida, all cities, 1–50 employees, owners, verified, 1,000, tabs by State." → `info` OK → count → summary + yes → full run, `--max-charge 2.20` → export `--tab-by State` → push to `Apify, Interior Design` (new rows on top of All Leads, Texas and Florida tabs, an empty row above the older batches, Scrape Info logged) → verify → cleanup → report.
- **Unclear (ask):** "Do 1,000 med spas." → niche is known, but location isn't. Ask country/state/city and the rest of the intake before anything runs.
- **Bad (refuse or question):** "Grab personal emails of everyone who follows these studios on Instagram and DM them." → personal data plus automated messaging. Refuse the messaging. Steer back to business owner contacts.
- **Bad (question):** "Run 5,000 med spa leads now." → the pool is ~260 and $5 only covers ~2,400 leads. Explain both, offer to widen the segment, and get a yes on the cost.
- **Unclear (ask):** "Get me some leads." → run the intake questions.

## Done when
- The run status is SUCCEEDED and no WARNING message row appeared.
- The batch is on top of the niche Sheet's lead tabs with one empty row above the older batches. The counts match the push output, and Scrape Info has the batch's row with every filter, counts and cost.
- Every row has First Name, Last Name, Email and Website.
- Dropped rows, actual cost and month-to-date total are reported, and cost is within the approved cap.
- `.tmp/apify/` is empty.
- Learnings are updated if anything new came up.

## Learnings

### 2026-12-07 – Lead actors use pay-per-event pricing with expensive add-ons
- What broke: Nothing. Found while building the integration.
- Cause: Most lead actors now charge per event. Add-ons (e.g. Google Maps lead enrichment) cost $100/1,000.
- Fix: `info` and `search` print every event price. Runs require `--max-charge`.
- Rule going forward: Quote main event + add-ons. Leave add-ons off.

### 2026-12-07 – `python` is not available on this machine
- What broke: `python` opens the Microsoft Store alias.
- Cause: Python 3.13 is only installed through the `py` launcher.
- Fix / rule going forward: Use `py execution/apify_run.py ...`.

### 2026-12-07 – peakydev limits free Apify users to 100 leads per month
- What broke: The first sample used the whole allowance. Later runs "SUCCEEDED" but returned one row: "You've exceeded your monthly run limit of 100 leads for Free Apify users".
- Cause: Free-plan cap built into `peakydev/leads-scraper-ppe`. It also requires `totalResults >= 100` and `maxPerCompany >= 10`, and it ignored `--max-items 10`. Only `--max-charge` stopped it ($0.05).
- Fix: Switched to `pipelinelabs/leads-finder-with-emails-apollo-lusha-zoominfo` (no free-plan cap, 50k/run, $2/1,000, `totalResults` min 1). `summarize` now warns when a run returns a "message" row.
- Rule going forward: Before choosing an actor, search its readme for "free" limits. Never trust `--max-items` alone.

### 2026-12-07 – Test results for the three niches (pipelinelabs)
- What happened: 10-lead samples for Med Spa, PT, Pilates (excluding PT) and Interior Design all came back 10/10 with First Name, Last Name, Email (all "deliverable") and Website. Titles were owners/founders/principals at real niche businesses. One duplicate person appeared, which `export` removes.
- Rule going forward: For these segments, skip new tests and go straight to count → full run. Re-test only when the segment or actor changes.
- Fallback actors if pipelinelabs breaks: `microworlds/leads-finder` ($3/1,000 on free plan, only ~60% of leads have emails, rating 2.9). `b2bsearch/b2b-leads-finder` (free plan capped at 25 results per API run and 500/month, so effectively paid-plan only).

### 2026-12-07 – 90-lead samples: complete data, but some off-niche companies
- What happened: Personal Training and Interior Design, 90 leads each (`customOffset: 10` correctly skipped the first 10). 90/90 had all 4 required fields, and all emails were deliverable/verified. A few repeated people (2 in Personal Training, 1 in Interior Design) are removed by `export`.
- Problem: Broad keyword matching pulls in off-niche companies. Personal Training: about 10/90 were fitness apps or brands (ladderapp, myswimpro, tracksmith). Interior Design: about 8/90 were furniture makers or tech, plus architecture firms. The title "president" also matches "vice president". 6 Personal Training leads had no state.
- Rule going forward: In intake, ask whether to exclude off-niche words (app, software, apparel, furniture) and the "vice president" title. Never add these exclusions without asking.
- Process mistake: I started this run with filters copied from the earlier test instead of asking each filter question. Always ask every filter question, even for small follow-up runs.

### 2026-12-07 – Ideas taken from the "scrape-leads" skill (code_crafter/leads-finder)
- What happened: Reviewed a third-party lead-scraping skill. It used another actor at the same price, saved leads to local CSV, asked for the token in chat and had no spend cap, so it was not installed.
- Kept: industry exclusions (pipelinelabs already has `companyIndustryExcludes`, 93 fixed names) and `seniorityExcludes: ["vp"]`, now in `suggested_exclusions`; `info --find` to look up exact filter values; "send only the fields asked for"; using filters the user states in the current message as answers; the list of other optional filters; flagging odd result counts in the report; count-of-0 and error-code troubleshooting (in `apify_reference.md`).
- Rule going forward: Look up every filter value with `info --find` before building the input. Offer industry exclusions in intake, with the warning that they can drop real niche businesses. If pipelinelabs breaks, `code_crafter/leads-finder` (~$0.002/lead + $0.02/run) is a fallback candidate: run `info --options` and a 10-lead test first, with approval.
