"""Mock downstream API for the n8n finance-intake demo (stdlib only).

POST /v1/documents      create a record; behaviour is keyed by the document reference
GET  /health            liveness
GET  /_state            what the mock has stored + call counters (for the test harness)
POST /_reset            clear all state

Auth: "Authorization: Bearer demo-token". "readonly-token" -> 403, anything else -> 401.
Idempotency: the same Idempotency-Key (or same ref) twice -> 409 with the existing record id.

Reference tags (substring of "ref") force failure paths:
  RATE429  first 2 calls -> 429 (Retry-After: 2), then 201
  ERR500   first 2 calls -> 500, then 201
  BAD400   always 400 (validation error)
  AUTH401  always 401 (token revoked)
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOCK = threading.Lock()
STATE = {"records": {}, "by_key": {}, "calls": {}, "log": []}


def reset():
    STATE.update({"records": {}, "by_key": {}, "calls": {}, "log": []})


class H(BaseHTTPRequestHandler):
    def _send(self, code, body=None, headers=None):
        data = json.dumps(body if body is not None else {}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return None

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {"ok": True})
        if self.path == "/_state":
            with LOCK:
                return self._send(200, STATE)
        self._send(404, {"error": "not_found"})

    def do_POST(self):
        if self.path == "/_reset":
            with LOCK:
                reset()
            return self._send(200, {"ok": True})
        if self.path != "/v1/documents":
            return self._send(404, {"error": "not_found"})

        auth = self.headers.get("Authorization", "")
        body = self._body()
        ref = (body or {}).get("ref", "")
        key = self.headers.get("Idempotency-Key") or ref

        with LOCK:
            n = STATE["calls"][ref] = STATE["calls"].get(ref, 0) + 1
            code, resp, hdr = self._decide(auth, body, ref, key, n)
            STATE["log"].append({"ref": ref, "call": n, "status": code})
        self._send(code, resp, hdr)

    def _decide(self, auth, body, ref, key, n):
        if auth == "Bearer readonly-token":
            return 403, {"error": "forbidden"}, {}
        if auth != "Bearer demo-token" or "AUTH401" in ref:
            return 401, {"error": "unauthorized"}, {}
        if body is None or not ref or "BAD400" in ref:
            return 400, {"error": "validation_failed", "detail": "ref/type/customer invalid"}, {}
        if key in STATE["by_key"]:
            return 409, {"error": "duplicate", "id": STATE["by_key"][key]}, {}
        if "RATE429" in ref and n <= 2:
            return 429, {"error": "rate_limited"}, {"Retry-After": "2"}
        if "ERR500" in ref and n <= 2:
            return 500, {"error": "internal"}, {}
        rid = f"rec_{len(STATE['records']) + 1:05d}"
        STATE["records"][rid] = body
        STATE["by_key"][key] = rid
        return 201, {"id": rid}, {}


if __name__ == "__main__":
    print("mock API on :8080")
    ThreadingHTTPServer(("0.0.0.0", 8080), H).serve_forever()
