"""
Google Sheets output for lead batches. Python standard library only, nothing to install.

Layout: ONE Google Sheet per niche ("Apify, Med Spas", ...) inside the Drive folder "Apify Leads".
  Tabs:  All Leads | one tab per State (or the batch's --tab-by column) | Off-Niche | Scrape Info
  Off-Niche holds leads flagged by execution/niche_rules.json, with a "Flag Reason" column, so the
  filters can be improved over time. They are kept out of All Leads and the State tabs.
  Every new batch is inserted at the TOP of each lead tab (under the header), with ONE EMPTY ROW
  between it and the older batches. Each lead row has a "Scraped At" date + time.
  Scrape Info is a log: one row per batch (newest on top) with every filter used, counts and cost.

One-time setup (the user does steps 1-4; nothing here costs money):
  1. https://console.cloud.google.com > create a project > "APIs & Services" > enable
     "Google Sheets API" and "Google Drive API".
  2. "OAuth consent screen": User type External, add your own Google account as a test user.
     Then set Publishing status to "In production". In "Testing", Google expires the sign-in
     every 7 days. You'll see an "unverified app" warning at sign-in: Advanced > Continue.
  3. "Credentials" > Create credentials > OAuth client ID > Application type "Desktop app".
     Copy the Client ID and Client secret into .env as GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET
     (or save the downloaded JSON as credentials.json in the project root; both are gitignored).
  4. py execution/google_sheets.py auth   (opens the browser once; saves token.json, gitignored)

Commands:
  auth                  One-time Google sign-in.
  push <batch.json>     Insert a batch (from apify_run.py export) at the top of its niche Sheet.
  status                Leads + cost per niche this month, read from each Sheet's Scrape Info.
"""

import argparse
import base64
import hashlib
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CREDS = ROOT / "credentials.json"
TOKEN = ROOT / "token.json"
SHEET_MAP = ROOT / "sheets.json"          # niche -> spreadsheet id (IDs only, no lead data)
FOLDER_NAME = "Apify Leads"
SCOPES = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive.file"]
SHEETS_API = "https://sheets.googleapis.com/v4/spreadsheets"
DRIVE_API = "https://www.googleapis.com/drive/v3/files"
ALL_TAB, LOG_TAB, OFF_TAB = "All Leads", "Scrape Info", "Off-Niche"
LOG_COLUMNS = ["Scraped At", "Niche", "Segment", "Country", "State(s)", "City(ies)", "Company Size",
               "Job Titles", "Seniority", "Keywords", "Excluded Keywords", "Industries", "Excluded Industries",
               "Excluded Titles", "Excluded Seniority", "Email Status", "Other Filters",
               "Leads Requested", "Raw Rows", "Leads Delivered", "Flagged Off-Niche", "Dropped Incomplete", "Dropped Duplicates",
               "Dropped Already In Sheet", "Dropped Not Leads", "Cost (USD)", "Source", "Actor", "Tab By", "Run IDs"]
MONTHLY_TARGET, MONTHLY_CREDIT = 4000, 5.00

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


# ---------------------------------------------------------------- auth

def _client():
    """OAuth client from .env (GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET), or credentials.json as a fallback."""
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    cid, secret = os.environ.get("GOOGLE_CLIENT_ID", "").strip(), os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    if cid and secret:
        return {"client_id": cid, "client_secret": secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth", "token_uri": "https://oauth2.googleapis.com/token"}
    if CREDS.exists():
        c = json.loads(CREDS.read_text(encoding="utf-8"))
        return c.get("installed") or c.get("web") or sys.exit("ERROR: credentials.json is not an OAuth client file.")
    sys.exit("ERROR: Google OAuth not set. Fill GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env "
             "(see setup steps at the top of execution/google_sheets.py).")


def _post_form(url, data):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(), method="POST")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        if "invalid_grant" in body:
            sys.exit("ERROR: Google sign-in expired or was revoked. Run: py execution/google_sheets.py auth")
        sys.exit(f"ERROR: Google token request failed (HTTP {e.code}): {body[:300]}")


