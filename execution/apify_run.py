"""
Apify API integration for lead scraping.

Talks to the Apify REST API (https://docs.apify.com/api/v2) using only the Python
standard library, plus python-dotenv if it is installed. Nothing else to install.

Commands (the free ones first):
  check                         Verify APIFY_API_TOKEN; show account and usage. Free.
  search  <terms>               Search the Apify Store and rank actors by reliability. Free.
  info    <actor>               Pricing, users, success rate, and the real input fields. Free.
  run     <actor> --input FILE --max-items N --max-charge USD
                                Run an actor (COSTS MONEY), wait, download results.
  fetch   <dataset_id>          Download items from an existing dataset. No actor cost.
  export  <raw json...> --actor A --niche N --input RUN_INPUT --out PATH [--tab-by State]
                                Clean batch (mapped columns, deduped, incomplete rows dropped, filters
                                recorded) for: py execution/google_sheets.py push <batch.json>
  sample  <raw json...> --actor A --niche N --input RUN_INPUT
                                Grade a sample run (complete, off-niche, filters matched) -> PASS/FAIL. Free.
  sample  --size-for N          How many leads to sample before a run of N (5%, min 25, max 50).
  cleanup                       Delete everything in .tmp/apify/ (lead data lives only in Sheets).

Actor ids look like "pipelinelabs/leads-finder-with-emails-apollo-lusha-zoominfo" ("~" form also works).
Raw results are saved to .tmp/apify/ (deleted by `cleanup` after the batch is pushed to Google Sheets).
Off-niche flag rules per niche live in execution/niche_rules.json.

Typical batch (see directives/scrape_leads_apify.md):
  py execution/apify_run.py check
  py execution/apify_run.py info pipelinelabs/leads-finder-with-emails-apollo-lusha-zoominfo
  py execution/apify_run.py run pipelinelabs/leads-finder-with-emails-apollo-lusha-zoominfo       --input .tmp/apify/inputs/<name>.json --max-items 1000 --max-charge 2.20
  py execution/apify_run.py export .tmp/apify/<raw>.json --actor <actor> --niche "Med Spas"       --input .tmp/apify/inputs/<name>.json --out .tmp/apify/batch_med_spas
  py execution/google_sheets.py push .tmp/apify/batch_med_spas.json
  py execution/apify_run.py cleanup
"""

import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

API = "https://api.apify.com/v2"
ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / ".tmp" / "apify"
TERMINAL = {"SUCCEEDED", "FAILED", "TIMED-OUT", "ABORTED"}
LEAD_FIELDS = ["title", "name", "website", "phone", "email", "emails", "address", "city", "categoryName"]

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


# ---------------------------------------------------------------- helpers

def load_token(required=True):
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    token = os.environ.get("APIFY_API_TOKEN", "").strip()
    if required and not token:
        sys.exit("ERROR: APIFY_API_TOKEN is not set. Copy .env.example to .env and add your token "
                 "(Apify Console > Settings > API & Integrations).")
    return token or None


def api(method, path, token=None, params=None, body=None, timeout=90):
    """Call the Apify API. The token goes in a header, never in the URL or in error text."""
    url = API + path
    if params:
        clean = {k: v for k, v in params.items() if v is not None}
        if clean:
            url += "?" + urllib.parse.urlencode(clean)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:500]
        sys.exit(f"ERROR: Apify API {method} {path} returned HTTP {e.code}: {detail}")
    except urllib.error.URLError as e:
        sys.exit(f"ERROR: could not reach the Apify API: {e.reason}")
    return json.loads(raw) if raw else None


def norm_actor(actor):
    return actor.strip().replace("/", "~")


