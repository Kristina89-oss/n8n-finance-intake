"""Generates the n8n workflow JSON files (import with `n8n import:workflow`).

    python build_workflows.py

Workflows (ids are fixed so Execute Workflow nodes can reference them):
  01 Intake (IMAP)        mailbox trigger -> normalize -> 02 per message
  01b Harness entry       webhook (test only) -> same normalize -> 02 per message
  02 Process Message      dedup by Message-ID, sender allowlist, fan-out, ZIP handling -> 03 per file
  03 Process File         SHA-256 dedup, text extraction, Tier-1 rules, Tier-2 LLM, API push w/ retries, logging
  04 Error Handler        global error workflow: exception row + Slack
  05 Daily Metrics        scheduled summary to Slack
"""
import json
from pathlib import Path

HERE = Path(__file__).parent
TABLES = json.loads((HERE.parent / "deploy" / "table_ids.json").read_text())

ID = {"intake": "wfIntake00000001", "harness": "wfHarness0000001", "message": "wfMessage0000001",
      "file": "wfFile0000000001", "error": "wfError000000001", "metrics": "wfMetrics00000001"}
CRED_IMAP = {"imap": {"id": "tBPU10O2Y45MGAf2", "name": "IMAP account"}}
CRED_API = {"httpHeaderAuth": {"id": "mockapitoken0001", "name": "Mock API token"}}
CRED_GEMINI = {"httpHeaderAuth": {"id": "geminikey0000001", "name": "Gemini API key"}}
CRED_HARNESS = {"httpHeaderAuth": {"id": "harnessauth00001", "name": "Harness webhook token"}}

COLS = {  # table -> columns (for the resource mapper schema)
    "senders": ["email", "customer_code", "active", "note"],
    "processed_messages": ["message_id", "received_at", "sender", "subject", "status", "attachments", "execution_id"],
    "processed_files": ["sha256", "message_id", "filename", "doc_type", "customer_code", "route", "confidence", "api_record_id", "status"],
    "audit_logs": ["ts", "execution_id", "message_id", "sha256", "stage", "level", "event", "detail"],
    "exceptions": ["ts", "execution_id", "message_id", "filename", "sha256", "code", "severity", "detail", "status"],
}
TYPES = {"received_at": "date", "ts": "date", "attachments": "number", "confidence": "number", "active": "boolean"}


class WF:
    def __init__(self, key, name):
        self.key, self.name, self.nodes, self.conns = key, name, [], {}
        self.settings = {"executionOrder": "v1"}

    def add(self, name, type_, params=None, ver=1, pos=(0, 0), creds=None, **extra):
        n = {"parameters": params or {}, "id": f"{self.key}-{len(self.nodes) + 1:03d}", "name": name,
             "type": type_, "typeVersion": ver, "position": list(pos)}
        if creds:
            n["credentials"] = creds
        n.update(extra)
        self.nodes.append(n)
        return name

    def link(self, src, dst, out=0):
        outs = self.conns.setdefault(src, {"main": []})["main"]
        while len(outs) <= out:
            outs.append([])
        outs[out].append({"node": dst, "type": "main", "index": 0})

    def chain(self, *names):
        for a, b in zip(names, names[1:]):
            self.link(a, b)

    def save(self):
        doc = {"id": ID[self.key], "name": self.name, "nodes": self.nodes, "connections": self.conns,
               "settings": self.settings, "active": False, "versionId": f"{self.key}-v1"}
        (HERE / f"{self.name.split(' ')[0].lower()}_{self.key}.json").write_text(json.dumps(doc, indent=2, ensure_ascii=False))


def code(w, name, js, pos, **extra):
    return w.add(name, "n8n-nodes-base.code", {"jsCode": js.strip()}, 2, pos, **extra)


def rl(table):
    return {"__rl": True, "mode": "id", "value": TABLES[table]}


def schema(table):
    return [{"id": c, "displayName": c, "required": False, "defaultMatch": False, "display": True,
             "type": TYPES.get(c, "string"), "canBeUsedToMatch": True} for c in COLS[table]]


def dt_get(w, name, table, filters=None, pos=(0, 0), all_=False, once=False):
    p = {"resource": "row", "operation": "get", "dataTableId": rl(table), "matchType": "allConditions",
         "filters": {"conditions": [{"keyName": k, "condition": "eq", "keyValue": v} for k, v in (filters or {}).items()]},
         "returnAll": bool(all_), "options": {}}
    if not all_:
        p["limit"] = 1
    extra = {"alwaysOutputData": True}
    if once:
        extra["executeOnce"] = True
    return w.add(name, "n8n-nodes-base.dataTable", p, 1.1, pos, **extra)


def dt_write(w, name, table, values, pos, op="insert", match=None):
    p = {"resource": "row", "operation": op, "dataTableId": rl(table),
         "columns": {"mappingMode": "defineBelow", "value": values, "matchingColumns": list(match or {}),
                     "schema": schema(table), "attemptToConvertTypes": False, "convertFieldsToString": False},
         "options": {}}
    if op == "upsert":
        p["matchType"] = "allConditions"
        p["filters"] = {"conditions": [{"keyName": k, "condition": "eq", "keyValue": v} for k, v in match.items()]}
    return w.add(name, "n8n-nodes-base.dataTable", p, 1.1, pos)


def if_(w, name, left, pos, op="string", operation="equals", right=""):
    cond = {"id": "c1", "leftValue": left, "rightValue": right, "operator": {"type": op, "operation": operation}}
    if operation in ("exists", "notExists", "true", "false"):
        cond["operator"]["singleValue"] = True
    return w.add(name, "n8n-nodes-base.if", {"conditions": {
        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
        "conditions": [cond], "combinator": "and"}, "options": {}}, 2.2, pos)


def exec_wf(w, name, key, pos, mode="each"):
    return w.add(name, "n8n-nodes-base.executeWorkflow", {
        "source": "database", "workflowId": {"__rl": True, "value": ID[key], "mode": "id"},
        "mode": mode, "options": {"waitForSubWorkflow": True}}, 1.2, pos)


def start(w, pos=(0, 0)):
    return w.add("Start", "n8n-nodes-base.executeWorkflowTrigger", {"inputSource": "passthrough"}, 1.1, pos)


# --------------------------------------------------------------------------------------------
NORMALIZE_JS = """
// Normalises an IMAP item or a harness webhook item into one message record (+ binary attachments).
const out = [];
for (const item of $input.all()) {
  const j = item.json || {};
  const b = (j.body && typeof j.body === 'object' && !j.from) ? j.body : j;
  const bin = item.binary || {};
  const fromRaw = b.from?.value?.[0]?.address || b.from?.address || (typeof b.from === 'string' ? b.from : '') || b.sender || '';
  const m = String(fromRaw).match(/<([^>]+)>/);
  const sender = (m ? m[1] : String(fromRaw)).trim().toLowerCase();
  const subject = String(b.subject || '');
  const when = new Date(b.date || b.received_at || Date.now());
  const received = isNaN(when) ? new Date().toISOString() : when.toISOString();
  let mid = b.messageId || b.message_id || b.headers?.['message-id'] || '';
  if (!mid) mid = 'synthetic:' + sender + '|' + subject + '|' + received;
  out.push({ json: { message_id: String(mid).trim(), sender, subject, received_at: received,
                     attachment_count: Object.keys(bin).length }, binary: bin });
}
return out;
"""