def cmd_auth(a):
    c = _client()
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    result = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if q.get("state", [None])[0] == state:
                result.update({k: v[0] for k, v in q.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Google sign-in received. You can close this tab and return to the terminal.")

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    redirect = f"http://127.0.0.1:{server.server_address[1]}"
    url = c["auth_uri"] + "?" + urllib.parse.urlencode({
        "client_id": c["client_id"], "redirect_uri": redirect, "response_type": "code",
        "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "consent", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"})
    print("Opening the browser for Google sign-in. If it doesn't open, visit:\n" + url)
    webbrowser.open(url)
    while "code" not in result and "error" not in result:
        server.handle_request()
    server.server_close()
    if "error" in result:
        sys.exit(f"ERROR: Google sign-in failed: {result['error']}")
    tok = _post_form(c["token_uri"], {
        "code": result["code"], "client_id": c["client_id"], "client_secret": c.get("client_secret", ""),
        "redirect_uri": redirect, "grant_type": "authorization_code", "code_verifier": verifier})
    if "refresh_token" not in tok:
        sys.exit("ERROR: Google did not return a refresh token. Remove the app's access in your Google account and run auth again.")
    tok["expires_at"] = time.time() + tok.get("expires_in", 3600) - 60
    TOKEN.write_text(json.dumps(tok), encoding="utf-8")
    print("Google sign-in OK. token.json saved (secret, gitignored).")


def _access_token():
    if not TOKEN.exists():
        sys.exit("ERROR: not signed in to Google. Run: py execution/google_sheets.py auth")
    t = json.loads(TOKEN.read_text(encoding="utf-8"))
    if time.time() >= t.get("expires_at", 0):
        c = _client()
        new = _post_form(c["token_uri"], {"client_id": c["client_id"], "client_secret": c.get("client_secret", ""),
                                          "refresh_token": t["refresh_token"], "grant_type": "refresh_token"})
        t["access_token"] = new["access_token"]
        t["expires_at"] = time.time() + new.get("expires_in", 3600) - 60
        TOKEN.write_text(json.dumps(t), encoding="utf-8")
    return t["access_token"]


def g(method, url, body=None, params=None):
    """Call a Google API. The token goes in a header, never in output."""
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params, doseq=True)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {_access_token()}")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        sys.exit(f"ERROR: Google API {method} {url.split('?')[0]} returned HTTP {e.code}: "
                 f"{e.read().decode('utf-8', 'replace')[:500]}")
    except urllib.error.URLError as e:
        sys.exit(f"ERROR: could not reach Google: {e.reason}")
    return json.loads(raw) if raw else {}


# ---------------------------------------------------------------- sheet helpers

def _a1(tab, cells):
    return "'" + tab.replace("'", "''") + "'!" + cells


def _col_letter(i):
    s, i = "", i + 1
    while i:
        i, rem = divmod(i - 1, 26)
        s = chr(65 + rem) + s
    return s


def _tab_title(value):
    value = str(value or "").strip() or "Unknown"
    return value[:100] if value not in (ALL_TAB, LOG_TAB, OFF_TAB) else value + " (value)"


def _load_map():
    if SHEET_MAP.exists():
        return json.loads(SHEET_MAP.read_text(encoding="utf-8"))
    return {"folder_id": None, "sheets": {}}


def _save_map(m):
    SHEET_MAP.write_text(json.dumps(m, indent=2), encoding="utf-8")


def _folder_id(m):
    if m.get("folder_id"):
        return m["folder_id"]
    f = g("POST", DRIVE_API, {"name": FOLDER_NAME, "mimeType": "application/vnd.google-apps.folder"},
          {"fields": "id"})
    m["folder_id"] = f["id"]
    _save_map(m)
    print(f"Created Drive folder '{FOLDER_NAME}'.")
    return f["id"]


def _header_requests(sheet_id, ncols):
    return [{"repeatCell": {"range": {"sheetId": sheet_id, "startRowIndex": 0, "endRowIndex": 1,
                                      "startColumnIndex": 0, "endColumnIndex": ncols},
                            "cell": {"userEnteredFormat": {"textFormat": {"bold": True}}},
                            "fields": "userEnteredFormat.textFormat.bold"}}]