def describe_pricing(p):
    if not p:
        return "unknown (check the Store page)"
    model = p.get("pricingModel")
    if model == "PRICE_PER_DATASET_ITEM":
        unit = p.get("pricePerUnitUsd")
        return f"pay per result: ${unit * 1000:.2f} per 1,000" if unit is not None else "pay per result"
    if model == "FLAT_PRICE_PER_MONTH":
        return f"rental: ${p.get('pricePerUnitUsd')}/month (+ platform usage)"
    if model == "PAY_PER_EVENT":
        events = (p.get("pricingPerEvent") or {}).get("actorChargeEvents") or {}
        parts = []
        for key, ev in events.items():
            tiers = ev.get("eventTieredPricingUsd") or {}
            price = (tiers.get("FREE") or {}).get("tieredEventPriceUsd", ev.get("eventPriceUsd"))
            if price is not None:
                tag = " (main)" if ev.get("isPrimaryEvent") else ""
                parts.append(f"{ev.get('eventTitle', key)}{tag}: ${price * 1000:.2f}/1,000")
        return "pay per event: " + ("; ".join(parts) if parts else "see Store page")
    if model == "FREE":
        return "free actor (you pay platform usage: compute, proxy, storage)"
    return str(model)


def success_rate(stats):
    runs = (stats or {}).get("publicActorRunStats30Days") or {}
    total = runs.get("TOTAL")
    if not total:
        return None
    return 100.0 * runs.get("SUCCEEDED", 0) / total


def download_items(dataset_id, token):
    items, offset, page = [], 0, 1000
    while True:
        batch = api("GET", f"/datasets/{dataset_id}/items", token,
                    {"format": "json", "clean": "true", "offset": offset, "limit": page}, timeout=120)
        if not isinstance(batch, list):
            sys.exit(f"ERROR: unexpected dataset response for {dataset_id}")
        items.extend(batch)
        if len(batch) < page:
            return items
        offset += page


def flatten(obj, prefix=""):
    out = {}
    for key, val in obj.items():
        name = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(val, dict):
            out.update(flatten(val, name))
        elif isinstance(val, list):
            if all(not isinstance(v, (dict, list)) for v in val):
                out[name] = "; ".join("" if v is None else str(v) for v in val)
            else:
                out[name] = json.dumps(val, ensure_ascii=False)
        else:
            out[name] = val
    return out


def write_csv(items, path):
    rows = [flatten(i) if isinstance(i, dict) else {"value": i} for i in items]
    cols = []
    for r in rows:
        for c in r:
            if c not in cols:
                cols.append(c)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    print(f"CSV written: {path} ({len(rows)} rows, {len(cols)} columns)")


def summarize(items):
    """Show which fields came back and how often they are filled, nested ones included."""
    print(f"\nItems returned: {len(items)}")
    if not items:
        print("WARNING: dataset is empty. Check required inputs (location?), filters, and the run log.")
        return
    # Some actors report plan limits or errors as a fake data row while the run still "SUCCEEDED".
    if len(items) <= 2:
        for it in items:
            text = " ".join(str(v) for v in it.values()) if isinstance(it, dict) else str(it)
            if any(w in text.lower() for w in ("exceeded", "limit", "upgrade", "error", "not allowed")):
                print(f"WARNING: this looks like an actor message, not data: {text[:200]}")
    counts, kinds = {}, {}
    for it in items:
        if not isinstance(it, dict):
            continue
        for k, v in it.items():
            filled = v not in (None, "", [], {})
            counts[k] = counts.get(k, 0) + (1 if filled else 0)
            if isinstance(v, dict):
                kinds[k] = "nested object"
            elif isinstance(v, list):
                kinds.setdefault(k, "list")
    n = len(items)
    print("Field fill rate (top 40):")
    for k, c in sorted(counts.items(), key=lambda x: -x[1])[:40]:
        extra = f"  [{kinds[k]}]" if k in kinds else ""
        print(f"  {k:<40} {100 * c / n:5.0f}%{extra}")
    missing = [f for f in LEAD_FIELDS if f in counts and counts[f] == 0]
    if missing:
        print(f"Lead fields present but always empty: {', '.join(missing)}")
    print("Note: fields may be nested. Check the saved JSON before mapping.")


def save_items(items, label):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = OUT_DIR / f"{label.replace('~', '_').replace('/', '_')}_{stamp}.json"
    path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Raw results saved: {path}")
    return path


# ---------------------------------------------------------------- commands

def cmd_check(a):
    token = load_token()
    me = api("GET", "/users/me", token)["data"]
    print(f"Token OK. Account username: {me.get('username')}")
    plan = (me.get("plan") or {}).get("id")
    if plan:
        print(f"Plan: {plan}")
    lim = api("GET", "/users/me/limits", token).get("data", {})
    used = (lim.get("current") or {}).get("monthlyUsageUsd")
    cap = (lim.get("limits") or {}).get("maxMonthlyUsageUsd")
    if used is not None:
        line = f"Usage this billing cycle: ${used:.2f}"
        if cap:
            line += f" of ${cap:.2f} limit"
        print(line)


