# Finance Document Intake (n8n)

Finance back-office documents (remittance advices, statements, deduction reports) arrive by e-mail, often inside ZIP archives. This n8n project reads the mailbox, checks the sender, unpacks archives, identifies customer and document type, delivers exactly one record per document to a downstream API, and reports anything that needs a person in plain language on Slack.

![Architecture](docs/architecture.png)

Rules the system follows: **never guess, never fail silently, never duplicate, keep business rules in tables staff can edit.**

- [1. What is in the box](#1-what-is-in-the-box)
- [2. Deployment](#2-deployment)
- [3. Configuration reference](#3-configuration-reference)
- [4. Operations guide for staff](#4-operations-guide-for-staff)
- [5. Slack messages explained](#5-slack-messages-explained)
- [6. Testing](#6-testing)
- [7. Troubleshooting](#7-troubleshooting)
- [8. Security notes and limits](#8-security-notes-and-limits)

## 1. What is in the box

| Workflow | Role |
|---|---|
| `01 Intake (IMAP)` | Mailbox trigger, normalises each e-mail, starts `02` once per e-mail |
| `01b Harness entry` | Test-only webhook that feeds the same pipeline (used by the test harness) |
| `02 Process Message` | Message-ID dedup, sender allowlist, claim, attachment fan-out, ZIP handling, final status |
| `03 Process File` | SHA-256 dedup, text extraction, Tier 1 rules, Tier 2 LLM, API delivery with retries, logging, Slack |
| `04 Error Handler` | Global error workflow: exception row and Slack alert for unexpected failures |
| `05 Daily Metrics` | Scheduled 24-hour summary to Slack (publish it when Slack is configured) |
| `06 Harness control` | Test-only endpoints: read state, reset state, clear file hashes |
| `07 Add Sender Form` | Self-service web form for adding an allowed sender |

Data Tables (created by `deploy/setup_tables.py`):

| Table | Purpose | Edited by |
|---|---|---|
| `customers` | customer code, name, account number, file-name hint | staff |
| `senders` | allowed e-mail addresses | staff (use the form) |
| `classification_rules` | Tier 1 rules | staff |
| `settings` | thresholds, limits, Slack, model, API address | staff / admin |
| `processed_messages` | message-level idempotency and status | system |
| `processed_files` | file-level idempotency (SHA-256) | system |
| `audit_logs` | every step of every file | system |
| `exceptions` | open items for people | system (staff set `status`) |

```
deploy/        docker-compose.yml, setup_tables.py, push_workflows.sh, open_tunnel.bat
workflows/     build_workflows.py (generates the importable JSON), check_js.py
mock_api/      stand-in for the downstream API with switchable failures
generator/     synthetic test documents + scenario manifest
harness/       run_scenarios.py (18 end-to-end scenarios)
docs/          architecture diagram, case study
```

## 2. Deployment

**Requirements:** Docker, an n8n version with Data Tables (tested on 2.44), a Gmail (or any IMAP) mailbox, a Gemini API key, a Slack incoming webhook.

1. **Start n8n.** `deploy/docker-compose.yml` runs n8n (pinned version, own volume) and the mock API. Two settings matter:
   - `NODE_FUNCTION_ALLOW_BUILTIN=crypto` (the file workflow hashes attachments in a Code node);
   - keep the editor off the public internet (the demo binds to `127.0.0.1` and is reached through an SSH tunnel; for production put a reverse proxy with authentication in front).
   Create `deploy/.env` with a random `N8N_ENCRYPTION_KEY=...` (back it up: without it saved credentials cannot be decrypted).
2. **Create the owner account** in the n8n UI, then create a short-lived API key (Settings, n8n API) and save it to `deploy/.n8n_api_key`.
3. **Create the Data Tables:**
   ```bash
   python deploy/setup_tables.py --sender first.allowed@sender.com
   ```
   This creates the eight tables, seeds customers, rules and settings, and writes `deploy/table_ids.json`. Revoke the API key afterwards.
4. **Generate and import the workflows:**
   ```bash
   python workflows/build_workflows.py      # reads table_ids.json, writes the JSON files
   python workflows/check_js.py             # syntax-checks every Code node
   ```
   Import each JSON with the n8n UI (Workflows, Import from file) or `n8n import:workflow --input=...`, then publish `01`, `02`, `03`, `04`, `07` (plus `01b` and `06` only where you run the harness).
5. **Create the credentials** (names matter, the workflows reference them):

   | Name | Type | Content |
   |---|---|---|
   | `IMAP account` | IMAP | host `imap.gmail.com`, port 993, SSL, mailbox address and an **app password** |
   | `Gemini API key` | Header Auth | header `x-goog-api-key`, value your key |
   | `Mock API token` | Header Auth | header `Authorization`, value `Bearer <token>` of the downstream API |
   | `Add sender form login` | Basic Auth | username and password staff use for the form |
   | `Harness webhook token` | Header Auth | header `X-Harness-Token` (only if you run the harness) |

   If a credential gets a different internal ID, open the node that uses it and re-select it.
6. **Fill `settings`:** `api_base_url` (your real downstream API instead of the mock), `slack_webhook_url`, `form_url` (public address of the add-sender form).
7. **Switch on Slack and mail.** Send a test e-mail from an allowed sender to the mailbox and check Slack.

## 3. Configuration reference

`settings` table (change a value, it applies to the next message, no restart):

| Key | Default | Meaning |
|---|---|---|
| `allowed_extensions` | `pdf,csv,docx,jpg,jpeg,zip` | accepted attachment types, others are rejected with an exception |
| `max_attachment_mb` | `15` | larger files are rejected |
| `max_zip_entries` | `50` | larger archives are rejected |
| `llm_model` | `gemini-3.5-flash` | Tier 2 model (model names change; update here if the API says a model is gone) |
| `llm_confidence_threshold` | `0.85` | AI answers below this go to exceptions |
| `api_base_url` | `http://mock-api:8080` | downstream API |
| `api_max_retries` | `3` | retries for 429 and 5xx |
| `api_backoff_seconds` | `2` | base wait, doubled per retry; `Retry-After` wins when present |
| `slack_webhook_url` | empty | empty means no Slack messages |
| `slack_notify_success` | `true` | `false` = only problems are posted |
| `form_url` | demo URL | link used in unknown-sender alerts |

## 4. Operations guide for staff

**Allow a new sender.** Open the add-sender form, sign in, type the e-mail address, submit. It works immediately. When Slack reports an e-mail from an unknown sender, click "add them here" in the message: the address is pre-filled. Then ask the sender to send the e-mail again (the first one was ignored and marked as read).
To block a sender, set `active` to `false` in the `senders` table (the row stays for history).

**Add a customer.** In `customers`, add a row: `customer_code` (short, upper case), `name`, `account_no` (the account number printed on that customer's documents, used to recognise them), optional `filename_hint` (a regular expression for their file names), `active = true`.

**Add or change a classification rule.** In `classification_rules`, one row per rule:

| Column | Meaning |
|---|---|
| `priority` | lower number is checked first |
| `active` | switch a rule off without deleting it |
| `match_field` | `filename`, `subject`, `csv_header` (first line of a CSV) or `content` (text of the document) |
| `pattern` | JavaScript regular expression; start it with `(?i)` for case-insensitive |
| `doc_type` | `remittance`, `deduction_report` or `statement` |

Example: documents from a new customer are called `RA_<number>.pdf`. Add `match_field = filename`, `pattern = ^RA_\d+`, `doc_type = remittance`, and add the customer in `customers`. A document is accepted by rules only when both the type and the customer are found; otherwise the AI tier looks at it.

**Work through exceptions.** `exceptions` lists everything a person must look at (code, file, message, plain detail). After you have dealt with one, set its `status` to `resolved` so the open list stays meaningful. Files that failed are never marked as delivered, so forwarding the e-mail again retries them.

**Tune sensitivity.** Raise `llm_confidence_threshold` to send more documents to people; lower it to automate more.

## 5. Slack messages explained

| Message | Meaning | What to do |
|---|---|---|
| ✅ Document processed | delivered to the finance system; customer, file, confidence and record number are shown | nothing |
| ℹ️ Duplicate document skipped | the same file was already delivered | nothing |
| ⛔ E-mail from an unknown sender | sender not on the list, nothing was opened | add the sender (link in the message) and ask for a resend, or ignore |
| ⚠️ Document not recognised | not a known document type or unknown customer; not sent anywhere | open the file; if it is real, add the customer or rule and resend |
| ⚠️ File type not supported / ZIP problems | the file type is not allowed, or the ZIP is nested, corrupt or too big | ask the sender to resend in a supported form |
| 🚨 Finance system refused / not answering | token expired (401), no permission (403), or the API kept failing | fix the token or wait for the API, then resend |
| 🚨 An automation failed unexpectedly | something outside the expected cases | open the named execution in n8n |

The last line of each message carries a short technical code for support.

## 6. Testing

`mock_api/server.py` accepts `POST /v1/documents` and fails on demand: a reference containing `RATE429` returns 429 twice, `ERR500` returns 500 twice, `BAD400` always 400, `AUTH401` always 401; the same Idempotency-Key twice returns 409.

```bash
python generator/gen_docs.py                 # synthetic documents + manifest
bash harness/run_on_server.sh                # runs all 18 scenarios and verifies the tables
bash harness/run_on_server.sh --only S06,S07 # a subset
```

The 18 scenarios cover: rules for PDF, CSV and DOCX; a scanned JPEG through the AI tier; a subject-alias match; a three-file ZIP; a nested and a corrupt ZIP; the same file twice; a replayed e-mail; an unknown sender; an unsupported file type; an unrelated PDF; API 429, 500, 400, 401; and a duplicate at the API (409).

## 7. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Sent e-mails are not picked up | the trigger reads **unread** mail in the inbox only. Check the Spam folder (mark "not spam" and add a filter), and do not open the message before it is processed |
| Nothing arrives in Slack | `slack_webhook_url` is empty or revoked; check `settings` |
| "Document not recognised" for a real document | the customer is missing in `customers`, or no rule matches; add them (section 4) |
| `llm_unavailable` exceptions | the AI service is overloaded or the model name is retired; check `llm_model`, then resend |
| Form returns 404 right after a restart | webhooks register a few seconds after n8n starts; retry |
| Saved credentials stop working after a rebuild | `N8N_ENCRYPTION_KEY` changed; restore the original key |

## 8. Security notes and limits

- Unknown senders are never opened; attachments are type- and size-checked; ZIPs are single-level only.
- Keep the n8n editor private. Only the add-sender form should be reachable from outside, behind its login.
- Rotate the n8n API key, Slack webhook and API tokens after setup; none of them is stored in the workflows.
- A new document type (beyond remittance, deduction report, statement) needs a small workflow change: the type list in the AI schema and in the Tier 1 rules is fixed.
- Demo data is synthetic and the downstream API in this repository is a mock; point `api_base_url` at the real system for production.