def build_intake():
    for key, name, trigger in (("intake", "01 Intake (IMAP)", "imap"), ("harness", "01b Harness entry", "webhook")):
        w = WF(key, name)
        w.settings["errorWorkflow"] = ID["error"]
        if trigger == "imap":
            t = w.add("Email Trigger (IMAP)", "n8n-nodes-base.emailReadImap", {
                "mailbox": "INBOX", "postProcessAction": "read", "format": "resolved",
                "dataPropertyAttachmentsPrefixName": "attachment_",
                "options": {"customEmailConfig": "[\"UNSEEN\"]", "forceReconnect": 60}},
                2.2, (0, 0), creds=CRED_IMAP)
        else:
            t = w.add("Harness webhook", "n8n-nodes-base.webhook", {
                "httpMethod": "POST", "path": "harness-intake", "authentication": "headerAuth",
                "responseMode": "onReceived", "options": {}}, 2, (0, 0), creds=CRED_HARNESS,
                webhookId="7d2f4a1e-5b0c-4c63-9a8e-1f3b2c4d5e6f")
        n = code(w, "Normalize message", NORMALIZE_JS, (260, 0))
        e = exec_wf(w, "Process message", "message", (520, 0))
        w.chain(t, n, e)
        w.save()


# --------------------------------------------------------------------------------------------
def build_message():
    w = WF("message", "02 Process Message")
    w.settings["errorWorkflow"] = ID["error"]
    s = start(w, (0, 0))
    ls = dt_get(w, "Load settings", "settings", all_=True, once=True, pos=(240, 0))
    rm = code(w, "Restore msg", """
const base = $('Start').first();
const settings = {};
for (const r of $('Load settings').all()) if (r.json.key) settings[r.json.key] = r.json.value;
return [{ json: { ...base.json, settings }, binary: base.binary }];
""", (480, 0))
    gm = dt_get(w, "Get message row", "processed_messages", {"message_id": "={{ $json.message_id }}"}, (720, 0))
    md = code(w, "Message decision", """
// Message-level idempotency: a message already finished is never processed twice.
// A row stuck in 'processing' (crashed run) is picked up again; file-level hashes protect the rest.
const ctx = $('Restore msg').first();
const row = $json.id ? $json : null;
const skip = !!row && ['done', 'done_with_exceptions'].includes(row.status);
const trail = skip ? [{ stage: 'intake', level: 'info', event: 'message_already_processed', detail: 'status=' + row.status }] : [];
return [{ json: { ...ctx.json, skip, claim_exists: !!row, trail }, binary: ctx.binary }];
""", (960, 0))
    sk = if_(w, "Already processed?", "={{ $json.skip }}", (1200, 0), op="boolean", operation="true")
    gs = dt_get(w, "Get sender", "senders", {"email": "={{ $json.sender }}"}, (1440, 100))
    sd = code(w, "Sender decision", """
const ctx = $('Message decision').first();
const allowed = !!$json.id && $json.active !== false;
const trail = allowed ? [] : [{ stage: 'intake', level: 'warn', event: 'sender_not_allowed', detail: ctx.json.sender }];
return [{ json: { ...ctx.json, allowed, msg_status: allowed ? 'processing' : 'ignored_sender', trail }, binary: ctx.binary }];
""", (1680, 100))
    um = dt_write(w, "Upsert message", "processed_messages", {
        "message_id": "={{ $json.message_id }}", "received_at": "={{ $json.received_at }}",
        "sender": "={{ $json.sender }}", "subject": "={{ $json.subject }}", "status": "={{ $json.msg_status }}",
        "attachments": "={{ $json.attachment_count }}", "execution_id": "={{ $execution.id }}"},
        (1920, 100), op="upsert", match={"message_id": "={{ $json.message_id }}"})
    al = if_(w, "Sender allowed?", "={{ $('Sender decision').first().json.allowed }}", (2160, 100), op="boolean", operation="true")

    rb = code(w, "Restore after claim", """
const ctx = $('Sender decision').first();
return [{ json: ctx.json, binary: ctx.binary }];
""", (2280, -120))
    fo = code(w, "Fan out attachments", """
// One item per attachment; invalid ones are flagged (reject) and still go to the file workflow, which logs them.
const ctx = $input.first();
const s = ctx.json.settings;
const okExt = String(s.allowed_extensions || '').split(',').map(x => x.trim().toLowerCase());
const maxBytes = Number(s.max_attachment_mb || 15) * 1024 * 1024;
const base = { message_id: ctx.json.message_id, sender: ctx.json.sender, subject: ctx.json.subject,
               received_at: ctx.json.received_at, settings: s, origin: 'attachment' };
const bin = ctx.binary || {};
const keys = Object.keys(bin);
if (!keys.length) return [{ json: { ...base, filename: '(no attachments)', kind: 'file', reject: true, exception: null,
  trail: [{ stage: 'fanout', level: 'info', event: 'no_attachments', detail: '' }] } }];
const out = [];
for (const k of keys) {
  const b = bin[k];
  const filename = b.fileName || k;
  const ext = (filename.split('.').pop() || '').toLowerCase();
  const size = (await this.helpers.getBinaryDataBuffer(0, k)).length;
  const item = { ...base, filename, ext, size, kind: ext === 'zip' ? 'zip' : 'file', reject: false, exception: null, trail: [] };
  if (!okExt.includes(ext)) { item.reject = true; item.kind = 'file';
    item.exception = { code: 'unsupported_format', severity: 'medium', detail: filename + ' (.' + ext + ') is not allowed' };
    item.trail.push({ stage: 'fanout', level: 'warn', event: 'unsupported_format', detail: filename }); }
  else if (size > maxBytes) { item.reject = true; item.kind = 'file';
    item.exception = { code: 'file_too_large', severity: 'medium', detail: filename + ' is ' + size + ' bytes' };
    item.trail.push({ stage: 'fanout', level: 'warn', event: 'file_too_large', detail: filename }); }
  const bdata = item.kind === 'zip' ? { ...b, mimeType: 'application/zip', fileExtension: 'zip' } : b;
  out.push({ json: item, binary: item.reject ? undefined : { data: bdata } });
}
return out;
""", (2520, 0))
    sw = w.add("File or ZIP", "n8n-nodes-base.switch", {"rules": {"values": [
        {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
                        "conditions": [{"id": "z", "leftValue": "={{ $json.kind }}", "rightValue": "zip",
                                        "operator": {"type": "string", "operation": "equals"}}], "combinator": "and"},
         "renameOutput": True, "outputKey": "zip"}]},
        "options": {"fallbackOutput": "extra", "renameFallbackOutput": "file"}}, 3.2, (2640, 0))
    zp = w.add("Unzip", "n8n-nodes-base.compression", {"operation": "decompress", "binaryPropertyName": "data",
                                                       "outputPrefix": "file_"}, 1.1, (2880, -120),
               onError="continueErrorOutput")
    ze = code(w, "ZIP entries", """
// Single-level ZIP only: nested archives and oversize/odd archives reject the whole archive.
const s = $('Sender decision').first().json.settings;
const okExt = String(s.allowed_extensions || '').split(',').map(x => x.trim().toLowerCase());
const maxEntries = Number(s.max_zip_entries || 50), maxBytes = Number(s.max_attachment_mb || 15) * 1024 * 1024;
const src = $('Fan out attachments').all().filter(i => i.json.kind === 'zip');
const out = [];
let n = 0;
for (const item of $input.all()) {
  const parent = (src[n++] || src[0]).json;
  const base = { message_id: parent.message_id, sender: parent.sender, subject: parent.subject, received_at: parent.received_at, settings: s };
  const bin = item.binary || {};
  const keys = Object.keys(bin).filter(k => k.startsWith('file_'));
  const names = keys.map(k => bin[k].fileName || k);
  const rej = (code, detail) => out.push({ json: { ...base, filename: parent.filename, ext: 'zip', origin: 'attachment', reject: true,
      exception: { code, severity: 'medium', detail }, trail: [{ stage: 'zip', level: 'warn', event: code, detail }] } });
  const files = keys.map((k, i) => [k, names[i]]).filter(([k, nm]) => !nm.endsWith('/'));
  if (!files.length) { rej('invalid_archive', parent.filename + ' contains no files'); continue; }
  if (files.length > maxEntries) { rej('archive_too_large', parent.filename + ' has ' + files.length + ' entries'); continue; }
  const nested = files.find(([k, nm]) => nm.toLowerCase().endsWith('.zip'));
  if (nested) { rej('nested_archive', parent.filename + ' contains ' + nested[1]); continue; }
  for (const [k, nm] of files) {
    const filename = nm.split('/').pop();
    const ext = (filename.split('.').pop() || '').toLowerCase();
    const size = (await this.helpers.getBinaryDataBuffer(0, k)).length;
    const it = { ...base, filename, ext, size, origin: 'zip:' + parent.filename, reject: false, exception: null, trail: [] };
    if (!okExt.includes(ext) || size > maxBytes) {
      it.reject = true;
      it.exception = { code: !okExt.includes(ext) ? 'unsupported_format' : 'file_too_large', severity: 'medium', detail: filename + ' in ' + parent.filename };
      it.trail.push({ stage: 'zip', level: 'warn', event: it.exception.code, detail: it.exception.detail });
      out.push({ json: it });
    } else out.push({ json: it, binary: { data: bin[k] } });
  }
}
return out;
""", (3120, -160))
    zi = code(w, "Invalid ZIP", """
const s = $('Sender decision').first().json.settings;
const src = $('Fan out attachments').all().filter(i => i.json.kind === 'zip');
return $input.all().map((item, i) => {
  const p = (src[i] || src[0]).json;
  const detail = p.filename + ' could not be opened: ' + (item.json.error?.message || item.json.error || 'unknown');
  return { json: { message_id: p.message_id, sender: p.sender, subject: p.subject, received_at: p.received_at, settings: s,
    filename: p.filename, ext: 'zip', origin: 'attachment', reject: true,
    exception: { code: 'invalid_archive', severity: 'medium', detail },
    trail: [{ stage: 'zip', level: 'warn', event: 'invalid_archive', detail }] } };
});
""", (3120, 40))
    ef = exec_wf(w, "Process file", "file", (3400, 0))
    w.nodes[-1]["alwaysOutputData"] = True
    ge = dt_get(w, "Get exceptions", "exceptions", {"message_id": "={{ $('Restore msg').first().json.message_id }}"},
                (3640, 0), all_=True, once=True)
    fs = code(w, "Final status", """
const ctx = $('Restore msg').first().json;
const n = $('Get exceptions').all().filter(r => r.json.id).length;
return [{ json: { ...ctx, msg_status: n ? 'done_with_exceptions' : 'done', exception_count: n,
  trail: [{ stage: 'intake', level: n ? 'warn' : 'info', event: 'message_finished', detail: 'exceptions=' + n }] } }];
""", (3880, 0))
    uf = dt_write(w, "Upsert final status", "processed_messages", {
        "message_id": "={{ $json.message_id }}", "received_at": "={{ $json.received_at }}",
        "sender": "={{ $json.sender }}", "subject": "={{ $json.subject }}", "status": "={{ $json.msg_status }}",
        "attachments": "={{ $json.attachment_count }}", "execution_id": "={{ $execution.id }}"},
        (4120, 0), op="upsert", match={"message_id": "={{ $json.message_id }}"})

    # audit-only exits (already processed / sender not allowed)
    ar = code(w, "Audit rows", """
const src = $('Sender decision').isExecuted ? $('Sender decision').first() : $('Message decision').first();
const j = src.json, ts = new Date().toISOString();
return (j.trail || []).map(t => ({ json: { ts, execution_id: String($execution.id), message_id: j.message_id, sha256: '',
  stage: t.stage, level: t.level, event: t.event, detail: String(t.detail || '').slice(0, 1000) } }));
""", (2400, 260))
    ai = dt_write(w, "Write audit", "audit_logs", {c: "={{ $json." + c + " }}" for c in COLS["audit_logs"]}, (2640, 260))

    w.chain(s, ls, rm, gm, md, sk)
    w.link(sk, ar, 0)          # skip -> audit
    w.link(sk, gs, 1)          # not processed -> sender check
    w.chain(gs, sd, um, al)
    w.link(al, rb, 0)
    w.chain(rb, fo)
    w.link(al, ar, 1)
    ur = code(w, "Unknown sender row", """
// Unknown sender with attachments = something a person should look at (mail without attachments stays audit-only).
const j = $('Sender decision').first().json;
if (!(j.attachment_count > 0)) return [];
return [{ json: { ts: new Date().toISOString(), execution_id: String($execution.id), message_id: j.message_id, filename: j.subject || '(no subject)',
  sha256: '', code: 'sender_not_allowed', severity: 'medium', detail: j.sender + ' sent ' + j.attachment_count + ' attachment(s); nothing was processed', status: 'open' } }];
""", (2400, 420))
    ue = dt_write(w, "Insert exception", "exceptions", {c: "={{ $json." + c + " }}" for c in COLS["exceptions"]}, (2640, 420))
    ut = code(w, "Unknown sender text", """
const j = $('Sender decision').first().json;
const s = j.settings || {};
if (!(j.attachment_count > 0) || !s.slack_webhook_url) return [];
const link = s.form_url ? s.form_url + '?' + encodeURIComponent('Sender email') + '=' + encodeURIComponent(j.sender) : '';
return [{ json: { slack_url: s.slack_webhook_url, text: [':no_entry: *E-mail from an unknown sender*', '*From:* ' + j.sender, '*Subject:* ' + (j.subject || '(no subject)'),
  '*Attachments:* ' + j.attachment_count + ' (not opened, not processed)',
  '*What happened:* The sender is not on the allowed list, so the e-mail was ignored for safety.',
  '*What to do:* If you know this sender, ' + (link ? '<' + link + '|add them here>' : 'add them to the Senders list') + ' and ask them to send the e-mail again.',
  '_Technical: sender_not_allowed, execution ' + $execution.id + '_'].join('\\n') } }];
""", (2400, 560))
    us = w.add("Slack alert", "n8n-nodes-base.httpRequest", {"method": "POST", "url": "={{ $json.slack_url }}", "sendBody": True,
        "specifyBody": "json", "jsonBody": "={{ JSON.stringify({ text: $json.text }) }}", "options": {"timeout": 10000}},
        4.2, (2640, 560), onError="continueRegularOutput")
    w.link(al, ur, 1)
    w.link(al, ut, 1)
    w.chain(ur, ue)
    w.chain(ut, us)
    w.chain(ar, ai)
    w.chain(fo, sw)
    w.link(sw, zp, 0)
    w.link(sw, ef, 1)
    w.link(zp, ze, 0)
    w.link(zp, zi, 1)
    w.link(ze, ef)
    w.link(zi, ef)
    w.chain(ef, ge, fs, uf)
    w.save()