def cmd_search(a):
    token = load_token(required=False)
    # Pull a wider pool by relevance, then rank by monthly users (a rough reliability signal).
    res = api("GET", "/store", token, {"search": a.terms, "limit": max(a.limit * 4, 40)})
    items = res["data"]["items"]
    items.sort(key=lambda i: -((i.get("stats") or {}).get("totalUsers30Days") or 0))
    items = items[:a.limit]
    if not items:
        print("No actors found. Try different words.")
    for it in items:
        st = it.get("stats") or {}
        users = st.get("totalUsers30Days") or 0
        rating = st.get("actorReviewRating")
        flag = "" if users >= 100 else "   <- under 100 monthly users: less proven"
        print(f"\n{it.get('username')}/{it.get('name')}  -  {it.get('title')}")
        print(f"   monthly users: {users:,} | rating: {f'{rating:.1f}' if rating else 'n/a'} "
              f"({st.get('actorReviewCount') or 0} reviews){flag}")
        print(f"   {describe_pricing(it.get('currentPricingInfo'))}")


def cmd_info(a):
    token = load_token(required=False)
    actor = norm_actor(a.actor)
    d = api("GET", f"/acts/{actor}", token)["data"]
    st = d.get("stats") or {}
    rate = success_rate(st)
    pricing = (d.get("pricingInfos") or [None])[-1]
    print(f"{d.get('username')}/{d.get('name')}  -  {d.get('title')}")
    rating = st.get("actorReviewRating")
    print(f"Monthly users: {st.get('totalUsers30Days') or 0:,} | rating: {f'{rating:.1f}' if rating else 'n/a'} "
          f"({st.get('actorReviewCount') or 0} reviews)")
    print(f"Success rate, last 30 days: {f'{rate:.1f}%' if rate is not None else 'n/a'}")
    if d.get("isDeprecated"):
        print("WARNING: this actor is marked DEPRECATED.")
    print(f"Pricing: {describe_pricing(pricing)}")
    if pricing and pricing.get("minimalMaxTotalChargeUsd"):
        print(f"Minimum --max-charge this actor accepts: ${pricing['minimalMaxTotalChargeUsd']}")
    ex = (d.get("exampleRunInput") or {}).get("body")
    if ex:
        print(f"\nExample input:\n{ex}")
    build = api("GET", f"/acts/{actor}/builds/default", token)["data"]
    schema = build.get("inputSchema") or (build.get("actorDefinition") or {}).get("input")
    if isinstance(schema, str):
        schema = json.loads(schema)
    if schema:
        req = set(schema.get("required") or [])
        print("\nInput fields (* = required):")
        find = (a.find or "").lower()
        for name, p in (schema.get("properties") or {}).items():
            if p.get("editor") == "hidden" or p.get("sectionCaption") and not p.get("type"):
                continue
            options = p.get("enum") or (p.get("items") or {}).get("enum") or []
            if find:  # only fields whose name/title or allowed values contain the text
                hits = [o for o in options if find in str(o).lower()]
                if not hits and find not in f"{name} {p.get('title', '')}".lower():
                    continue
                options = hits or options
            default = f" default={json.dumps(p['default'])}" if "default" in p else ""
            rng = "".join(f" {k}={p[k]}" for k in ("minimum", "maximum") if k in p)
            print(f"  {'*' if name in req else ' '} {name:<34} {p.get('type', '')}{default}{rng}  {p.get('title', '')}")
            if options and (a.options or find):
                print(f"        options ({len(options)}): {', '.join(map(str, options))}")
    print(f"\nStore page: https://apify.com/{d.get('username')}/{d.get('name')}")


