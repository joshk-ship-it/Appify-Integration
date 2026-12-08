# Project Brief: Apify Lead Scraping Agent

The full brief. CLAUDE.md Part 2 is the 10–15 line summary. The step-by-step process is `directives/scrape_leads_apify.md`.
Sources: the user's requirements, the Apify tutorial transcripts (`Full-Transcript`, `Concised-Transcript`), and the cold-email course notes on lead scraping. Last updated 2026-12-08.

---

## 1. Goal
- **Problem:** Finding owner-level B2B leads (name + email) by hand is slow and expensive.
- **Who experiences it:** The user, who runs cold-email campaigns.
- **Desired outcome:** The user picks a niche and filters. The agent pulls verified leads from Apify at an approved cost and stacks them into one Google Sheet (`Apify Leads`), with a tab per niche.
- **Why this is useful:** About $2 per 1,000 leads instead of hours of manual work. Every batch is traceable (date, filters, cost).
- **Current process:** This project. The first test batches were scraped on 2026-12-07.

## 2. Finished Product
- **Type:** Agent workflow: Claude Code + one directive + two stdlib-only Python scripts.
- **Intended user:** The project owner.
- **Where it runs:** Locally on Windows or macOS in this folder. Data goes to Google Drive.
- **Niches (only these 3, ever):** Personal Training Studios · Med Spas · Interior Design. Pilates was dropped on 2026-12-07, and Personal Training excludes Pilates-tagged businesses.
- **A lead =** First Name, Last Name, Email, Website (required) + company name, job title, LinkedIn, city, state, country, company size, industry, email status.
- **Volume:** Batches of ~1,000. Target 4,000 in month 1 (the free plan covers ≈2,400/month).
- **Deliverable destination:** Google Sheets only. Nothing is kept on disk.
- **Sheet layout:** One Sheet for all three niches, `Apify Leads`, in Drive folder `Apify Leads` (changed from one Sheet per niche on 2026-12-08). Tabs:
  1. One tab per niche: `Personal Training Studios` · `Med Spas` · `Interior Design`.
  2. One tab per niche + State (or the chosen split), e.g. `Med Spas - Texas`.
  3. Off-Niche, shared by all niches (flagged leads + Niche + Flag Reason, to learn from).
  4. Scrape Info, shared by all niches (one row per batch: date/time, niche, every filter, counts, cost, run IDs).

  New batches go **on top**, with **one empty row** between batches. Every lead has a **Scraped At** date + time.
- **How it will be used:** Lead lists for cold email. Later stages are separate: AI icebreaker in the Personalization column, upload to Instantly/Smartlead.

## 3. Features and Priorities
- **Must have (built):**
  - Apify connection.
  - Actor health/pricing check.
  - Cost-capped runs (`--max-charge`).
  - Count-only pool sizing.
  - Export with dedupe, incomplete-row drop and off-niche flagging.
  - Google Sheets push (stacking, tabs, Scrape Info log).
  - Month-to-date status.
  - Local cleanup.
- **Built 2026-12-08:** Sample run before every full run. Every decision maker per company (founder, co-founder, CEO, owner, president, principal, medical director); non-decision-makers dropped when the company has one.
- **Should have (later):** Email re-verification before sending (required before any upload). Tuning `niche_rules.json` from the Off-Niche tab.
- **Optional (later):** AI icebreakers per lead. Apify schedules. n8n/Make webhooks.
- **Avoid:** Custom scrapers when a Store actor works. Paid add-ons. Any automatic outreach.

## 4. Examples and References
- **Docs:** `apify_reference.md` (condensed transcript knowledge), `Full-Transcript`, `Concised-Transcript`, https://docs.apify.com, Apify Web Scraping Academy.
- **Implementation:** `execution/apify_run.py`, `execution/google_sheets.py`, `execution/niche_rules.json`.
- **Actor:** `pipelinelabs/leads-finder-with-emails-apollo-lusha-zoominfo` ($2/1,000, every lead has an email, no free-plan cap). Chosen after testing. `peakydev/leads-scraper-ppe` caps free users at 100 leads/month.
- **Example input:** "Interior Design, US, Texas + Florida, all cities, 1–50 employees, owners/principals, exclude furniture/lighting/VPs, verified, 1,000, tabs by State."
- **Expected output:** About 1,000 rows pushed to the top of the `Interior Design`, `Interior Design - Texas` and `Interior Design - Florida` tabs in `Apify Leads`, flagged rows in Off-Niche, and one Scrape Info row with every filter and the cost.
- **Test results (2026-12-07):**
  - 30/30 leads (10 per niche) and 180/180 leads (90 PT + 90 ID) had all 4 required fields, with deliverable emails.
  - About 5–12% were off-niche (apps, furniture makers, vice presidents). These are now flagged into the Off-Niche tab.