# --------------------------------------------------------------------------------------------
def build_file():
    w = WF("file", "03 Process File")
    w.settings["errorWorkflow"] = ID["error"]
    s = start(w, (0, 0))
    rj = if_(w, "Rejected earlier?", "={{ $json.reject }}", (220, 0), op="boolean", operation="true")
    hf = code(w, "Hash file", """
// SHA-256 of the raw bytes; CSV text is read here, everything else is extracted later.
const it = $input.first();
const j = it.json;
const buf = await this.helpers.getBinaryDataBuffer(0, 'data');
const sha = require('crypto').createHash('sha256').update(buf).digest('hex');
const text = (j.ext === 'csv' || j.ext === 'txt') ? buf.toString('utf8').slice(0, 20000) : '';
return [{ json: { ...j, sha256: sha, text, trail: [...(j.trail || []), { stage: 'hash', level: 'info', event: 'sha256', detail: sha }] }, binary: it.binary }];
""", (460, 100))
    gd = dt_get(w, "Get file by hash", "processed_files", {"sha256": "={{ $json.sha256 }}", "status": "done"}, (700, 100))
    dd = code(w, "Dup decision", """
// File-level idempotency: same bytes already processed successfully -> skip, no second record.
const ctx = $('Hash file').first();
const dup = !!$json.id;
const trail = [...ctx.json.trail];
let outcome = null;
if (dup) { outcome = 'skipped_duplicate';
  trail.push({ stage: 'dedup', level: 'info', event: 'duplicate_file_hash', detail: 'already processed as ' + ($json.filename || '') + ' (message ' + ($json.message_id || '') + ')' }); }
return [{ json: { ...ctx.json, dup, outcome, trail }, binary: ctx.binary }];
""", (940, 100))
    di = if_(w, "Duplicate?", "={{ $json.dup }}", (1180, 100), op="boolean", operation="true")
    lr = dt_get(w, "Load rules", "classification_rules", all_=True, once=True, pos=(1420, 200))
    lc = dt_get(w, "Load customers", "customers", all_=True, once=True, pos=(1660, 200))
    rc = code(w, "Restore file", """
const ctx = $('Dup decision').first();
const bin = ctx.binary ? { ...ctx.binary } : ctx.binary;
if (bin && ctx.json.ext === 'docx') bin.data = { ...bin.data, mimeType: 'application/zip', fileExtension: 'zip' };  // DOCX is a ZIP container
return [{ json: ctx.json, binary: bin }];
""", (1900, 200))
    sx = w.add("Which format?", "n8n-nodes-base.switch", {"rules": {"values": [
        {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
                        "conditions": [{"id": "p", "leftValue": "={{ $json.ext }}", "rightValue": "pdf",
                                        "operator": {"type": "string", "operation": "equals"}}], "combinator": "and"},
         "renameOutput": True, "outputKey": "pdf"},
        {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
                        "conditions": [{"id": "d", "leftValue": "={{ $json.ext }}", "rightValue": "docx",
                                        "operator": {"type": "string", "operation": "equals"}}], "combinator": "and"},
         "renameOutput": True, "outputKey": "docx"}]},
        "options": {"fallbackOutput": "extra", "renameFallbackOutput": "other"}}, 3.2, (2140, 200))
    xp = w.add("Extract PDF text", "n8n-nodes-base.extractFromFile", {"operation": "pdf", "binaryPropertyName": "data", "options": {}},
               1.1, (2400, 80), onError="continueRegularOutput")
    xd = w.add("Unzip DOCX", "n8n-nodes-base.compression", {"operation": "decompress", "binaryPropertyName": "data",
                                                            "outputPrefix": "file_"}, 1.1, (2400, 220), onError="continueRegularOutput")
    xt = code(w, "DOCX text", """
let xml = '';
for (const item of $input.all()) {
  for (const [k, b] of Object.entries(item.binary || {})) {
    if ((b.fileName || '').endsWith('document.xml')) {
      xml = (await this.helpers.getBinaryDataBuffer(0, k)).toString('utf8');
    }
  }
}
const text = xml.replace(/<\\/w:p>/g, '\\n').replace(/<\\/w:tc>/g, ' | ').replace(/<[^>]+>/g, '')
  .replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"');
return [{ json: { text } }];
""", (2640, 220))
    xo = code(w, "Text passthrough", """
const j = $('Restore file').first().json;
return [{ json: { text: j.text || '' } }];
""", (2400, 360))
    c1 = code(w, "Tier 1 rules", """
// Tier 1: deterministic rules from the editable Data Tables (file name, subject alias, CSV header, content fingerprint).
const ctx = $('Restore file').first();
const j = ctx.json;
const text = String($json.text ?? j.text ?? '');
const mk = p => (p || '').startsWith('(?i)') ? new RegExp(p.slice(4), 'i') : new RegExp(p);  // table patterns: JS regex, optional (?i) prefix
const rules = $('Load rules').all().map(r => r.json).filter(r => r.id && r.active !== false).sort((a, b) => a.priority - b.priority);
const customers = $('Load customers').all().map(r => r.json).filter(r => r.id && r.active !== false);
const hay = { filename: j.filename || '', subject: j.subject || '', csv_header: j.ext === 'csv' ? (text.split(/\\r?\\n/)[0] || '') : '', content: text };
let docType = null, ruleHit = '';
for (const r of rules) {
  let re; try { re = mk(r.pattern); } catch (e) { continue; }
  const v = hay[r.match_field];
  if (v && re.test(v)) { docType = r.doc_type; ruleHit = r.match_field + ' ~ ' + r.pattern; break; }
}
let cust = null, custHow = '';
for (const c of customers) if (c.account_no && text.includes(c.account_no)) { cust = c.customer_code; custHow = 'account_no in content'; break; }
if (!cust) for (const c of customers) {
  if (!c.filename_hint) continue;
  try { if (mk(c.filename_hint).test(j.filename || '')) { cust = c.customer_code; custHow = 'filename_hint'; break; } } catch (e) {}
}
let ref = (text.match(/(?:Remittance No|Advice No|Reference)\\s*[:#]?\\s*([A-Za-z0-9._\\-]+)/i) || [])[1];
if (!ref && j.ext === 'csv') { const first = (text.split(/\\r?\\n/)[1] || '').split(',')[0]; if (first) ref = first.replace(/-\\d+$/, ''); }
if (!ref) ref = 'SHA-' + j.sha256.slice(0, 12);
const route = docType && cust ? 'rules' : 'needs_llm';
const trail = [...j.trail, { stage: 'tier1', level: 'info', event: route === 'rules' ? 'classified_by_rules' : 'no_confident_rule_match',
  detail: 'doc_type=' + (docType || '-') + ' (' + (ruleHit || '-') + '), customer=' + (cust || '-') + ' (' + (custHow || '-') + ')' }];
return [{ json: { ...j, text: text.slice(0, 6000), doc_type: docType, customer_code: cust, reference: ref, route,
  confidence: route === 'rules' ? 1 : 0, trail }, binary: ctx.binary }];
""", (2880, 200))
    rt = if_(w, "Rules matched?", "={{ $json.route }}", (3120, 200), operation="equals", right="rules")

    bl = code(w, "Build LLM request", """
// Tier 2: strict structured output; unknown stays unknown, never guessed.
const it = $input.first();
const j = it.json, s = j.settings;
const customers = $('Load customers').all().map(r => r.json).filter(r => r.id);
const types = ['remittance', 'deduction_report', 'statement', 'unknown'];
const prompt = 'You classify finance back-office documents (remittance advices, deduction reports, statements of account) for a vendor.\\n' +
  'Return JSON only. doc_type must be one of: ' + types.join(', ') + '. Use "unknown" if the document is none of these or you are not sure.\\n' +
  'customer_code must be one of: ' + customers.map(c => c.customer_code + ' (' + c.name + ', account ' + c.account_no + ')').join('; ') +
  ', or "UNKNOWN". Never guess: if the customer is not clearly printed in the document, answer UNKNOWN.\\n' +
  'confidence is your honest 0..1 certainty. reference is the document/remittance number printed on it, or "".\\n' +
  'File name: ' + j.filename + '\\nEmail subject: ' + j.subject + '\\n';
const parts = [{ text: prompt }];
if (j.ext === 'jpg' || j.ext === 'jpeg') {
  const buf = await this.helpers.getBinaryDataBuffer(0, 'data');
  parts.push({ inline_data: { mime_type: 'image/jpeg', data: buf.toString('base64') } });
} else if (j.ext === 'pdf' && !String(j.text).trim()) {
  const buf = await this.helpers.getBinaryDataBuffer(0, 'data');
  parts.push({ inline_data: { mime_type: 'application/pdf', data: buf.toString('base64') } });
} else parts.push({ text: 'Document text:\\n' + String(j.text).slice(0, 6000) });
const body = { contents: [{ role: 'user', parts }], generationConfig: { temperature: 0, responseMimeType: 'application/json',
  responseSchema: { type: 'OBJECT', required: ['doc_type', 'customer_code', 'confidence', 'reference'], properties: {
    doc_type: { type: 'STRING', enum: types }, customer_code: { type: 'STRING' }, confidence: { type: 'NUMBER' }, reference: { type: 'STRING' } } } } };
const model = s.llm_model || 'gemini-2.5-flash';
return [{ json: { ...j, llm_url: 'https://generativelanguage.googleapis.com/v1beta/models/' + model + ':generateContent', llm_body: body }, binary: it.binary }];
""", (3360, 340))
    lm = w.add("Gemini classify", "n8n-nodes-base.httpRequest", {
        "method": "POST", "url": "={{ $json.llm_url }}", "authentication": "genericCredentialType",
        "genericAuthType": "httpHeaderAuth", "sendBody": True, "specifyBody": "json",
        "jsonBody": "={{ JSON.stringify($json.llm_body) }}", "options": {"timeout": 60000}}, 4.2, (3600, 340),
        creds=CRED_GEMINI, retryOnFail=True, maxTries=3, waitBetweenTries=5000, onError="continueRegularOutput")
    vl = code(w, "Validate LLM answer", """
// Strict validation: schema, known customer, confidence >= threshold. Otherwise an exception, not a guess.
const ctx = $('Build LLM request').first();
const j = { ...ctx.json }; delete j.llm_body; delete j.llm_url;
const customers = $('Load customers').all().map(r => r.json).filter(r => r.id);
const th = Number(j.settings.llm_confidence_threshold || 0.85);
let p = null, err = '';
try { p = JSON.parse($json.candidates?.[0]?.content?.parts?.[0]?.text); }
catch (e) { err = String($json.error?.message || $json.error || ($json.candidates ? 'unparsable answer' : 'no answer')); }
const trail = [...j.trail];
const ok = p && ['remittance', 'deduction_report', 'statement'].includes(p.doc_type)
  && customers.some(c => c.customer_code === p.customer_code) && Number(p.confidence) >= th;
if (ok) {
  trail.push({ stage: 'tier2', level: 'info', event: 'classified_by_llm', detail: p.doc_type + '/' + p.customer_code + ' conf=' + p.confidence });
  const ref = /^[A-Za-z0-9._\\-]{4,}$/.test(p.reference || '') ? p.reference : j.reference;
  return [{ json: { ...j, doc_type: p.doc_type, customer_code: p.customer_code, route: 'llm', confidence: Number(p.confidence), reference: ref, trail, outcome: null } }];
}
const code = p ? 'low_confidence' : 'llm_unavailable';
const detail = p ? 'LLM said ' + JSON.stringify(p) + ' (threshold ' + th + ')' : err;
trail.push({ stage: 'tier2', level: 'warn', event: code, detail });
return [{ json: { ...j, outcome: 'exception', exception: { code, severity: code === 'llm_unavailable' ? 'high' : 'medium', detail }, trail } }];
""", (3840, 340))
    lo = if_(w, "LLM accepted?", "={{ $json.outcome }}", (4080, 340), operation="notEquals", right="exception")

    pa = code(w, "Prepare API call", """
const j = $input.first().json;
const s = j.settings;
return [{ json: { ...j, api_url: String(s.api_base_url).replace(/\\/$/, '') + '/v1/documents',
  api_body: { ref: j.reference, type: j.doc_type, customer: j.customer_code, sha256: j.sha256, filename: j.filename,
              message_id: j.message_id, source: j.origin } } }];
""", (4320, 200))
    pp = w.add("POST to API", "n8n-nodes-base.httpRequest", {
        "method": "POST", "url": "={{ $json.api_url }}", "authentication": "genericCredentialType",
        "genericAuthType": "httpHeaderAuth", "sendHeaders": True,
        "headerParameters": {"parameters": [{"name": "Idempotency-Key", "value": "={{ $json.sha256 }}"}]},
        "sendBody": True, "specifyBody": "json", "jsonBody": "={{ JSON.stringify($json.api_body) }}",
        "options": {"timeout": 20000, "response": {"response": {"fullResponse": True, "neverError": True}}}},
        4.2, (4560, 200), creds=CRED_API)
    ca = code(w, "Classify API result", """
// Error classification: 2xx ok | 409 duplicate = already done | 429/5xx retry with backoff | 400/401/403 stop and raise.
const j = { ...$('Prepare API call').first().json };
const status = $json.statusCode, body = $json.body || {};
const attempt = $runIndex, max = Number(j.settings.api_max_retries || 3), base = Number(j.settings.api_backoff_seconds || 2);
const trail = [...j.trail];
const ex = (code, severity, detail) => ({ ...j, outcome: 'exception', exception: { code, severity, detail }, trail: [...trail, { stage: 'api', level: 'error', event: code, detail }] });
let out;
if (status === 200 || status === 201) {
  out = { ...j, outcome: 'done', api_record_id: body.id || '', trail: [...trail, { stage: 'api', level: 'info', event: 'created', detail: 'record ' + body.id + ' after ' + (attempt + 1) + ' attempt(s)' }] };
} else if (status === 409) {
  out = { ...j, outcome: 'done', api_record_id: body.id || '', trail: [...trail, { stage: 'api', level: 'info', event: 'duplicate_409_treated_as_done', detail: 'record ' + body.id }] };
} else if (status === 429 || status >= 500 || status === undefined) {
  if (attempt < max) {
    const ra = Number($json.headers?.['retry-after']);
    out = { ...j, outcome: 'retry', wait_s: ra > 0 ? ra : base * Math.pow(2, attempt) };
  } else out = ex('retries_exhausted', 'high', 'API still returned ' + status + ' after ' + (attempt + 1) + ' attempts');
} else if (status === 401) out = ex('api_unauthorized', 'high', 'API returned 401: token missing/expired - stop and alert');
else if (status === 403) out = ex('api_forbidden', 'high', 'API returned 403: token lacks permission');
else out = ex('api_rejected_' + status, 'medium', 'API returned ' + status + ': ' + JSON.stringify(body).slice(0, 300));
return [{ json: out }];
""", (4800, 200))
    ro = if_(w, "Retry?", "={{ $json.outcome }}", (5040, 200), operation="equals", right="retry")
    wt = w.add("Backoff wait", "n8n-nodes-base.wait", {"resume": "timeInterval", "amount": "={{ $json.wait_s }}", "unit": "seconds"},
               1.1, (5040, 380), webhookId="2b6c1d0e-8f3a-4e57-b1c9-0d4e5f6a7b8c")

    fin = code(w, "Finalize", """
// Common sink: turns the item's trail / exception / outcome into rows for the three result tables.
const j = $input.first().json;
// Plain-language alert text for people (code and technical detail only in the last line).
const HUMAN = {
  low_confidence: ['Document not recognised', 'This file is not one of the document types we process (remittance advice, statement of account, deduction report), or the customer could not be identified. Nothing was sent to the finance system.', 'Open the file. If it is a real finance document, make sure the customer exists in the Customers table, then forward the e-mail again.'],
  llm_unavailable: ['Automatic classification was unavailable', 'The AI classifier did not answer, so this document could not be checked. It was not guessed and nothing was sent to the finance system.', 'Forward the e-mail again in a few minutes.'],
  unsupported_format: ['File type not supported', 'Only PDF, CSV, DOCX, JPG and ZIP files are accepted. The file was ignored.', 'Ask the sender to resend the document in a supported format.'],
  file_too_large: ['File is too large', 'The file is bigger than the allowed size and was not processed.', 'Ask the sender to split or compress it.'],
  nested_archive: ['ZIP inside a ZIP', 'Archives inside archives are rejected for safety, so nothing from this archive was processed.', 'Ask the sender to send a single-level ZIP or the files separately.'],
  invalid_archive: ['ZIP could not be opened', 'The archive is damaged or empty, so nothing from it was processed.', 'Ask the sender to create the archive again and resend it.'],
  archive_too_large: ['ZIP has too many files', 'The archive has more files than allowed, so nothing from it was processed.', 'Ask the sender to split it into smaller archives.'],
  api_unauthorized: ['Finance system refused our login', 'The access token for the finance system is missing or expired (HTTP 401). Nothing can be delivered until this is fixed.', 'Renew the API token in the n8n credential "Mock API token", then forward the e-mail again.'],
  api_forbidden: ['Finance system denied permission', 'Our access token is valid but not allowed to create records (HTTP 403).', 'Ask the finance system administrator to grant write permission to the token.'],
  retries_exhausted: ['Finance system is not answering', 'The finance system kept failing or rate-limiting after several automatic retries, so the document was not delivered.', 'Check the finance system status, then forward the e-mail again.'],
};
function humanText(j) {
  const c = j.exception.code;
  let h = HUMAN[c];
  if (!h && c.startsWith('api_rejected')) h = ['Finance system rejected the document', 'The finance system refused this record (' + c.replace('api_rejected_', 'HTTP ') + '). It will not be retried automatically.', 'Check the document against the finance system rules, correct it and resend.'];
  if (!h) h = ['Problem while processing a document', String(j.exception.detail || ''), 'Open the execution in n8n for details.'];
  let seen = '';
  if (c === 'low_confidence') {
    const dt = (/"doc_type":"([^"]*)"/.exec(j.exception.detail) || [])[1] || 'unknown';
    const ref = (/"reference":"([^"]*)"/.exec(j.exception.detail) || [])[1];
    const cf = (/"confidence":([0-9.]+)/.exec(j.exception.detail) || [])[1];
    seen = (cf ? '*AI confidence:* ' + Math.round(100 * Number(cf)) + '% in its answer (a document is accepted only with a known type and customer, at least ' + Math.round(100 * Number((j.settings || {}).llm_confidence_threshold || 0.85)) + '%)\\n' : '') + '*What the AI saw:* ' + (dt === 'unknown' ? 'a document that is not a remittance, statement or deduction report' : 'a ' + dt.replace('_', ' ') + ' for an unknown customer') + (ref ? ' (reference ' + ref + ')' : '');
  }
  const icon = j.exception.severity === 'high' ? ':rotating_light:' : ':warning:';
  return [icon + ' *' + h[0] + '*', '*File:* ' + (j.filename || '-'), '*From:* ' + (j.sender || '-') + (j.subject ? '   *Subject:* ' + j.subject : ''),
    '*What happened:* ' + h[1], seen, '*What to do:* ' + h[2], '_Technical: ' + c + ', execution ' + $execution.id + '_'].filter(Boolean).join('\\n');
}

function confText(j) {
  const thr = Math.round(100 * Number((j.settings || {}).llm_confidence_threshold || 0.85));
  return j.route === 'llm' ? Math.round(100 * (j.confidence || 0)) + '% (AI classifier, minimum required ' + thr + '%)' : '100% (matched by explicit rules)';
}
function okText(j) {
  const names = { remittance: 'Remittance advice', deduction_report: 'Deduction report', statement: 'Statement of account' };
  let cust = null;
  try { cust = $('Load customers').all().map(r => r.json).find(c => c.customer_code === j.customer_code); } catch (e) {}
  const who = j.customer_code ? (cust ? cust.name + ' (' + j.customer_code + ')' : j.customer_code) : '-';
  const from = '*From:* ' + (j.sender || '-') + (j.subject ? '   *Subject:* ' + j.subject : '');
  if (j.outcome === 'skipped_duplicate') return [':information_source: *Duplicate document skipped*', '*File:* ' + (j.filename || '-'), from,
    '*What happened:* This exact file was already processed before, so it was not sent to the finance system a second time.', '_Technical: duplicate_file_hash_'].join('\\n');
  const how = j.route === 'llm' ? 'recognised by the AI classifier (confidence ' + Math.round(100 * (j.confidence || 0)) + '%)' : 'recognised by the standard rules';
  return [':white_check_mark: *' + (names[j.doc_type] || 'Document') + ' processed*', '*Customer:* ' + who, '*Confidence:* ' + confText(j), '*File:* ' + (j.filename || '-'), from,
    '*Result:* record ' + (j.api_record_id || '-') + ' created in the finance system (' + how + ').'].join('\\n');
}
const ts = new Date().toISOString();
const common = { execution_id: String($execution.id), message_id: j.message_id || '', sha256: j.sha256 || '' };
const trail = [...(j.trail || [])];
if (!trail.length) trail.push({ stage: 'file', level: 'info', event: 'finished', detail: j.outcome || '' });
const rows = trail.map(t => ({ json: { _table: 'audit_logs', row: { ts, ...common, stage: t.stage, level: t.level, event: t.event, detail: String(t.detail || '').slice(0, 1000) } } }));
if (j.exception) rows.push({ json: { _table: 'exceptions', slack_url: (j.settings || {}).slack_webhook_url || '', slack_text: j.exception ? humanText(j) : '',
  row: { ts, ...common, filename: j.filename || '', code: j.exception.code, severity: j.exception.severity || 'medium', detail: String(j.exception.detail || '').slice(0, 1000), status: 'open' } } });
if (j.outcome === 'done' || j.outcome === 'skipped_duplicate') rows.push({ json: { _table: 'notify', slack_url: (j.settings || {}).slack_webhook_url || '',
  slack_text: String((j.settings || {}).slack_notify_success).toLowerCase() === 'false' ? '' : okText(j) } });
if (j.outcome === 'done') rows.push({ json: { _table: 'processed_files',
  row: { sha256: j.sha256, message_id: j.message_id, filename: j.filename, doc_type: j.doc_type, customer_code: j.customer_code,
         route: j.route, confidence: j.confidence ?? 1, api_record_id: j.api_record_id || '', status: 'done' } } });
return rows;
""", (5300, 100))
    sr = w.add("Which table?", "n8n-nodes-base.switch", {"rules": {"values": [
        {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
                        "conditions": [{"id": t, "leftValue": "={{ $json._table }}", "rightValue": t,
                                        "operator": {"type": "string", "operation": "equals"}}], "combinator": "and"},
         "renameOutput": True, "outputKey": t} for t in ("audit_logs", "exceptions", "processed_files", "notify")]}, "options": {}},
        3.2, (5540, 100))
    ia = dt_write(w, "Insert audit", "audit_logs", {c: "={{ $json.row." + c + " }}" for c in COLS["audit_logs"]}, (5800, 0))
    ie = dt_write(w, "Insert exception", "exceptions", {c: "={{ $json.row." + c + " }}" for c in COLS["exceptions"]}, (5800, 120))
    ip = dt_write(w, "Insert file", "processed_files", {c: "={{ $json.row." + c + " }}" for c in COLS["processed_files"]}, (5800, 240))
    sl = code(w, "Slack text", """
// Real-time alert for every exception (skipped silently when no webhook URL is configured in Settings).
const src = $('Finalize').all().find(i => i.json._table === 'exceptions');
if (!src || !src.json.slack_url) return [];
return [{ json: { slack_url: src.json.slack_url, text: src.json.slack_text } }];
""", (6040, 120))
    sh = w.add("Slack alert", "n8n-nodes-base.httpRequest", {"method": "POST", "url": "={{ $json.slack_url }}", "sendBody": True,
        "specifyBody": "json", "jsonBody": "={{ JSON.stringify({ text: $json.text }) }}", "options": {"timeout": 10000}},
        4.2, (6280, 120), onError="continueRegularOutput")

    w.link(s, rj)
    w.link(rj, fin, 0)
    w.link(rj, hf, 1)
    w.chain(hf, gd, dd, di)
    w.link(di, fin, 0)
    w.link(di, lr, 1)
    w.chain(lr, lc, rc, sx)
    w.link(sx, xp, 0)
    w.link(sx, xd, 1)
    w.link(sx, xo, 2)
    w.link(xp, c1)
    w.chain(xd, xt, c1)
    w.link(xo, c1)
    w.chain(c1, rt)
    w.link(rt, pa, 0)
    w.link(rt, bl, 1)
    w.chain(bl, lm, vl, lo)
    w.link(lo, pa, 0)
    w.link(lo, fin, 1)
    w.chain(pa, pp, ca, ro)
    w.link(ro, wt, 0)
    w.link(wt, pp)
    w.link(ro, fin, 1)
    w.link(fin, sr)
    w.link(sr, ia, 0)
    w.link(sr, ie, 1)
    w.link(sr, ip, 2)
    st = code(w, "Success text", """
// Good-news message for every processed document (switch off with settings.slack_notify_success = false).
const src = $('Finalize').all().find(i => i.json._table === 'notify');
if (!src || !src.json.slack_url || !src.json.slack_text) return [];
return [{ json: { slack_url: src.json.slack_url, text: src.json.slack_text } }];
""", (6040, 300))
    w.link(sr, st, 3)
    w.link(st, sh)
    w.chain(ie, sl, sh)
    w.save()


