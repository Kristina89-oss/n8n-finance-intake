"""Test harness: replays the generated scenarios against the demo n8n and checks the result tables.

Needs the SSH tunnel (http://localhost:5679), workflows 01b + 06 published, deploy/.harness_token.

    python run_scenarios.py                 # reset state, run all scenarios in order, verify
    python run_scenarios.py --only S01,S06  # subset (no reset unless --reset)
    python run_scenarios.py --no-reset

Scenarios are sent one at a time and the harness waits for each message to finish, so the
results are deterministic. Messages enter through the same Normalize -> Process message path as
real IMAP mail; only the transport differs.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = os.environ.get("HARNESS_BASE", "http://localhost:5679/webhook")
DATA = Path(os.environ.get("HARNESS_DATA", ROOT / "generator" / "out"))
TOKEN = Path(os.environ.get("HARNESS_TOKEN_FILE", ROOT / "deploy" / ".harness_token")).read_text().strip()
MANIFEST = json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))
FILES = DATA / "files"
ALLOWED_SENDER = "demo.inbox@example.com"
BLOCKED_SENDER = "supplier@unknown-sender.example"
FINAL = {"done", "done_with_exceptions", "ignored_sender"}


def http(method, path, body=None, headers=None, timeout=60):
    h = {"X-Harness-Token": TOKEN, **(headers or {})}
    req = urllib.request.Request(BASE + path, data=body, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def multipart(fields, files):
    b = uuid.uuid4().hex
    out = b""
    for k, v in fields.items():
        out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    for k, (name, data) in files.items():
        out += (f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{name}"\r\n'
                f'Content-Type: application/octet-stream\r\n\r\n').encode() + data + b"\r\n"
    out += f"--{b}--\r\n".encode()
    return out, f"multipart/form-data; boundary={b}"


def report():
    code, data = http("GET", "/harness-report")
    if code != 200:
        sys.exit(f"report failed: {code} {data[:200]}")
    d = json.loads(data)
    return d[0] if isinstance(d, list) else d


def wait_finish(mid, replay, timeout=150):
    end = time.time() + timeout
    while time.time() < end:
        time.sleep(2.5)
        r = report()
        row = next((m for m in r["processed_messages"] if m["message_id"] == mid), None)
        ev = [a["event"] for a in r["audit_logs"] if a["message_id"] == mid]
        if row and row["status"] in FINAL and (not replay or "message_already_processed" in ev):
            time.sleep(1.5)  # let trailing log rows land
            return report()
    return report()


def check(sc, r, mid):
    ev = [a for a in r["audit_logs"] if a["message_id"] == mid]
    names = [a["event"] for a in ev]
    exc = [e for e in r["exceptions"] if e["message_id"] == mid]
    codes = [e["code"] for e in exc]
    ex = sc["expect"]
    bad = []
    for d in ex.get("docs", []):
        route, api = d.get("route"), d.get("api")
        if route == "rules" and "classified_by_rules" not in names:
            bad.append("not classified by rules")
        if route == "llm" and "classified_by_llm" not in names:
            bad.append("not classified by LLM")
        if route == "skip_duplicate_hash" and "duplicate_file_hash" not in names:
            bad.append("duplicate hash not detected")
        if api == "created" and not ({"created", "duplicate_409_treated_as_done"} & set(names)):
            bad.append("no API record created")
        if api == "created_after_retry":
            m = [re.search(r"after (\d+) attempt", a["detail"]) for a in ev if a["event"] == "created"]
            if not m or not m[0] or int(m[0].group(1)) < 2:
                bad.append("expected created after >=2 attempts")
        if api == "exception_no_retry" and "api_rejected_400" not in codes:
            bad.append("expected api_rejected_400")
        if api == "exception_alert" and "api_unauthorized" not in codes:
            bad.append("expected api_unauthorized")
    n_created = sum(1 for n in names if n == "created")
    n_docs = sum(1 for d in ex.get("docs", []) if str(d.get("api", "")).startswith("created"))
    if n_docs > 1 and n_created != n_docs:
        bad.append(f"expected {n_docs} created, got {n_created}")
    if ex.get("exception") and ex["exception"] not in codes:
        bad.append(f"expected exception {ex['exception']}, got {codes}")
    if ex.get("skipped") and ex["skipped"] not in names:
        bad.append(f"expected {ex['skipped']}")
    if not ex.get("exception") and not any(d.get("api", "").startswith("exception") for d in ex.get("docs", [])) and codes:
        bad.append(f"unexpected exceptions {codes}")
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--no-reset", action="store_true")
    ap.add_argument("--reset", action="store_true")
    a = ap.parse_args()
    only = set(a.only.split(",")) if a.only else None
    if (only is None and not a.no_reset) or a.reset:
        for _ in range(10):  # webhooks need a few seconds after a restart
            code, _ = http("POST", "/harness-reset", b"{}", {"Content-Type": "application/json"})
            if code == 200:
                break
            time.sleep(3)
        print("reset:", code)
        time.sleep(2)
    run = time.strftime("%H%M%S")
    ids = {sc["id"]: f"<h-{run}-{sc['id']}@harness.local>" for sc in MANIFEST["scenarios"]}
    results = []
    for sc in MANIFEST["scenarios"]:
        if only and sc["id"] not in only:
            continue
        act = sc.get("action") or {}
        if act.get("clear_hash_table_first"):
            http("POST", "/harness-clear-hashes", b"{}", {"Content-Type": "application/json"})
            time.sleep(1.5)
        replay = act.get("replay")
        mid = ids[replay] if replay else ids[sc["id"]]
        fields = {"from": ALLOWED_SENDER if sc["sender_role"] == "allowed" else BLOCKED_SENDER,
                  "subject": sc["subject"], "messageId": mid, "date": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        files = {f"attachment_{i}": (n, (FILES / n).read_bytes()) for i, n in enumerate(sc["attachments"])}
        body, ctype = multipart(fields, files)
        t0 = time.time()
        code, data = http("POST", "/harness-intake", body, {"Content-Type": ctype})
        if code != 200:
            results.append((sc["id"], sc["title"], [f"webhook {code}: {data[:120]!r}"], 0))
            continue
        r = wait_finish(mid, bool(replay))
        results.append((sc["id"], sc["title"], check(sc, r, mid), time.time() - t0))
        print(f"{sc['id']} {'PASS' if not results[-1][2] else 'FAIL'}  {sc['title']}", flush=True)
    print()
    fails = [x for x in results if x[2]]
    for sid, title, bad, secs in results:
        print(f"{sid:4} {'PASS' if not bad else 'FAIL'}  {secs:5.1f}s  {title}" + ("" if not bad else "\n        -> " + "; ".join(bad)))
    print(f"\n{len(results) - len(fails)}/{len(results)} passed")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