- **Conflicts flagged:**
  - The course suggests one Sheet per batch named "Source, Segment, Date". The user chose one growing Sheet with a tab per niche instead, with the date in Scraped At and the filters in Scrape Info.
  - The tutorial describes "pay per result". Lead actors now charge per event.

## 5. AI Instructions and Examples
Not applicable to scraping. The scrape is deterministic. AI icebreakers are a later stage.

## 6. Design and Workflow
- **Trigger:** A new Claude Code session, or the user asking for leads.
- **Steps:**
  1. `check` + `status` (credit and month-to-date).
  2. Intake questions, every time: niche → country → state → city → company size → job titles → contacts per company → off-niche exclusions → email status → how many → tab split.
  3. Filter table → user "yes".
  4. Actor health check.
  5. Build input.
  6. Count (free) → pool size → "yes".
  7. Sample run (5% of the batch, 25–50 leads) → graded PASS/FAIL → final "yes".
  8. Full run with a `--max-charge` cap.
  9. Export (merge sample + full, dedupe, drop incomplete, decision makers per company, flag off-niche).
  10. Push to the niche's tabs in the `Apify Leads` Sheet.
  11. Verify.
  12. Cleanup.
  13. Report.
  14. Learnings.
- **Branches:**
  - **Pool smaller than requested:** offer to widen (needs a yes).
  - **Run fails or returns a "message" row:** fix and retry once, then use the fallback actor.
  - **Sample fails:** fix the filters and re-sample (with approval). Two fails → stop and discuss.
  - **Pool too small:** offer Google Maps as a source (it lacks owner names, so it needs a name step).
  - **New actor:** do a 10–20 lead test first.
- **Human approval points:** Filters before any run. Spend before any paid run. Any change to rules, actors or segment widening.
- **Error handling:**
  - Scripts exit non-zero with a clear message.
  - Partial data is kept until it's pushed.
  - Fixes are recorded in Learnings.
  - For problems, follow the transcripts' guidance in `apify_reference.md`: actor filters first, check the output, keep stages separate.

## 7. Constraints and Preferences
**Hard constraints**
- **Required tools:** Apify REST API v2, Google Sheets + Drive APIs (OAuth Desktop client), Python 3.13 via `py`.
- **Budget:** Apify Free plan, $5/month credit ≈ 2,400 leads at $2/1,000. Every paid run needs approval and a `--max-charge` cap (leads × $0.002 + 10%).
- **Secrets (in `.env`, never shown):** `APIFY_API_TOKEN`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`. `token.json` is created by the Google sign-in. All are gitignored.
- **Privacy:** Business owner contact data only. Check terms and laws (CAN-SPAM, GDPR) before outreach. No personal social-media data.
- **Non-negotiables:**
  - Never invent actor fields; look them up with `info --options`.
  - Never assume a filter, especially location.
  - Never keep lead data on disk after the push.

**Preferences**
- Store actors over custom code. Established actors (≥ ~100 monthly users, high 30-day success rate).
- Simple: two scripts, one rules file, one directive.

## 8. Definition of Done (per batch)
- The run status is SUCCEEDED, with no "message" row.
- The batch is on top of the niche's lead tabs in `Apify Leads` with one empty row above the older batches, and flagged rows are in Off-Niche.
- The Scrape Info row has date/time, every filter, counts and cost.
- Every delivered row has First Name, Last Name, Email and Website.
- Cost is within the approved cap and reported with month-to-date.
- `.tmp/apify/` is empty.

## 9. Failure Conditions
- **Unacceptable:**
  - Running anything before the user has seen and approved the filters.
  - Spending without approval.
  - Off-niche or incomplete leads in a niche tab.
  - Leaking secrets.
  - Lead files left on disk.
- **Edge cases:**
  - Actor plan limits that return a fake "message" row.
  - Actors that ignore `--max-items`.
  - "president" matching "vice president".
  - Leads with no state (they go to an "Unknown" tab).
  - The same person with two emails.
  - Small pools (Med Spas ≈ 260 nationwide at owner level).
- **When information is missing:** Ask. Location has no default.
- **When a step fails:** Read the error. Fix the script or input. Retry once (with approval if paid). Use the fallback actor. Record it in Learnings.
- **Approval needed (in addition to CLAUDE.md Part 1):**
  - Every paid run.
  - Raising caps.
  - Widening a segment.
  - Switching actors.
  - Editing `niche_rules.json`.
  - Any Drive/Sheets change other than pushing an approved batch.
  - Schedules or webhooks.
  - Any outreach.