# --------------------------------------------------------------------------------------------
def build_error():
    w = WF("error", "04 Error Handler")
    t = w.add("Error Trigger", "n8n-nodes-base.errorTrigger", {}, 1, (0, 0))
    b = code(w, "Build exception row", """
const e = $('Error Trigger').first().json;
return [{ json: { ts: new Date().toISOString(), execution_id: String(e.execution?.id || ''), message_id: '',
  filename: e.workflow?.name || '', sha256: '', code: 'workflow_error', severity: 'high',
  detail: ((() => { const er = e.execution?.error; return (er && (er.message || (typeof er === 'string' ? er : ''))) || JSON.stringify(e).slice(0, 500); })() + ' @ ' + (e.execution?.lastNodeExecuted || '?')).slice(0, 1000), status: 'open' } }];
""", (480, 0))
    ls = dt_get(w, "Load settings", "settings", {"key": "slack_webhook_url"}, (240, 0))
    ie = dt_write(w, "Insert exception", "exceptions", {c: "={{ $json." + c + " }}" for c in COLS["exceptions"]}, (720, 0))
    sl = code(w, "Slack text", """
const url = ($('Load settings').first().json || {}).value || '';
if (!url) return [];
const r = $json;
const ex = $('Error Trigger').first().json;
return [{ json: { slack_url: url, text: [':rotating_light: *An automation failed unexpectedly*', '*Workflow:* ' + (ex.workflow?.name || r.filename), '*Step:* ' + (ex.execution?.lastNodeExecuted || 'unknown'), '*What happened:* ' + r.detail.split(' @ ')[0], '*What to do:* Open execution ' + r.execution_id + ' in n8n (Executions) to see the failing step. Documents already processed are safe; unprocessed e-mails can be forwarded again.', '_Technical: workflow_error_'].join('\\n') } }];
""", (960, 0))
    sh = w.add("Slack alert", "n8n-nodes-base.httpRequest", {"method": "POST", "url": "={{ $json.slack_url }}", "sendBody": True,
        "specifyBody": "json", "jsonBody": "={{ JSON.stringify({ text: $json.text }) }}", "options": {"timeout": 10000}},
        4.2, (1200, 0), onError="continueRegularOutput")
    w.chain(t, ls, b, ie, sl, sh)
    w.save()


