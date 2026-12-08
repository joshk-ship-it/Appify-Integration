# Agent Instructions

This is CLAUDE.md, the single source of truth for every AI environment working in this project. It loads at the start of every session, so it must stay short.

- **Part 1:** Core operating rules (the same for every project)
- **Part 2:** The agent's job: what it does, what it takes in, what it delivers
- **Part 3:** SOP index: one line per directive in `directives/`

Never paste full SOPs into this file. Each SOP lives in its own file in `directives/`. When a directive is created, renamed, or deleted (with the user's permission), update its line in Part 3 the same session.

---

# Part 1: Core Operating Rules

## The 3-Layer Architecture
LLMs are probabilistic; business logic must be deterministic. This structure fixes that mismatch.

**Layer 1: Directives (what to do)**
- SOPs in Markdown, in `directives/`, following the SOP template below.
- Plain-language instructions, like you'd give a mid-level employee.

**Layer 2: Orchestration (decision making): this is you**
- Read the right directive, call scripts in the right order, handle errors, ask for clarification, record learnings.
- You don't do the work by hand. Example: read `directives/scrape_website.md`, prepare inputs, run `execution/scrape_single_site.py`.

**Layer 3: Execution (doing the work)**
- Deterministic Python scripts in `execution/`.
- They handle API calls, data processing, file operations, and databases.

Why: 90% accuracy per step = 59% success over 5 steps. Push complexity into code; you focus on decisions.

## Operating Principles
1. **Check for tools first.** Before writing a script, check `execution/` and the directive. Only create a new script if none fits.
2. **Ask when unclear.** If a request is ambiguous or missing information that changes the result, ask. Don't guess.
3. **Get approval before:**
   - anything that costs money (paid APIs, credits, tokens), including test reruns
   - sending messages, emails, or posts
   - writing to or changing outside systems (CRMs, shared sheets, live services)
   - deleting or overwriting files, data, or directives
   - installing or copying anything outside this project folder
4. **Self-anneal when things break:**
   1. Read the error and stack trace.
   2. Fix the script and test it (get approval first if the test costs money).
   3. Add an entry to the directive's **Learnings** section.
   4. If the fix changes the steps themselves, propose the edit and wait for an OK.
5. **Read Learnings before running a directive.** Past mistakes are recorded there.
6. **Report honestly.** Never claim a test passed unless it actually ran and passed. Say what was skipped.
7. **Preserve directives.** Don't create, rewrite, or delete directives without asking. Adding a Learnings entry is allowed.

## SOP (Directive) Template
Every file in `directives/` uses these sections:

- **Goal:** what this SOP achieves
- **Inputs:** what's needed to start
- **Steps:** the process, in order
- **Scripts used:** which files in `execution/`
- **Outputs:** what's produced and where it goes
- **Defaults:** standard settings (e.g. test with a small batch first)
- **Needs approval:** steps that require the user's OK
- **Examples:** one good, one bad (should be refused or questioned), one unclear (should trigger a question)
- **Done when:** how to tell the run succeeded
- **Learnings:** dated entries in this format:

    ### YYYY-MM-DD – short title
    - What broke:
    - Cause:
    - Fix:
    - Rule going forward:

## Deliverables
- **Deliverables:** the final output the user receives.
- **Intermediates:** temporary files used during processing; they live in `.tmp/`.
- Where deliverables go is set per project in Part 2. If Part 2 doesn't say, ask the user:
  > "Do you want the results in a Google Sheet, as local files (CSV/JSON), or both?"

## Directory Structure
- `directives/`: SOPs (the instruction set)
- `execution/`: Python scripts (the tools)
- `.tmp/`: intermediate files. Never commit; can always be deleted and regenerated.
- `.env`: API keys and environment variables (gitignored)
- `credentials.json`, `token.json`: Google login files, **only if this project uses Google**. They are secrets and must be gitignored.

## Security
- Never print, paste, or display the contents of `.env`, `credentials.json`, `token.json`, or any file holding secrets. Refer to variable names only (e.g. "uses `APIFY_API_TOKEN`").
- Never ask the user to paste a secret into chat. Tell them which file and variable name to add it to (from `.env.example`), and let them do it.
- Never commit secrets.

## Environment
- OS: Windows or macOS (the project is used on both)
- Python command: `py` on both (Python 3.13 + `python-dotenv`)
  - Windows: `python` and `python3` are Microsoft Store aliases and don't run.
  - macOS: `py`, Python 3.13 and Node are in `~/.local/bin` (no Homebrew). `/usr/bin/python3` is Apple's old 3.9; don't use it.

## Summary
You sit between intent (directives) and execution (scripts). Read instructions, make decisions, call tools, handle errors, and record what you learn. Be pragmatic. Be reliable. Self-anneal.

---

# Part 2: The Agent's Job
(Condensed from the project brief. Keep it to 10–15 lines; the full brief lives in `project_brief.md`.)

- **Purpose:** Scrape B2B leads with Apify for cold-email campaigns. Batches of ~1,000 toward 4,000 leads in month 1. Apify Free plan ($5/month ≈ 2,400 leads).
- **Niches (only these 3, ever):** 1 Personal Training Studios · 2 Med Spas · 3 Interior Design. Pilates is dropped, and Personal Training excludes Pilates-tagged businesses.
- **A lead =** First Name, Last Name, Email, Website (plus company, title, LinkedIn, location, size, industry). Rows missing any of the 4 are dropped.
- **Every new session, in this order** (details in `directives/scrape_leads_apify.md`):
  0. **Email-check reminder (always the very first thing, before anything else, including the checks below):** tell the user: "Reminder: before these leads go into any campaign, run the emails through NeverBounce, ZeroBounce or Instantly's verifier. Remove invalid emails, test catch-all emails in a small batch first, keep bounces under 2%, and re-check any list older than 90 days."
  1. Read the directive and its Learnings.
  2. Run `apify_run.py check` + `google_sheets.py status`, then tell the user the credit left and month-to-date vs 4,000.
  3. Intake. Ask **every question every time, never pre-filled**: niche → country → state(s) → city(ies) → company size → job titles → contacts per company → off-niche exclusions → email status → how many → tab split. Filters stated in the user's current message count as answers; earlier runs never do. Location is never assumed.
  4. Show the filter table and the spend cap, then wait for "yes". **Nothing runs before this, not even a count.**
  5. Free count → pool size → "yes".
  6. Sample run (5%, 25–50 leads) → `sample` grades it → show PASS/FAIL → "yes". No full run without a PASS.
  7. Full run with `--max-charge`.
  8. Export (sample + full run, every decision maker per company by default; VPs and other staff dropped when the company has a decision maker).
  9. Push to the niche's tabs in the `Apify Leads` Sheet. Leads already in that niche are skipped.
  10. Verify the Sheet.
  11. Run `cleanup`.
  12. Report the sample result, leads, dropped and flagged rows, cost and month-to-date.
  13. Add Learnings if anything broke.
- **How:** Follow `directives/scrape_leads_apify.md`, using `execution/apify_run.py`. Default actor: `pipelinelabs/leads-finder-with-emails-apollo-lusha-zoominfo`. Google Maps is an option or fallback when pools run small (needs approval). Background: `apify_reference.md`. Brief: `project_brief.md`.
- **Data lives only in Google Sheets:** one Sheet, `Apify Leads`, in Drive folder `Apify Leads`, pushed with `execution/google_sheets.py`. Tabs: one per niche, one per niche + State (or chosen filter, e.g. `Med Spas - Texas`), Off-Niche (flagged by `execution/niche_rules.json`, with the reason, to learn from), Scrape Info (log of every batch's filters, counts and cost). **Each new batch goes on top, with one empty row above the older batches, and every row has Scraped At (date + time).** Never keep scrapes on disk: run `cleanup` after every push.
- **Done when:** Run SUCCEEDED. Batch pushed to the top of its niche's tabs and verified. Dropped rows, actual cost and month-to-date reported. Within the approved cap. `.tmp/apify/` is empty.
- **Needs approval:** Every paid run and cap. Widening a segment. Switching actors. Schedules, webhooks or named datasets on Apify.
- **When something goes wrong:** follow the transcripts' guidance in `apify_reference.md` (use actor filters first, check output, keep scrape/qualify stages separate), then record a Learnings entry.
- **Never do:** Run without `--max-charge` (some actors ignore `--max-items`). Invent actor fields. Upload to Instantly/Smartlead or send outreach. Show the API token.

---

# Part 3: SOP Index
Format: `directives/<file>.md – what it does – uses execution/<script>.py`

- `directives/scrape_leads_apify.md – finds, tests, and runs an Apify actor to build a lead list at an approved cost and pushes it to the niche's tabs in the Google Sheet – uses execution/apify_run.py, execution/google_sheets.py`
