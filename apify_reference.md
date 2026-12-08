# Apify Reference (condensed from the tutorial transcripts)

Background knowledge for `directives/scrape_leads_apify.md`. Sources: `Full-Transcript`, `Concised-Transcript`, plus facts checked against the live Apify API on 2026-12-07 (marked **verified**). Prices and limits change, so confirm them with `py execution/apify_run.py info <actor>` before quoting.

## Core concepts
- **Actor:** a serverless program (usually a scraper) that runs in Apify's cloud. Built by Apify (`apify/...`) or by third parties (`compass/...`, `clockworks/...`).
- **Run (a "task" in the tutorial):** one execution of an actor with a specific input. In Apify's UI, a *saved task* is a stored input configuration you can rerun.
- **Dataset:** where a run's results go. Each run gets a `defaultDatasetId`. Results can be exported as JSON, CSV, Excel or HTML.

## Choosing an actor
1. Define exactly what data you need first (niche, location, fields).
2. Search the Store before considering custom code. Try several phrasings (e.g. "google maps scraper" and "google maps leads").
3. Compare 2–3 candidates on:
   - **Monthly users**: ~100+ is a rough heuristic for "proven", not a guarantee.
   - **Rating** and number of reviews.
   - **30-day success rate** (**verified**: available as `publicActorRunStats30Days`; `info` shows it).
   - **Maintainer**: Apify or an established company is usually safer.
   - **Pricing model** and add-on costs.
   - **Input fields** and **output fields**, from the docs and a test run.
4. Always test before production use.

## Pricing (don't assume similar actors cost the same)
- **Pay per result:** a price per 1,000 results. Easy to estimate cost per lead.
- **Pay per event** (**verified**: now the most common model for lead actors): a main event (e.g. "place scraped") plus **paid add-ons** that can cost far more than the main event. Example: `compass/crawler-google-places` charges $4/1,000 places, but business-lead enrichment, email verification and social enrichment are each **$100/1,000**. Turn add-ons on only when needed. Some actors set a minimum `maxTotalChargeUsd` (e.g. $0.50).
- **Rental:** a monthly fee to use the actor, plus platform usage.
- **Platform usage:** compute units (memory × runtime), data transfer, proxy, storage. Heavier sites need more memory (256 MB for Instagram, 1 GB for Google Maps, 4 GB for Indeed in the demo), so they cost more.
- **Proxy:** usually built into actors. Datacenter is cheapest and least trusted. Residential is ~$10/GB (per transcript) and adds up fast. SERP proxy is ~$3/1,000 searches.
- The tutorial mentions $5/month in free credit. Check the current plan with `check`.
- A low advertised actor price is never the whole cost. Count add-ons, proxy, enrichment, and other APIs separately.
- **Spending protection:** set a monthly usage limit and notifications in Console > Billing > Limits. Use `--max-items` and `--max-charge` on every run.

## Inputs
- Every actor's input is JSON. The Console's manual form is just a UI over that JSON.
- **Never invent input field names.** Get them from `info` (it reads the actor's input schema) or the actor's docs.
- **Location matters.** In the tutorial, Indeed returned nothing with only a search term and worked after adding a location. Check whether the actor needs a country, city, coordinates, radius, location ID or start URL. Google Maps (`compass/crawler-google-places`) takes **one location per run**.
- Use the actor's own filters (category, min rating, has-website, date range, language, max results) to avoid paying for data you will throw away. Filters can be paid add-ons too.
- Put a result limit in the input itself (e.g. `maxCrawledPlacesPerSearch`) **and** pass `--max-items`.

## Outputs
- The Console's default view is a **summary**. **"All fields"** often has twice as much data (nested author/profile info, descriptions, images, extra metadata). Check all fields before concluding a field is missing.
- Output is often **nested** (objects and arrays). Inspect the saved JSON before mapping fields. `export` maps each actor's fields to the Sheet columns (`MAPPINGS` in `execution/apify_run.py`).
- Google Maps gives name, category, address, city/state, phone, website, rating (`totalScore`), `reviewsCount` and a Maps URL. The phone is usually the main line, not a decision-maker.

## Run lifecycle (start ≠ finished ≠ results)
1. **Start:** submits the job and returns a run id.
2. **Wait:** poll until status is SUCCEEDED, FAILED, TIMED-OUT or ABORTED.
3. **Retrieve:** fetch items from that run's `defaultDatasetId`. In production, never use a hard-coded dataset ID. That is only for testing.
- Handle failed runs, timeouts, empty datasets, missing fields and incomplete records. Never assume success.

## Storage
- **Datasets:** structured results. **Unnamed datasets are deleted after 7 days.** Our script downloads results right away, pushes them to Google Sheets, then deletes the local copy. Name a dataset in the Console only if it must stay on Apify (that costs storage).
- **Key-value stores:** run input, metadata, screenshots, session state.
- **Request queues:** URL queues used by crawlers (e.g. Website Content Crawler follows links page to page).

## Integrations, webhooks, schedules
- **API token:** Console > Settings > API & Integrations. It lives in `.env` as `APIFY_API_TOKEN`.
- **Webhook events:** run created / succeeded / failed / timed out / aborted, sent to any URL (n8n, Make, Zapier, your own server). Native integrations also exist (email, Google Drive, Slack, GitHub issues).
- In n8n or Make: trigger on "actor run succeeded", then get dataset items using the run's `defaultDatasetId`.
- **Schedules:** cron-style (hourly/daily/weekly…) with a time zone, running an actor or saved task. Example: a weekly re-scrape to catch new businesses. Creating schedules or webhooks changes the live account, so it needs approval.

## Lead-gen pipeline (from the tutorial's restaurant example)
1. Scrape businesses (Google Maps) by category + location.
2. Qualify with filters: has a website, rating below or above a threshold, minimum review count.
3. Enrich: find emails from the website domain (the tutorial used Anymailfinder; expect ~30–50% hit rate). Skip Facebook-page "websites". Enrichment is a separate, separately priced stage.
4. Personalize outreach (AI) using category, neighborhood (not the full street address) and description.
5. Draft, not send. Sending always needs approval.
Keep scraping, enrichment, qualification and outreach as separate stages.

## Custom actors (last resort)
Use one only when no Store actor supports the site or fields, browser interaction is required, or existing actors keep failing. Apify's IDE supports JavaScript/TypeScript/Python templates (Axios + Cheerio for simple pages; Crawlee + Puppeteer/Playwright for browser automation). Building one needs the user's approval.

## Docs and troubleshooting
- Apify docs: https://docs.apify.com. API reference: https://docs.apify.com/api/v2.
- Web Scraping Academy: https://docs.apify.com/academy.
- Each actor's Store page (readme, input/output, changelog, issues).
- **Quick fixes:**
  - **401:** the token is wrong or expired. Make a new one in Console → Settings → Integrations, and the user puts it in `.env`.
  - **402:** out of credit. Wait for the monthly reset, or the user adds a payment method.
  - **0 results:** filters are too narrow or a value is misspelled. Check with `info --find`, then loosen one filter at a time.
  - **Results exactly equal the requested count:** there are more leads available.
  - **Off-niche results:** keyword matching is loose. Add keyword, industry or title exclusions; don't just widen.
- Avoid Apify's `run-sync-get-dataset-items` endpoint for big runs. It waits about 5 minutes at most, so a 1,000-lead run can time out. `apify_run.py` starts the run and polls instead.
- Being able to scrape something doesn't make every use of it permitted. Check the site's terms, privacy rules and outreach laws.