def cmd_run(a):
    actor = norm_actor(a.actor)
    run_input = json.loads(Path(a.input).read_text(encoding="utf-8"))
    params = {"maxItems": a.max_items, "maxTotalChargeUsd": a.max_charge,
              "timeout": a.timeout, "memory": a.memory}
    print(f"Actor: {actor}\nCaps: max {a.max_items} items, max charge ${a.max_charge}")
    print(f"Input:\n{json.dumps(run_input, indent=2, ensure_ascii=False)}")
    if a.dry_run:
        print("\nDRY RUN: nothing was sent to Apify.")
        return
    token = load_token()
    run = api("POST", f"/acts/{actor}/runs", token, params, run_input)["data"]
    run_id = run["id"]
    print(f"\nRun started: {run_id}  (console: https://console.apify.com/view/runs/{run_id})")
    deadline = time.time() + a.wait
    while run.get("status") not in TERMINAL:
        if time.time() > deadline:
            print(f"\nStill {run.get('status')} after {a.wait}s. Not aborted. Fetch later with:\n"
                  f"  py execution/apify_run.py fetch {run.get('defaultDatasetId')}")
            sys.exit(2)
        run = api("GET", f"/actor-runs/{run_id}", token, {"waitForFinish": 60}, timeout=90)["data"]
        print(f"  status: {run.get('status')}  {run.get('statusMessage') or ''}".rstrip())
    status = run.get("status")
    print(f"\nFinal status: {status}")
    if run.get("usageTotalUsd") is not None:
        print(f"Platform usage reported for this run: ${run['usageTotalUsd']:.4f} "
              "(per-result or per-event actor charges may be billed separately; check Console > Billing)")
    dataset_id = run.get("defaultDatasetId")
    print(f"Dataset id: {dataset_id}")
    items = download_items(dataset_id, token) if dataset_id else []
    save_items(items, actor)
    summarize(items)
    if a.csv and items:
        write_csv(items, a.csv)
    if status != "SUCCEEDED":
        print(f"\nRun did not succeed ({status}). Any partial results were still saved.")
        sys.exit(1)


def cmd_fetch(a):
    token = load_token()
    items = download_items(a.dataset_id, token)
    save_items(items, f"dataset_{a.dataset_id}")
    summarize(items)
    if a.csv and items:
        write_csv(items, a.csv)


# ---------------------------------------------------------------- lead export

SHEET_COLUMNS = ["First Name", "Last Name", "Email", "Website", "Company Name", "Job Title",
                 "LinkedIn URL", "City", "State", "Country", "Company Size", "Industry",
                 "Email Status", "Niche", "Segment", "Source", "Scraped At", "Personalization"]
REQUIRED = ["First Name", "Last Name", "Email", "Website"]

# Sheet column -> actor output field, per actor. Add an actor here after inspecting a real test run.
MAPPINGS = {
    "pipelinelabs~leads-finder-with-emails-apollo-lusha-zoominfo": {
        "First Name": "firstName", "Last Name": "lastName", "Email": "email", "Website": "companyDomain",
        "Company Name": "companyName", "Job Title": "title", "LinkedIn URL": "linkedinUrl",
        "City": "companyCity", "State": "companyState", "Country": "companyCountry",
        "Company Size": "companySize", "Industry": "companyIndustry", "Email Status": "emailStatus",
    },
    "peakydev~leads-scraper-ppe": {
        "First Name": "firstName", "Last Name": "lastName", "Email": "email", "Website": "organizationWebsite",
        "Company Name": "organizationName", "Job Title": "title", "LinkedIn URL": "linkedinUrl",
        "City": "organizationCity", "State": "organizationState", "Country": "organizationCountry",
        "Company Size": "organizationEmployeeRange", "Industry": "organizationIndustry", "Email Status": "emailStatus",
    },
}

# Run-input field -> "Scrape Info" column. Anything not listed goes to "Other Filters".
FILTER_COLUMNS = {
    "companyLocationCountryIncludes": "Country", "companyLocationStateIncludes": "State(s)",
    "companyLocationCityIncludes": "City(ies)", "companySizeIncludes": "Company Size",
    "personTitleIncludes": "Job Titles", "seniorityIncludes": "Seniority",
    "companyKeywordIncludes": "Keywords", "companyKeywordExcludes": "Excluded Keywords",
    "emailStatusIncludes": "Email Status", "totalResults": "Leads Requested",
    "companyIndustryIncludes": "Industries", "companyIndustryExcludes": "Excluded Industries",
    "personTitleExcludes": "Excluded Titles", "seniorityExcludes": "Excluded Seniority",
}
FILTER_SKIP = {"countOnly", "dontSaveProgress", "resetProgress", "companyMatchMode", "companyKeywordMode",
               "companyNameMatchMode", "companyDomainMatchMode", "roleMatchMode", "includeTitleVariants"}


