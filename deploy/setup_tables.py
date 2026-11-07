"""Create the n8n Data Tables (business rules + operational state) and seed the rules.

Needs the SSH tunnel open (http://localhost:5679) and an n8n API key saved to
deploy/.n8n_api_key (one line, never committed). Idempotent: existing tables are reused,
seed rows are inserted only into empty tables.

    python setup_tables.py --sender test.inbox.sender@gmail.com
"""
import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE = "http://localhost:5679/api/v1"
HERE = Path(__file__).parent
KEY = (HERE / ".n8n_api_key").read_text().strip()

S, N, B, D = "string", "number", "boolean", "date"

TABLES = {
    # --- business rules (staff-editable) ---
    "customers": [("customer_code", S), ("name", S), ("account_no", S), ("filename_hint", S), ("active", B)],
    "senders": [("email", S), ("customer_code", S), ("active", B), ("note", S)],
    "classification_rules": [("priority", N), ("active", B), ("match_field", S), ("pattern", S),
                             ("doc_type", S), ("note", S)],
    "settings": [("key", S), ("value", S), ("description", S)],
    # --- operational state ---
    "processed_messages": [("message_id", S), ("received_at", D), ("sender", S), ("subject", S),
                           ("status", S), ("attachments", N), ("execution_id", S)],
    "processed_files": [("sha256", S), ("message_id", S), ("filename", S), ("doc_type", S),
                        ("customer_code", S), ("route", S), ("confidence", N), ("api_record_id", S),
                        ("status", S)],
    "audit_logs": [("ts", D), ("execution_id", S), ("message_id", S), ("sha256", S), ("stage", S),
                   ("level", S), ("event", S), ("detail", S)],
    "exceptions": [("ts", D), ("execution_id", S), ("message_id", S), ("filename", S), ("sha256", S),
                   ("code", S), ("severity", S), ("detail", S), ("status", S)],
}

SEED = {
    "customers": [
        {"customer_code": "NWG", "name": "Northwind Grocers", "account_no": "NWG-00417", "filename_hint": r"^NWG[_-]", "active": True},
        {"customer_code": "BPR", "name": "Bluepeak Retail", "account_no": "BPR-20881", "filename_hint": r"^BPR[_-]", "active": True},
        {"customer_code": "HCO", "name": "Harbor & Co", "account_no": "HCO-30155", "filename_hint": r"HarborCo", "active": True},
        {"customer_code": "SUN", "name": "Sunrise Markets", "account_no": "SUN-77302", "filename_hint": "", "active": True},
    ],
    "classification_rules": [
        {"priority": 10, "active": True, "match_field": "filename", "pattern": r"(?i)remittance", "doc_type": "remittance", "note": "file name"},
        {"priority": 11, "active": True, "match_field": "filename", "pattern": r"(?i)deduction", "doc_type": "deduction_report", "note": "file name"},
        {"priority": 12, "active": True, "match_field": "filename", "pattern": r"(?i)statement", "doc_type": "statement", "note": "file name"},
        {"priority": 20, "active": True, "match_field": "subject", "pattern": r"(?i)remit(tance)?\s*adv", "doc_type": "remittance", "note": "subject alias"},
        {"priority": 30, "active": True, "match_field": "csv_header", "pattern": r"Deduction ID,Invoice No,Reason Code", "doc_type": "deduction_report", "note": "CSV header signature"},
        {"priority": 40, "active": True, "match_field": "content", "pattern": r"(?i)REMITTANCE ADVICE|PAYMENT ADVICE", "doc_type": "remittance", "note": "content fingerprint"},
        {"priority": 41, "active": True, "match_field": "content", "pattern": r"(?i)STATEMENT OF ACCOUNT", "doc_type": "statement", "note": "content fingerprint"},
    ],
    "settings": [
        {"key": "allowed_extensions", "value": "pdf,csv,docx,jpg,jpeg,zip", "description": "Attachment types accepted; everything else is rejected"},
        {"key": "max_attachment_mb", "value": "15", "description": "Reject larger attachments"},
        {"key": "max_zip_entries", "value": "50", "description": "Reject ZIPs with more entries (zip-bomb guard)"},
        {"key": "llm_model", "value": "gemini-3.5-flash", "description": "Tier 2 fallback model"},
        {"key": "llm_confidence_threshold", "value": "0.85", "description": "Below this the document goes to exceptions, never guessed"},
        {"key": "api_base_url", "value": "http://mock-api:8080", "description": "Downstream API"},
        {"key": "api_max_retries", "value": "3", "description": "Retries for 429/5xx before raising an exception"},
        {"key": "slack_webhook_url", "value": "", "description": "Slack incoming webhook for exception alerts and the daily summary (empty = no Slack)"},
        {"key": "slack_notify_success", "value": "true", "description": "true = Slack message for every processed document, false = alerts for problems only"},
        {"key": "form_url", "value": "https://demo.example.com/form/add-sender", "description": "Link to the add-sender form shown in unknown-sender alerts"},
        {"key": "api_backoff_seconds", "value": "2", "description": "Base backoff; Retry-After wins when present"},
    ],
}


def call(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"X-N8N-API-KEY": KEY, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        sys.exit(f"{method} {path} -> {e.code}: {e.read().decode()[:400]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sender", help="allow-listed test sender email")
    a = ap.parse_args()

    existing = {t["name"]: t["id"] for t in call("GET", "/data-tables?limit=250").get("data", [])}
    ids = {}
    for name, cols in TABLES.items():
        if name in existing:
            ids[name] = existing[name]
            print(f"exists  {name}")
            continue
        t = call("POST", "/data-tables", {"name": name, "columns": [{"name": c, "type": t} for c, t in cols]})
        ids[name] = t["id"]
        print(f"created {name}")

    seed = dict(SEED)
    if a.sender:
        seed["senders"] = [{"email": a.sender.lower(), "customer_code": "", "active": True, "note": "test inbox sender"}]
    for name, rows in seed.items():
        have = call("GET", f"/data-tables/{ids[name]}/rows?limit=1").get("data", [])
        if have:
            print(f"seeded  {name} (skipped, not empty)")
            continue
        call("POST", f"/data-tables/{ids[name]}/rows", {"data": rows})
        print(f"seeded  {name}: {len(rows)} rows")

    (HERE / "table_ids.json").write_text(json.dumps(ids, indent=2))
    print("ids ->", HERE / "table_ids.json")


if __name__ == "__main__":
    main()