def _create_sheet(m, niche, columns):
    title = f"Apify, {niche}"
    tabs = [{"properties": {"title": t, "gridProperties": {"frozenRowCount": 1}}} for t in (ALL_TAB, LOG_TAB)]
    s = g("POST", SHEETS_API, {"properties": {"title": title}, "sheets": tabs})
    sid = s["spreadsheetId"]
    ids = {t["properties"]["title"]: t["properties"]["sheetId"] for t in s["sheets"]}
    g("POST", f"{SHEETS_API}/{sid}/values:batchUpdate", {"valueInputOption": "RAW", "data": [
        {"range": _a1(ALL_TAB, "A1"), "values": [columns]},
        {"range": _a1(LOG_TAB, "A1"), "values": [LOG_COLUMNS]}]})
    g("POST", f"{SHEETS_API}/{sid}:batchUpdate", {"requests":
        _header_requests(ids[ALL_TAB], len(columns)) + _header_requests(ids[LOG_TAB], len(LOG_COLUMNS))})
    folder = _folder_id(m)
    parents = g("GET", f"{DRIVE_API}/{sid}", params={"fields": "parents"}).get("parents", [])
    g("PATCH", f"{DRIVE_API}/{sid}", {}, {"addParents": folder, "removeParents": ",".join(parents), "fields": "id"})
    m["sheets"][niche] = sid
    _save_map(m)
    print(f"Created Sheet '{title}' in '{FOLDER_NAME}'.")
    return sid


# ---------------------------------------------------------------- commands

def cmd_push(a):
    batch = json.loads(Path(a.batch).read_text(encoding="utf-8"))
    columns, rows, info = batch["columns"], batch["rows"], batch["info"]
    niche, tab_by = info["Niche"], info.get("Tab By", "State")
    m = _load_map()
    sid = m["sheets"].get(niche) or _create_sheet(m, niche, columns)
    meta = g("GET", f"{SHEETS_API}/{sid}", params={"fields": "spreadsheetUrl,sheets.properties(title,sheetId)"})
    tab_ids = {t["properties"]["title"]: t["properties"]["sheetId"] for t in meta["sheets"]}

    # Skip leads already in this niche's Sheet (All Leads or Off-Niche).
    email_col = _col_letter(columns.index("Email"))
    look = [t for t in (ALL_TAB, OFF_TAB) if t in tab_ids]
    got = g("GET", f"{SHEETS_API}/{sid}/values:batchGet",
            params={"ranges": [_a1(t, f"{email_col}2:{email_col}") for t in look]})
    known = {v[0].strip().lower() for vr in got.get("valueRanges", []) for v in vr.get("values", [])
             if v and v[0].strip()}
    off_rows = batch.get("off_niche", [])
    new = [r for r in rows if r["Email"].strip().lower() not in known]
    off = [r for r in off_rows if r["Email"].strip().lower() not in known]
    info["Dropped Already In Sheet"] = (len(rows) - len(new)) + (len(off_rows) - len(off))
    info["Leads Delivered"] = len(new)
    info["Flagged Off-Niche"] = len(off)
    tab_cols = lambda t: columns + ["Flag Reason"] if t == OFF_TAB else columns

    # Which tabs get rows: All Leads + one per value of the tab-by column + Off-Niche.
    groups = {ALL_TAB: new}
    if new and tab_by and tab_by != "none":
        for r in new:
            groups.setdefault(_tab_title(r.get(tab_by)), []).append(r)
    if off:
        groups[OFF_TAB] = off

    # Create missing tabs (with header) first.
    missing = [t for t in groups if t not in tab_ids]
    if missing:
        rep = g("POST", f"{SHEETS_API}/{sid}:batchUpdate", {"requests": [
            {"addSheet": {"properties": {"title": t, "gridProperties": {"frozenRowCount": 1}}}} for t in missing]})
        for reply in rep.get("replies", []):
            p = reply["addSheet"]["properties"]
            tab_ids[p["title"]] = p["sheetId"]
        g("POST", f"{SHEETS_API}/{sid}/values:batchUpdate", {"valueInputOption": "RAW",
          "data": [{"range": _a1(t, "A1"), "values": [tab_cols(t)]} for t in missing]})
        g("POST", f"{SHEETS_API}/{sid}:batchUpdate", {"requests":
          [r for t in missing for r in _header_requests(tab_ids[t], len(tab_cols(t)))]})

    # Does each tab already have data in row 2? If so, leave one empty row between new and old.
    targets = [t for t, rs in groups.items() if rs]
    has_data = {}
    if targets:
        got = g("GET", f"{SHEETS_API}/{sid}/values:batchGet", params={"ranges": [_a1(t, "A2") for t in targets]})
        for t, vr in zip(targets, got.get("valueRanges", [])):
            has_data[t] = bool(vr.get("values"))

    # Insert rows at the top (under the header): batch rows + 1 blank separator if older data exists.
    inserts = [{"insertDimension": {"range": {"sheetId": tab_ids[t], "dimension": "ROWS", "startIndex": 1,
                                              "endIndex": 1 + len(groups[t]) + (1 if has_data[t] else 0)},
                                    "inheritFromBefore": False}} for t in targets]
    # Scrape Info: one log row, newest on top.
    inserts.append({"insertDimension": {"range": {"sheetId": tab_ids[LOG_TAB], "dimension": "ROWS",
                                                  "startIndex": 1, "endIndex": 2}, "inheritFromBefore": False}})
    g("POST", f"{SHEETS_API}/{sid}:batchUpdate", {"requests": inserts})

    data = [{"range": _a1(t, "A2"), "values": [[r.get(c, "") for c in tab_cols(t)] for r in groups[t]]} for t in targets]
    data.append({"range": _a1(LOG_TAB, "A2"), "values": [[info.get(c, "") for c in LOG_COLUMNS]]})
    g("POST", f"{SHEETS_API}/{sid}/values:batchUpdate", {"valueInputOption": "RAW", "data": data})

    print(f"Pushed {len(new)} new leads (+{len(off)} to Off-Niche) to 'Apify, {niche}' "
          f"(skipped {info['Dropped Already In Sheet']} already in the Sheet).")
    print(f"Tabs updated: {', '.join(f'{t} (+{len(groups[t])})' for t in targets) or 'none'}; Scrape Info logged.")
    print(f"Sheet: {meta['spreadsheetUrl']}")