def build_metrics():
    w = WF("metrics", "05 Daily Metrics")
    w.settings["errorWorkflow"] = ID["error"]
    t = w.add("Every day 08:00", "n8n-nodes-base.scheduleTrigger", {"rule": {"interval": [{"field": "days", "triggerAtHour": 8}]}}, 1.2, (0, 0))
    ga = dt_get(w, "Audit logs", "audit_logs", all_=True, once=True, pos=(240, 0))
    ge = dt_get(w, "Exceptions", "exceptions", all_=True, once=True, pos=(480, 0))
    gs = dt_get(w, "Settings", "settings", {"key": "slack_webhook_url"}, (720, 0))
    c = code(w, "Summarise last 24h", """
const since = Date.now() - 24 * 3600 * 1000;
const recent = r => new Date(r.json.ts || r.json.createdAt).getTime() >= since;
const audit = $('Audit logs').all().filter(r => r.json.id && recent(r));
const exc = $('Exceptions').all().filter(r => r.json.id && recent(r));
const count = ev => audit.filter(r => r.json.event === ev).length;
const byCode = {};
for (const e of exc) byCode[e.json.code] = (byCode[e.json.code] || 0) + 1;
const url = ($('Settings').first().json || {}).value || '';
const lines = [
  ':bar_chart: *Finance intake, last 24h*',
  'files created in API: ' + (count('created') + count('duplicate_409_treated_as_done')),
  'classified by rules: ' + count('classified_by_rules') + ' | by LLM: ' + count('classified_by_llm'),
  'duplicate files skipped: ' + count('duplicate_file_hash') + ' | messages skipped: ' + count('message_already_processed'),
  'senders not allowed: ' + count('sender_not_allowed'),
  'open exceptions (24h): ' + exc.length + (exc.length ? ' (' + Object.entries(byCode).map(([k, v]) => k + ' x' + v).join(', ') + ')' : ''),
];
return [{ json: { slack_url: url, text: lines.join('\\n') } }];
""", (960, 0))
    ii = if_(w, "Webhook set?", "={{ $json.slack_url }}", (1200, 0), operation="notEmpty")
    sh = w.add("Slack summary", "n8n-nodes-base.httpRequest", {"method": "POST", "url": "={{ $json.slack_url }}", "sendBody": True,
        "specifyBody": "json", "jsonBody": "={{ JSON.stringify({ text: $json.text }) }}", "options": {"timeout": 10000}}, 4.2, (1440, 0))
    w.chain(t, ga, ge, gs, c, ii)
    w.link(ii, sh, 0)
    w.save()