def describe_filters(run_input):
    """Readable filters from the run input, for the Sheet's Scrape Info log."""
    out, other = {}, []
    for k, v in run_input.items():
        if k in FILTER_SKIP or v in (None, "", [], {}):
            continue
        text = ", ".join(map(str, v)) if isinstance(v, list) else str(v)
        if k in FILTER_COLUMNS:
            out[FILTER_COLUMNS[k]] = text
        else:
            other.append(f"{k}: {text}")
    out.setdefault("State(s)", "all")
    out.setdefault("City(ies)", "all")
    out["Other Filters"] = "; ".join(other)
    return out


def _cell(v):
    if v is None:
        return ""
    if isinstance(v, list):
        return ", ".join(str(x) for x in v[:3] if x not in (None, ""))
    return str(v).strip()


def _website(v):
    v = _cell(v)
    if v and not v.lower().startswith(("http://", "https://")):
        v = "https://" + v
    return v


RULES_FILE = Path(__file__).resolve().parent / "niche_rules.json"


def load_flag_rules(niche):
    """Off-niche patterns for a niche from niche_rules.json: {column: [compiled regex, ...]}."""
    rules = json.loads(RULES_FILE.read_text(encoding="utf-8")) if RULES_FILE.exists() else {}
    if niche not in rules:
        print(f"WARNING: no off-niche rules for '{niche}' in {RULES_FILE.name}; nothing will be flagged.")
        return {}
    return {col: [re.compile(pat, re.I) for pat in pats] for col, pats in rules[niche].get("flag", {}).items()}


def flag_reason(row, rules):
    for col, pats in rules.items():
        for pat in pats:
            if pat.search(row.get(col, "")):
                return f"{col} matches '{pat.pattern}' ({row.get(col, '')[:60]})"
    return ""


# Title rank for --per-company: lower = more senior. Under 50 = decision maker; VPs are never one.
# Founder/co-founder and CEO first (the user's choice, 2026-12-08), then owner, president, principal.
TITLE_PRIORITY = [
    (re.compile(r"\b(co[- ]?)?founder\b", re.I), 0),
    (re.compile(r"\bceo\b|chief executive", re.I), 1),
    (re.compile(r"\bowner\b", re.I), 2),
    (re.compile(r"(?<!vice )\bpresident\b", re.I), 3),
    (re.compile(r"\bprincipal\b", re.I), 4),
    (re.compile(r"\bmedical director\b", re.I), 5),
]


def title_rank(title):
    if re.search(r"\bvice president\b|\bvp\b", title or "", re.I):
        return 99
    return min((r for pat, r in TITLE_PRIORITY if pat.search(title or "")), default=50)


def is_decision_maker(title):
    return title_rank(title) < 50


def parse_per_company(v):
    """'decision-makers' (default) or a number (0 = no limit)."""
    if str(v).lower() in ("decision-makers", "dm", "all-decision-makers"):
        return "decision-makers"
    return int(v)


def company_key(row):
    """Same company = same website domain (or, without one, the same company name)."""
    d = re.sub(r"^https?://(www\.)?", "", row.get("Website", "").lower()).split("/")[0].strip()
    return d or row.get("Company Name", "").strip().lower()