def cmd_status(a):
    if not TOKEN.exists():
        print("Google is not connected yet: fill GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET in .env, "
              "then run: py execution/google_sheets.py auth")
    m = _load_map()
    if not m["sheets"]:
        print("No niche Sheets yet. 0 leads this month.")
        return
    month = datetime.now().strftime("%Y-%m")
    total_leads, total_cost = 0, 0.0
    for niche, sid in m["sheets"].items():
        vals = g("GET", f"{SHEETS_API}/{sid}/values/{urllib.parse.quote(_a1(LOG_TAB, 'A2:Z'), safe='')}").get("values", [])
        i_lead, i_cost = LOG_COLUMNS.index("Leads Delivered"), LOG_COLUMNS.index("Cost (USD)")
        leads = cost = 0
        for row in vals:
            if row and row[0].startswith(month):
                leads += int(float(row[i_lead])) if len(row) > i_lead and row[i_lead] else 0
                cost += float(row[i_cost]) if len(row) > i_cost and row[i_cost] else 0.0
        total_leads += leads
        total_cost += cost
        print(f"{niche:<28} {leads:>6} leads  ${cost:.2f}")
    print(f"{'This month total':<28} {total_leads:>6} of {MONTHLY_TARGET} leads  ${total_cost:.2f} of ${MONTHLY_CREDIT:.2f}")


def main():
    p = argparse.ArgumentParser(description="Google Sheets output for lead batches (see file header).")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("auth", help="one-time Google sign-in").set_defaults(fn=cmd_auth)
    pu = sub.add_parser("push", help="insert a batch at the top of its niche Sheet")
    pu.add_argument("batch", help="batch JSON from apify_run.py export")
    pu.set_defaults(fn=cmd_push)
    sub.add_parser("status", help="leads and cost per niche this month").set_defaults(fn=cmd_status)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