def build_form():
    """Self-service form so staff can allow a sender without any access to the n8n editor."""
    ID["form"] = "wfForm00000000001"
    w = WF("form", "07 Add Sender Form")
    w.settings["errorWorkflow"] = ID["error"]
    t = w.add("Add sender form", "n8n-nodes-base.formTrigger", {
        "path": "add-sender", "authentication": "basicAuth", "formTitle": "Allow a new sender",
        "formDescription": "Documents e-mailed from this address will be processed from now on. Takes effect immediately.",
        "formFields": {"values": [
            {"fieldLabel": "Sender email", "fieldType": "email", "requiredField": True, "placeholder": "ap@customer.com"},
            {"fieldLabel": "Customer code (optional)", "fieldType": "text", "placeholder": "NWG"},
            {"fieldLabel": "Note (optional)", "fieldType": "text", "placeholder": "Accounts payable team"}]},
        "responseMode": "lastNode", "options": {}}, 2.2, (0, 0),
        creds={"httpBasicAuth": {"id": "formauth00000001", "name": "Add sender form login"}},
        webhookId="add-sender")
    c = code(w, "Clean input", """
const f = $input.first().json;
const email = String(f['Sender email'] || '').trim().toLowerCase();
const ok = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email);
return [{ json: { ok, email, customer_code: String(f['Customer code (optional)'] || '').trim().toUpperCase(),
  note: String(f['Note (optional)'] || '').trim(), ts: new Date().toISOString(),
  message: ok ? email + ' is now an allowed sender.' : 'That does not look like an email address, nothing was changed.' } }];
""", (240, 0))
    i = if_(w, "Valid email?", "={{ $json.ok }}", (480, 0), op="boolean", operation="true")
    u = dt_write(w, "Upsert sender", "senders", {
        "email": "={{ $json.email }}", "customer_code": "={{ $json.customer_code }}", "active": "={{ true }}",
        "note": "={{ $json.note || 'added via form' }}"}, (720, -80), op="upsert", match={"email": "={{ $json.email }}"})
    a = dt_write(w, "Audit sender added", "audit_logs", {
        "ts": "={{ $('Clean input').first().json.ts }}", "execution_id": "={{ $execution.id }}", "message_id": "",
        "sha256": "", "stage": "admin", "level": "info", "event": "sender_added",
        "detail": "={{ $('Clean input').first().json.email }}"}, (960, -80))
    d = w.add("Done page", "n8n-nodes-base.form", {"operation": "completion", "completionTitle": "Sender list",
        "completionMessage": "={{ $('Clean input').first().json.message }}", "options": {}}, 2.3, (1200, 0))
    w.chain(t, c, i)
    w.link(i, u, 0)
    w.link(i, d, 1)
    w.chain(u, a, d)
    w.save()