def clean_items(a):
    """Shared by export and sample: map, drop incomplete/duplicate rows, cap per company, flag off-niche."""
    actor = norm_actor(a.actor)
    mapping = MAPPINGS.get(actor)
    if not mapping:
        sys.exit(f"ERROR: no column mapping for {actor}. Inspect a test run's JSON and add one to MAPPINGS.")
    scraped_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    rules = load_flag_rules(a.niche)
    kept, seen_email, seen_person = [], set(), set()
    stats = {"raw": 0, "not_a_lead": 0, "incomplete": 0, "duplicate": 0, "extra_per_company": 0}
    for path in a.files:
        for it in json.loads(Path(path).read_text(encoding="utf-8")):
            stats["raw"] += 1
            if not isinstance(it, dict) or it.get("rowType", "lead") != "lead" or "count" in it:
                stats["not_a_lead"] += 1
                continue
            row = {col: _cell(it.get(field)) for col, field in mapping.items()}
            row["Website"] = _website(it.get(mapping["Website"]))
            row.update({"Niche": a.niche, "Segment": getattr(a, "segment", "") or "", "Source": a.source,
                        "Scraped At": scraped_at, "Personalization": ""})
            if any(not row[c] for c in REQUIRED):
                stats["incomplete"] += 1
                continue
            email = row["Email"].lower()
            person = (row["First Name"].lower(), row["Last Name"].lower(), row["Company Name"].lower())
            if email in seen_email or person in seen_person:
                stats["duplicate"] += 1
                continue
            seen_email.add(email)
            seen_person.add(person)
            kept.append(row)
    cap = getattr(a, "per_company", "decision-makers")
    by_co = {}
    for i, row in enumerate(kept):
        row["_dm"] = is_decision_maker(row["Job Title"])
        by_co.setdefault(company_key(row), []).append((title_rank(row["Job Title"]), i, row))
    if cap == "decision-makers":
        # Every decision maker at a company stays; a company with none keeps only its best contact.
        keep_ids = set()
        for group in by_co.values():
            dms = [i for rank, i, r in group if r["_dm"]]
            keep_ids |= set(dms) if dms else {sorted(group)[0][1]}
    elif cap > 0:
        keep_ids = {i for group in by_co.values() for _, i, _ in sorted(group)[:cap]}
    else:
        keep_ids = set(range(len(kept)))
    stats["extra_per_company"] = len(kept) - len(keep_ids)
    kept = [r for i, r in enumerate(kept) if i in keep_ids]
    rows, off_niche = [], []
    for row in kept:
        reason = flag_reason(row, rules)
        if reason:
            off_niche.append(dict(row, **{"Flag Reason": reason}))
        else:
            rows.append(row)
    run_input = json.loads(Path(a.input).read_text(encoding="utf-8")) if a.input else {}
    return rows, off_niche, stats, run_input, scraped_at


def cmd_export(a):
    """Raw actor JSON -> one clean batch file for execution/google_sheets.py push."""
    rows, off_niche, stats, run_input, scraped_at = clean_items(a)
    filters = describe_filters(run_input)
    batch = {
        "columns": SHEET_COLUMNS,
        "rows": rows,
        "off_niche": off_niche,
        "info": {"Scraped At": scraped_at, "Niche": a.niche, "Segment": a.segment or "", "Source": a.source,
                 "Actor": a.actor, "Tab By": a.tab_by, **filters,
                 "Raw Rows": stats["raw"], "Leads Delivered": len(rows), "Flagged Off-Niche": len(off_niche),
                 "Dropped Incomplete": stats["incomplete"], "Dropped Duplicates": stats["duplicate"],
                 "Dropped Not Leads": stats["not_a_lead"],
                 "Cost (USD)": a.cost if a.cost is not None else "", "Run IDs": a.run_ids or "",
                 "Max Per Company": ("decision makers" if a.per_company == "decision-makers"
                                     else a.per_company or "no limit"),
                 "Dropped Extra Per Company": stats["extra_per_company"],
                 "Sample Size": a.sample_size if a.sample_size is not None else ""},
    }
    out = Path(a.out).with_suffix(".json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(batch, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Batch ready: {len(rows)} leads + {len(off_niche)} flagged off-niche -> {out}")
    for r in off_niche[:15]:
        print(f"   off-niche: {r['Company Name'][:40]:<40} <- {r['Flag Reason'][:90]}")
    print("Dropped: " + (", ".join(f"{k.replace('_', ' ')} {v}" for k, v in stats.items() if k != "raw" and v) or "none")
          + f" (from {stats['raw']} raw rows)")
    print(f"Filters recorded: {', '.join(f'{k}={v}' for k, v in filters.items() if v) or 'none (pass --input)'}")
    print(f"Next: py execution/google_sheets.py push {out.as_posix()}")


# Sample gate: the full run goes ahead only if the sample passes all of these.
SAMPLE_MIN_COMPLETE = 0.90     # share of raw lead rows with First Name, Last Name, Email and Website
SAMPLE_MAX_OFF_NICHE = 0.15    # share of usable leads flagged off-niche
SAMPLE_MIN_MATCH = 0.90        # share of usable leads whose state / size / email status match the filters


def sample_size(n):
    """Leads to sample before a full run of n: 5%, at least 25 and at most 50 (never more than n)."""
    return min(n, max(25, min(50, round(n * 0.05))))


def cmd_sample(a):
    """Grade a sample run against the filters and the gate above. Free: reads local files only."""
    if a.size_for is not None:
        print(f"Sample size for {a.size_for} leads: {sample_size(a.size_for)}")
        return
    if not (a.files and a.actor and a.niche and a.input):
        sys.exit("ERROR: pass the sample's raw JSON file(s), --actor, --niche and --input.")
    rows, off_niche, stats, run_input, _ = clean_items(a)
    leads = stats["raw"] - stats["not_a_lead"]
    usable = rows + off_niche
    if leads == 0:
        sys.exit("FAIL: the sample has no lead rows (check for a 'message' row from the actor).")
    complete = (leads - stats["incomplete"]) / leads
    off_share = len(off_niche) / len(usable) if usable else 1.0

    def share_matching(col, field, test):
        wanted = [str(v).lower() for v in run_input.get(field) or []]
        if not wanted or not usable:
            return None
        hits = sum(1 for r in usable if test(r.get(col, "").lower(), wanted))
        return hits / len(usable)

    checks = {
        "State": share_matching("State", "companyLocationStateIncludes", lambda v, w: v in w),
        "City": share_matching("City", "companyLocationCityIncludes", lambda v, w: v in w),
        "Company Size": share_matching("Company Size", "companySizeIncludes",
                                       lambda v, w: v.replace(" ", "") in [x.replace(" ", "") for x in w]),
        "Email Status": share_matching("Email Status", "emailStatusIncludes",
                                       lambda v, w: v in w or (v == "deliverable" and "verified" in w)),
    }
    print(f"Sample: {stats['raw']} raw rows, {leads} lead rows, {len(usable)} usable "
          f"({len(rows)} in niche, {len(off_niche)} flagged off-niche)")
    problems = []
    print(f"  Complete (4 required fields): {complete:.0%}  (need >= {SAMPLE_MIN_COMPLETE:.0%})")
    if complete < SAMPLE_MIN_COMPLETE:
        problems.append("too many incomplete rows")
    print(f"  Off-niche: {off_share:.0%}  (need <= {SAMPLE_MAX_OFF_NICHE:.0%})")
    if off_share > SAMPLE_MAX_OFF_NICHE:
        problems.append("too many off-niche leads")
    for name, share in checks.items():
        if share is None:
            continue
        print(f"  {name} matches filter: {share:.0%}  (need >= {SAMPLE_MIN_MATCH:.0%})")
        if share < SAMPLE_MIN_MATCH:
            problems.append(f"{name} often outside the filter")
    if stats["duplicate"] or stats["extra_per_company"]:
        print(f"  Duplicates: {stats['duplicate']}, extra contacts at the same company: {stats['extra_per_company']}")
    titles = {}
    for r in usable:
        titles[r["Job Title"]] = titles.get(r["Job Title"], 0) + 1
    print("  Top titles: " + ", ".join(f"{t} ({n})" for t, n in sorted(titles.items(), key=lambda x: -x[1])[:8]))
    for r in off_niche[:10]:
        print(f"  off-niche: {r['Company Name'][:40]:<40} <- {r['Flag Reason'][:80]}")
    print("  Spot-check these 5 by hand (real niche business? owner-level title?):")
    for r in usable[:5]:
        print(f"    {r['First Name']} {r['Last Name']} | {r['Job Title'][:30]} | {r['Company Name'][:35]} | "
              f"{r['Website']} | {r['City']}, {r['State']}")
    if problems:
        print("RESULT: FAIL - " + "; ".join(problems) + ". Fix the filters and re-sample (with approval); "
              "do not start the full run.")
        sys.exit(2)
    print("RESULT: PASS - the sample matches the filters. Show it to the user before the full run.")