def build_control():
    """Test-only endpoints used by the Python harness: read state, reset state, clear file hashes."""
    ID["control"] = "wfControl00000001"
    w = WF("control", "06 Harness control")
    hook = lambda name, method, path, wid, pos: w.add(name, "n8n-nodes-base.webhook", {
        "httpMethod": method, "path": path, "authentication": "headerAuth", "responseMode": "lastNode", "options": {}},
        2, pos, creds=CRED_HARNESS, webhookId=wid)
    # report
    r = hook("Report webhook", "GET", "harness-report", "a1b2c3d4-0001-4000-8000-000000000001", (0, 0))
    prev = r
    for i, t in enumerate(("processed_messages", "processed_files", "audit_logs", "exceptions")):
        n = dt_get(w, "Read " + t, t, all_=True, once=True, pos=(240 * (i + 1), 0))
        w.link(prev, n)
        prev = n
    out = code(w, "Assemble report", """
const rows = n => $(n).all().map(r => r.json).filter(r => r.id);
return [{ json: { processed_messages: rows('Read processed_messages'), processed_files: rows('Read processed_files'),
  audit_logs: rows('Read audit_logs'), exceptions: rows('Read exceptions') } }];
""", (1240, 0))
    w.link(prev, out)
    # reset everything
    r2 = hook("Reset webhook", "POST", "harness-reset", "a1b2c3d4-0002-4000-8000-000000000002", (0, 300))
    prev = r2
    for i, t in enumerate(("processed_messages", "processed_files", "audit_logs", "exceptions")):
        n = w.add("Clear " + t, "n8n-nodes-base.dataTable", {"resource": "table", "operation": "clear", "dataTableId": rl(t)},
                  1.1, (240 * (i + 1), 300), executeOnce=True)
        w.link(prev, n)
        prev = n
    mk = w.add("Reset mock API", "n8n-nodes-base.httpRequest", {"method": "POST", "url": "http://mock-api:8080/_reset", "options": {}},
               4.2, (1200, 300), executeOnce=True)
    w.link(prev, mk)
    # clear only the file-hash table (forces the API 409 path)
    r3 = hook("Clear hashes webhook", "POST", "harness-clear-hashes", "a1b2c3d4-0003-4000-8000-000000000003", (0, 600))
    c3 = w.add("Clear processed_files only", "n8n-nodes-base.dataTable", {"resource": "table", "operation": "clear",
               "dataTableId": rl("processed_files")}, 1.1, (240, 600), executeOnce=True)
    w.link(r3, c3)
    w.save()


if __name__ == "__main__":
    build_form()
    build_control()
    build_intake()
    build_message()
    build_file()
    build_error()
    build_metrics()
    print(*sorted(p.name for p in HERE.glob("*.json")), sep="\n")