def cmd_cleanup(a):
    """Delete local scrape files. Data lives in Google Sheets, not on disk."""
    if not OUT_DIR.exists():
        print("Nothing to clean.")
        return
    files = [p for p in OUT_DIR.rglob("*") if p.is_file()]
    for p in files:
        p.unlink()
    for d in sorted((p for p in OUT_DIR.rglob("*") if p.is_dir()), reverse=True):
        d.rmdir()
    print(f"Deleted {len(files)} local scrape file(s) from {OUT_DIR}")


def main():
    p = argparse.ArgumentParser(description="Apify API integration (see module docstring for examples).")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("check", help="verify token, show usage (free)").set_defaults(fn=cmd_check)

    s = sub.add_parser("search", help="search the Apify Store (free)")
    s.add_argument("terms")
    s.add_argument("--limit", type=int, default=10)
    s.set_defaults(fn=cmd_search)

    i = sub.add_parser("info", help="actor pricing, reliability, input fields (free)")
    i.add_argument("actor")
    i.add_argument("--options", action="store_true", help="also list allowed values for each field")
    i.add_argument("--find", help="only show fields/allowed values containing this text (e.g. texas, furniture)")
    i.set_defaults(fn=cmd_info)

    r = sub.add_parser("run", help="run an actor (COSTS MONEY)")
    r.add_argument("actor")
    r.add_argument("--input", required=True, help="path to a JSON file with the actor input")
    r.add_argument("--max-items", type=int, required=True, help="hard cap on results charged")
    r.add_argument("--max-charge", type=float, required=True, help="hard cap in USD for the run")
    r.add_argument("--timeout", type=int, help="actor run timeout in seconds")
    r.add_argument("--memory", type=int, help="memory in MB (power of 2); default is the actor's")
    r.add_argument("--wait", type=int, default=1800, help="seconds to wait before giving up locally")
    r.add_argument("--csv", help="also write a flattened CSV to this path")
    r.add_argument("--dry-run", action="store_true", help="show what would be sent; call nothing")
    r.set_defaults(fn=cmd_run)

    f = sub.add_parser("fetch", help="download an existing dataset")
    f.add_argument("dataset_id")
    f.add_argument("--csv", help="also write a flattened CSV to this path")
    f.set_defaults(fn=cmd_fetch)

    e = sub.add_parser("export", help="raw JSON -> clean batch file for google_sheets.py push")
    e.add_argument("files", nargs="+", help="raw JSON files from .tmp/apify/")
    e.add_argument("--actor", required=True, help="actor that produced the files (selects the mapping)")
    e.add_argument("--niche", required=True, help="Personal Training Studios | Med Spas | Interior Design")
    e.add_argument("--segment", help="short segment label, e.g. 'Owners 1-50 Employees, Texas'")
    e.add_argument("--source", default="Apify")
    e.add_argument("--input", required=True, help="the run input JSON, so the filters used are recorded")
    e.add_argument("--tab-by", default="State", choices=SHEET_COLUMNS + ["none"],
                   help="one tab per value of this column (default State)")
    e.add_argument("--cost", type=float, help="actual cost in USD")
    e.add_argument("--run-ids", help="Apify run id(s)")
    e.add_argument("--out", required=True, help="batch file path, e.g. .tmp/apify/batch_med_spas")
    e.add_argument("--per-company", type=parse_per_company, default="decision-makers",
                   help="'decision-makers' (default: every founder/CEO/owner/president/principal/medical director "
                        "at a company; a company with none keeps its best contact) or a number (0 = no limit)")
    e.add_argument("--sample-size", type=int, help="leads in the sample run (recorded in Scrape Info)")
    e.set_defaults(fn=cmd_export)

    sp = sub.add_parser("sample", help="grade a sample run before the full run (free)")
    sp.add_argument("files", nargs="*", help="the sample run's raw JSON file(s)")
    sp.add_argument("--actor")
    sp.add_argument("--niche")
    sp.add_argument("--input", help="the sample's run input JSON")
    sp.add_argument("--source", default="Apify")
    sp.add_argument("--per-company", type=parse_per_company, default="decision-makers")
    sp.add_argument("--size-for", type=int, metavar="N", help="just print the sample size for a run of N leads")
    sp.set_defaults(fn=cmd_sample)

    sub.add_parser("cleanup", help="delete all local scrape files in .tmp/apify").set_defaults(fn=cmd_cleanup)

    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
